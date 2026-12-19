import { describe, expect, it } from "vitest";
import { cellKey, columnProvenance, experimentProvenance, serverCellProvenance, incomparableMap, isNotEvaluated, metricProvenance, scoreProvenance, inputPreview, matrixRows, regressionMap, summarizeMatrix, summaryMeta, summaryVariants, toSummaryRecord, usesHeuristicJudge } from "./eval-matrix";
import type { DatasetItem, ExperimentResult, MetricScore, Regression } from "./types";

const s = (value: number | null, passed: boolean | null = value === null ? null : value >= 0.7): MetricScore => ({
  value,
  passed,
  reason: null,
});

function result(item: string, variant: string, scores: Record<string, MetricScore>, extra: Partial<ExperimentResult> = {}): ExperimentResult {
  return {
    item_id: item,
    variant,
    output: "ok",
    latency_ms: 1000,
    cost_usd: 0.001,
    input_tokens: 10,
    output_tokens: 5,
    error: null,
    scores,
    ...extra,
  };
}

function item(id: string): DatasetItem {
  return {
    id,
    dataset_id: "d",
    input: { question: `q-${id}` },
    expected_output: null,
    context: [],
    metadata: {},
    source_trace_id: null,
    source_span_id: null,
    created_at: "2026-11-09T00:00:00Z",
  };
}

describe("summarizeMatrix", () => {
  const results = [
    result("i1", "A", { f: s(1), lat: s(1, true) }),
    result("i2", "A", { f: s(0.5), lat: s(0, false) }, { latency_ms: 3000, cost_usd: 0.002 }),
    result("i1", "B", { f: s(0.9), lat: s(1, true) }),
    result("i2", "B", { f: s(null), lat: s(1, true) }, { error: "timeout", latency_ms: null }),
  ];

  it("computes means and pass rates ignoring n/a", () => {
    const m = summarizeMatrix(results, [{ type: "faithfulness", name: "f" }, "lat"]);
    expect(m.variants).toEqual(["A", "B"]);
    expect(m.cells.A.f.mean).toBeCloseTo(0.75);
    expect(m.cells.A.f.pass_rate).toBe(0.5);
    expect(m.cells.B.f).toEqual({ mean: 0.9, pass_rate: 1, n: 1, not_evaluated: 0, simulated_excluded: 0, provenance: null });
    expect(m.cells.B.lat.pass_rate).toBe(1);
  });

  it("picks the best variant per metric and skips columns with nothing to compare", () => {
    const m = summarizeMatrix(results, ["f", "lat", "missing"]);
    expect(m.best.f).toEqual(["B"]);
    expect(m.best.lat).toEqual(["B"]);
    expect(m.best.missing).toEqual([]);
    expect(m.cells.A.missing).toEqual({ mean: null, pass_rate: null, n: 0, not_evaluated: 0, simulated_excluded: 0, provenance: null });
  });

  it("does not highlight a column where every variant ties", () => {
    const tie = [result("i1", "A", { x: s(1) }), result("i1", "B", { x: s(1) }), result("i1", "C", { x: s(0.2) })];
    expect(summarizeMatrix(tie, ["x"]).best.x).toEqual(["A", "B"]);
    expect(summarizeMatrix(tie.slice(0, 2), ["x"]).best.x).toEqual([]);
  });

  it("keeps the explicit variant order, includes variants without results, and reports perf", () => {
    const m = summarizeMatrix(results, ["f"], ["B", "Z"]);
    expect(m.variants).toEqual(["B", "Z", "A"]);
    expect(m.cells.Z.f.mean).toBeNull();
    expect(m.perf.A).toEqual({ count: 2, errors: 0, latency_mean: 2000, cost_total: 0.003 });
    expect(m.perf.B.errors).toBe(1);
    expect(m.perf.B.latency_mean).toBe(1000);
  });

  it("converts to the contract summary record", () => {
    const rec = toSummaryRecord(summarizeMatrix(results, ["f"]));
    expect(rec).toEqual({ A: { f: { mean: 0.75, pass_rate: 0.5 } }, B: { f: { mean: 0.9, pass_rate: 1 } } });
  });
});

describe("regressionMap", () => {
  it("groups regressions per cell", () => {
    const regs: Regression[] = [
      { item_id: "i1", variant: "A", metric: "f", baseline: 1, current: 0.5, errored: false },
      { item_id: "i1", variant: "A", metric: "lat", baseline: 1, current: 0, errored: false },
      { item_id: "i2", variant: "A", metric: "f", baseline: 0.9, current: 0.4, errored: false },
    ];
    const map = regressionMap(regs);
    expect(map.size).toBe(2);
    expect(map.get(cellKey("i1", "A"))!.map((r) => r.metric)).toEqual(["f", "lat"]);
    expect(map.get(cellKey("i1", "B"))).toBeUndefined();
  });
});

