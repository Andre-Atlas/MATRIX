import { describe, expect, it } from "vitest";
import {
  agreementWord,
  calibrationJudge,
  divergentCases,
  fixed,
  latestByJudge,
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

  it("names the strength of a rank correlation", () => {
    expect([0.9, 0.5, 0.25, 0.1, -0.3, null].map(agreementWord)).toEqual(["strong", "moderate", "weak", "none", "inverse", null]);
  });
});

describe("metricRows", () => {
  it("keeps the contract order and gives null for a metric without summary", () => {
    const rows = metricRows(cal({ metrics: ["g_eval", "faithfulness"], summary: { faithfulness: { labeled: 2 } as never } }));
    expect(rows.map((r) => r.metric)).toEqual(["faithfulness", "g_eval"]);
    expect(rows[0].agreement).toEqual({ labeled: 2 });
    expect(rows[1].agreement).toBeNull();
  });
});

describe("calibrationJudge", () => {
  it("is null before the run and simulated for the heuristic", () => {
    expect(calibrationJudge(cal({ judge_kind: null }))).toBeNull();
    expect(calibrationJudge(cal({ judge_kind: "heuristic", judge_model: null, simulated: null }))).toEqual({ kind: "heuristic", model: null, simulated: true });
    expect(calibrationJudge(cal({}))).toEqual({ kind: "llm", model: "qwen2.5:1.5b", simulated: false });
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
  it("keeps the newest finished run per judge and set version, real and simulated apart", () => {
    const rows = latestByJudge([
      cal({ id: "old", created_at: "2026-12-19T01:00:00Z" }),
      cal({ id: "new", created_at: "2026-12-19T02:00:00Z" }),
      cal({ id: "heur", judge_kind: "heuristic", judge_model: null, simulated: true }),
      cal({ id: "big", judge_model: "qwen2.5:7b" }),
      cal({ id: "running", status: "running", created_at: "2026-12-19T03:00:00Z" }),
      cal({ id: "other-set", set: { dataset_id: "d", commit_id: "v2", tree_hash: "h2", draft: false, case_count: 10 } }),
    ]);
    expect(rows.map((r) => r.calibration.id).sort()).toEqual(["big", "heur", "new", "other-set"]);
    expect(rows.find((r) => r.calibration.id === "heur")?.judge.simulated).toBe(true);
  });
});
