"""Active-ruleset store.

The default ruleset ships in rules.json. Uploading a rules PDF replaces it at
runtime: the extracted rules are persisted to rules_uploaded.json (gitignored,
survives restarts) and become the active set until reset.

Everything that reviews transcripts should get its rules from active_rules()
rather than schema.load_rules(), so an uploaded ruleset takes effect everywhere
(retrieval, both agents, the rule-detail tool) without further plumbing.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

from schema import Rule, load_rules

# Uploaded ruleset lives next to rules.json. The file wraps the rules with the
# source PDF's name so the UI can show where the active rules came from.
UPLOADED_RULES_PATH = Path(__file__).parent / "rules_uploaded.json"


def _read_uploaded() -> dict | None:
    if not UPLOADED_RULES_PATH.exists():
        return None
    data = json.loads(UPLOADED_RULES_PATH.read_text())
    data["rules"] = [Rule(**r) for r in data["rules"]]
    return data


def active_rules() -> list[Rule]:
    """The ruleset reviews run against: uploaded if present, else the default."""
    uploaded = _read_uploaded()
    return uploaded["rules"] if uploaded else load_rules()


def ruleset_info() -> dict:
    """Describe the active ruleset for the API/frontend."""
    uploaded = _read_uploaded()
    if uploaded:
        return {
            "source": "uploaded",
            "name": uploaded.get("source_name"),
            "uploaded_at": uploaded.get("uploaded_at"),
            "rules": [r.model_dump() for r in uploaded["rules"]],
        }
    return {
        "source": "default",
        "name": "rules.json",
        "uploaded_at": None,
        "rules": [r.model_dump() for r in load_rules()],
    }


def save_uploaded_rules(rules: list[Rule], source_name: str) -> None:
    payload = {
        "source_name": source_name,
        "uploaded_at": datetime.now(timezone.utc).isoformat(),
        "rules": [r.model_dump() for r in rules],
    }
    UPLOADED_RULES_PATH.write_text(json.dumps(payload, indent=2))


def clear_uploaded_rules() -> bool:
    """Reset to the default ruleset. Returns True if an upload was removed."""
    if UPLOADED_RULES_PATH.exists():
        UPLOADED_RULES_PATH.unlink()
        return True
    return False
