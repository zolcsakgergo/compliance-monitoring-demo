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