describe("matrixRows", () => {
  const items = [item("i1"), item("i2"), item("i3")];
  const results = [
    result("i1", "A", { f: s(1), g: s(0.9) }),
    result("i1", "B", { f: s(1), g: s(0.2) }),
    result("i2", "A", { f: s(0.3), g: s(0.9) }),
    result("i2", "B", { f: s(0.9), g: s(0.9) }),
    result("gone", "A", { f: s(1) }),
  ];
  const regs = regressionMap([{ item_id: "i2", variant: "A", metric: "f", baseline: 1, current: 0.3, errored: false }]);

  it("lays out items × variants, keeping pending cells and orphaned results", () => {
    const rows = matrixRows(items, results, ["A", "B"]);
    expect(rows.map((r) => r.item_id)).toEqual(["i1", "i2", "i3", "gone"]);
    expect(rows[2].cells.map((c) => c.result)).toEqual([null, null]);
    expect(rows[3].item).toBeNull();
    expect(rows[1].cells[0].failed).toBe(true);
    expect(rows[1].cells[1].failed).toBe(false);
  });

  it("filters to rows with a failing cell", () => {
    expect(matrixRows(items, results, ["A", "B"], { onlyFailures: true }).map((r) => r.item_id)).toEqual(["i1", "i2"]);
  });

  it("restricts failures and regressions to the selected metric", () => {
    expect(matrixRows(items, results, ["A", "B"], { onlyFailures: true, metric: "g" }).map((r) => r.item_id)).toEqual(["i1"]);
    expect(matrixRows(items, results, ["A", "B"], { onlyRegressions: true, metric: "g" }, regs)).toEqual([]);
  });

  it("filters to rows with a regression and attaches them to cells", () => {
    const rows = matrixRows(items, results, ["A", "B"], { onlyRegressions: true }, regs);
    expect(rows.map((r) => r.item_id)).toEqual(["i2"]);
    expect(rows[0].cells[0].regressions).toHaveLength(1);
    expect(rows[0].cells[1].regressions).toHaveLength(0);
  });

  it("treats an errored result as failed", () => {
    const rows = matrixRows([item("x")], [result("x", "A", {}, { error: "boom", output: null })], ["A"], { onlyFailures: true });
    expect(rows).toHaveLength(1);
  });
});

describe("inputPreview", () => {
  it("renders keys compactly and truncates", () => {
    expect(inputPreview({ question: "hi", k: 3 })).toBe("question: hi\nk: 3");
    expect(inputPreview({ q: "x".repeat(50) }, 10)).toHaveLength(10);
  });
});

describe("summary _meta", () => {
  const meta = { cells_total: 4, cells_failed: 1, partial: true, judge: "heuristic" as const };
  const summary = { ...toSummaryRecord(summarizeMatrix([result("i1", "A", { f: s(1) })], ["f"])), _meta: meta };

  it("is not a variant and yields no NaN", () => {
    expect(summaryVariants(summary).map(([k]) => k)).toEqual(["A"]);
    expect(summaryMeta(summary)).toEqual(meta);
    const means = summaryVariants(summary).flatMap(([, m]) => Object.values(m).map((a) => a.mean));
    expect(means.every((x) => x === null || Number.isFinite(x))).toBe(true);
  });

  it("detects the heuristic judge from _meta or cell details", () => {
    expect(usesHeuristicJudge(summary)).toBe(true);
    expect(usesHeuristicJudge({ _meta: { ...meta, judge: "llm" } })).toBe(false);
    const r = result("i1", "A", { f: { ...s(1), details: { judge: "heuristic" } } });
    expect(usesHeuristicJudge(null, [r])).toBe(true);
  });

  it("groups errored regressions", () => {
    const reg: Regression = { item_id: "i1", variant: "A", metric: "f", baseline: 1, current: null, errored: true };
    expect(regressionMap([reg]).get(cellKey("i1", "A"))?.[0].errored).toBe(true);
  });
});

