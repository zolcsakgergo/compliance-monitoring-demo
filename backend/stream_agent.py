"""Streaming variant of the compliance review.

Same logic as agent.review_transcript (retrieval → reasoned review → validation
→ escalation), but yields a sequence of events as it goes so the UI can show
progress live:

    {"type": "step",      "key": ..., "label": ..., "detail": ...}
    {"type": "reasoning", "text": <delta>}      # reasoning models only
    {"type": "result",    "result": <ReviewResult dict>}

agent.py (blocking) stays the canonical path used by POST /review; this powers
POST /review/stream. Logic is shared via the imported helpers so the two don't
drift.
"""

import json

from pydantic import ValidationError

from agent import (
    INVALID_OUTPUT_PREFIX,
    _apply_escalation_policy,
    _build_messages,
    _parse_and_validate,
)
from providers import complete, stream_complete
from retrieval import retrieve_relevant_rules
from schema import ReviewResult


def stream_review(transcript: str, model: str | None = None):
    """Run a review, yielding progress/reasoning/result events."""
    yield {"type": "step", "key": "retrieve", "label": "Retrieving relevant rules"}
    rules = retrieve_relevant_rules(transcript)
    valid_ids = {r.id for r in rules}
    yield {
        "type": "step",
        "key": "analyze",
        "label": f"Reviewing against {len(rules)} rule{'s' if len(rules) != 1 else ''}",
        "detail": ", ".join(r.id for r in rules),
    }

    messages = _build_messages(transcript, rules)

    # Reasoning models can take tens of seconds to first token (cold load +
    # prompt processing), during which no deltas arrive. Emit a waiting step so
    # the UI shows activity instead of looking frozen.
    yield {"type": "step", "key": "await", "label": "Waiting for the model"}

    # Stream the model. Reasoning deltas go to the UI; content deltas are the
    # JSON answer assembling, which we keep until 'done' to parse.
    raw = ""
    reasoning_started = False
    for kind, text in stream_complete(messages, model=model):
        if kind == "reasoning":
            if not reasoning_started:
                reasoning_started = True
                yield {"type": "step", "key": "reason", "label": "Reasoning"}
            yield {"type": "reasoning", "text": text}
        elif kind == "done":
            raw = text

    yield {"type": "step", "key": "validate", "label": "Validating findings"}
    try:
        result = _apply_escalation_policy(_parse_and_validate(raw, valid_ids))
    except (json.JSONDecodeError, ValidationError, ValueError):
        # One blocking retry, mirroring the hand-rolled agent's policy.
        messages.append({"role": "assistant", "content": raw})
        messages.append(
            {"role": "user", "content": "That was not valid. Return ONLY the JSON object."}
        )
        try:
            retry = complete(messages, model=model)
            result = _apply_escalation_policy(
                _parse_and_validate(retry.content or "", valid_ids)
            )
        except (json.JSONDecodeError, ValidationError, ValueError) as e:
            result = ReviewResult(
                findings=[],
                escalate=True,
                escalation_reason=f"{INVALID_OUTPUT_PREFIX} ({e})",
            )

    yield {"type": "result", "result": result.model_dump()}
