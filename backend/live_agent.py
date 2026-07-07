"""Live-call monitoring: replay a transcript as if the call were happening now,
reviewing incrementally at checkpoints so violations surface MID-call — the
supervisor can act while the customer is still on the line.

In production the turn stream would come from the call platform (e.g. Genesys
AudioHook / Notifications); here a stored transcript is replayed turn-by-turn
with a short delay, which exercises exactly the same incremental-review logic.

Events (one JSON object per SSE `data:` line):
    {"type": "turn",       "index": int, "speaker": str, "text": str}
    {"type": "status",     "label": str}
    {"type": "finding",    "finding": <Finding dict>}
    {"type": "escalation", "escalate": bool, "reason": str|None}
    {"type": "done",       "result": <ReviewResult dict>}

Design notes:
- Checkpoint cadence: reviewing after every turn would multiply LLM calls.
  Every CHECKPOINT_EVERY turns plus once at call end is enough to demonstrate
  mid-call detection.
- Reviews must not pause the call: a live conversation doesn't wait for the
  compliance monitor. Checkpoint reviews run on a background worker while
  turns keep replaying; results are harvested between turns as they complete,
  so findings trail the turns that triggered them by a few seconds — same as
  a real monitor. At most one review is in flight: if a checkpoint boundary
  arrives while one is still running, it's skipped (a later checkpoint or the
  final review covers those turns).
- Partial-call semantics: absence-based rules (recording notice, ID checks,
  risk warnings) must not fire at turn 2 just because the disclosure hasn't
  happened YET. Mid-call checkpoints add an in-progress note to the prompt;
  only the final checkpoint reviews with end-of-call semantics.
- Findings accumulate and dedupe by rule_id: a rule already reported at an
  earlier checkpoint is not re-emitted.
- Mid-call checkpoints get a single model attempt (an invalid response just
  means that checkpoint is skipped — the next one covers the same turns); the
  final review keeps the full retry-then-escalate policy from agent.py.
"""

import json
import re
import time
from concurrent.futures import Future, ThreadPoolExecutor

from pydantic import ValidationError

from agent import (
    INVALID_OUTPUT_PREFIX,
    MAX_ATTEMPTS,
    _apply_escalation_policy,
    _build_messages,
    _extract_json,
    _parse_and_validate,
    _sanitize_json_escapes,
)
from providers import complete
from retrieval import retrieve_relevant_rules
from schema import Finding, ReviewResult

# Pause between replayed turns. Paced like a real conversation (people take a
# few seconds per utterance): readable, and it gives background checkpoint
# reviews time to complete while the call is still running — findings land
# mid-call instead of piling up at the end. A 12-turn call plays in ~25s.
TURN_DELAY_S = 2.0

# Run a mid-call review after every N turns (plus the final end-of-call review).
CHECKPOINT_EVERY = 4

_TURN_RE = re.compile(r"^([A-Za-z][\w ]*?):\s*(.*)$")

IN_PROGRESS_NOTE = (
    "\n\nIMPORTANT: the call is still IN PROGRESS — this is a partial "
    "transcript. Do not flag a MISSING disclosure (recording notice, identity "
    "check, risk warning, fee disclosure) if it could still plausibly be given "
    "later in the call; only flag an absence once the point where it was "
    "required has clearly passed (e.g. account details were already disclosed "
    "with no identity check). And remember: if a disclosure or check WAS "
    "already given, that rule is SATISFIED — never report a rule with evidence "
    "of the agent complying. Things the agent actually said wrong are judged "
    "as normal."
)


def parse_turns(transcript: str) -> list[dict]:
    """Split a transcript into speaker turns. Unprefixed lines continue the
    previous turn (multi-line utterances)."""
    turns: list[dict] = []
    for line in transcript.splitlines():
        line = line.strip()
        if not line:
            continue
        m = _TURN_RE.match(line)
        if m:
            turns.append({"speaker": m.group(1).strip(), "text": m.group(2)})
        elif turns:
            turns[-1]["text"] += " " + line
    return turns


def _render(turns: list[dict]) -> str:
    return "\n".join(f"{t['speaker']}: {t['text']}" for t in turns)


def _salvage_findings(raw: str, valid_ids: set[str]) -> list[Finding]:
    """Best effort: pull the individually-valid findings out of a reply that
    failed strict validation (e.g. one finding of three has a null evidence).
    Live monitoring prefers a partial result over discarding the whole review."""
    try:
        data = json.loads(_sanitize_json_escapes(_extract_json(raw)))
    except json.JSONDecodeError:
        return []
    items = data.get("findings") if isinstance(data, dict) else None
    salvaged: list[Finding] = []
    for item in items if isinstance(items, list) else []:
        try:
            finding = Finding(**item)
        except ValidationError:
            continue
        if finding.rule_id in valid_ids:
            salvaged.append(finding)
    return salvaged


