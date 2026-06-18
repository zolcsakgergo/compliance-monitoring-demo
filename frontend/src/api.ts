import type { ModelInfo, ReviewResult, Step } from "./types";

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

export interface StreamHandlers {
  onStep: (step: Step) => void;
  onReasoning: (delta: string) => void;
  onResult: (result: ReviewResult) => void;
  onError: (message: string) => void;
}

// Consume the SSE stream from POST /review/stream. Parses `data:` framed JSON
// events from the response body and dispatches them to the handlers.
export async function streamReview(
  transcript: string,
  model: string | null,
  h: StreamHandlers,
  signal?: AbortSignal,
): Promise<void> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}/review/stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ transcript, model }),
      signal,
    });
  } catch (e) {
    if (signal?.aborted) return; // user stopped — not an error
    h.onError(e instanceof Error ? e.message : "Network error");
    return;
  }
  if (!res.ok || !res.body) {
    h.onError(`Stream failed (${res.status} ${res.statusText})`);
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
        const event = JSON.parse(dataLine.slice(5).trim());
        switch (event.type) {
          case "step":
            h.onStep(event);
            break;
          case "reasoning":
            h.onReasoning(event.text);
            break;
          case "result":
            h.onResult(event.result);
            break;
          case "error":
            h.onError(event.message);
            break;
        }
      }
    }
  } catch (e) {
    if (signal?.aborted) return; // aborting the fetch rejects the read — expected
    h.onError(e instanceof Error ? e.message : "Stream interrupted");
  }
}
