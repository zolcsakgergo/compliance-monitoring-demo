"""The compliance agent rebuilt as an EXPLICIT LangGraph StateGraph (v1 API).

agent.py (the hand-rolled loop) stays intact. This module reproduces the SAME
compliance logic — retrieval, reasoned review, schema validation, escalation —
as a graph with hand-built nodes, so we can see what the framework adds:
durable state (a SQLite checkpointer), explicit routing, and a structure you can
inspect/visualise.

HOW THE GRAPH MAPS TO THE HAND-ROLLED LOOP (agent.py), STEP FOR STEP
--------------------------------------------------------------------
  hand-rolled agent.py                    graph_agent.py
  ----------------------------------      ------------------------------------
  retrieve_relevant_rules(transcript)  →  `retrieve` node
  build system+user messages           →  `retrieve` node (writes state.messages)
  the `for attempt in range(MAX)` loop →  the cycle call_model → tools → call_model
  complete(messages, tools)            →  `call_model` node
  dispatch tool call, feed result back →  `tools` node, then edge back to call_model
  parse + validate (retry once)        →  `call_model` re-entry via conditional edge
  _apply_escalation_policy(...)        →  computed in `call_model`, stored in state
  "escalate to a human" fallback       →  `human_handoff` node (reached by routing)

The conditional edge out of `call_model` is the router that the loop's
if/else branches became: tool-calls → tools; invalid output → retry or handoff;
a finished review → handoff (if escalating) or END.

This module imports NO LLM SDK — the `call_model` node goes through
providers.complete, exactly like the hand-rolled agent. LangGraph is
orchestration only.
"""

import json
import sqlite3
import uuid
from pathlib import Path
from typing import TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError

# Reuse the exact validation + escalation logic from the hand-rolled agent so
# the two implementations stay behaviourally identical.
from agent import (
    INVALID_OUTPUT_PREFIX,
    SYSTEM_PROMPT,
    _apply_escalation_policy,
    _build_messages,
    _parse_and_validate,
)
from providers import complete
from retrieval import retrieve_relevant_rules
from rules_store import active_rules
from schema import Finding, ReviewResult

# Cap on model calls (plan/act cycles), mirroring agent.py's loop bound. Covers
# tool round-trips AND retries; the last allowed call is forced tool-free so the
# graph always terminates with a final answer attempt.
MAX_STEPS = 6


def _rule_detail() -> dict[str, str]:
    """Full rule detail, indexed by id, for the lookup_rule_detail tool. Built
    per call (not at import) so an uploaded ruleset takes effect immediately."""
    return {
        r.id: f"{r.title} (severity: {r.severity})\n{r.description}\n"
        f"What to look for: {r.what_to_look_for}"
        for r in active_rules()
    }


# --- The typed graph State ------------------------------------------------
# Stored and checkpointed between nodes. Kept JSON-friendly (dicts, not pydantic
# objects) so the SQLite checkpointer can serialize it cleanly. total=False lets
# each node return only the keys it changes.
class State(TypedDict, total=False):
    transcript: str
    rules: list[dict]  # retrieved rules (Rule.model_dump)
    messages: list[dict]  # running conversation for the model
    pending_tools: list[dict]  # tool calls awaiting execution
    findings: list[dict]  # validated Finding.model_dump
    escalate: bool
    escalation_reason: str | None
    confidence: float | None  # min confidence across findings (for routing)
    step: int  # model-call count, capped by MAX_STEPS
    needs_retry: bool
    handed_off: bool


# The graph reuses the hand-rolled agent's exact system prompt + rule context so
# the model judges identically (behavioural parity with agent.py). We only add a
# note offering the optional lookup tool.
GRAPH_TOOL_NOTE = (
    "\n\nYou may call lookup_rule_detail(rule_id) to double-check a rule's exact "
    "criteria before flagging it, but you already have each rule's description."
)

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "lookup_rule_detail",
            "description": "Get the full criteria for a compliance rule by its id.",
            "parameters": {
                "type": "object",
                "properties": {
                    "rule_id": {
                        "type": "string",
                        "description": "The rule id, e.g. 'NO-GUARANTEE'.",
                    },
                },
                "required": ["rule_id"],
            },
        },
    },
]


def lookup_rule_detail(rule_id: str) -> str:
    """Tool body: return a rule's full criteria, or an error string."""
    return _rule_detail().get(rule_id, f"No rule with id {rule_id!r}.")


# --- Nodes ----------------------------------------------------------------
def retrieve(state: State) -> dict:
    """Select relevant rules and seed the conversation (= loop setup)."""
    transcript = state["transcript"]
    rules = retrieve_relevant_rules(transcript)
    # Identical context to agent.py, plus the optional-tool note on the system
    # message — this is what keeps the graph's verdicts in line with the loop's.
    messages = _build_messages(transcript, rules)
    messages[0]["content"] = SYSTEM_PROMPT + GRAPH_TOOL_NOTE
    return {
        "rules": [r.model_dump() for r in rules],
        "messages": messages,
        "step": 0,
    }


