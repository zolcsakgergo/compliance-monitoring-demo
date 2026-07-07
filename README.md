# Compliance Monitor — AI review of contact-center calls

An AI-powered compliance monitoring tool for customer-service calls: it reviews
transcripts against a regulatory ruleset using an LLM that **reasons** about
violations (not keyword matching), surfaces findings **live while the call is
still running**, and gives supervisors actionable options — coach the agent,
step into the call, or dismiss a false positive.

Built as a full-stack demo of production-minded LLM engineering: structured
outputs with defensive validation, escalation policy enforced in code, an
evaluation harness with a golden set, live streaming UX, and swappable model
backends (local Ollama by default, Claude on Amazon Bedrock optionally).

---

## What it does

**Batch review** — paste or pick a call transcript, get validated findings:
rule violated, severity, a verbatim evidence quote (highlighted in the
transcript), plain-language explanation, and the model's confidence. Reasoning
models stream their chain-of-thought live while they work.

**Live call monitor** — replays a call turn-by-turn (simulating a live feed
from a call platform) and reviews it incrementally in the background. Findings
pop up mid-call; a critical violation at turn 7 is on the supervisor's screen
while the customer is still on the line. Each finding offers supervisor
actions:

- **Coach** — the LLM drafts a private whisper to the agent ("walk back the
  guarantee claim, here's how"), grounded in the call so far.
- **Step in** — drafts the message the supervisor says to the customer when
  joining the call.
- **Dismiss** — waves off a false positive.

**Bring-your-own ruleset** — upload a compliance policy as a PDF. The text is
extracted and an LLM converts it into the structured rule schema (validated,
retried once, rejected with a clear error if hopeless). The uploaded ruleset
becomes active everywhere — review, live monitor, retrieval — until reset to
the built-in default (10 UK/EU retail-finance rules).

## Architecture

```
 React + TypeScript (Vite)
 ├── batch review UI ─────────── SSE ──┐        progress / reasoning / result
 └── live monitor UI ─────────── SSE ──┤        turns / findings / escalation
                                       ▼
 FastAPI backend
 ├── POST /review, /review/stream ──── agent.py / stream_agent.py
 ├── POST /live/stream, /live/action ─ live_agent.py / supervisor.py
 ├── GET|POST|DELETE /rules* ────────── pdf_rules.py / rules_store.py
 │
 ├── retrieval.py    rule retrieval (keyword now, vector-store seam reserved)
 ├── schema.py       ONE set of Pydantic models validates both the API
 │                   contract and the raw LLM output
 ├── graph_agent.py  LangGraph variant of the same agent (tool calling,
 │                   SQLite checkpointing) — behaviourally identical by design
 ├── eval_harness.py golden-set evaluation (precision/recall per rule,
 │                   JSON-validity rate, latency)
 └── providers.py    the ONLY module that imports an LLM SDK
        ├── Ollama (local, default — qwen2.5:7b / deepseek-r1:8b)
        └── Claude on Amazon Bedrock (optional — Haiku 4.5, per-model routing)

 LangSmith tracing across agents and raw LLM calls (opt-in via .env)
```

## Key engineering decisions

**The escalation policy lives in code, not in the model.** Anything
high/critical severity or below a confidence threshold escalates to a human —
computed deterministically after the LLM answers, overriding whatever the
model thought. An AI compliance product must not let the AI decide what
humans get to see.

**One schema, two jobs.** The same Pydantic models validate the HTTP API and
the model's raw JSON. Malformed model output is rejected at the boundary,
retried once with the error fed back, and — if still broken — converted into
an escalation ("invalid model output") rather than a silent failure or a
guess. The live monitor goes one step further and *salvages* individually
valid findings out of a near-valid response, preferring a partial mid-call
result over discarding the review.

**The call never pauses for the monitor.** Live checkpoint reviews run on a
background worker while turns keep flowing; findings trail the turns that
triggered them by a few seconds, exactly like a human monitor. At most one
review is in flight — a skipped checkpoint is covered by a later one or the
final end-of-call review. Mid-call reviews also carry partial-call prompt
semantics: an absence-based rule (e.g. "recording notice required") must not
fire at turn 2 just because the disclosure hasn't happened *yet*.

**Precision over recall, on purpose.** A false alarm wastes a supervisor's
time and erodes trust in the whole system. The prompt encodes this explicitly,
and the sharpest precision fix came from eval-driven iteration: the local 7B
model was emitting "findings" whose own evidence showed the agent *complying*
(a report-card misreading of the output schema). One added prompt rule —
"a finding ALWAYS means the rule was violated" — eliminated the false
positives *and* cut review latency ~5× (all those junk findings were also
generated tokens).

**Absence-based rules can't be retrieved.** Some rules are violated by what's
*missing* — no recording notice, no ID check. No retriever (keyword or vector)
can select a rule based on text that isn't there, so those rules are always
reviewed. The retrieval module documents this honestly and keeps a single
`retrieve_relevant_rules()` seam so an embeddings retriever can drop in when
the ruleset grows to hundreds of rules.

**One module owns the LLM SDKs.** Everything calls `providers.complete()` /
`stream_complete()`. Adding Claude-on-Bedrock touched one file; the agents,
the live monitor, and the PDF extractor didn't change. Bedrock models appear
in the UI picker only when AWS credentials are configured, so the app runs
fully local by default.

## Evaluation

`backend/eval_harness.py` runs a golden set of transcripts — clean calls,
clear violations, ambiguous judgment calls, and adversarial traps (e.g. an
FSCS protection explanation that *sounds* like a guarantee but is fully
compliant). It reports:

- per-rule and overall **precision / recall** (false alarms vs missed
  violations)
- **JSON-validity rate** — how often the model produced schema-valid output
  (a real reliability metric for small local models)
- **latency** per review

```sh
cd backend && MODEL_NAME=qwen2.5:7b .venv/bin/python eval_harness.py
```

The eval is pinned to the built-in ruleset so uploaded rulesets can't shift
the baseline. Golden cases are labeled with the rule IDs a competent human
reviewer would flag.

## Running it

Prereqs: Python 3.12+, Node 18+, [Ollama](https://ollama.com) with a model
pulled (`ollama pull qwen2.5:7b`; optionally `deepseek-r1:8b` for visible
reasoning).

```sh
# backend
cd backend
uv venv && uv pip install -r requirements.txt   # or python -m venv + pip
.venv/bin/uvicorn main:app --reload --port 8000

# frontend
cd frontend
npm install && npm run dev                       # http://localhost:5173
```

Optional — LangSmith tracing and/or Claude on Bedrock: copy
`backend/.env.example` to `backend/.env` and fill in the keys. With AWS
credentials present, "Claude Haiku 4.5 (Bedrock)" appears in the model picker
(≈ $0.003 per review at $1/$5 per MTok).

Try the **"Live: call goes wrong"** sample in Live mode: the call starts
compliant, the first checkpoint comes back clean, and the guaranteed-returns
violation surfaces mid-call with an escalation.

## Production roadmap

Deliberately not built — a demo that starts with two commands beats
docker-compose sprawl — but designed for:

- **Event-driven ingestion.** The live monitor consumes an in-process turn
  stream; in production that's the call platform's event feed (e.g. Genesys
  Cloud AudioHook for audio, the Notifications API for events) feeding a queue
  of review jobs with horizontally scaled workers.
- **Postgres as system of record** — rules, **versioned rulesets**, review
  results and audit log — with pgvector for retrieval at hundreds-of-rules
  scale. Every review result records the ruleset version and model that
  produced it: a regulator asking "why was this call flagged in March?" gets
  a reproducible answer.
- **Human approval for uploaded rulesets.** Extracted rules land as *pending*
  until a compliance officer approves; an LLM must not silently rewrite the
  rules its own reviews run on.
- **Supervisor feedback loop.** Dismissed findings become labeled false
  positives and fold into the eval golden set — human corrections turn into
  regression tests.
- **Adversarial conversation generation** — an agent that writes transcripts
  designed to evade each rule, measuring and hardening recall.
- **Cost/latency/quality scoring** in the eval harness across backends
  (local 7B vs hosted Claude) to make the model choice a measured tradeoff.
- **OCR fallback** for scanned rule PDFs (extension point marked in
  `pdf_rules.extract_pdf_text`).
- Multi-tenancy, per-tenant metering, and access control for SaaS delivery;
  distribution through the platform marketplace (e.g. Genesys App Foundry).

## Repo layout

```
backend/
  main.py           FastAPI app: review, live, rules endpoints (SSE streaming)
  agent.py          core reviewer: prompt, validation, retry, escalation policy
  stream_agent.py   streaming variant (progress + reasoning events)
  live_agent.py     live-call replay + background checkpoint reviews
  supervisor.py     coach / step-in message drafting
  graph_agent.py    LangGraph implementation (tools, checkpointing)
  retrieval.py      rule retrieval + the vector-store seam
  pdf_rules.py      PDF → structured ruleset extraction
  rules_store.py    active-ruleset persistence (default vs uploaded)
  schema.py         shared Pydantic contracts
  eval_harness.py   golden-set evaluation
  providers.py      model backends: Ollama (local) / Claude on Bedrock
frontend/src/
  App.tsx           batch/live modes, ruleset upload, model picker
  components/       transcript view (evidence highlighting), findings panels,
                    live monitor with supervisor actions
```
