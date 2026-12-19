import { describe, expect, it } from "vitest";
import { recentEvalAlerts } from "./online-eval-alerts";
import type { Alert } from "./types";

const NOW = Date.parse("2026-12-19T12:00:00Z");
const alert = (over: Partial<Alert>): Alert => ({
  id: "a",
  rule_id: null,
  online_eval_id: "oe1",
  trace_id: null,
  message: "m",
  created_at: "2026-12-19T11:00:00Z",
  ...over,
});

describe("recentEvalAlerts", () => {
  it("keeps the newest not-evaluated alert of each eval from the last 24 h", () => {
    const out = recentEvalAlerts(
      [
        alert({ id: "old", created_at: "2026-12-18T10:00:00Z" }),
        alert({ id: "a1", created_at: "2026-12-19T09:00:00Z" }),
        alert({ id: "a2", created_at: "2026-12-19T10:00:00Z" }),
        alert({ id: "rule", rule_id: "r1", online_eval_id: null, trace_id: "t" }),
        alert({ id: "scored", online_eval_id: "oe2", trace_id: "t" }),
        alert({ id: "b", online_eval_id: "oe3" }),
      ],
      NOW,
    );
    expect(Object.fromEntries(Object.entries(out).map(([k, v]) => [k, v.id]))).toEqual({ oe1: "a2", oe3: "b" });
  });

  it("is empty for servers before J3 (no online_eval_id)", () => {
    expect(recentEvalAlerts([{ id: "x", rule_id: "r", trace_id: "t", message: "m", created_at: "2026-12-19T11:00:00Z" }], NOW)).toEqual({});
  });
});
