import type { Severity } from "./types";

// Human-readable titles for rule ids the backend returns. Mirrors rules.json.
export const RULE_TITLES: Record<string, string> = {
  "REC-CONSENT": "Recording consent",
  "ID-VERIFY": "Identity verification",
  "NO-GUARANTEE": "No misleading guarantees",
  "RISK-DISCLOSURE": "Risk disclosure",
  VULNERABLE: "Vulnerable-customer handling",
  "PRESSURE-SELLING": "No high-pressure sales",
  "FEES-DISCLOSURE": "Fee transparency",
  "COMPLAINT-PATH": "Complaint signposting",
  "DATA-MINIMIZATION": "Data minimization",
  "ADVICE-BOUNDARY": "Advice vs information",
};

export function ruleTitle(id: string): string {
  return RULE_TITLES[id] ?? id;
}

// Ordering for "highest severity" comparisons.
export const SEVERITY_RANK: Record<Severity, number> = {
  low: 1,
  medium: 2,
  high: 3,
  critical: 4,
};

export const SEVERITY_LABEL: Record<Severity, string> = {
  low: "Low",
  medium: "Medium",
  high: "High",
  critical: "Critical",
};
