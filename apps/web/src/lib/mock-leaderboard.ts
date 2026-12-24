// L1 (Ciclo 9, AND-115), mock mode only: real-looking evaluation runs of `support-copilot-lora` (base model,
// v2 and v3 on the own fixtures of B1) and the evaluate route of A1. The base run has no BBH, so its cell
// reads "—"; a newer `[demo]` run of v3 must never reach the leaderboard.

import { ApiError } from "./api-error";
import type { BenchmarkRun, BenchmarkTaskResult, VersionEvaluateRequest, VersionEvaluateResponse } from "./types";

const FIXTURE_LABEL = "fixture própria, não comparável com números publicados";
const FIXTURES: Record<string, string> = {
  gsm8k: "gsm8k_mini",
  ifeval: "ifeval_mini",
  mmlu_pro: "mcq_mini",
  bbh: "bbh_mini",
  humaneval: "code_mini",
};
const PRIMARY: Record<string, string> = {
  gsm8k: "exact_match",
  ifeval: "prompt_level_strict_acc",
  mmlu_pro: "acc",
  bbh: "exact_match",
  humaneval: "pass@1",
};

function taskResult(runId: string, task: string, score: number, at: string, extra: Record<string, number> = {}): BenchmarkTaskResult {
  return {
    id: `tr-${runId}-${task}`,
    project_id: "proj-default",
    benchmark_run_id: runId,
    task_name: task,
    modality: "text",
    eval_mode: "generate_until",
    num_fewshot: 0,
    sample_count: 12,
    primary_metric: PRIMARY[task],
    primary_score: score,
    simulated: false,
    metrics: { [PRIMARY[task]]: score, [`${PRIMARY[task]}_stderr`]: 0.04, ...extra },
    latency_ms_p50: 410,
    latency_ms_p95: 980,
    details: {
      engine: "lm_eval",
      fixture: FIXTURES[task],
      fixture_label: FIXTURE_LABEL,
      comparable_with_published: false,
    },
    created_at: at,
  };
}

function evalRun(
  id: string,
  target: string,
  versionId: string | null,
  scores: Record<string, number>,
  finishedAt: string,
  extra: Partial<Record<string, Record<string, number>>> = {},
): BenchmarkRun {
  const tasks = Object.keys(scores);
  return {
    id,
    project_id: "proj-default",
    name: versionId ? `support-copilot-lora-${id.split("-").pop()}-eval` : "base model on the own fixtures",
    suite: "lm_eval",
    tasks,
    runner_backend: "lm_eval",
    runner_config: { require_real: true },
    eval_mode: "generate_until",
    num_fewshot: 0,
    target_model: target,
    model_version_id: versionId,
    dataset_id: null,
    dataset_commit_id: null,
    status: "completed",
    simulated: false,
    simulated_reason: null,
    summary_metrics: {
      tasks: scores,
      engine: "lm_eval",
      real_tasks: tasks,
      simulated_tasks: [],
      fixture_label: FIXTURE_LABEL,
      comparable_with_published: false,
    },
    job_id: `job-${id}`,
    error: null,
    created_at: finishedAt,
    started_at: finishedAt,
    finished_at: finishedAt,
    task_results: tasks.map((t) => taskResult(id, t, scores[t], finishedAt, extra[t] ?? {})),
  };
}

export const MOCK_LEADERBOARD_SERVED: Record<string, { model: string; digest: string }> = {
  "mv-lora-v3": { model: "matrix-support-copilot-lora:v3", digest: "sha256:3f1c9a7be2d04c11" },
  "mv-lora-v2": { model: "matrix-support-copilot-lora:v2", digest: "sha256:9b07d2e1aa5c3f42" },
};

