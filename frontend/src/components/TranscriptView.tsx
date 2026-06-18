import { useEffect } from "react";
import type { ReactNode } from "react";
import type { Finding } from "../types";
import { severityVars } from "../severity";

interface Props {
  transcript: string;
  findings: Finding[];
  activeId: string | null;
  onSelect: (ruleId: string | null) => void;
}

interface Match {
  start: number;
  end: number;
  finding: Finding;
}

// Find the (first) location of each finding's evidence within a line, then
// keep only non-overlapping matches so we can splice the text cleanly.
function matchesForLine(line: string, findings: Finding[]): Match[] {
  const found: Match[] = [];
  for (const f of findings) {
    if (!f.evidence) continue;
    const idx = line.indexOf(f.evidence);
    if (idx === -1) continue;
    found.push({ start: idx, end: idx + f.evidence.length, finding: f });
  }
  found.sort((a, b) => a.start - b.start);
  const kept: Match[] = [];
  let cursor = 0;
  for (const m of found) {
    if (m.start >= cursor) {
      kept.push(m);
      cursor = m.end;
    }
  }
  return kept;
}

function renderText(
  text: string,
  findings: Finding[],
  activeId: string | null,
  onSelect: (id: string | null) => void,
): ReactNode[] {
  const matches = matchesForLine(text, findings);
  if (matches.length === 0) return [text];

  const nodes: ReactNode[] = [];
  let pos = 0;
  matches.forEach((m, i) => {
    if (m.start > pos) nodes.push(text.slice(pos, m.start));
    const isActive = m.finding.rule_id === activeId;
    nodes.push(
      <mark
        key={`${m.finding.rule_id}-${i}`}
        id={`ev-${m.finding.rule_id}`}
        className={`ev${isActive ? " ev--active" : ""}`}
        style={severityVars(m.finding.severity)}
        onClick={(e) => {
          e.stopPropagation();
          onSelect(isActive ? null : m.finding.rule_id);
        }}
      >
        {text.slice(m.start, m.end)}
      </mark>,
    );
    pos = m.end;
  });
  if (pos < text.length) nodes.push(text.slice(pos));
  return nodes;
}

export function TranscriptView({ transcript, findings, activeId, onSelect }: Props) {
  // When a finding becomes active, bring its highlighted evidence into view.
  useEffect(() => {
    if (!activeId) return;
    document.getElementById(`ev-${activeId}`)?.scrollIntoView({
      behavior: "smooth",
      block: "center",
    });
  }, [activeId]);

  const lines = transcript.split("\n").filter((l) => l.trim().length > 0);

  return (
    <div className="transcript-doc">
      {lines.map((line, i) => {
        const m = /^([A-Za-z][\w ]*?):\s?(.*)$/.exec(line);
        const speaker = m ? m[1] : null;
        const text = m ? m[2] : line;
        const isAgent = speaker?.toLowerCase() === "agent";
        return (
          <div key={i} className={`turn${isAgent ? " turn--agent" : ""}`}>
            {speaker && <div className="turn__speaker">{speaker}</div>}
            <div className="turn__text">
              {renderText(text, findings, activeId, onSelect)}
            </div>
          </div>
        );
      })}
    </div>
  );
}
