import { describe, expect, it } from "vitest";
import {
  agreementWord,
  calibrationJudge,
  divergentCases,
  fixed,
  latestByJudge,
  metricJudge,
  metricRows,
  percent,
  perCase,
  short,
} from "./calibration";
import type { CalibrationCaseRow, JudgeCalibration } from "./types";

const row = (over: Partial<CalibrationCaseRow>): CalibrationCaseRow => ({
  item_key: "k",
  metric: "faithfulness",
  human: 1,
  judge: 1,
  not_evaluated: false,
  error: false,
  ms: 10,
  reason: "",
  ...over,
});

const cal = (over: Partial<JudgeCalibration>): JudgeCalibration => ({
  id: "c1",
  name: "c",
  status: "done",
  error: null,
  set: { dataset_id: "d", commit_id: "v1", tree_hash: "h", draft: true, case_count: 24 },
  metrics: ["faithfulness", "g_eval"],
  judge_requested: null,
  judge_kind: "llm",
  judge_model: "qwen2.5:1.5b",
  prompt_hash: "p",
  simulated: false,
  summary: null,
  created_by: null,
  created_at: "2026-12-19T01:00:00Z",
  started_at: null,
  finished_at: null,
  ...over,
});

describe("calibration formatting", () => {
  it("returns null for absent numbers so the UI can show a dash", () => {
    expect(fixed(0.12345)).toBe("0.12");
    expect(fixed(null)).toBeNull();
    expect(fixed(Number.NaN)).toBeNull();
    expect(percent(0.25)).toBe("25%");
    expect(percent(undefined)).toBeNull();
    expect(perCase(950)).toBe("950 ms");
    expect(perCase(2500)).toBe("2.5 s");
    expect(perCase(null)).toBeNull();
    expect(short("abcdef0123456789")).toBe("abcdef01");
    expect(short(null)).toBeNull();
  });

  it("names the strength of a rank correlation by |rho|", () => {
    expect([0.9, 0.5, 0.25, 0.1, null].map(agreementWord)).toEqual(["strong", "moderate", "weak", "none", null]);
  });

  it("says inverse only when a negative correlation is itself relevant", () => {
    // −0.05 is no correlation at all, not an "inverse" one (Z1 do ciclo 5).
    expect([-0.05, -0.19, -0.3, -0.55, -0.8].map(agreementWord)).toEqual(["none", "none", "weak inverse", "moderate inverse", "strong inverse"]);
  });
});

describe("metricRows", () => {
  it("keeps the contract order and gives null for a metric without summary", () => {
    const rows = metricRows(cal({ metrics: ["g_eval", "faithfulness"], summary: { faithfulness: { labeled: 2 } as never } }));
    expect(rows.map((r) => r.metric)).toEqual(["faithfulness", "g_eval"]);
    expect(rows[0].agreement).toEqual({ labeled: 2 });
    expect(rows[1].agreement).toBeNull();
  });

  it("gives each row the provenance of its own metric", () => {
    const rows = metricRows(
      cal({
        simulated: true,
        summary: { faithfulness: { labeled: 2, simulated: true } as never, g_eval: { labeled: 2, simulated: false } as never },
      }),
    );
    expect(rows.map((r) => r.judge?.simulated)).toEqual([true, false]);
  });
});

describe("calibrationJudge", () => {
  it("is null before the run and simulated for the heuristic", () => {
    expect(calibrationJudge(cal({ judge_kind: null }))).toBeNull();
    expect(calibrationJudge(cal({ judge_kind: "heuristic", judge_model: null, simulated: null }))).toEqual({ kind: "heuristic", model: null, simulated: true });
    expect(calibrationJudge(cal({}))).toEqual({ kind: "llm", model: "qwen2.5:1.5b", simulated: false });
  });

  it("does not conclude real for an LLM judge when the server sent no simulated flag", () => {
    expect(calibrationJudge(cal({ simulated: null }))).toEqual({ kind: "llm", model: "qwen2.5:1.5b", simulated: null });
    expect(calibrationJudge(cal({ simulated: undefined as never }))?.simulated).toBeNull();
  });
});

describe("metricJudge", () => {
  it("uses the metric's own simulated flag, else the calibration's false, else unknown", () => {
    const mixed = cal({ simulated: true, summary: { faithfulness: { simulated: true } as never, g_eval: { simulated: false } as never } });
    expect(metricJudge(mixed, "faithfulness")?.simulated).toBe(true);
    expect(metricJudge(mixed, "g_eval")?.simulated).toBe(false);
    // The calibration says some metric was simulated, but not which: unknown, never real.
    expect(metricJudge(cal({ simulated: true, summary: { faithfulness: {} as never } }), "faithfulness")?.simulated).toBeNull();
    // No metric was simulated: real holds for all.
    expect(metricJudge(cal({ simulated: false, summary: { faithfulness: {} as never } }), "faithfulness")?.simulated).toBe(false);
    // The heuristic is always simulated, whatever a metric says.
    expect(metricJudge(cal({ judge_kind: "heuristic", judge_model: null, simulated: true, summary: { g_eval: { simulated: false } as never } }), "g_eval")?.simulated).toBe(true);
    expect(metricJudge(cal({ judge_kind: null }), "g_eval")).toBeNull();
  });
});

