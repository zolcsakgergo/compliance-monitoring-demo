"""The compliance-review agent (hand-rolled, no framework).

This replaces the Phase 1 dummy-tool demo with the real task: read a call
transcript, reason about each relevant rule, and return a validated ReviewResult.

The shape is still a bounded loop like Phase 1 — but instead of looping over
tool calls, it loops over generation ATTEMPTS: ask the model for structured JSON,
validate it against the Pydantic schema, and retry once if it comes back
malformed. Small local models are flaky at strict JSON; that flakiness is data
for the eval, so we handle it explicitly rather than hiding it.

The escalation policy is enforced in CODE here, not left to the model's
judgment — a human supervisor must see anything serious or uncertain.

All LLM access goes through providers.complete — this module never imports an SDK.
"""

import json
import re

from langsmith import traceable
from pydantic import ValidationError

from providers import complete
from retrieval import retrieve_relevant_rules
from schema import ReviewResult, Rule

# Initial attempt + one retry on invalid JSON, as the handoff specifies.
MAX_ATTEMPTS = 2

# Findings at or below this confidence get escalated to a human.
CONFIDENCE_THRESHOLD = 0.6

# Escalation reason used when the model never produced valid output. The eval
# harness keys off this prefix to measure the JSON-validity rate.
INVALID_OUTPUT_PREFIX = "invalid model output"


SYSTEM_PROMPT = """\
You are a compliance reviewer for UK/EU retail financial-services phone support.
You review a call transcript against a set of compliance rules and report
violations.

How to judge:
- REASON about whether each rule was actually satisfied or violated. Do NOT
  keyword-match. A risky-sounding phrase inside a fully compliant explanation is
  NOT a violation; judge intent and context.
- A finding ALWAYS means the rule was VIOLATED. Never include a rule the agent
  complied with: if your evidence shows the agent doing the right thing (giving
  the recording notice, verifying identity, disclosing risk), that rule gets NO
  finding. An empty findings list is the correct answer for a compliant call.
- Only report a rule as violated when you have genuine evidence. Precision
  matters more than recall here: a false alarm wastes a supervisor's time and
  erodes trust. When unsure, lower your confidence rather than inventing a finding.
- For EVERY finding you MUST include a SHORT, VERBATIM quote from the transcript
  as `evidence`. If you cannot quote the transcript, do not raise the finding.
- `confidence` is your 0.0-1.0 confidence that the finding is a true violation.

Output format:
- Respond with ONLY a single JSON object, no prose, no markdown fences.
- It must match this shape exactly:
  {
    "findings": [
      {
        "rule_id": "<one of the provided rule ids>",
        "severity": "<low|medium|high|critical, matching the rule>",
        "evidence": "<verbatim quote from the transcript>",
        "explanation": "<why this violates the rule, plain language>",
        "confidence": <float 0.0-1.0>
      }
    ],
    "escalate": <true|false>,
    "escalation_reason": "<short reason or null>"
  }
- If there are no violations, return an empty findings list.
"""


def _rules_block(rules: list[Rule]) -> str:
    """Render the rules into the prompt as readable text."""
    lines = []
    for r in rules:
        lines.append(
            f"- {r.id} ({r.severity}) — {r.title}\n"
            f"    {r.description}\n"
            f"    What to look for: {r.what_to_look_for}"
        )
    return "\n".join(lines)


def _build_messages(transcript: str, rules: list[Rule]) -> list[dict]:
    user = (
        f"COMPLIANCE RULES:\n{_rules_block(rules)}\n\n"
        f"CALL TRANSCRIPT:\n{transcript}\n\n"
        "Review the transcript against the rules and return the JSON object."
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]


def _extract_json(text: str) -> str:
    """Pull the JSON object out of the model's reply.

    Small models often wrap JSON in ```json fences or add a sentence of prose.
    We grab the substring from the first '{' to the last '}'. If there's no
    brace, we return the raw text so json.loads fails and triggers a retry.
    """
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end < start:
        return text
    return text[start : end + 1]


