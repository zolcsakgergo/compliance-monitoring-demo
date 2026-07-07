"""Model provider abstraction.

This is the only module allowed to import an LLM SDK. Everything else in the
project should go through `complete()` / `stream_complete()` so backends can be
swapped without touching call sites.

Two backends, routed PER MODEL via the MODELS map:
- "local":   Ollama, through its OpenAI-compatible API (the default).
- "bedrock": Claude on Amazon Bedrock, through the Anthropic SDK's Mantle
             client. Bedrock models only show up in the picker when AWS
             credentials are configured, so the app runs fine without them.
"""

import os
from types import SimpleNamespace

from dotenv import load_dotenv
from langsmith.wrappers import wrap_openai
from openai import OpenAI

# Load .env (LANGSMITH_* / AWS_* keys, optional overrides) before anything
# reads env — including the AWS credential chain inside the Bedrock client.
load_dotenv()

# Ollama exposes an OpenAI-compatible API at this base URL.
LOCAL_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434/v1")

# Ollama ignores the API key, but the OpenAI SDK requires a non-empty value.
LOCAL_API_KEY = os.environ.get("OLLAMA_API_KEY", "ollama")

# Bedrock region. Claude model availability varies by region; us-east-1 is the
# safe default for a demo.
AWS_REGION = os.environ.get("AWS_REGION", "us-east-1")

# Interchangeable models. `reasoning` marks models that emit a separate chain-
# of-thought the UI can stream (DeepSeek-R1 via Ollama's `reasoning` delta
# field). `backend` routes the call. Add an entry to make a model selectable.
MODELS: dict[str, dict] = {
    "qwen2.5:7b": {"label": "Qwen 2.5 7B (local)", "reasoning": False, "backend": "local"},
    "deepseek-r1:8b": {"label": "DeepSeek-R1 8B (local)", "reasoning": True, "backend": "local"},
    # Bedrock Mantle model IDs carry the `anthropic.` prefix. Haiku 4.5 is the
    # cheapest Claude ($1/$5 per MTok — ~$0.003 per review here) and is strong
    # at strict-JSON tasks, which is exactly this app's failure mode locally.
    "anthropic.claude-haiku-4-5": {
        "label": "Claude Haiku 4.5 (Bedrock)",
        "reasoning": False,
        "backend": "bedrock",
    },
}

# Default model to request. Override with MODEL_NAME.
LOCAL_MODEL = os.environ.get("MODEL_NAME", "qwen2.5:7b")

# The Anthropic API requires max_tokens. Reviews return a few hundred tokens of
# JSON; 8192 leaves generous headroom without risking runaway output.
BEDROCK_MAX_TOKENS = 8192


def _bedrock_configured() -> bool:
    """Whether AWS credentials are available (env keys or a named profile)."""
    return bool(os.environ.get("AWS_ACCESS_KEY_ID") or os.environ.get("AWS_PROFILE"))


def list_models() -> list[dict]:
    """Selectable models, for the frontend picker. Bedrock entries are hidden
    when no AWS credentials are configured."""
    return [
        {"id": name, "label": meta["label"], "reasoning": meta["reasoning"]}
        for name, meta in MODELS.items()
        if meta["backend"] != "bedrock" or _bedrock_configured()
    ]


def supports_reasoning(model: str) -> bool:
    return MODELS.get(model, {}).get("reasoning", False)


def _resolve(model: str | None) -> str:
    return model or LOCAL_MODEL


def _backend_for(model: str) -> str:
    return MODELS.get(model, {}).get("backend", "local")


def _client():
    # wrap_openai adds LangSmith tracing of the actual LLM calls. It's a no-op
    # passthrough unless LANGSMITH_TRACING=true and an API key are set, so it's
    # safe to apply unconditionally.
    return wrap_openai(OpenAI(base_url=LOCAL_BASE_URL, api_key=LOCAL_API_KEY))