function initialRuns(): BenchmarkRun[] {
  const demo: BenchmarkRun = {
    ...evalRun("bm-l1-v3-demo", "support-copilot-lora:v3", "mv-lora-v3", { gsm8k: 0.99 }, "2026-12-19T23:00:00Z"),
    name: "[demo] support-copilot-lora-v3-eval",
    runner_backend: "local_sim",
    runner_config: { mode: "demo" },
    simulated: true,
  };
  return [
    demo,
    evalRun(
      "bm-l1-v3",
      MOCK_LEADERBOARD_SERVED["mv-lora-v3"].model,
      "mv-lora-v3",
      { gsm8k: 0.583, ifeval: 0.667, mmlu_pro: 0.5, bbh: 0.417 },
      "2026-12-19T22:10:00Z",
      { ifeval: { inst_level_strict_acc: 0.75 } },
    ),
    evalRun(
      "bm-l1-v2",
      MOCK_LEADERBOARD_SERVED["mv-lora-v2"].model,
      "mv-lora-v2",
      { gsm8k: 0.5, ifeval: 0.583, mmlu_pro: 0.5, bbh: 0.333 },
      "2026-12-19T21:40:00Z",
      { ifeval: { inst_level_strict_acc: 0.667 } },
    ),
    evalRun(
      "bm-l1-base",
      "meta-llama/Llama-3.1-8B-Instruct",
      null,
      { gsm8k: 0.417, ifeval: 0.5, mmlu_pro: 0.583 },
      "2026-12-19T21:00:00Z",
      { ifeval: { inst_level_strict_acc: 0.583 } },
    ),
  ];
}

const g = globalThis as unknown as { __matrixMockLeaderboard?: BenchmarkRun[] };

function runs(): BenchmarkRun[] {
  if (!g.__matrixMockLeaderboard) g.__matrixMockLeaderboard = initialRuns();
  return g.__matrixMockLeaderboard;
}

/** Evaluation runs a `GET /benchmarks/runs` lists: per version, or the completed ones when a status is asked. */
export function mockLeaderboardRuns(params: Record<string, string | number | undefined>): BenchmarkRun[] {
  const all = runs();
  if (params.model_version_id) {
    return all.filter((r) => r.model_version_id === String(params.model_version_id)).map(({ task_results, ...r }) => (void task_results, r));
  }
  if (params.status) {
    return all.filter((r) => r.status === String(params.status)).map(({ task_results, ...r }) => (void task_results, r));
  }
  return [];
}

export function mockLeaderboardRun(id: string): BenchmarkRun | undefined {
  return runs().find((r) => r.id === id);
}

/** `POST /api/v1/models/{id}/versions/{v}/evaluate`: 409 when the version is not served, as A1 does. */
export function mockEvaluateVersion(
  modelId: string,
  modelName: string,
  version: number,
  versionId: string,
  body: VersionEvaluateRequest,
): VersionEvaluateResponse {
  const served = MOCK_LEADERBOARD_SERVED[versionId];
  if (!served) {
    throw new ApiError(
      409,
      `version ${version} of '${modelName}' is not served: bind it to a model on the local Ollama first; nothing is simulated in its place`,
    );
  }
  const tasks = body.tasks ?? ["gsm8k", "ifeval", "mmlu_pro", "bbh"];
  if (tasks.length === 0 && !body.dataset_id) throw new ApiError(422, "nothing to evaluate: give benchmark tasks or a dataset_id");
  const id = `bm-l1-${versionId}-${Date.now().toString(36)}`;
  const scores = Object.fromEntries(tasks.map((t, i) => [t, Math.round((0.5 + 0.05 * i) * 1000) / 1000]));
  if (tasks.length) runs().unshift(evalRun(id, served.model, versionId, scores, new Date().toISOString()));
  return {
    status: "queued",
    model_id: modelId,
    version,
    mode: "real",
    served: { provider: "ollama", model: served.model, digest: served.digest, version },
    job_id: tasks.length ? `job-${id}` : null,
    benchmark_run_id: tasks.length ? id : null,
    experiment_id: body.dataset_id ? "exp_real_judge" : null,
    experiment_job_id: body.dataset_id ? "job-exp_real_judge" : null,
  };
}
