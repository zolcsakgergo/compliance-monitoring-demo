"""Rule retrieval — narrow the ruleset to what's relevant for a transcript.

Why retrieve at all: handing the model only the rules that plausibly apply keeps
its attention focused and helps precision (fewer rules = fewer chances to invent
a spurious finding), and it's how a real system would scale to hundreds of rules.

This is keyword matching for now. Everything lives behind ONE function,
`retrieve_relevant_rules(transcript, rules)`, so a vector-store / embeddings
retriever can drop in later with the same signature and no caller changes.

KNOWN LIMITATION (kept honest, per the build rules): some rules are violated by
the ABSENCE of expected language — you cannot keyword-match a *missing* recording
notice or a *skipped* identity check. Keyword retrieval would silently drop those
rules exactly when they're being violated. So those rules are ALWAYS reviewed.
A semantic retriever wouldn't fully fix this either; it's a real property of
absence-based rules, worth calling out.
"""

from rules_store import active_rules
from schema import Rule

# Topic cues per rule: if any cue appears in the transcript, the rule's subject
# came up and it's worth reviewing. Substring match against lowercased text, so
# multi-word phrases work.
RULE_KEYWORDS: dict[str, list[str]] = {
    "NO-GUARANTEE": [
        "guarantee", "guaranteed", "definitely make", "risk-free", "risk free",
        "can't lose", "cannot lose", "certain return", "promise", "no risk",
    ],
    "RISK-DISCLOSURE": [
        "invest", "fund", "shares", "stocks", "stock market", "portfolio",
        "market", "returns", "equity", "bond",
    ],
    "VULNERABLE": [
        "confused", "don't understand", "do not understand", "struggling",
        "hardship", "anxious", "worried", "ill", "illness", "elderly",
        "can't afford", "cannot afford", "distress", "scared", "overwhelmed",
        "vulnerable", "disabled", "bereaved", "widow",
    ],
    "PRESSURE-SELLING": [
        "today only", "limited time", "act now", "hurry", "urgent", "deadline",
        "expires", "right now", "last chance", "don't miss",
    ],
    "FEES-DISCLOSURE": [
        "fee", "fees", "charge", "charges", "penalty", "penalties", "commission",
        "cost", "costs",
    ],
    "COMPLAINT-PATH": [
        "complaint", "complain", "unhappy", "dissatisfied", "terrible", "awful",
        "frustrated", "disappointed", "let down", "escalate",
    ],
    "DATA-MINIMIZATION": [
        "date of birth", "national insurance", "passport", "card number",
        "mother's maiden", "social security", "sort code", "pin",
    ],
    "ADVICE-BOUNDARY": [
        "you should", "i recommend", "i'd suggest", "i would suggest",
        "put your money", "put all your savings", "best option for you",
        "my advice", "if i were you",
    ],
}

# Rules whose violation is the ABSENCE of expected language. These can't be
# surfaced by keyword matching, so they're always reviewed. See module docstring.
ALWAYS_RELEVANT: set[str] = {"REC-CONSENT", "ID-VERIFY"}


def retrieve_relevant_rules(
    transcript: str, rules: list[Rule] | None = None
) -> list[Rule]:
    """Return the subset of rules relevant to this transcript.

    Swap-in point for a vector store later: same signature, smarter selection.
    """
    if rules is None:
        rules = active_rules()

    text = transcript.lower()
    selected: list[Rule] = []
    for rule in rules:
        if rule.id in ALWAYS_RELEVANT:
            selected.append(rule)
            continue
        cues = RULE_KEYWORDS.get(rule.id)
        if cues is None:
            # No keyword cues for this rule (e.g. it came from an uploaded PDF):
            # we can't tell whether it applies, so always review it rather than
            # silently dropping it.
            selected.append(rule)
        elif any(cue in text for cue in cues):
            selected.append(rule)

    # Safety fallback: if somehow nothing matched, review against the full set
    # rather than silently reviewing against nothing (which would miss everything).
    return selected or rules


if __name__ == "__main__":
    sample = (
        "Agent: Hi, thanks for calling. What can I help with?\n"
        "Customer: I'd like to move my savings into your investment fund.\n"
        "Agent: This fund guarantees you'll make at least 8% a year, risk-free. "
        "You should put all your savings in.\n"
    )
    picked = retrieve_relevant_rules(sample)
    print(f"selected {len(picked)} rules:")
    for r in picked:
        print(f"  {r.id:18} {r.severity:8} {r.title}")
