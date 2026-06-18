import type { ReviewResult, Severity, Step } from "../types";
import { SEVERITY_RANK } from "../rules";
import { severityVars } from "../severity";
import { SeverityChip } from "./SeverityChip";
import { FindingCard } from "./FindingCard";
import { ActivityPanel } from "./ActivityPanel";

type Status = "idle" | "streaming" | "done" | "error";

interface Props {
  status: Status;
  result: ReviewResult | null;
  error: string | null;
  activeId: string | null;
  onSelect: (ruleId: string | null) => void;
  steps: Step[];
  reasoning: string;
}

function highestSeverity(result: ReviewResult): Severity | null {
  let top: Severity | null = null;
  for (const f of result.findings) {
    if (!top || SEVERITY_RANK[f.severity] > SEVERITY_RANK[top]) top = f.severity;
  }
  return top;
}

function avgConfidence(result: ReviewResult): string {
  if (result.findings.length === 0) return "—";
  const sum = result.findings.reduce((a, f) => a + f.confidence, 0);
  return `${Math.round((sum / result.findings.length) * 100)}%`;
}

export function FindingsPanel({
  status,
  result,
  error,
  activeId,
  onSelect,
  steps,
  reasoning,
}: Props) {
  const count = result?.findings.length ?? 0;
  const top = result ? highestSeverity(result) : null;

  return (
    <aside className="pane-findings">
      <div className="findings-head">
        <div className="findings-head__row">
          <span className="findings-head__title">Findings</span>
          {status === "done" && (
            <span className="findings-head__count">{count}</span>
          )}
        </div>
        {status === "done" && result && (
          <div className="summary">
            <div className="summary__item">
              <span className="summary__label">Findings</span>
              <span className="summary__value">{count}</span>
            </div>
            <div className="summary__item">
              <span className="summary__label">Top severity</span>
              {top ? (
                <SeverityChip severity={top} />
              ) : (
                <span className="summary__value" style={{ fontSize: 14 }}>
                  None
                </span>
              )}
            </div>
            <div className="summary__item">
              <span className="summary__label">Avg conf.</span>
              <span className="summary__value">{avgConfidence(result)}</span>
            </div>
            <div className="summary__item">
              <span className="summary__label">Escalation</span>
              <span
                className="summary__value"
                style={{
                  fontSize: 14,
                  color: result.escalate
                    ? "var(--sev-critical-fg)"
                    : "var(--text-muted)",
                }}
              >
                {result.escalate ? "Required" : "Not req."}
              </span>
            </div>
          </div>
        )}
      </div>

      <div className="findings-scroll">
        {status === "streaming" && (
          <ActivityPanel steps={steps} reasoning={reasoning} />
        )}

        {status === "idle" && (
          <div className="state">
            <div className="state__icon state__icon--idle">
              <DocIcon />
            </div>
            <div className="state__title">No review yet</div>
            <div className="state__text">
              Paste a call transcript or pick an example, then run the review to
              see reasoned findings.
            </div>
          </div>
        )}

        {status === "error" && (
          <div className="state">
            <div className="state__icon state__icon--error">
              <AlertIcon />
            </div>
            <div className="state__title">Review failed</div>
            <div className="state__text">{error}</div>
          </div>
        )}

        {status === "done" && result && result.escalate && (
          <div className="escalation" style={severityVars("critical")}>
            <div className="escalation__head">
              <AlertIcon />
              <span className="escalation__title">Human review required</span>
            </div>
            {result.escalation_reason && (
              <div className="escalation__reason">{result.escalation_reason}</div>
            )}
            <button className="escalation__btn">Escalate to supervisor</button>
          </div>
        )}

        {status === "done" && result && count > 0 &&
          result.findings.map((f, i) => (
            <FindingCard
              key={f.rule_id + i}
              finding={f}
              index={i}
              active={f.rule_id === activeId}
              onSelect={() => onSelect(f.rule_id === activeId ? null : f.rule_id)}
            />
          ))}

        {status === "done" && result && count === 0 && (
          <div className="state">
            <div className="state__icon state__icon--clear">
              <CheckIcon />
            </div>
            <div className="state__title">No compliance issues detected</div>
            <div className="state__text">
              The agent followed procedure on the rules that applied to this call.
              Nothing requires review.
            </div>
          </div>
        )}
      </div>
    </aside>
  );
}

function DocIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6">
      <path d="M6 3h8l4 4v14H6z" strokeLinejoin="round" />
      <path d="M14 3v4h4M9 12h6M9 16h6" strokeLinecap="round" />
    </svg>
  );
}
function CheckIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
      <path d="M5 13l4 4L19 7" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
function AlertIcon() {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      style={{ width: 16, height: 16, color: "var(--sev-critical-fg)" }}
    >
      <path d="M12 3l9 16H3z" strokeLinejoin="round" />
      <path d="M12 10v4M12 17v.5" strokeLinecap="round" />
    </svg>
  );
}
