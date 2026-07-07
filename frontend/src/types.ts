// Mirrors backend/schema.py — keep these in sync with the Pydantic models.
export type Severity = "low" | "medium" | "high" | "critical";

export interface Finding {
  rule_id: string;
  severity: Severity;
  evidence: string;
  explanation: string;
  confidence: number; // 0.0 - 1.0
}

export interface ReviewResult {
  findings: Finding[];
  escalate: boolean;
  escalation_reason: string | null;
}

export interface ModelInfo {
  id: string;
  label: string;
  reasoning: boolean;
}

export interface RuleInfo {
  id: string;
  title: string;
  severity: Severity;
  description: string;
  what_to_look_for: string;
}

// The active ruleset, from GET /rules: either the shipped default or one
// extracted from an uploaded PDF.
export interface RulesetInfo {
  source: "default" | "uploaded";
  name: string | null;
  uploaded_at: string | null;
  rules: RuleInfo[];
}

export interface Step {
  key: string;
  label: string;
  detail?: string;
}

// Events streamed from POST /review/stream (one JSON object per SSE `data:`).
export type ReviewEvent =
  | { type: "step"; key: string; label: string; detail?: string }
  | { type: "reasoning"; text: string }
  | { type: "result"; result: ReviewResult }
  | { type: "error"; message: string };

// One replayed turn of a live call, from POST /live/stream.
export interface LiveTurn {
  index: number;
  speaker: string;
  text: string;
}

// Events streamed from POST /live/stream.
export type LiveEvent =
  | ({ type: "turn" } & LiveTurn)
  | { type: "status"; label: string }
  | { type: "finding"; finding: Finding }
  | { type: "escalation"; escalate: boolean; reason: string | null }
  | { type: "done"; result: ReviewResult }
  | { type: "error"; message: string };

export type SupervisorAction = "coach" | "stepin";

// A finding as tracked by the live monitor UI: the backend Finding plus the
// supervisor's local handling state.
export interface LiveFinding extends Finding {
  dismissed?: boolean;
  busy?: SupervisorAction | null; // action currently being drafted
  action?: { kind: SupervisorAction; text: string } | null;
}