def _bedrock_client():
    # Imported lazily so the app runs without the AWS extras configured.
    from anthropic import AnthropicBedrockMantle

    return AnthropicBedrockMantle(aws_region=AWS_REGION)


def _to_anthropic(messages) -> tuple[str | None, list[dict]]:
    """Split OpenAI-style messages into Anthropic's (system, messages) shape.
    All content in this app is plain text, so the conversion is direct."""
    system_parts = [m["content"] for m in messages if m["role"] == "system"]
    rest = [
        {"role": m["role"], "content": m["content"]}
        for m in messages
        if m["role"] != "system"
    ]
    return ("\n\n".join(system_parts) or None), rest


def complete(messages, tools=None, model: str | None = None, **extra):
    """Send a (blocking) chat completion request to the model's backend.

    Args:
        messages: list of {"role", "content"} dicts (OpenAI chat format).
        tools: optional list of tool definitions for function calling.
        model: model id to use; defaults to LOCAL_MODEL.
        extra: passed through to the completion call (e.g. temperature,
            response_format={"type": "json_object"} for Ollama's JSON mode).

    Returns:
        An object with a `.content` str attribute (OpenAI message shape).
    """
    model = _resolve(model)
    if _backend_for(model) == "bedrock":
        return _bedrock_complete(messages, tools=tools, model=model, **extra)

    kwargs = {"model": model, "messages": messages, **extra}
    if tools:
        kwargs["tools"] = tools

    response = _client().chat.completions.create(**kwargs)
    return response.choices[0].message


def _bedrock_complete(messages, tools=None, model: str = "", **extra):
    """Claude-on-Bedrock completion, adapted to the `.content` shape callers use."""
    if tools:
        # Only the graph agent passes tools, and it runs on the local default;
        # fail loudly rather than silently dropping them if that ever changes.
        raise ValueError("tool calling is not wired up for the bedrock backend")

    system, rest = _to_anthropic(messages)
    kwargs: dict = {"model": model, "max_tokens": BEDROCK_MAX_TOKENS, "messages": rest}
    if system:
        kwargs["system"] = system
    # temperature passes through (supported on Haiku 4.5). Ollama's JSON mode
    # (response_format) has no Bedrock equivalent here and is safely dropped —
    # Claude follows the JSON-only instruction reliably without it.
    if extra.get("temperature") is not None:
        kwargs["temperature"] = extra["temperature"]

    response = _bedrock_client().messages.create(**kwargs)
    text = "".join(b.text for b in response.content if b.type == "text")
    return SimpleNamespace(content=text, usage=response.usage)


def stream_complete(messages, model: str | None = None):
    """Stream a completion, yielding (kind, text) tuples as deltas arrive:

        ("reasoning", <delta>)  — chain-of-thought, for reasoning models only
        ("content",   <delta>)  — the answer text (the JSON we'll parse)
        ("done",      <full content>)  — emitted once at the end

    Reasoning is exposed by Ollama in a non-standard `reasoning` delta field, so
    we read it via model_dump() rather than a typed attribute.
    """
    model = _resolve(model)
    if _backend_for(model) == "bedrock":
        yield from _bedrock_stream(messages, model=model)
        return

    client = _client()
    stream = client.chat.completions.create(
        model=model, messages=messages, stream=True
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


def _bedrock_stream(messages, model: str):
    """Stream a Claude-on-Bedrock completion as (kind, text) tuples. Claude
    Haiku's chain-of-thought isn't enabled here, so only content deltas flow."""
    system, rest = _to_anthropic(messages)
    kwargs: dict = {"model": model, "max_tokens": BEDROCK_MAX_TOKENS, "messages": rest}
    if system:
        kwargs["system"] = system

    parts: list[str] = []
    with _bedrock_client().messages.stream(**kwargs) as stream:
        for text in stream.text_stream:
            parts.append(text)
            yield ("content", text)
    yield ("done", "".join(parts))