def _checkpoint_review(
    partial: str, model: str | None, final: bool
) -> tuple[list[Finding], Exception | None]:
    """Review the call-so-far. Returns (findings, error); error is only set when
    every attempt produced invalid output AND nothing could be salvaged."""
    rules = retrieve_relevant_rules(partial)
    valid_ids = {r.id for r in rules}
    messages = _build_messages(partial, rules)
    if not final:
        messages[-1]["content"] += IN_PROGRESS_NOTE

    attempts = MAX_ATTEMPTS if final else 1
    last_error: Exception | None = None
    raw = ""
    for _ in range(attempts):
        # temperature=0: checkpoint reviews repeat over overlapping context, so
        # determinism beats sampling variety — it cuts both JSON flakiness and
        # one-off spurious findings that would stick for the rest of the call.
        raw = complete(messages, model=model, temperature=0).content or ""
        try:
            return _parse_and_validate(raw, valid_ids).findings, None
        except (json.JSONDecodeError, ValidationError, ValueError) as e:
            last_error = e
            messages.append({"role": "assistant", "content": raw})
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "That was not valid. Return ONLY a single JSON object "
                        "matching the required schema, nothing else."
                    ),
                }
            )

    salvaged = _salvage_findings(raw, valid_ids)
    if salvaged:
        return salvaged, None
    return [], last_error


def stream_live(transcript: str, model: str | None = None):
    """Replay a call turn-by-turn, yielding events as findings emerge."""
    turns = parse_turns(transcript)
    if not turns:
        yield {
            "type": "error",
            "message": "Could not parse any speaker turns (expected 'Agent: …' / 'Customer: …' lines).",
        }
        return

    reported: dict[str, Finding] = {}

    def emit_new(findings: list[Finding]):
        for f in findings:
            if f.rule_id in reported:
                continue
            reported[f.rule_id] = f
            yield {"type": "finding", "finding": f.model_dump()}

    def escalation_event() -> dict:
        # Reuse the coded escalation policy on everything reported so far.
        result = _apply_escalation_policy(
            ReviewResult(findings=list(reported.values()), escalate=False)
        )
        return {
            "type": "escalation",
            "escalate": result.escalate,
            "reason": result.escalation_reason,
        }

    yield {"type": "status", "label": "Live call connected"}

    # One worker = at most one review in flight, mirroring one monitor per call
    # (and Ollama serialises requests anyway).
    with ThreadPoolExecutor(max_workers=1) as pool:
        in_flight: Future | None = None

        def harvest():
            """Emit results of a completed background review, if any."""
            nonlocal in_flight
            if in_flight is None or not in_flight.done():
                return
            findings, _ = in_flight.result()
            in_flight = None
            had_new = False
            for event in emit_new(findings):
                had_new = True
                yield event
            if had_new:
                yield escalation_event()
            yield {"type": "status", "label": "Listening"}

        for i, turn in enumerate(turns):
            yield {"type": "turn", "index": i, "speaker": turn["speaker"], "text": turn["text"]}
            is_last = i == len(turns) - 1
            yield from harvest()
            # Mid-call checkpoint (the final turn is covered by the end-of-call
            # review). Skipped when a review is still running — the call doesn't
            # wait for the monitor.
            if not is_last and (i + 1) % CHECKPOINT_EVERY == 0 and in_flight is None:
                yield {
                    "type": "status",
                    "label": f"Reviewing the first {i + 1} turns in the background",
                }
                in_flight = pool.submit(
                    _checkpoint_review, _render(turns[: i + 1]), model, False
                )
            if not is_last:
                time.sleep(TURN_DELAY_S)

        # Call ended: collect any still-running mid-call review before the
        # final pass (its findings are usually a subset, but dedupe decides).
        if in_flight is not None:
            findings, _ = in_flight.result()
            in_flight = None
            for event in emit_new(findings):
                yield event

        yield {"type": "status", "label": "Call ended — running final review"}
        findings, error = _checkpoint_review(_render(turns), model, final=True)
        for event in emit_new(findings):
            yield event

    result = _apply_escalation_policy(
        ReviewResult(findings=list(reported.values()), escalate=False)
    )
    if error is not None:
        # Final review never produced valid output: escalate per agent.py policy
        # (any mid-call findings are still included). First line only — full
        # pydantic tracebacks don't belong in a supervisor-facing reason.
        result.escalate = True
        reason = f"{INVALID_OUTPUT_PREFIX} ({str(error).splitlines()[0]})"
        result.escalation_reason = (
            f"{result.escalation_reason}; {reason}" if result.escalation_reason else reason
        )
    yield {"type": "escalation", "escalate": result.escalate, "reason": result.escalation_reason}
    yield {"type": "done", "result": result.model_dump()}
