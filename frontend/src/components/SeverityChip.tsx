import type { Severity } from "../types";
import { SEVERITY_LABEL } from "../rules";
import { severityVars } from "../severity";

export function SeverityChip({ severity }: { severity: Severity }) {
  return (
    <span className="chip" style={severityVars(severity)}>
      <span className="chip__dot" aria-hidden="true" />
      {SEVERITY_LABEL[severity]}
    </span>
  );
}
