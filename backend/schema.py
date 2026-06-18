"""Pydantic models for the compliance product.

These models do double duty (per the handoff's design): the SAME schema both
validates the FastAPI request/response AND validates the raw JSON the LLM
returns. If the model emits something off-shape, Pydantic rejects it here and
the agent can retry / escalate.
"""

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

Severity = Literal["low", "medium", "high", "critical"]


class Finding(BaseModel):
    """One flagged compliance issue."""

    rule_id: str  # must match an id in rules.json
    severity: Severity
    evidence: str = Field(
        description="Exact quote from the transcript that evidences the issue."
    )
    explanation: str = Field(
        description="Why this constitutes a violation of the rule."
    )
    confidence: float = Field(ge=0.0, le=1.0)  # model's confidence in the finding


class ReviewResult(BaseModel):
    """The full result of reviewing one transcript."""

    findings: list[Finding]
    escalate: bool  # true if any finding is high/critical OR low confidence
    escalation_reason: str | None = None


class Rule(BaseModel):
    """One compliance rule loaded from rules.json."""

    id: str
    title: str
    severity: Severity
    description: str
    what_to_look_for: str


# rules.json lives next to this module.
RULES_PATH = Path(__file__).parent / "rules.json"


def load_rules(path: Path = RULES_PATH) -> list[Rule]:
    """Load and validate the ruleset from rules.json.

    Parsing through the Rule model means a malformed or mistyped rule (e.g. an
    invalid severity) fails loudly at load time rather than midway through a
    review.
    """
    raw = json.loads(path.read_text())
    return [Rule(**item) for item in raw]
