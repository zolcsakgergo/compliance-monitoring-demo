"""Model provider abstraction.

This is the only module allowed to import an LLM SDK. Everything else in the
project should go through `complete()` so the underlying backend can be swapped
without touching call sites.
"""

import os

from dotenv import load_dotenv
from langsmith.wrappers import wrap_openai
from openai import OpenAI

# Load .env (LANGSMITH_* keys, optional overrides) before anything reads env.
load_dotenv()

# Selects which backend `complete()` talks to. Only "local" (Ollama) is wired
# up for now; other values raise so misconfiguration fails loudly.
MODEL_BACKEND = os.environ.get("MODEL_BACKEND", "local")

# Ollama exposes an OpenAI-compatible API at this base URL.
LOCAL_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434/v1")

# Ollama ignores the API key, but the OpenAI SDK requires a non-empty value.
LOCAL_API_KEY = os.environ.get("OLLAMA_API_KEY", "ollama")

# Interchangeable models. `reasoning` marks models that emit a separate chain-
# of-thought (DeepSeek-R1 surfaces it in a `reasoning` field via Ollama's
# OpenAI-compatible API). Add an entry here to make a pulled model selectable.
MODELS: dict[str, dict] = {
    "qwen2.5:7b": {"label": "Qwen 2.5 7B", "reasoning": False},
    "deepseek-r1:8b": {"label": "DeepSeek-R1 8B", "reasoning": True},
}

# Default model to request. Override with MODEL_NAME (must be pulled in Ollama).
LOCAL_MODEL = os.environ.get("MODEL_NAME", "qwen2.5:7b")


def list_models() -> list[dict]:
    """Selectable models, for the frontend picker."""
    return [
        {"id": name, "label": meta["label"], "reasoning": meta["reasoning"]}
        for name, meta in MODELS.items()
    ]


def supports_reasoning(model: str) -> bool:
    return MODELS.get(model, {}).get("reasoning", False)


def _resolve(model: str | None) -> str:
    return model or LOCAL_MODEL


def _client():
    if MODEL_BACKEND != "local":
        raise ValueError(
            f"Unsupported MODEL_BACKEND={MODEL_BACKEND!r}; only 'local' is supported."
        )
    # wrap_openai adds LangSmith tracing of the actual LLM calls. It's a no-op
    # passthrough unless LANGSMITH_TRACING=true and an API key are set, so it's
    # safe to apply unconditionally.
    return wrap_openai(OpenAI(base_url=LOCAL_BASE_URL, api_key=LOCAL_API_KEY))


def complete(messages, tools=None, model: str | None = None, **extra):
    """Send a (blocking) chat completion request to the configured backend.

    Args:
        messages: list of {"role", "content"} dicts (OpenAI chat format).
        tools: optional list of tool definitions for function calling.
        model: model id to use; defaults to LOCAL_MODEL.
        extra: passed through to the completion call (e.g. temperature,
            response_format={"type": "json_object"} for Ollama's JSON mode).

    Returns:
        The first choice's message object from the completion response.
    """
    client = _client()

    kwargs = {"model": _resolve(model), "messages": messages, **extra}
    if tools:
        kwargs["tools"] = tools

    response = client.chat.completions.create(**kwargs)
    return response.choices[0].message


def stream_complete(messages, model: str | None = None):
    """Stream a completion, yielding (kind, text) tuples as deltas arrive:

        ("reasoning", <delta>)  — chain-of-thought, for reasoning models only
        ("content",   <delta>)  — the answer text (the JSON we'll parse)
        ("done",      <full content>)  — emitted once at the end

    Reasoning is exposed by Ollama in a non-standard `reasoning` delta field, so
    we read it via model_dump() rather than a typed attribute.
    """
    client = _client()
    stream = client.chat.completions.create(
        model=_resolve(model), messages=messages, stream=True
    )
    content_parts: list[str] = []
    try:
        for chunk in stream:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta.model_dump()
            if delta.get("reasoning"):
                yield ("reasoning", delta["reasoning"])
            if delta.get("content"):
                content_parts.append(delta["content"])
                yield ("content", delta["content"])
        yield ("done", "".join(content_parts))
    finally:
        # If the consumer stops early (client disconnected / aborted), closing
        # the stream tears down the HTTP connection to Ollama, which cancels the
        # in-flight generation instead of letting it run to completion unseen.
        close = getattr(stream, "close", None)
        if callable(close):
            close()