describe("judge provenance", () => {
  const llm = { value: 0.8, passed: true, reason: "ok", judge_kind: "llm" as const, judge_model: "qwen2.5:1.5b", simulated: false };
  const fake = { value: 0.5, passed: false, reason: "lexical", judge_kind: "heuristic" as const, judge_model: null, simulated: true };
  const miss = { value: null, passed: null, reason: "judge timeout", judge_kind: "llm" as const, judge_model: "qwen2.5:1.5b", simulated: false, not_evaluated: true };
  const res = (variant: string, item: string, score: object): ExperimentResult =>
    ({ item_id: item, variant, output: "o", latency_ms: 1, cost_usd: 0, input_tokens: 1, output_tokens: 1, error: null, scores: { f: score } }) as ExperimentResult;

  it("reads a score's provenance, including the pre-E2 details.judge", () => {
    expect(scoreProvenance(llm)).toEqual({ kind: "llm", model: "qwen2.5:1.5b", simulated: false });
    expect(scoreProvenance(fake)).toEqual({ kind: "heuristic", model: null, simulated: true });
    expect(scoreProvenance({ value: 1, passed: true, reason: null, details: { judge: "heuristic" } })).toEqual({ kind: "heuristic", model: null, simulated: true });
    expect(scoreProvenance({ value: 1, passed: true, reason: null })).toBeNull();
  });

  it("detects not_evaluated from the flag or from details", () => {
    expect(isNotEvaluated(miss)).toBe(true);
    expect(isNotEvaluated({ value: null, passed: null, reason: "x", details: { not_evaluated: true } })).toBe(true);
    expect(isNotEvaluated({ value: null, passed: null, reason: "n/a" })).toBe(false);
    expect(isNotEvaluated(undefined)).toBe(false);
  });

  it("resolves an experiment's provenance from the top-level fields, then _meta, then the cells", () => {
    expect(experimentProvenance({ judge_kind: "llm", judge_model: "m1", simulated: false })).toEqual({ kind: "llm", model: "m1", simulated: false });
    const meta = { cells_total: 1, cells_failed: 0, partial: false, judge: "heuristic" as const };
    expect(experimentProvenance({ summary: { _meta: meta } })).toEqual({ kind: "heuristic", model: null, simulated: true });
    expect(experimentProvenance({ judge_kind: null, judge_model: null, simulated: null })).toBeNull();
    // Z1 (ciclo 4): a run with no judged metric keeps the legacy `judge: "heuristic"` beside `judge_kind: null`.
    const unjudged = { cells_total: 1, cells_failed: 0, partial: false, judge: "heuristic" as const, judge_kind: null, judge_model: null, simulated: false };
    expect(experimentProvenance({ summary: { _meta: unjudged } })).toBeNull();
    expect(experimentProvenance({ judge_kind: null, judge_model: null, simulated: false, summary: { _meta: unjudged } })).toBeNull();
    expect(experimentProvenance(null, [res("A", "1", llm)])).toEqual({ kind: "llm", model: "qwen2.5:1.5b", simulated: false });
    expect(metricProvenance([res("A", "1", { value: 1, passed: true, reason: null })], "f")).toBeNull();
  });

  it("counts not-evaluated cells apart: no mean from them, never 0, never a pass", () => {
    const m = summarizeMatrix([res("A", "1", llm), res("A", "2", miss)], ["f"]);
    expect(m.cells.A.f).toMatchObject({ mean: 0.8, pass_rate: 1, n: 1, not_evaluated: 1 });
    const only = summarizeMatrix([res("A", "1", miss)], ["f"]);
    expect(only.cells.A.f).toMatchObject({ mean: null, pass_rate: null, n: 0, not_evaluated: 1 });
  });

  it("does not average real and simulated values together", () => {
    const m = summarizeMatrix([res("A", "1", llm), res("A", "2", fake)], ["f"]);
    expect(m.cells.A.f).toMatchObject({ mean: 0.8, pass_rate: 1, simulated_excluded: 1 });
    const allFake = summarizeMatrix([res("A", "1", fake)], ["f"]);
    expect(allFake.cells.A.f).toMatchObject({ mean: 0.5, simulated_excluded: 0 });
  });

  it("groups incomparable cells by item and variant", () => {
    const map = incomparableMap([
      { item_id: "i1", variant: "A", metric: "f" },
      { item_id: "i1", variant: "A", metric: "g" },
    ]);
    expect(map.get(cellKey("i1", "A"))).toEqual(["f", "g"]);
    expect(incomparableMap(undefined).size).toBe(0);
  });
});

