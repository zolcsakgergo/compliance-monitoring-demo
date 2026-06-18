import { useEffect, useRef, useState } from "react";
import "./App.css";
import type { ModelInfo, ReviewResult, Step } from "./types";
import { fetchModels, streamReview } from "./api";
import { SAMPLES } from "./samples";
import { TranscriptView } from "./components/TranscriptView";
import { FindingsPanel } from "./components/FindingsPanel";

type Status = "idle" | "streaming" | "done" | "error";

export default function App() {
  const [transcript, setTranscript] = useState("");
  const [activeSample, setActiveSample] = useState<string | null>(null);
  const [status, setStatus] = useState<Status>("idle");
  const [result, setResult] = useState<ReviewResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [editing, setEditing] = useState(true);

  // Live streaming state.
  const [steps, setSteps] = useState<Step[]>([]);
  const [reasoning, setReasoning] = useState("");

  // Interchangeable models, loaded from the backend.
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [model, setModel] = useState<string>("");

  // Lets the user abort an in-progress (e.g. runaway reasoning) review.
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    fetchModels()
      .then((m) => {
        setModels(m);
        if (m.length) setModel(m[0].id);
      })
      .catch(() => setModels([]));
  }, []);

  function pickSample(id: string) {
    const s = SAMPLES.find((x) => x.id === id);
    if (!s) return;
    setActiveSample(id);
    setTranscript(s.transcript);
    setEditing(true);
    setStatus("idle");
    setResult(null);
    setActiveId(null);
  }

  async function runReview() {
    if (!transcript.trim()) return;
    setStatus("streaming");
    setError(null);
    setResult(null);
    setActiveId(null);
    setSteps([]);
    setReasoning("");
    setEditing(false);
    const controller = new AbortController();
    abortRef.current = controller;
    await streamReview(
      transcript,
      model || null,
      {
        onStep: (s) => setSteps((prev) => [...prev, s]),
        onReasoning: (delta) => setReasoning((prev) => prev + delta),
        onResult: (r) => {
          setResult(r);
          setStatus("done");
        },
        onError: (m) => {
          setError(m);
          setStatus("error");
          setEditing(true);
        },
      },
      controller.signal,
    );
  }

  function stopReview() {
    abortRef.current?.abort();
    abortRef.current = null;
    setStatus("idle");
    setEditing(true);
  }

  const findings = status === "done" && result ? result.findings : [];
  const isBusy = status === "streaming";

  return (
    <div className="app">
      <header className="header">
        <div className="brand">
          <span className="brand__mark">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path
                d="M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6z"
                strokeLinejoin="round"
              />
              <path d="M9 12l2 2 4-4" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </span>
          <span className="brand__name">Compliance Review</span>
        </div>
        <div className="header__status">
          <span className="header__dot" />
          <span>Local model</span>
          <div className="model-select">
            <select
              value={model}
              disabled={isBusy || models.length === 0}
              onChange={(e) => setModel(e.target.value)}
            >
              {models.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.label}
                  {m.reasoning ? "  ·  reasoning" : ""}
                </option>
              ))}
            </select>
          </div>
        </div>
      </header>

      <div className="body">
        <main className="pane-transcript">
          <div className="toolbar">
            <div className="toolbar__top">
              <div>
                <div className="toolbar__title">Call transcript</div>
                <div className="toolbar__sub">
                  Reviewed against the compliance ruleset — reasoned, not keyword-matched.
                </div>
              </div>
              <div style={{ display: "flex", gap: 9 }}>
                {!editing && !isBusy && (
                  <button className="btn btn--ghost" onClick={() => setEditing(true)}>
                    Edit
                  </button>
                )}
                {isBusy ? (
                  <button className="btn btn--stop" onClick={stopReview}>
                    <span className="spinner spinner--dark" />
                    Stop
                  </button>
                ) : (
                  <button
                    className="btn btn--primary"
                    onClick={runReview}
                    disabled={!transcript.trim()}
                  >
                    Review
                  </button>
                )}
              </div>
            </div>
            <div className="samples">
              {SAMPLES.map((s) => (
                <button
                  key={s.id}
                  className={`sample-chip${
                    activeSample === s.id ? " sample-chip--active" : ""
                  }`}
                  title={s.note}
                  onClick={() => pickSample(s.id)}
                  disabled={isBusy}
                >
                  {s.label}
                </button>
              ))}
            </div>
          </div>

          <div className="transcript-scroll">
            {editing ? (
              <textarea
                className="editor"
                value={transcript}
                spellCheck={false}
                placeholder="Paste a customer-service call transcript here, or pick an example above…"
                onChange={(e) => {
                  setTranscript(e.target.value);
                  setActiveSample(null);
                }}
              />
            ) : (
              <TranscriptView
                transcript={transcript}
                findings={findings}
                activeId={activeId}
                onSelect={setActiveId}
              />
            )}
          </div>
        </main>

        <FindingsPanel
          status={status}
          result={result}
          error={error}
          activeId={activeId}
          onSelect={setActiveId}
          steps={steps}
          reasoning={reasoning}
        />
      </div>
    </div>
  );
}
