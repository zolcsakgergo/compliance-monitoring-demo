import { useEffect, useRef, useState } from "react";
import "./App.css";
import type {
  LiveFinding,
  LiveTurn,
  ModelInfo,
  ReviewResult,
  RulesetInfo,
  Step,
  SupervisorAction,
} from "./types";
import {
  fetchModels,
  fetchRuleset,
  resetRuleset,
  streamLive,
  streamReview,
  supervisorAction,
  uploadRulesPdf,
} from "./api";
import { setRuleTitles } from "./rules";
import { SAMPLES } from "./samples";
import { TranscriptView } from "./components/TranscriptView";
import { FindingsPanel } from "./components/FindingsPanel";
import { LiveFindingsPanel } from "./components/LiveFindingsPanel";

type Status = "idle" | "streaming" | "done" | "error";
type Mode = "batch" | "live";

export default function App() {
  const [mode, setMode] = useState<Mode>("batch");
  const [transcript, setTranscript] = useState("");
  const [activeSample, setActiveSample] = useState<string | null>(null);
  const [status, setStatus] = useState<Status>("idle");
  const [result, setResult] = useState<ReviewResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [editing, setEditing] = useState(true);

  // Batch review streaming state.
  const [steps, setSteps] = useState<Step[]>([]);
  const [reasoning, setReasoning] = useState("");

  // Live-call monitor state.
  const [liveStatus, setLiveStatus] = useState<Status>("idle");
  const [liveTurns, setLiveTurns] = useState<LiveTurn[]>([]);
  const [liveFindings, setLiveFindings] = useState<LiveFinding[]>([]);
  const [liveLabel, setLiveLabel] = useState("");
  const [liveEscalation, setLiveEscalation] = useState<{
    escalate: boolean;
    reason: string | null;
  } | null>(null);
  const [liveError, setLiveError] = useState<string | null>(null);
  const transcriptScrollRef = useRef<HTMLDivElement | null>(null);

  // Interchangeable models, loaded from the backend.
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [model, setModel] = useState<string>("");

  // The active ruleset (default rules.json or an uploaded PDF's rules).
  const [ruleset, setRuleset] = useState<RulesetInfo | null>(null);
  const [rulesBusy, setRulesBusy] = useState(false);
  const [rulesError, setRulesError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  // Lets the user abort an in-progress (e.g. runaway reasoning) review.
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    fetchModels()
      .then((m) => {
        setModels(m);
        if (m.length) setModel(m[0].id);
      })
      .catch(() => setModels([]));
    fetchRuleset().then(applyRuleset).catch(() => setRuleset(null));
  }, []);

  function applyRuleset(rs: RulesetInfo) {
    setRuleset(rs);
    setRuleTitles(rs.rules); // so finding cards can title uploaded rule ids
  }

  async function onRulesPdfPicked(file: File | undefined) {
    if (!file) return;
    setRulesBusy(true);
    setRulesError(null);
    try {
      applyRuleset(await uploadRulesPdf(file));
    } catch (e) {
      setRulesError(e instanceof Error ? e.message : "Upload failed");
    } finally {
      setRulesBusy(false);
      if (fileInputRef.current) fileInputRef.current.value = ""; // allow re-picking the same file
    }
  }

  async function onResetRules() {
    setRulesBusy(true);
    setRulesError(null);
    try {
      applyRuleset(await resetRuleset());
    } catch (e) {
      setRulesError(e instanceof Error ? e.message : "Reset failed");
    } finally {
      setRulesBusy(false);
    }
  }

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

  // ── Live-call monitor ──────────────────────────────────────

  async function runLive() {
    if (!transcript.trim()) return;
    setLiveStatus("streaming");
    setLiveError(null);
    setLiveTurns([]);
    setLiveFindings([]);
    setLiveEscalation(null);
    setLiveLabel("Connecting…");
    setActiveId(null);
    setEditing(false);
    const controller = new AbortController();
    abortRef.current = controller;
    await streamLive(
      transcript,
      model || null,
      (event) => {
        switch (event.type) {
          case "turn":
            setLiveTurns((prev) => [...prev, event]);
            break;
          case "status":
            setLiveLabel(event.label);
            break;
          case "finding":
            setLiveFindings((prev) => [...prev, { ...event.finding }]);
            break;
          case "escalation":
            setLiveEscalation({ escalate: event.escalate, reason: event.reason });
            break;
          case "done":
            setLiveStatus("done");
            setLiveLabel("Call ended");
            break;
          case "error":
            setLiveError(event.message);
            setLiveStatus("error");
            setEditing(true);
            break;
        }
      },
      controller.signal,
    );
  }

  function stopLive() {
    abortRef.current?.abort();
    abortRef.current = null;
    setLiveStatus("idle");
    setEditing(true);
  }

  async function handleLiveAction(ruleId: string, action: SupervisorAction | "dismiss") {
    if (action === "dismiss") {
      setLiveFindings((prev) =>
        prev.map((f) => (f.rule_id === ruleId ? { ...f, dismissed: true } : f)),
      );
      return;
    }
    const finding = liveFindings.find((f) => f.rule_id === ruleId);
    if (!finding || finding.busy) return;
    setLiveFindings((prev) =>
      prev.map((f) => (f.rule_id === ruleId ? { ...f, busy: action } : f)),
    );
    // The supervisor sees the call as replayed so far — that's the context the
    // coach/step-in draft should be grounded in.
    const callSoFar = liveTurns.map((t) => `${t.speaker}: ${t.text}`).join("\n");
    try {
      const text = await supervisorAction(action, callSoFar, finding, model || null);
      setLiveFindings((prev) =>
        prev.map((f) =>
          f.rule_id === ruleId ? { ...f, busy: null, action: { kind: action, text } } : f,
        ),
      );
    } catch (e) {
      setLiveFindings((prev) =>
        prev.map((f) =>
          f.rule_id === ruleId
            ? {
                ...f,
                busy: null,
                action: {
                  kind: action,
                  text: e instanceof Error ? e.message : "Drafting failed",
                },
              }
            : f,
        ),
      );
    }
  }

  function switchMode(next: Mode) {
    if (isBusy) return;
    setMode(next);
    setActiveId(null);
    setEditing(true);
  }

  // Keep the newest turn visible while the live call replays.
  useEffect(() => {
    if (mode !== "live" || liveStatus !== "streaming") return;
    const el = transcriptScrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [mode, liveStatus, liveTurns.length]);

  const findings = status === "done" && result ? result.findings : [];
  const liveVisibleFindings = liveFindings.filter((f) => !f.dismissed);
  const liveTranscript = liveTurns.map((t) => `${t.speaker}: ${t.text}`).join("\n");
  const isBusy = status === "streaming" || liveStatus === "streaming";
  const isLive = mode === "live";
  const showLivePlayback = isLive && liveStatus !== "idle" && !editing;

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
                <div className="toolbar__title">
                  {isLive ? "Live call monitor" : "Call transcript"}
                </div>
                <div className="toolbar__sub">
                  {isLive
                    ? "Replays the call turn by turn; findings surface while the customer is still on the line."
                    : "Reviewed against " +
                      (ruleset?.source === "uploaded"
                        ? `the rules extracted from ${ruleset.name}`
                        : "the default compliance ruleset") +
                      (ruleset ? ` (${ruleset.rules.length} rules)` : "") +
                      " — reasoned, not keyword-matched."}
                </div>
              </div>
              <div style={{ display: "flex", gap: 9, alignItems: "center" }}>
                <div className="mode-toggle">
                  <button
                    className={`mode-toggle__opt${!isLive ? " mode-toggle__opt--on" : ""}`}
                    disabled={isBusy}
                    onClick={() => switchMode("batch")}
                  >
                    Batch
                  </button>
                  <button
                    className={`mode-toggle__opt${isLive ? " mode-toggle__opt--on" : ""}`}
                    disabled={isBusy}
                    onClick={() => switchMode("live")}
                  >
                    Live
                  </button>
                </div>
                {!editing && !isBusy && (
                  <button className="btn btn--ghost" onClick={() => setEditing(true)}>
                    Edit
                  </button>
                )}
                {isBusy ? (
                  <button className="btn btn--stop" onClick={isLive ? stopLive : stopReview}>
                    <span className="spinner spinner--dark" />
                    Stop
                  </button>
                ) : (
                  <button
                    className="btn btn--primary"
                    onClick={isLive ? runLive : runReview}
                    disabled={!transcript.trim()}
                  >
                    {isLive ? "Start live call" : "Review"}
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
            <div className="ruleset">
              <input
                ref={fileInputRef}
                type="file"
                accept=".pdf,application/pdf"
                style={{ display: "none" }}
                onChange={(e) => onRulesPdfPicked(e.target.files?.[0])}
              />
              <span
                className={`ruleset__chip${
                  ruleset?.source === "uploaded" ? " ruleset__chip--custom" : ""
                }`}
              >
                {ruleset === null
                  ? "Ruleset: default"
                  : ruleset.source === "uploaded"
                    ? `Custom ruleset: ${ruleset.name}`
                    : "Ruleset: default"}
              </span>
              <button
                className="btn btn--ghost btn--small"
                disabled={rulesBusy || isBusy}
                onClick={() => fileInputRef.current?.click()}
              >
                {rulesBusy ? (
                  <>
                    <span className="spinner spinner--muted" />
                    Extracting rules…
                  </>
                ) : (
                  "Upload rules PDF"
                )}
              </button>
              {ruleset?.source === "uploaded" && !rulesBusy && (
                <button
                  className="btn btn--ghost btn--small"
                  disabled={isBusy}
                  onClick={onResetRules}
                >
                  Reset to default
                </button>
              )}
              {rulesError && <span className="ruleset__error">{rulesError}</span>}
            </div>
          </div>

          <div className="transcript-scroll" ref={transcriptScrollRef}>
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
            ) : showLivePlayback ? (
              <TranscriptView
                transcript={liveTranscript}
                findings={liveVisibleFindings}
                activeId={activeId}
                onSelect={setActiveId}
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

        {isLive ? (
          <LiveFindingsPanel
            status={liveStatus}
            statusLabel={liveLabel}
            error={liveError}
            findings={liveFindings}
            escalation={liveEscalation}
            activeId={activeId}
            onSelect={setActiveId}
            onAction={handleLiveAction}
          />
        ) : (
          <FindingsPanel
            status={status}
            result={result}
            error={error}
            activeId={activeId}
            onSelect={setActiveId}
            steps={steps}
            reasoning={reasoning}
          />
        )}
      </div>
    </div>
  );
}