describe("provenance per variant × metric (Z1-M9)", () => {
  const llm = { value: 0.9, passed: true, reason: "ok", judge_kind: "llm" as const, judge_model: "qwen2.5:1.5b", simulated: false };
  const fake = { value: 0.95, passed: true, reason: "lexical", judge_kind: "heuristic" as const, judge_model: null, simulated: true };
  const res = (variant: string, item: string, score: object): ExperimentResult =>
    ({ item_id: item, variant, output: "o", latency_ms: 1, cost_usd: 0, input_tokens: 1, output_tokens: 1, error: null, scores: { f: score } }) as ExperimentResult;

  it("never marks best between a real mean and a simulated one, and says the column is mixed", () => {
    const m = summarizeMatrix([res("A", "1", llm), res("B", "1", fake)], ["f"]);
    expect(m.cells.A.f.provenance).toEqual({ kind: "llm", model: "qwen2.5:1.5b", simulated: false });
    expect(m.cells.B.f.provenance).toEqual({ kind: "heuristic", model: null, simulated: true });
    // B's simulated 0.95 is higher, but it is not comparable with A's real 0.90.
    expect(m.best.f).toEqual([]);
    expect(m.mixed_provenance.f).toBe(true);
    expect(columnProvenance(m, "f")).toBe("per-cell");
  });

  it("still ranks variants that share a provenance", () => {
    const m = summarizeMatrix([res("A", "1", llm), res("B", "1", { ...llm, value: 0.5 })], ["f"]);
    expect(m.best.f).toEqual(["A"]);
    expect(m.mixed_provenance.f).toBe(false);
    expect(columnProvenance(m, "f")).toEqual({ kind: "llm", model: "qwen2.5:1.5b", simulated: false });
  });

  it("takes the server's summary provenance over the one derived from the cells", () => {
    // The cells look real, but the server says B's mean is simulated (LLM judge + lexical embedder).
    const summary = {
      A: { f: { mean: 0.9, pass_rate: 1, judge_kind: "llm" as const, judge_model: "qwen2.5:1.5b", simulated: false } },
      B: { f: { mean: 0.5, pass_rate: 0, judge_kind: "llm" as const, judge_model: "qwen2.5:1.5b", simulated: true, simulated_excluded: 2 } },
      _meta: { cells_total: 2, cells_failed: 0, partial: false, judge: "llm" as const },
    };
    const m = summarizeMatrix([res("A", "1", llm), res("B", "1", { ...llm, value: 0.5 })], ["f"], undefined, summary);
    expect(m.cells.B.f.provenance).toEqual({ kind: "llm", model: "qwen2.5:1.5b", simulated: true });
    expect(m.cells.B.f.simulated_excluded).toBe(2);
    expect(m.best.f).toEqual([]);
    expect(m.mixed_provenance.f).toBe(true);
    expect(serverCellProvenance(summary, "_meta", "f")).toBeNull();
    // No judge_kind in the server aggregate (older server, unjudged metric): derived from the cells.
    expect(serverCellProvenance({ A: { f: { mean: 1, pass_rate: 1 } } }, "A", "f")).toBeNull();
  });

  it("does not conclude real for an LLM judge when the server sends no simulated flag (Z1 do ciclo 5)", () => {
    const summary = {
      A: { f: { mean: 0.9, pass_rate: 1, judge_kind: "llm" as const, judge_model: "qwen2.5:1.5b" } },
      B: { f: { mean: 0.5, pass_rate: 0, judge_kind: "llm" as const, judge_model: "qwen2.5:1.5b", simulated: false } },
      H: { f: { mean: 0.4, pass_rate: 0, judge_kind: "heuristic" as const, judge_model: null } },
    };
    expect(serverCellProvenance(summary, "A", "f")).toMatchObject({ kind: "llm", simulated: null });
    expect(serverCellProvenance(summary, "H", "f")).toMatchObject({ kind: "heuristic", simulated: true });
    const noFlag = { value: 0.9, passed: true, reason: "ok", judge_kind: "llm" as const, judge_model: "qwen2.5:1.5b" };
    expect(scoreProvenance(noFlag)).toEqual({ kind: "llm", model: "qwen2.5:1.5b", simulated: null });
    expect(experimentProvenance({ judge_kind: "llm", judge_model: "m1" })).toEqual({ kind: "llm", model: "m1", simulated: null });
    // A mean of unknown provenance is not ranked against a real one.
    const m = summarizeMatrix([res("A", "1", noFlag), res("B", "1", { ...llm, value: 0.5 })], ["f"], undefined, summary);
    expect(m.cells.A.f.provenance?.simulated).toBeNull();
    expect(m.best.f).toEqual([]);
    expect(m.mixed_provenance.f).toBe(true);
    // Derived from cells: one score without the flag makes the pooled provenance unknown, not real.
    const pooled = summarizeMatrix([res("A", "1", noFlag), res("A", "2", llm)], ["f"]);
    expect(pooled.cells.A.f.provenance?.simulated).toBeNull();
  });

  it("has no provenance for an unjudged metric", () => {
    const m = summarizeMatrix([result("i1", "A", { lat: s(1) }), result("i1", "B", { lat: s(0.2) })], ["lat"]);
    expect(m.cells.A.lat.provenance).toBeNull();
    expect(columnProvenance(m, "lat")).toBeNull();
    expect(m.best.lat).toEqual(["A"]);
  });
});
