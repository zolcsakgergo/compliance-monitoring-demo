"""FastAPI app — the compliance review API.

- GET  /models         lists selectable models (for the frontend picker).
- POST /review         blocking review; returns a validated ReviewResult.
- POST /review/stream  Server-Sent Events: progress steps + reasoning deltas
                       (for reasoning models) + a final result event.

The same Pydantic models validate the HTTP response and the LLM output. This
module does NOT import an LLM SDK; all model access is inside the agent layer,
which goes through providers.
"""

import json

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from agent import review_transcript
from providers import list_models
from schema import ReviewResult
from stream_agent import stream_review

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
