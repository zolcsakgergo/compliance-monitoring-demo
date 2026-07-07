import type {
  Finding,
  LiveEvent,
  ModelInfo,
  ReviewResult,
  RulesetInfo,
  Step,
  SupervisorAction,
} from "./types";

// The FastAPI backend. Override at build time with VITE_API_BASE if needed.
const API_BASE = import.meta.env.VITE_API_BASE ?? "http://localhost:8000";

export async function reviewTranscript(transcript: string): Promise<ReviewResult> {
  const res = await fetch(`${API_BASE}/review`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ transcript }),
  });
  if (!res.ok) {
    throw new Error(`Review failed (${res.status} ${res.statusText})`);
  }
  return (await res.json()) as ReviewResult;
}

export async function fetchModels(): Promise<ModelInfo[]> {
  const res = await fetch(`${API_BASE}/models`);
  if (!res.ok) throw new Error(`Could not load models (${res.status})`);
  return (await res.json()) as ModelInfo[];
}

export async function fetchRuleset(): Promise<RulesetInfo> {
  const res = await fetch(`${API_BASE}/rules`);
  if (!res.ok) throw new Error(`Could not load ruleset (${res.status})`);
  return (await res.json()) as RulesetInfo;
}

// Upload a rules PDF; the backend extracts a structured ruleset from it and
// makes it the active set. Extraction runs through the LLM, so this can take
// a while — the caller should show a busy state.
export async function uploadRulesPdf(file: File): Promise<RulesetInfo> {
  const form = new FormData();
  form.append("file", file);
  const res = await fetch(`${API_BASE}/rules/upload`, {
    method: "POST",
    body: form,
  });
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (body?.detail) detail = body.detail;
    } catch {
      // non-JSON error body; keep the status text
    }
    throw new Error(detail);
  }
  return (await res.json()) as RulesetInfo;
}

export async function resetRuleset(): Promise<RulesetInfo> {
  const res = await fetch(`${API_BASE}/rules/upload`, { method: "DELETE" });
  if (!res.ok) throw new Error(`Could not reset ruleset (${res.status})`);
  return (await res.json()) as RulesetInfo;
}

export interface StreamHandlers {
  onStep: (step: Step) => void;
  onReasoning: (delta: string) => void;
  onResult: (result: ReviewResult) => void;
  onError: (message: string) => void;
}

// POST to an SSE endpoint and dispatch each `data:`-framed JSON event. Shared
// by the batch review stream and the live-call stream.
async function streamSSE(
  path: string,
  body: unknown,
  onEvent: (event: { type: string } & Record<string, unknown>) => void,
  onError: (message: string) => void,
  signal?: AbortSignal,
): Promise<void> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal,
    });
  } catch (e) {
    if (signal?.aborted) return; // user stopped — not an error
    onError(e instanceof Error ? e.message : "Network error");
    return;
  }
  if (!res.ok || !res.body) {
    onError(`Stream failed (${res.status} ${res.statusText})`);
    return;
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      let sep: number;
      while ((sep = buffer.indexOf("\n\n")) >= 0) {
        const frame = buffer.slice(0, sep);
        buffer = buffer.slice(sep + 2);
        const dataLine = frame.split("\n").find((l) => l.startsWith("data:"));
        if (!dataLine) continue;
        onEvent(JSON.parse(dataLine.slice(5).trim()));
      }
    }
  } catch (e) {
    if (signal?.aborted) return; // aborting the fetch rejects the read — expected
    onError(e instanceof Error ? e.message : "Stream interrupted");
  }
}

// Consume the SSE stream from POST /review/stream.
export async function streamReview(
  transcript: string,
  model: string | null,
  h: StreamHandlers,
  signal?: AbortSignal,
): Promise<void> {
  await streamSSE(
    "/review/stream",
    { transcript, model },
    (event) => {
      switch (event.type) {
        case "step":
          h.onStep(event as unknown as Step);
          break;
        case "reasoning":
          h.onReasoning(event.text as string);
          break;
        case "result":
          h.onResult(event.result as ReviewResult);
          break;
        case "error":
          h.onError(event.message as string);
          break;
      }
    },
    h.onError,
    signal,
  );
}

// Consume the SSE stream from POST /live/stream (live-call replay).
export async function streamLive(
  transcript: string,
  model: string | null,
  onEvent: (event: LiveEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  await streamSSE(
    "/live/stream",
    { transcript, model },
    (event) => onEvent(event as unknown as LiveEvent),
    (message) => onEvent({ type: "error", message }),
    signal,
  );
}

// Ask the backend to draft a supervisor action (coach whisper / step-in
// message) for one finding on the live call.
export async function supervisorAction(
  action: SupervisorAction,
  transcript: string,
  finding: Finding,
  model: string | null,
): Promise<string> {
  const res = await fetch(`${API_BASE}/live/action`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action, transcript, finding, model }),
  });
  if (!res.ok) throw new Error(`Action failed (${res.status} ${res.statusText})`);
  const data = (await res.json()) as { text: string };
  return data.text;
}
