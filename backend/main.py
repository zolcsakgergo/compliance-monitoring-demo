"""FastAPI app — the compliance review API.

- GET  /models         lists selectable models (for the frontend picker).
- GET  /rules          describes the active ruleset (default or uploaded).
- POST /rules/upload   upload a rules PDF; the LLM extracts a structured
                       ruleset that replaces the default until reset.
- DELETE /rules/upload resets to the default rules.json ruleset.
- POST /review         blocking review; returns a validated ReviewResult.
- POST /review/stream  Server-Sent Events: progress steps + reasoning deltas
                       (for reasoning models) + a final result event.
- POST /live/stream    SSE: replay a transcript as a live call — turns arrive
                       one by one, findings surface mid-call via incremental
                       checkpoint reviews.
- POST /live/action    draft a supervisor action (coach whisper / step-in
                       message) for one finding on the live call.

The same Pydantic models validate the HTTP response and the LLM output. This
module does NOT import an LLM SDK; all model access is inside the agent layer,
which goes through providers.
"""

import json
from typing import Literal

from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from agent import review_transcript
from live_agent import stream_live
from pdf_rules import RulesExtractionError, rules_from_pdf
from providers import list_models
from rules_store import clear_uploaded_rules, ruleset_info, save_uploaded_rules
from schema import ReviewResult
from stream_agent import stream_review
from supervisor import draft_action

app = FastAPI(title="Compliance Monitor", version="0.3.0")

# Allow the Vite dev server through CORS. Vite increments the port (5173,
# 5174, …) when one is busy, so match any localhost/127.0.0.1 port in dev
# rather than pinning a single one.
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1):\d+",
    allow_methods=["*"],
    allow_headers=["*"],
)


class ReviewRequest(BaseModel):
    transcript: str
    model: str | None = None  # which model to use; None = backend default


@app.get("/models")
def models() -> list[dict]:
    return list_models()


@app.get("/rules")
def rules() -> dict:
    return ruleset_info()


@app.post("/rules/upload")
async def upload_rules(file: UploadFile) -> dict:
    """Extract a ruleset from an uploaded PDF and make it the active ruleset."""
    if not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Please upload a PDF file.")
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")
    try:
        extracted = rules_from_pdf(data)
    except RulesExtractionError as e:
        raise HTTPException(status_code=422, detail=str(e))
    save_uploaded_rules(extracted, source_name=file.filename or "uploaded.pdf")
    return ruleset_info()


@app.delete("/rules/upload")
def reset_rules() -> dict:
    """Drop the uploaded ruleset and fall back to the default rules.json."""
    clear_uploaded_rules()
    return ruleset_info()


@app.post("/review", response_model=ReviewResult)
def review(req: ReviewRequest) -> ReviewResult:
    # Runs retrieval + reasoned review. Always returns a valid ReviewResult:
    # on model failure the agent falls back to an escalation rather than raising.
    return review_transcript(req.transcript)


@app.post("/review/stream")
def review_stream(req: ReviewRequest) -> StreamingResponse:
    """Stream the review as Server-Sent Events. Each event is one JSON object
    on a `data:` line."""

    def event_source():
        try:
            for event in stream_review(req.transcript, model=req.model):
                yield f"data: {json.dumps(event)}\n\n"
        except Exception as e:  # surface failures to the client instead of hanging
            yield f"data: {json.dumps({'type': 'error', 'message': str(e)})}\n\n"

    return StreamingResponse(
        event_source(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/live/stream")
def live_stream(req: ReviewRequest) -> StreamingResponse:
    """Replay the transcript as a live call, streaming turns + mid-call findings."""

    def event_source():
        try:
            for event in stream_live(req.transcript, model=req.model):
                yield f"data: {json.dumps(event)}\n\n"
        except Exception as e:  # surface failures to the client instead of hanging
            yield f"data: {json.dumps({'type': 'error', 'message': str(e)})}\n\n"

    return StreamingResponse(
        event_source(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


class ActionRequest(BaseModel):
    action: Literal["coach", "stepin"]
    transcript: str  # the call so far, as seen by the supervisor
    finding: dict  # the Finding being acted on
    model: str | None = None


@app.post("/live/action")
def live_action(req: ActionRequest) -> dict:
    """Draft the supervisor's coach whisper / step-in message for one finding."""
    text = draft_action(req.action, req.transcript, req.finding, model=req.model)
    return {"text": text}
