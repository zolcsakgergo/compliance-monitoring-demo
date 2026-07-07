import type { LiveFinding, SupervisorAction } from "../types";
import { severityVars } from "../severity";
import { FindingCard } from "./FindingCard";

type LiveStatus = "idle" | "streaming" | "done" | "error";

interface Props {
  status: LiveStatus;
  statusLabel: string;
  error: string | null;
  findings: LiveFinding[];
  escalation: { escalate: boolean; reason: string | null } | null;
  activeId: string | null;
  onSelect: (ruleId: string | null) => void;
  onAction: (ruleId: string, action: SupervisorAction | "dismiss") => void;
}

const ACTION_LABEL: Record<SupervisorAction, string> = {
  coach: "Whisper to agent",
  stepin: "Supervisor step-in",
};

export function LiveFindingsPanel({
  status,
  statusLabel,
  error,
  findings,
  escalation,
  activeId,
  onSelect,
  onAction,
}: Props) {
  const open = findings.filter((f) => !f.dismissed);

  return (
    <aside className="pane-findings">
      <div className="findings-head">
        <div className="findings-head__row">
          <span className="findings-head__title">Live monitor</span>
          {status === "streaming" && (
            <span className="live-badge">
              <span className="live-badge__dot" />
              LIVE
            </span>
          )}
          {findings.length > 0 && (
            <span className="findings-head__count">{open.length}</span>
          )}
        </div>
        {status !== "idle" && statusLabel && (
          <div className="live-status">
            {status === "streaming" && <span className="spinner spinner--muted" />}
            <span>{statusLabel}</span>
          </div>
        )}
      </div>

      <div className="findings-scroll">
        {status === "idle" && (
          <div className="state">
            <div className="state__icon state__icon--idle">
              <HeadsetIcon />
            </div>
            <div className="state__title">No call in progress</div>
            <div className="state__text">
              Start a live call to replay the transcript turn by turn. Findings
              surface mid-call, and you can coach the agent or step in while the
              customer is still on the line.
            </div>
          </div>
        )}

        {status === "error" && (
          <div className="state">
            <div className="state__icon state__icon--error">
              <AlertIcon />
            </div>
            <div className="state__title">Live monitor failed</div>
            <div className="state__text">{error}</div>
          </div>
        )}

        {escalation?.escalate && status !== "idle" && (
          <div className="escalation" style={severityVars("critical")}>
            <div className="escalation__head">
              <AlertIcon />
              <span className="escalation__title">Supervisor attention required</span>
            </div>
            {escalation.reason && (
              <div className="escalation__reason">{escalation.reason}</div>
            )}
          </div>
        )}

        {findings.map((f, i) => (
          <FindingCard
            key={f.rule_id + i}
            finding={f}
            index={i}
            active={f.rule_id === activeId}
            dimmed={f.dismissed}
            onSelect={() => onSelect(f.rule_id === activeId ? null : f.rule_id)}
            footer={
              f.dismissed ? (
                <span className="live-dismissed">Dismissed by supervisor</span>
              ) : (
                <>
                  <div className="live-actions">
                    <ActionButton
                      label="Coach"
                      busy={f.busy === "coach"}
                      disabled={!!f.busy}
                      onClick={() => onAction(f.rule_id, "coach")}
                    />
                    <ActionButton
                      label="Step in"
                      busy={f.busy === "stepin"}
                      disabled={!!f.busy}
                      onClick={() => onAction(f.rule_id, "stepin")}
                    />
                    <ActionButton
                      label="Dismiss"
                      disabled={!!f.busy}
                      onClick={() => onAction(f.rule_id, "dismiss")}
                    />
                  </div>
                  {f.action && (
                    <div className="whisper">
                      <div className="whisper__label">{ACTION_LABEL[f.action.kind]}</div>
                      <div className="whisper__text">{f.action.text}</div>
                    </div>
                  )}
                </>
              )
            }
          />
        ))}

        {status === "streaming" && findings.length === 0 && (
          <div className="state">
            <div className="state__icon state__icon--clear">
              <EarIcon />
            </div>
            <div className="state__title">Monitoring…</div>
            <div className="state__text">No compliance issues detected so far.</div>
          </div>
        )}

        {status === "done" && findings.length === 0 && (
          <div className="state">
            <div className="state__icon state__icon--clear">
              <CheckIcon />
            </div>
            <div className="state__title">Call ended clean</div>
            <div className="state__text">
              No compliance issues were detected during this call.
            </div>
          </div>
        )}
      </div>
    </aside>
  );
}

function ActionButton({
  label,
  busy,
  disabled,
  onClick,
}: {
  label: string;
  busy?: boolean;
  disabled?: boolean;
  onClick: () => void;
}) {
  return (
    <button className="btn btn--ghost btn--small" disabled={disabled} onClick={onClick}>
      {busy && <span className="spinner spinner--muted" />}
      {label}
    </button>
  );
}

function HeadsetIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6">
      <path d="M4 13a8 8 0 0 1 16 0" strokeLinecap="round" />
      <rect x="3" y="13" width="4" height="6" rx="1.5" />
      <rect x="17" y="13" width="4" height="6" rx="1.5" />
      <path d="M19 19a3 3 0 0 1-3 3h-3" strokeLinecap="round" />
    </svg>
  );
}
function EarIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6">
      <path d="M6 10a6 6 0 1 1 12 0c0 3-2 4-3 6s-1 5-4 5-3-2-3-2" strokeLinecap="round" />
      <path d="M9.5 10a2.5 2.5 0 1 1 5 0" strokeLinecap="round" />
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