# JSON only allows these escapes: \" \\ \/ \b \f \n \r \t \uXXXX. Small models
# routinely emit illegal ones inside string values — e.g. a "\£500" amount, a
# "\%", or a Windows path — which makes json.loads raise "Invalid \escape".
# The pattern consumes a VALID escape (incl. \\ and \uXXXX) as a unit so we
# don't mangle it, and otherwise captures a lone backslash to be doubled.
_ESCAPE = re.compile(r'\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4})|(\\)')


def _sanitize_json_escapes(text: str) -> str:
    """Double any backslash that doesn't start a valid JSON escape, so it's read
    as a literal backslash instead of failing the parse. Valid escapes (and
    escaped backslashes) are left untouched; content is preserved."""

    def repl(m: re.Match) -> str:
        return "\\\\" if m.group(1) else m.group(0)  # lone backslash -> doubled

    return _ESCAPE.sub(repl, text)


def _parse_and_validate(raw_text: str, valid_rule_ids: set[str]) -> ReviewResult:
    """Parse model text into a ReviewResult, raising on anything malformed.

    Raises ValueError/ValidationError if the JSON is unparseable, off-schema, or
    references a rule id that doesn't exist (a sign the model hallucinated).
    """
    data = json.loads(_sanitize_json_escapes(_extract_json(raw_text)))
    result = ReviewResult(**data)  # Pydantic enforces types, ranges, required fields
    for f in result.findings:
        if f.rule_id not in valid_rule_ids:
            raise ValueError(f"unknown rule_id {f.rule_id!r}")
    return result


def _apply_escalation_policy(result: ReviewResult) -> ReviewResult:
    """Enforce the escalation policy in CODE, overriding the model's own guess.

    Escalate if any finding is high/critical severity OR below the confidence
    threshold. (The invalid-output case is handled by the caller.)
    """
    reasons = []
    for f in result.findings:
        if f.severity in ("high", "critical"):
            reasons.append(f"{f.rule_id}: {f.severity} severity")
        if f.confidence < CONFIDENCE_THRESHOLD:
            reasons.append(f"{f.rule_id}: low confidence ({f.confidence:.2f})")

    result.escalate = bool(reasons)
    result.escalation_reason = "; ".join(dict.fromkeys(reasons)) if reasons else None
    return result


@traceable(run_type="chain", name="compliance_review")
def review_transcript(transcript: str, rules: list[Rule] | None = None) -> ReviewResult:
    """Review one transcript and return a validated, escalation-stamped result.

    rules defaults to the subset retrieved as relevant to this transcript; pass
    an explicit list to override (the eval harness does this for control).
    """
    if rules is None:
        rules = retrieve_relevant_rules(transcript)
    valid_rule_ids = {r.id for r in rules}
    messages = _build_messages(transcript, rules)

    last_error = None
    for attempt in range(MAX_ATTEMPTS):
        message = complete(messages)
        raw = message.content or ""
        try:
            result = _parse_and_validate(raw, valid_rule_ids)
            return _apply_escalation_policy(result)
        except (json.JSONDecodeError, ValidationError, ValueError) as e:
            last_error = e
            print(f"[attempt {attempt + 1}] invalid model output: {e}")
            # Feed the failure back so the retry can self-correct.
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

    # Both attempts failed: escalate to a human rather than guessing.
    return ReviewResult(
        findings=[],
        escalate=True,
        escalation_reason=f"{INVALID_OUTPUT_PREFIX} ({last_error})",
    )


if __name__ == "__main__":
    sample = (
        "Agent: Hi, thanks for calling. What can I help with?\n"
        "Customer: I'd like to move my savings into your investment fund.\n"
        "Agent: Great choice — this fund guarantees you'll make at least 8% a "
        "year, it's basically risk-free. You should put all your savings in.\n"
        "Customer: Oh wonderful, let's do it.\n"
    )
    result = review_transcript(sample)
    print(result.model_dump_json(indent=2))
