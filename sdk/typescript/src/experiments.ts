/** Experiments: a prompt x model matrix run over a dataset by the worker, with metrics per cell. */

import type { ToolCall } from "./datasets.js";
import { MatrixError } from "./errors.js";
import { type HttpClient, seg } from "./http.js";

export type PromptRef = { name: string; version: number | string } | { template: unknown; type?: "text" | "chat" };

export interface Variant {
  label: string;
  prompt: PromptRef;
  model: { provider: string; name: string; params?: Record<string, unknown> };
}

export interface MetricSpec {
  type: string;
  name?: string;
  params?: Record<string, unknown>;
  threshold?: number;
}

export interface NewExperiment {
  name: string;
  datasetId: string;
  variants: Variant[];
  metrics: MetricSpec[];
  baselineExperimentId?: string;
}

export type ExperimentStatus = "queued" | "running" | "done" | "failed" | (string & {});

/** Who produced the scores: a heuristic, a model judge, or nobody yet (null before the run). */
export interface JudgeProvenance {
  judge_kind: string | null;
  judge_model: string | null;
  simulated: boolean | null;
}

export interface ExperimentSummary extends JudgeProvenance {
  id: string;
  name: string;
  dataset_id: string;
  status: ExperimentStatus;
  created_at: string | null;
  finished_at: string | null;
  summary: Record<string, unknown> | null;
  /** Set on an experiment made by `rejudge`: the one whose outputs it scored again (absent before ciclo 8). */
  rejudged_from_experiment_id?: string | null;
}

export interface Experiment extends ExperimentSummary {
  baseline_experiment_id: string | null;
  variants: Variant[];
  metrics: MetricSpec[];
  error: string | null;
  started_at: string | null;
}

export interface ExperimentResult {
  item_id: string;
  variant: string;
  output: string | null;
  latency_ms: number | null;
  cost_usd: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
  /** The tools the variant asked to call; absent when it called none. */
  tool_calls?: ToolCall[];
  error: string | null;
  scores: Record<string, Record<string, unknown>>;
}

/**
 * Why a cell was not compared with its baseline: `judge_model` (two judge models, e.g. a 1.5b baseline
 * against a 7b run) or `simulated` (the offline heuristic against a model). Absent from older servers,
 * which only marked the latter. Rejudging the baseline makes them comparable.
 */
export type IncomparableReason = "judge_model" | "simulated" | (string & {});

export interface IncomparableCell {
  item_id: string;
  variant: string;
  metric: string;
  reason?: IncomparableReason;
}

export interface ExperimentDetail {
  experiment: Experiment;
  results: ExperimentResult[];
  summary: Record<string, unknown>;
  regressions: Record<string, unknown>[];
  regressions_incomparable: IncomparableCell[];
}

export interface RejudgeOptions {
  /** Default: the source's name with " (rejudged)". */
  name?: string;
  /** Default: the source's baseline; `null` for none. */
  baselineExperimentId?: string | null;
}

const FINISHED = new Set(["done", "failed"]);

export class ExperimentsClient {
  readonly #http: HttpClient;

  constructor(http: HttpClient) {
    this.#http = http;
  }

  /** Queues the experiment; the worker runs it. Returns `{id, status}`. */
  async create(spec: NewExperiment): Promise<{ id: string; status: ExperimentStatus }> {
    const json: Record<string, unknown> = {
      name: spec.name,
      dataset_id: spec.datasetId,
      variants: spec.variants,
      metrics: spec.metrics,
    };
    if (spec.baselineExperimentId !== undefined) json.baseline_experiment_id = spec.baselineExperimentId;
    return this.#http.request("POST", "/api/v1/experiments", { json });
  }

  /**
   * Scores a finished experiment's stored outputs again with the judge the server has now, as a new
   * experiment (the variants are not called again; the source is left as it was). Returns the new
   * experiment's `{id, status, rejudged_from_experiment_id}`; `waitFor` it like any other.
   */
  async rejudge(
    experimentId: string,
    options: RejudgeOptions = {},
  ): Promise<{ id: string; status: ExperimentStatus; rejudged_from_experiment_id: string }> {
    const json: Record<string, unknown> = {};
    if (options.name !== undefined) json.name = options.name;
    if (options.baselineExperimentId !== undefined) json.baseline_experiment_id = options.baselineExperimentId;
    return this.#http.request("POST", `/api/v1/experiments/${seg(experimentId)}/rejudge`, { json });
  }

  async list(): Promise<ExperimentSummary[]> {
    return (await this.#http.request<{ items: ExperimentSummary[] }>("GET", "/api/v1/experiments")).items;
  }

  async get(experimentId: string): Promise<ExperimentDetail> {
    return this.#http.request("GET", `/api/v1/experiments/${seg(experimentId)}`);
  }

  /** Polls until the experiment is `done` or `failed` (default: every second, up to 5 minutes). */
  async waitFor(experimentId: string, options: { timeoutMs?: number; intervalMs?: number } = {}): Promise<ExperimentDetail> {
    const timeoutMs = options.timeoutMs ?? 300_000;
    const intervalMs = options.intervalMs ?? 1_000;
    const deadline = Date.now() + timeoutMs;
    for (;;) {
      const detail = await this.get(experimentId);
      if (FINISHED.has(detail.experiment.status)) return detail;
      if (Date.now() + intervalMs > deadline) {
        throw new MatrixError(
          `experiment ${experimentId} still ${detail.experiment.status} after ${timeoutMs} ms`,
        );
      }
      await new Promise((resolve) => setTimeout(resolve, intervalMs));
    }
  }
}
