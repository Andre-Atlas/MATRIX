import { describe, expect, it } from "vitest";
import {
  baseModelNames,
  buildColumns,
  buildRows,
  defaultComparison,
  formatDelta,
  formatMetricValue,
  isRealRun,
  judgeProvenanceText,
  latestRealRun,
  normalizeModelName,
  scoreDelta,
  shortDigest,
} from "./leaderboard";
import { mockLeaderboardRun } from "./mock-leaderboard";
import type { BenchmarkRun, ModelVersion, RegisteredModelDetail } from "./types";

function version(n: number, extra: Partial<ModelVersion> = {}): ModelVersion {
  return {
    id: `mv-${n}`,
    model_id: "m1",
    version: n,
    artifact_id: null,
    run_id: null,
    eval_experiment_id: null,
    safety_scan_id: null,
    stage: "none",
    lora_config: null,
    signature: null,
    metrics_snapshot: {},
    model_card: null,
    created_by: null,
    created_at: "2026-12-19T00:00:00Z",
    ...extra,
  };
}

const MODEL: RegisteredModelDetail = {
  id: "m1",
  name: "minha-lora",
  description: null,
  model_type: "lora",
  base_model: "qwen2.5:0.5b",
  tags: [],
  created_at: "2026-12-19T00:00:00Z",
  updated_at: "2026-12-19T00:00:00Z",
  versions: [version(1), version(2, { lora_config: { r: 8, base_model: "Qwen2.5:0.5B" } as never }), version(3)],
  aliases: { champion: 2 },
};

function run(id: string, extra: Partial<BenchmarkRun>): BenchmarkRun {
  return {
    ...(mockLeaderboardRun("bm-l1-v3") as BenchmarkRun),
    id,
    ...extra,
  };
}

describe("leaderboard helpers (L1)", () => {
  it("normalizes Ollama names like the server: case and :latest", () => {
    expect(normalizeModelName("Qwen2.5")).toBe("qwen2.5:latest");
    expect(normalizeModelName("qwen2.5:0.5b")).toBe("qwen2.5:0.5b");
    expect(normalizeModelName("library/llama3")).toBe("library/llama3:latest");
    expect(baseModelNames(MODEL)).toEqual(["qwen2.5:0.5b", "Qwen2.5:0.5B"]);
  });

  it("keeps the labelled simulation out", () => {
    expect(isRealRun(run("a", {}))).toBe(true);
    expect(isRealRun(run("b", { runner_backend: "local_sim" }))).toBe(false);
    expect(isRealRun(run("h", { runner_backend: "http" }))).toBe(false);
    expect(isRealRun(run("c", { name: "[demo] x" }))).toBe(false);
    expect(isRealRun(run("d", { runner_config: { mode: "demo" } }))).toBe(false);
    expect(isRealRun(run("e", { status: "running" }))).toBe(false);
    const newest = run("new", { finished_at: "2026-12-20T00:00:00Z" });
    const demo = run("demo", { finished_at: "2026-12-21T00:00:00Z", runner_backend: "local_sim" });
    expect(latestRealRun([run("old", { finished_at: "2026-12-18T00:00:00Z" }), demo, newest])?.id).toBe("new");
    expect(latestRealRun([demo])).toBeNull();
  });

  it("builds base and version columns, rows with '—' for missing numbers, and the default pair", () => {
    const base = run("base", {
      model_version_id: null,
      target_model: "qwen2.5:0.5B",
      task_results: (mockLeaderboardRun("bm-l1-base") as BenchmarkRun).task_results,
    });
    const notBase = run("other", { model_version_id: null, target_model: "llama3:8b" });
    const v2 = run("v2", { model_version_id: "mv-2" });
    const cols = buildColumns(MODEL, { "mv-2": [v2], "mv-3": [] }, [base, notBase]);
    expect(cols.map((c) => c.key)).toEqual(["base", "v1", "v2", "v3"]);
    expect(cols[0].run?.id).toBe("base");
    expect(cols[2].aliases).toEqual(["champion"]);
    expect(cols[3].run).toBeNull();

    const rows = buildRows(cols);
    const primaries = rows.filter((r) => r.primary);
    expect(primaries.map((r) => r.task)).toEqual(["gsm8k", "ifeval", "mmlu_pro", "bbh"]);
    const bbh = primaries.find((r) => r.task === "bbh")!;
    expect(bbh.values.base).toBeNull();
    expect(bbh.values.v2).toBe(0.417);
    expect(bbh.ownFixture).toBe(true);
    // stderr never becomes a row
    expect(rows.some((r) => r.metric.includes("stderr"))).toBe(false);
    expect(rows.some((r) => r.metric === "inst_level_strict_acc" && !r.primary)).toBe(true);
    expect(formatMetricValue(bbh.values.base)).toBe("—");

    expect(defaultComparison(cols)).toEqual({ baseline: "base", candidate: "v2" });
  });

  it("falls back to the oldest version when the base model has no numbers", () => {
    const cols = buildColumns(
      MODEL,
      { "mv-1": [run("v1", { model_version_id: "mv-1" })], "mv-3": [run("v3", { model_version_id: "mv-3" })] },
      [],
    );
    expect(defaultComparison(cols)).toEqual({ baseline: "v1", candidate: "v3" });
    expect(defaultComparison(buildColumns(MODEL, {}, []))).toEqual({ baseline: null, candidate: null });
  });

  it("uses the summary when the run detail is missing, without simulated tasks", () => {
    const summaryOnly = run("s", {
      model_version_id: "mv-3",
      task_results: undefined,
      summary_metrics: { tasks: { gsm8k: 0.5, bbh: 0.9 }, simulated_tasks: ["bbh"] },
    });
    const rows = buildRows(buildColumns(MODEL, { "mv-3": [summaryOnly] }, []));
    expect(rows.map((r) => `${r.task}:${r.metric}`)).toEqual(["gsm8k:score"]);
    expect(rows[0].ownFixture).toBe(false);
  });

  it("formats differences, digests and the judge", () => {
    expect(scoreDelta(0.5, 0.583)).toBeCloseTo(0.083);
    expect(scoreDelta(null, 0.5)).toBeNull();
    expect(formatDelta(0.0834)).toBe("+0.083");
    expect(formatDelta(-0.05)).toBe("\u22120.050");
    expect(formatDelta(0.0001)).toBe("0.000");
    expect(formatDelta(null)).toBe("—");
    expect(shortDigest("sha256:3f1c9a7be2d04c11ffff")).toBe("3f1c9a7be2d0");
    expect(shortDigest(null)).toBe("—");
    expect(judgeProvenanceText({ judge_kind: "llm", judge_model: "qwen2.5:7b", simulated: false })).toBe(
      "qwen2.5:7b (local LLM judge)",
    );
    expect(judgeProvenanceText({ judge_kind: "heuristic", judge_model: null, simulated: true })).toMatch(/simulated/);
    expect(judgeProvenanceText({ judge_kind: null, judge_model: null, simulated: null })).toBe("—");
    expect(judgeProvenanceText(null)).toBe("—");
  });
});
