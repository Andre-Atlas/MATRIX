import { describe, expect, it } from "vitest";
import { callRows, entityRows, lowerIsBetter, noiseVerdict, numberDetail, pathSteps, statementRows, truncationNote } from "./metric-details";
import { summarizeMatrix } from "./eval-matrix";
import type { ExperimentResult, MetricScore } from "./types";

const score = (details?: Record<string, unknown>, over: Partial<MetricScore> = {}): MetricScore => ({ value: 0.5, passed: false, reason: "r", details, ...over });

describe("metric details", () => {
  it("reads judged rows and leaves what the server did not send as null", () => {
    const rows = statementRows(score({ statements: [{ statement: "a", supported: true, reason: "", turn: 2 }, { supported: false, counted: true, side: "output" }, "junk"] }))!;
    expect(rows).toEqual([
      { statement: "a", supported: true, reason: null, turn: 2, side: null, counted: null },
      { statement: "—", supported: false, reason: null, turn: null, side: "output", counted: true },
    ]);
    expect(statementRows(score())).toBeNull();
    expect(statementRows(undefined)).toBeNull();
  });

  it("separates wrong statements the contexts caused from the others", () => {
    const [right, counted, wrong] = statementRows(
      score({ statements: [{ statement: "a", supported: true, counted: false }, { statement: "b", supported: false, counted: true }, { statement: "c", supported: false, counted: false }] }),
    )!;
    expect([right, counted, wrong].map(noiseVerdict)).toEqual(["right", "counted", "wrong"]);
  });

  it("reads calls, path and entities, and drops a call with an unknown status", () => {
    const s = score({
      calls: [
        { status: "missing", expected: { name: "f", arguments: '{"a": 1}' }, actual: null },
        { status: "extra", expected: null, actual: { name: "g", arguments: { b: 2 } }, judge_text: "same" },
        { status: "?" },
      ],
      path: [{ node: "n1", type: "code", result: null }, { node: "n2", type: "regex", result: false }],
      entities: [{ entity: "PIX", kind: "code", found: false }],
    });
    expect(callRows(s)).toEqual([
      { status: "missing", expected: { name: "f", arguments: '{"a": 1}' }, actual: null, judgeText: null },
      { status: "extra", expected: null, actual: { name: "g", arguments: '{"b":2}' }, judgeText: "same" },
    ]);
    expect(pathSteps(s)!.map((p) => p.result)).toEqual([null, false]);
    expect(entityRows(s)).toEqual([{ entity: "PIX", kind: "code", found: false }]);
    expect(numberDetail(s, "precision")).toBeNull();
  });

  it("says when a list was cut", () => {
    expect(truncationNote(score({ statements_total: 44 }), 30)).toBe("Only the first 30 of 44 are listed.");
    expect(truncationNote(score({ truncated: true }), 5)).toMatch(/only its first part/);
    expect(truncationNote(score({}), 5)).toBeNull();
  });
});

describe("metrics where lower is better", () => {
  const result = (variant: string, value: number, over: Partial<MetricScore> = {}): ExperimentResult => ({
    item_id: "i1",
    variant,
    output: "x",
    latency_ms: 1,
    cost_usd: 0,
    input_tokens: 1,
    output_tokens: 1,
    error: null,
    scores: { noise: { value, passed: true, reason: null, ...over }, f: { value, passed: true, reason: null } },
  });

  it("marks the lowest mean as best, by the metric type or by the flag of the score", () => {
    expect(lowerIsBetter("noise_sensitivity")).toBe(true);
    expect(lowerIsBetter("faithfulness")).toBe(false);
    const byType = summarizeMatrix([result("A", 0.4), result("B", 0.1)], [{ type: "noise_sensitivity", name: "noise" }, { type: "faithfulness", name: "f" }]);
    expect(byType.best).toEqual({ noise: ["B"], f: ["A"] });
    expect(byType.lower_is_better).toEqual({ noise: true, f: false });
    const byFlag = summarizeMatrix([result("A", 0.4, { lower_is_better: true }), result("B", 0.1, { lower_is_better: true })], ["noise"]);
    expect(byFlag.best.noise).toEqual(["B"]);
  });
});
