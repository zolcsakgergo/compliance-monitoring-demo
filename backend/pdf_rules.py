"""Turn an uploaded rules PDF into a validated ruleset.

Two stages:
  1. pypdf extracts the raw text from the PDF.
  2. The LLM converts that free text into structured Rule objects (same JSON-
     with-validation-and-one-retry pattern as agent.review_transcript). Small
     models are flaky at strict JSON; the retry + Pydantic validation is the
     same defence the review path uses.

Raises RulesExtractionError with a human-readable message on any failure, so
the API layer can map it straight to a 4xx response.
"""

import io
import json
import re

from pydantic import ValidationError
from pypdf import PdfReader

from agent import _extract_json, _sanitize_json_escapes
from providers import complete
from schema import Rule

# One retry on invalid JSON, mirroring agent.MAX_ATTEMPTS.
MAX_ATTEMPTS = 2

# Cap the text handed to the model. Local 7-8B models degrade (and slow to a
# crawl) on very long prompts; a rules document past this size is almost
# certainly boilerplate-heavy, and the front of the document carries the rules.
MAX_TEXT_CHARS = 24_000


class RulesExtractionError(Exception):
    """The PDF could not be turned into a valid ruleset."""


EXTRACTION_SYSTEM_PROMPT = """\
You convert a compliance-rules document into a structured ruleset for an
automated call-transcript reviewer.

Read the document and extract each distinct compliance rule. For every rule
produce:
- "id": a SHORT unique identifier in UPPER-KEBAB-CASE derived from the rule's
  subject (e.g. "REC-CONSENT", "FEES-DISCLOSURE").
- "title": a short human-readable title.
- "severity": one of exactly "low", "medium", "high", "critical" — judge from
  the document's own emphasis; use "medium" when the document gives no signal.
- "description": what the rule requires, in one or two plain sentences.
- "what_to_look_for": concrete guidance for a reviewer reading a call
  transcript — what would show the rule being violated or satisfied.

Guidelines:
- Extract rules that can be checked against a phone-call transcript. Skip pure
  boilerplate (tables of contents, legal citations, version history).
- Do not invent rules that are not in the document.
- Ids must be unique.

Output format:
- Respond with ONLY a single JSON object, no prose, no markdown fences:
  {"rules": [{"id": ..., "title": ..., "severity": ..., "description": ...,
  "what_to_look_for": ...}]}
"""


def extract_pdf_text(data: bytes) -> str:
    """Pull the plain text out of a PDF, or raise RulesExtractionError."""
    try:
        reader = PdfReader(io.BytesIO(data))
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    except Exception as e:
        raise RulesExtractionError(f"Could not read the PDF: {e}") from e
    text = text.strip()
    if not text:
        raise RulesExtractionError(
            "The PDF contains no extractable text (it may be a scanned image)."
        )
    return text[:MAX_TEXT_CHARS]


def _normalize_id(raw: str) -> str:
    """Force an id into UPPER-KEBAB-CASE so ids are stable and displayable."""
    slug = re.sub(r"[^A-Za-z0-9]+", "-", raw).strip("-").upper()
    return slug or "RULE"


def _parse_rules(raw_text: str) -> list[Rule]:
    """Parse model output into validated Rules; raise on anything malformed."""
    data = json.loads(_sanitize_json_escapes(_extract_json(raw_text)))
    items = data.get("rules")
    if not isinstance(items, list) or not items:
        raise ValueError("no rules found in model output")

    rules: list[Rule] = []
    seen: set[str] = set()
    for item in items:
        rule = Rule(**item)
        rule.id = _normalize_id(rule.id)
        # De-duplicate ids rather than failing: -2, -3, … suffixes.
        base, n = rule.id, 2
        while rule.id in seen:
            rule.id = f"{base}-{n}"
            n += 1
        seen.add(rule.id)
        rules.append(rule)
    return rules


def rules_from_pdf(data: bytes) -> list[Rule]:
    """Extract a validated ruleset from PDF bytes, or raise RulesExtractionError."""
    text = extract_pdf_text(data)

    messages = [
        {"role": "system", "content": EXTRACTION_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": f"RULES DOCUMENT:\n{text}\n\nExtract the ruleset as the JSON object.",
        },
    ]

    last_error: Exception | None = None
    for _ in range(MAX_ATTEMPTS):
        # temperature=0 + JSON mode: extraction should be deterministic and
        # well-formed, unlike the review path where sampling variety is fine.
        raw = (
            complete(
                messages,
                temperature=0,
                response_format={"type": "json_object"},
            ).content
            or ""
        )
        try:
            return _parse_rules(raw)
        except (json.JSONDecodeError, ValidationError, ValueError) as e:
            last_error = e
            # Feed the failure back so the retry can self-correct.
            messages.append({"role": "assistant", "content": raw})
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "That was not valid. Return ONLY a single JSON object of "
                        'the form {"rules": [...]} matching the required schema.'
                    ),
                }
            )

    raise RulesExtractionError(
        f"The model could not produce a valid ruleset from this PDF ({last_error})."
    )