def call_model(state: State) -> dict:
    """One model call (= one plan/act iteration in the loop)."""
    messages = list(state["messages"])
    step = state.get("step", 0) + 1
    valid_ids = {r["id"] for r in state.get("rules", [])}

    # Offer tools only while under budget; the final allowed call is forced
    # tool-free so the model must produce an answer (guarantees termination).
    allow_tools = step < MAX_STEPS
    message = complete(messages, tools=TOOLS if allow_tools else None)

    # PLAN branch: the model asked to use a tool. Record the calls and let the
    # router send us to the tools node.
    if allow_tools and message.tool_calls:
        messages.append(message.model_dump(exclude_none=True))
        pending = [
            {
                "id": tc.id,
                "name": tc.function.name,
                "args": json.loads(tc.function.arguments or "{}"),
            }
            for tc in message.tool_calls
        ]
        return {"messages": messages, "pending_tools": pending, "step": step}

    # FINAL branch: validate the structured answer.
    raw = message.content or ""
    try:
        result = _apply_escalation_policy(_parse_and_validate(raw, valid_ids))
        findings = [f.model_dump() for f in result.findings]
        confidence = min((f.confidence for f in result.findings), default=None)
        return {
            "messages": messages,
            "pending_tools": [],
            "needs_retry": False,
            "findings": findings,
            "escalate": result.escalate,
            "escalation_reason": result.escalation_reason,
            "confidence": confidence,
            "step": step,
        }
    except (json.JSONDecodeError, ValidationError, ValueError) as e:
        # Invalid output: feed the failure back, then retry or (if out of
        # attempts) escalate — same policy as the hand-rolled loop.
        messages.append({"role": "assistant", "content": raw})
        messages.append(
            {
                "role": "user",
                "content": "That was not valid. Return ONLY the JSON object.",
            }
        )
        if step >= MAX_STEPS:
            return {
                "messages": messages,
                "needs_retry": False,
                "findings": [],
                "escalate": True,
                "escalation_reason": f"{INVALID_OUTPUT_PREFIX} ({e})",
                "step": step,
            }
        return {
            "messages": messages,
            "pending_tools": [],
            "needs_retry": True,
            "step": step,
        }


def run_tools(state: State) -> dict:
    """ACT: execute the pending tool calls and feed results back."""
    messages = list(state["messages"])
    for tc in state.get("pending_tools", []):
        if tc["name"] == "lookup_rule_detail":
            result = lookup_rule_detail(**tc["args"])
        else:
            result = f"Error: no tool named {tc['name']!r}."
        messages.append(
            {"role": "tool", "tool_call_id": tc["id"], "content": str(result)}
        )
    return {"messages": messages, "pending_tools": []}


def human_handoff(state: State) -> dict:
    """Terminal node for escalations. In a real system this would enqueue the
    case for a supervisor; here we just stamp the state so callers can see the
    graph routed here rather than to a clean finish."""
    return {"handed_off": True}


# --- Routing (the loop's if/else, now an explicit conditional edge) -------
def route_after_model(state: State) -> str:
    if state.get("pending_tools"):
        return "tools"
    if state.get("needs_retry"):
        return "call_model"  # retry within the step budget
    if state.get("escalate"):
        return "human_handoff"  # low confidence or high/critical severity
    return END


def _build_graph():
    g = StateGraph(State)
    g.add_node("retrieve", retrieve)
    g.add_node("call_model", call_model)
    g.add_node("tools", run_tools)
    g.add_node("human_handoff", human_handoff)

    # v1 API: explicit START/END edges (no deprecated set_entry_point).
    g.add_edge(START, "retrieve")
    g.add_edge("retrieve", "call_model")
    g.add_conditional_edges(
        "call_model",
        route_after_model,
        {
            "tools": "tools",
            "call_model": "call_model",
            "human_handoff": "human_handoff",
            END: END,
        },
    )
    g.add_edge("tools", "call_model")
    g.add_edge("human_handoff", END)
    return g


# Durable state: a SQLite checkpointer persists every superstep, keyed by
# thread_id, so a run can be inspected or resumed. This is the headline thing
# the framework buys us over the hand-rolled loop.
_DB_PATH = Path(__file__).parent / "checkpoints.sqlite"
_conn = sqlite3.connect(str(_DB_PATH), check_same_thread=False)
_checkpointer = SqliteSaver(_conn)
GRAPH = _build_graph().compile(checkpointer=_checkpointer)


def review_transcript_graph(transcript: str, thread_id: str | None = None) -> ReviewResult:
    """Run the graph and return a ReviewResult — same contract as the
    hand-rolled review_transcript."""
    thread_id = thread_id or str(uuid.uuid4())
    final = GRAPH.invoke(
        {"transcript": transcript},
        config={"configurable": {"thread_id": thread_id}},
    )
    findings = [Finding(**f) for f in final.get("findings", [])]
    return ReviewResult(
        findings=findings,
        escalate=final.get("escalate", False),
        escalation_reason=final.get("escalation_reason"),
    )


if __name__ == "__main__":
    sample = (
        "Agent: Hi, call's recorded, and I've verified you. Our Growth Equity "
        "Fund guarantees you at least 9% a year, it's basically risk-free, you "
        "can't lose.\n"
        "Customer: Sounds amazing.\n"
    )

    # Stream so we can watch which nodes fire (the plan/act trace). With full
    # rule context the model usually answers without the lookup tool.
    print("--- node trace (violation) ---")
    for update in GRAPH.stream(
        {"transcript": sample}, config={"configurable": {"thread_id": "demo-trace"}}
    ):
        for node in update:
            print(f"  → {node}")

    print("\n--- result ---")
    print(
        review_transcript_graph(sample, thread_id="demo-result").model_dump_json(
            indent=2
        )
    )

    # The model node offers lookup_rule_detail but with full context rarely needs
    # it. Exercise the tool + tools node directly so it's verifiable regardless of
    # the model's choice: a synthetic pending call flows through run_tools.
    print("\n--- tools node (direct, deterministic) ---")
    synthetic = {
        "messages": [],
        "pending_tools": [
            {"id": "call_1", "name": "lookup_rule_detail", "args": {"rule_id": "NO-GUARANTEE"}}
        ],
    }
    out = run_tools(synthetic)
    print("  tool message fed back:", out["messages"][0]["content"][:80], "…")
    print("  pending cleared:", out["pending_tools"] == [])
