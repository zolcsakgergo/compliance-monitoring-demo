import type { Severity } from "./types";

// Fallback titles for the shipped default ruleset, used until GET /rules has
// answered (or if it fails). Once the active ruleset is fetched, App calls
// setRuleTitles and these are superseded.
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

// Titles from the active ruleset (default or uploaded), set by App after
// fetching GET /rules. Uploaded rulesets have ids the static map can't know.
let activeTitles: Record<string, string> | null = null;

export function setRuleTitles(rules: { id: string; title: string }[]): void {
  activeTitles = Object.fromEntries(rules.map((r) => [r.id, r.title]));
}

export function ruleTitle(id: string): string {
  return activeTitles?.[id] ?? RULE_TITLES[id] ?? id;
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
