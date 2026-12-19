// Not-evaluated alerts of online evals (J3/J4). Pure, so server pages can call it.
import type { Alert } from "./types";

export const ALERT_WINDOW_MS = 24 * 3_600_000;

/** The newest not-evaluated alert of each online eval raised in the last 24 h (J3 alerts name the eval, not a trace). */
export function recentEvalAlerts(alerts: Alert[], now: number): Record<string, Alert> {
  const out: Record<string, Alert> = {};
  for (const a of alerts) {
    if (!a.online_eval_id || a.rule_id || a.trace_id) continue;
    const t = Date.parse(a.created_at);
    if (!Number.isFinite(t) || now - t > ALERT_WINDOW_MS) continue;
    const seen = out[a.online_eval_id];
    if (!seen || seen.created_at < a.created_at) out[a.online_eval_id] = a;
  }
  return out;
}
