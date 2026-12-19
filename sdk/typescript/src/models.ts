/**
 * Registry models: the real evaluation of a version against the local model that serves it (A1, ciclo 9).
 *
 * Bind the version first (`serve-version` on the operator's machine, or `PUT .../serving`). A version
 * without serving is refused with HTTP 409 (`MatrixApiError`): nothing is simulated in its place.
 */

import type { ExperimentDetail, MetricSpec, PromptRef } from "./experiments.js";
import { type HttpClient, seg } from "./http.js";

export interface EvaluateOptions {
  /** Golden dataset for the experiment judged by the local judge (omitted: no experiment). */
  datasetId?: string;
  /** Benchmark tasks on the own fixtures (default gsm8k, ifeval, mmlu_pro, bbh; `[]` for none). */
  tasks?: string[];
  /** Experiment metrics (default: a `g_eval` correctness rubric). Needs `datasetId`. */
  metrics?: MetricSpec[];
  /** Experiment prompt (default: a short instruction). Needs `datasetId`. */
  prompt?: PromptRef;
  /** Samples per benchmark task (1 to 100). */
  limit?: number;
  name?: string;
  /** The labelled simulation: no model is called and every number is `simulated`. */
  demo?: boolean;
}

export interface ServedModel {
  provider: string;
  model: string;
  digest: string | null;
  version: number;
}

/** What `evaluate` queued; pass it to `evaluation` to read the results. */
export interface EvaluationHandle {
  status: string;
  mode: "real" | "demo" | (string & {});
  model_id: string;
  version: number;
  served: ServedModel | null;
  job_id: string | null;
  benchmark_run_id: string | null;
  experiment_id: string | null;
  experiment_job_id: string | null;
  /** Demo mode only: what the numbers are. */
  label?: string;
}

export interface BenchmarkTaskResult {
  task_name: string;
  primary_metric: string;
  primary_score: number;
  simulated: boolean;
  metrics: Record<string, unknown>;
  /** Engine, fixture and its label ("fixture própria, não comparável com números publicados"). */
  details: Record<string, unknown> | null;
}

export interface BenchmarkRun {
  id: string;
  name: string;
  status: "queued" | "running" | "completed" | "failed" | "cancelled" | (string & {});
  simulated: boolean;
  simulated_reason: string | null;
  target_model: string;
  model_version_id: string | null;
  runner_backend: string;
  summary_metrics: Record<string, unknown>;
  error: string | null;
  task_results?: BenchmarkTaskResult[];
}

export interface Evaluation {
  handle: EvaluationHandle;
  benchmark: BenchmarkRun | null;
  experiment: ExperimentDetail | null;
  /** Both parts have finished (completed, done, failed or cancelled). */
  done: boolean;
}

const BENCHMARK_FINISHED = new Set(["completed", "failed", "cancelled"]);
const EXPERIMENT_FINISHED = new Set(["done", "failed"]);

export class ModelsClient {
  readonly #http: HttpClient;

  constructor(http: HttpClient) {
    this.#http = http;
  }

  /** Queues the real evaluation of a served version: a benchmark and, with `datasetId`, a judged experiment. */
  async evaluate(modelId: string, version: number, options: EvaluateOptions = {}): Promise<EvaluationHandle> {
    const json: Record<string, unknown> = {};
    if (options.datasetId !== undefined) json.dataset_id = options.datasetId;
    if (options.tasks !== undefined) json.tasks = options.tasks;
    if (options.metrics !== undefined) json.metrics = options.metrics;
    if (options.prompt !== undefined) json.prompt = options.prompt;
    if (options.limit !== undefined) json.limit = options.limit;
    if (options.name !== undefined) json.name = options.name;
    if (options.demo) json.demo = true;
    return this.#http.request("POST", `/api/v1/models/${seg(modelId)}/versions/${seg(version)}/evaluate`, { json });
  }

  /** Reads the benchmark run and the experiment that `evaluate` queued. */
  async evaluation(handle: EvaluationHandle): Promise<Evaluation> {
    const benchmark = handle.benchmark_run_id
      ? await this.#http.request<BenchmarkRun>("GET", `/api/v1/benchmarks/runs/${seg(handle.benchmark_run_id)}`)
      : null;
    const experiment = handle.experiment_id
      ? await this.#http.request<ExperimentDetail>("GET", `/api/v1/experiments/${seg(handle.experiment_id)}`)
      : null;
    const done =
      (benchmark === null || BENCHMARK_FINISHED.has(benchmark.status)) &&
      (experiment === null || EXPERIMENT_FINISHED.has(experiment.experiment.status));
    return { handle, benchmark, experiment, done };
  }
}
