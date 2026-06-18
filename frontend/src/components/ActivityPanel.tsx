import { useEffect, useRef } from "react";
import type { Step } from "../types";

interface Props {
  steps: Step[];
  reasoning: string;
}

// Shown while a review streams: a checklist of progress steps (last one
// "active"), plus the model's live reasoning if it's a reasoning model.
export function ActivityPanel({ steps, reasoning }: Props) {
  const reasoningRef = useRef<HTMLDivElement>(null);

  // Keep the reasoning box pinned to the latest token.
  useEffect(() => {
    const el = reasoningRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [reasoning]);

  return (
    <div className="activity">
      <ol className="steps">
        {steps.map((s, i) => {
          const isLast = i === steps.length - 1;
          return (
            <li key={`${s.key}-${i}`} className={`step${isLast ? " step--active" : ""}`}>
              <span className="step__marker" aria-hidden="true">
                {isLast ? <span className="step__spin" /> : <CheckMark />}
              </span>
              <span className="step__body">
                <span className="step__label">{s.label}</span>
                {s.detail && <span className="step__detail">{s.detail}</span>}
              </span>
            </li>
          );
        })}
      </ol>

      {reasoning && (
        <div className="reasoning">
          <div className="reasoning__head">
            <span className="reasoning__dot" />
            Model reasoning
          </div>
          <div className="reasoning__body" ref={reasoningRef}>
            {reasoning}
          </div>
        </div>
      )}
    </div>
  );
}

function CheckMark() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4">
      <path d="M5 13l4 4L19 7" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