describe("divergentCases", () => {
  it("puts the largest disagreements first, then the pairs the judge could not score", () => {
    const cases = [
      row({ item_key: "agree", human: 1, judge: 1 }),
      row({ item_key: "small", human: 1, judge: 0.75, abs_error: 0.25 }),
      row({ item_key: "ne", judge: null, not_evaluated: true }),
      row({ item_key: "big", human: 0, judge: 1, abs_error: 1 }),
      row({ item_key: "na", judge: null }),
      row({ item_key: "other-metric", metric: "g_eval", human: 0, judge: 1, abs_error: 1 }),
    ];
    expect(divergentCases(cases, 10, "faithfulness").map((c) => c.item_key)).toEqual(["big", "small", "ne"]);
    expect(divergentCases(cases, 2).map((c) => c.item_key)).toEqual(["big", "other-metric"]);
    expect(divergentCases(undefined)).toEqual([]);
  });
});

describe("latestByJudge", () => {
  const sum = (simulated: Partial<Record<"faithfulness" | "g_eval", boolean>>) =>
    Object.fromEntries(Object.entries(simulated).map(([m, sim]) => [m, { labeled: 2, pairs: 2, spearman: 0.5, simulated: sim }])) as never;

  it("keeps the newest finished run per judge, set version and metric, real and simulated apart", () => {
    const real = sum({ faithfulness: false, g_eval: false });
    const rows = latestByJudge([
      cal({ id: "old", created_at: "2026-12-19T01:00:00Z", summary: real }),
      cal({ id: "new", created_at: "2026-12-19T02:00:00Z", summary: real }),
      cal({ id: "heur", judge_kind: "heuristic", judge_model: null, simulated: true, summary: sum({ faithfulness: true, g_eval: true }) }),
      cal({ id: "big", judge_model: "qwen2.5:7b", summary: real }),
      cal({ id: "running", status: "running", created_at: "2026-12-19T03:00:00Z", summary: real }),
      cal({ id: "other-set", set: { dataset_id: "d", commit_id: "v2", tree_hash: "h2", draft: false, case_count: 10 }, summary: real }),
    ]);
    expect([...new Set(rows.map((r) => r.calibration.id))].sort()).toEqual(["big", "heur", "new", "other-set"]);
    expect(rows).toHaveLength(8); // 4 calibrations × 2 metrics
    expect(rows.filter((r) => r.calibration.id === "heur").every((r) => r.judge.simulated === true)).toBe(true);
  });

  it("keys and labels each metric by its own provenance (LLM with lexical embedder vs heuristic on one commit)", () => {
    // The LLM judge used the lexical embedder: faithfulness is simulated, G-Eval (no embedder) is real.
    const lexical = cal({ id: "llm-lexical", simulated: true, summary: sum({ faithfulness: true, g_eval: false }) });
    const heur = cal({ id: "heur", judge_kind: "heuristic", judge_model: null, simulated: true, summary: sum({ faithfulness: true, g_eval: true }) });
    const rows = latestByJudge([lexical, heur]);
    const pick = (id: string, m: string) => rows.find((r) => r.calibration.id === id && r.metric === m);
    expect(rows).toHaveLength(4); // never merged into one row per commit
    expect(pick("llm-lexical", "faithfulness")?.judge).toEqual({ kind: "llm", model: "qwen2.5:1.5b", simulated: true });
    expect(pick("llm-lexical", "g_eval")?.judge).toEqual({ kind: "llm", model: "qwen2.5:1.5b", simulated: false });
    expect(pick("heur", "g_eval")?.judge.simulated).toBe(true);
    expect(new Set(rows.map((r) => r.key)).size).toBe(4);
  });

  it("does not let a newer run with a simulated metric hide the older real one of the same model", () => {
    const rows = latestByJudge([
      cal({ id: "real", created_at: "2026-12-19T01:00:00Z", simulated: false, summary: sum({ faithfulness: false }) }),
      cal({ id: "lexical", created_at: "2026-12-19T02:00:00Z", simulated: true, summary: sum({ faithfulness: true }) }),
    ]);
    expect(rows.map((r) => [r.calibration.id, r.judge.simulated])).toEqual([
      ["lexical", true],
      ["real", false],
    ]);
  });
});
