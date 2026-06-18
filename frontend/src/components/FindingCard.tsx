import type { Finding } from "../types";
import { ruleTitle } from "../rules";
import { severityVars } from "../severity";
import { SeverityChip } from "./SeverityChip";
import { ConfidenceBar } from "./ConfidenceBar";

interface Props {
  finding: Finding;
  index: number;
  active: boolean;
  onSelect: () => void;
}

export function FindingCard({ finding, index, active, onSelect }: Props) {
  return (
    <div
      className={`fcard${active ? " fcard--active" : ""}`}
      style={{ ...severityVars(finding.severity), animationDelay: `${index * 45}ms` }}
      onClick={onSelect}
    >
      <div className="fcard__head">
        <div style={{ minWidth: 0 }}>
          <div className="fcard__title">{ruleTitle(finding.rule_id)}</div>
          <div className="fcard__id">{finding.rule_id}</div>
        </div>
        <SeverityChip severity={finding.severity} />
      </div>
      <blockquote className="fcard__evidence">
        {finding.evidence ? `“${finding.evidence}”` : "— no quote provided —"}
      </blockquote>
      <p className="fcard__explanation">{finding.explanation}</p>
      <ConfidenceBar value={finding.confidence} />
    </div>
  );
}
