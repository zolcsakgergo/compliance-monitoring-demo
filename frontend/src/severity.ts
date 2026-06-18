import type { CSSProperties } from "react";
import type { Severity } from "./types";

// Returns the CSS custom properties a severity-colored element reads
// (--sev-fg / --sev-bg / --sev-border). Set on a wrapper; children inherit.
export function severityVars(severity: Severity | "clear"): CSSProperties {
  return {
    ["--sev-fg" as string]: `var(--sev-${severity}-fg)`,
    ["--sev-bg" as string]: `var(--sev-${severity}-bg)`,
    ["--sev-border" as string]: `var(--sev-${severity}-border)`,
  };
}
