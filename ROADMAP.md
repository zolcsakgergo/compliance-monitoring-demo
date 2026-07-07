# Interview Demo Roadmap

Target: **Software Engineer, Full Stack — Agentic AI** @ Genesys (Innovations team, JR110919).

This project is a working version of example project #2 in the job description:

> "A compliance monitoring tool that evaluates live interactions against regulatory
> requirements and gives supervisors actionable options to coach or step into
> interactions."

The plan below closes the gap between the current demo (batch transcript review)
and that sentence, while demonstrating the JD's named skills: tool calling,
structured outputs, retrieval/RAG, evaluation, agentic failure modes, LangGraph,
and cost/latency/quality scoring.

---

## What the repo already demonstrates

- **Structured outputs with defensive validation** — the same Pydantic schema
  validates both the API response and the LLM's JSON; invalid output triggers a
  bounded retry, then escalates to a human instead of guessing (`agent.py`, `schema.py`).
- **Policy in code, not in the model** — escalation rules (high/critical severity,
  low confidence) are enforced deterministically after the LLM answers.
- **Agentic patterns with LangGraph** (a named preferred qual) — plan/act graph with
  tool calling (`lookup_rule_detail`), step caps, SQLite checkpointing (`graph_agent.py`).
- **Provider abstraction** — one module owns the LLM SDK; everything else calls
  `complete()` / `stream_complete()` (`providers.py`).
- **Evaluation infrastructure** — golden-set harness with clean / violating /
  ambiguous / adversarial categories, precision/recall per rule, JSON-validity
  rate, latency stats (`eval_harness.py`).
- **Observability** — LangSmith tracing across the agent and raw LLM calls.
- **Dynamic rulesets** — upload a rules PDF; the LLM extracts a structured,
  validated ruleset that replaces the hardcoded default (`pdf_rules.py`, `rules_store.py`).
- **React/TS frontend** with SSE streaming of progress, reasoning, and results.

## Gap analysis vs the JD

| # | Gap | JD line it maps to | Status |
|---|-----|--------------------|--------|
| 1 | Reviews are post-call, not **live** | "evaluates **live** interactions" | missing — top priority |
| 2 | Escalation is a boolean, no **supervisor actions** | "gives supervisors actionable options to coach or step into interactions" | missing |
| 3 | Eval lacks **cost** scoring and model comparison | "cost/latency/quality scoring" | partial (latency + quality only) |
| 4 | No **adversarial conversation generation** | named explicitly under eval infrastructure | missing |
| 5 | Retrieval is keyword-based, not **RAG** | "retrieval/RAG" | partial (seam exists in `retrieval.py`) |
| 6 | Single flaky local model = **demo risk**; no hosted/AWS story | "Bedrock … is a plus" | missing |
| 7 | README is one line — no architecture, decisions, or eval results | "show us what you've built" | missing |

## Next steps (build order)

### 1. Live-call mode + supervisor action panel  ✅ DONE
Simulate a live interaction instead of pasting a finished transcript:
- Replay a transcript turn-by-turn (simulated Genesys AudioHook / Notifications feed).
- Incremental review as turns arrive; findings pop mid-call.
- Supervisor panel with actions per finding: **coach** (whisper suggestion to the
  agent), **step in**, **dismiss**.
- Keep the existing batch mode; live mode is a second tab/toggle.
- Talk-track: turns-as-event-stream maps to SQS/EventBridge in production.

Built as: `live_agent.py` (checkpoint reviews every 4 turns + final, partial-call
prompt semantics so absence rules don't fire prematurely, per-finding salvage of
near-valid model output), `supervisor.py` (LLM-drafted coach whisper / step-in
message), `POST /live/stream` + `POST /live/action`, Batch/Live mode toggle and
`LiveFindingsPanel` in the frontend, plus a 12-turn "Live: call goes wrong"
sample where the violation lands mid-call.

Checkpoint reviews run on a background worker so the call NEVER pauses for the
monitor (findings trail the turns by a few seconds, like a real supervisor);
at most one review is in flight, and skipped checkpoints are covered by later
ones. Note for item 3: local qwen2.5:7b is generation-bound (~17-22 tok/s and
it pads output with findings for rules that were satisfied — the false-positive
pattern and the ~30s+ review latency are the same problem); a hosted model
fixes both.

### 2. Supervisor workflow with a feedback loop
- Escalation queue view: approve / dismiss each escalated finding.
- **Dismissed findings become eval cases** — closes the loop between the product
  (example #2) and eval infrastructure (example #3).

### 3. Hosted model provider + cost scoring in eval  ◐ provider DONE
- ✅ Bedrock backend in `providers.py` via the Anthropic SDK's Mantle client:
  per-model backend routing, Claude Haiku 4.5 (`anthropic.claude-haiku-4-5`,
  $1/$5 per MTok ≈ $0.003/review), hidden from the picker unless AWS creds are
  set, local Ollama stays the default. Blocking + streaming adapted to the
  existing OpenAI-shape call sites.
- TODO: track tokens/cost per review; extend `eval_harness.py` to compare
  **small-local vs hosted** on quality / latency / cost — the JD's scoring
  triad, demonstrated rather than claimed.
- Requires: Bedrock model access granted in the AWS console + IAM keys in
  `backend/.env` (see `.env.example`).

### 4. Adversarial conversation generator
- An LLM agent that, per rule, generates transcripts designed to evade detection
  (paraphrased guarantees, buried pressure tactics, compliant-sounding violations).
- Generated cases fold into the golden set; measure recall drop.
- Agentic + eval showcase in one feature.

### 5. RAG retrieval upgrade (ChromaDB)
- Replace keyword retrieval behind the existing `retrieve_relevant_rules()` seam.
- Embed each rule's `what_to_look_for` + a few synthetic violation examples
  (rules are normative text, transcripts are dialogue — don't embed descriptions raw).
- Chunk transcript into turn windows, retrieve per-chunk, union hits.
- **Absence-based rules stay always-on** (`ALWAYS_RELEVANT`) — you can't retrieve
  "recording consent" by similarity when the violation is that nobody mentioned it.
- Honest framing: retrieval earns its keep at hundreds of rules, not 10.

### 6. README as the pitch  ✅ DONE (2026-07-07)
- What it is, architecture diagram, how to run (one command).
- Key decisions with tradeoffs: escalation-in-code, precision over recall,
  absence-based rule handling, validate-and-retry.
- Eval results table (per model: precision / recall / validity / latency / cost).
- Production roadmap section (the talk-track items below).

## Talk-track only — deliberately not built

Mention in the README/interview, don't implement:

- **Real queue infra** (SQS/Celery workers) — live mode simulates the stream;
  a demo that starts with one command beats docker-compose sprawl.
- **Postgres + pgvector as system of record** with ruleset versioning stamped
  onto every review result (regulatory reproducibility). Chroma is the demo choice.
- **Human approval step for uploaded rulesets** — extracted rules land as
  *pending* until a compliance officer approves; no LLM silently rewrites the
  rules its own reviews run on.
- **OCR for scanned PDFs** (olmOCR-2 via Ollama, or Apple Vision) — one README
  line marks the extension point in `pdf_rules.extract_pdf_text()`.
- **Multi-tenancy, metering, access control** — enterprise SaaS story.
- **Genesys Cloud integration surfaces** — AudioHook (audio), Notifications /
  EventBridge (events), App Foundry (distribution). Naming these shows platform
  research.
