"""Supervisor actions for the live monitor.

When a finding surfaces mid-call the supervisor can act on it; the LLM drafts
the message so the supervisor edits-and-sends instead of composing from scratch:

- coach:   a private "whisper" to the agent (the customer never sees it) telling
           them what to fix right now.
- stepin:  a message the supervisor sends into the call themselves, addressed
           to the customer, correcting the compliance issue.

Plain text out — no JSON schema here, so no validation/retry machinery needed.
"""

from providers import complete
from rules_store import active_rules

COACH_SYSTEM = """\
You are a contact-centre supervisor silently monitoring a live call. A
compliance finding was just raised against the agent. Write a short private
whisper message to the AGENT (the customer cannot hear it): what to correct or
say next, right now, on this call. 1-2 sentences, direct and practical, no
preamble. Respond with the whisper text only."""

STEPIN_SYSTEM = """\
You are a contact-centre supervisor stepping into a live call because of a
compliance finding against the agent. Write the message you say to the
CUSTOMER as you join: introduce yourself as the supervisor, correct or clarify
the compliance issue plainly (e.g. walk back a misleading claim, give the
required disclosure), and keep their trust. 2-3 sentences, natural spoken
language, no preamble. Respond with the message text only."""

_SYSTEMS = {"coach": COACH_SYSTEM, "stepin": STEPIN_SYSTEM}


def _rule_context(rule_id: str) -> str:
    for r in active_rules():
        if r.id == rule_id:
            return f"{r.title}: {r.description}"
    return rule_id


def draft_action(
    action: str, transcript: str, finding: dict, model: str | None = None
) -> str:
    """Draft the supervisor's coach/step-in message for one finding."""
    system = _SYSTEMS.get(action)
    if system is None:
        raise ValueError(f"unknown supervisor action {action!r}")

    user = (
        f"CALL SO FAR:\n{transcript}\n\n"
        f"COMPLIANCE FINDING:\n"
        f"- Rule: {_rule_context(finding.get('rule_id', ''))}\n"
        f"- Severity: {finding.get('severity')}\n"
        f"- Evidence: \"{finding.get('evidence')}\"\n"
        f"- Why it's a violation: {finding.get('explanation')}"
    )
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    text = (complete(messages, model=model).content or "").strip()
    # Models sometimes wrap short replies in quotes; unwrap for clean display.
    if len(text) > 1 and text[0] in "\"'" and text[-1] == text[0]:
        text = text[1:-1].strip()
    return text
