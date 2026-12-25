// L1 (Ciclo 9, AND-115): leaderboard of a registered model, task × metric × version, with the difference
// between a baseline (the base model, or an older version) and a candidate (a fine-tune). Pure helpers: the
// tab and the version panel fetch the runs, this file decides what goes in each cell.
//
// Every number comes from a real benchmark run (`lm_eval` on the own fixtures of B1, or the sandbox for code).
// The labelled simulation (`local_sim`, the `[demo]` runs, tasks marked `simulated`) never fills a cell: a cell
// without a real number shows "—".

import type { BenchmarkRun, BenchmarkTaskResult, Experiment, RegisteredModelDetail } from "./types";

/** Placeholder for a field the server did not send, or a number that does not exist. */
export const MISSING = "—";

/** Short badge on tasks that ran on an own fixture (B1). The long form is the server's `fixture_label`. */
export const OWN_FIXTURE_BADGE = "fixture própria, não comparável";

/** Long form, as the server writes it (`benchmarks/catalog.py`, `OWN_FIXTURE_LABEL`). */
export const OWN_FIXTURE_LABEL = "fixture própria, não comparável com números publicados";

/** Tasks a version evaluation may run (A1: `real_eval_tasks()`), in the order the form lists them. */
export const VERSION_EVAL_TASKS: { key: string; label: string; defaultOn: boolean; note?: string }[] = [
  { key: "gsm8k", label: "GSM8K", defaultOn: true },
  { key: "ifeval", label: "IFEval", defaultOn: true },
  { key: "mmlu_pro", label: "MMLU-Pro", defaultOn: true },
  { key: "bbh", label: "BBH", defaultOn: true },
  { key: "humaneval", label: "HumanEval", defaultOn: false, note: "runs in the Docker sandbox" },
];

const TASK_LABELS: Record<string, string> = Object.fromEntries(VERSION_EVAL_TASKS.map((t) => [t.key, t.label]));

export function taskLabel(task: string): string {
  return TASK_LABELS[task] ?? task;
}

export interface LeaderboardColumn {
  /** "base" or `v<n>`. */
  key: string;
  kind: "base" | "version";
  /** "Base" or "v3". */
  label: string;
  /** The model that answered: the served tag of a version, or the base model's name. Null when unknown. */
  model: string | null;
  version: number | null;
  versionId: string | null;
  aliases: string[];
  /** Latest real, completed benchmark run of this column (with `task_results` once its detail is loaded). */
  run: BenchmarkRun | null;
}

export interface LeaderboardRow {
  key: string;
  task: string;
  metric: string;
  primary: boolean;
  /** The number came from an own fixture (B1): not comparable with published numbers. */
  ownFixture: boolean;
  /** Column key → value; null when that column has no real number for this task and metric. */
  values: Record<string, number | null>;
}

/** Ollama names compare without case and with `:latest` implied, as the server does (`evaluation._norm`). */
export function normalizeModelName(name: string): string {
  const lowered = name.trim().toLowerCase();
  const last = lowered.split("/").pop() ?? lowered;
  return last.includes(":") ? lowered : `${lowered}:latest`;
}

/** Names the base model goes by: the registered model's `base_model` and each version's `lora_config.base_model`. */
export function baseModelNames(model: RegisteredModelDetail): string[] {
  const names: string[] = [];
  const add = (v: unknown) => {
    if (typeof v === "string" && v.trim() && !names.includes(v.trim())) names.push(v.trim());
  };
  add(model.base_model);
  for (const v of model.versions ?? []) add((v.lora_config as Record<string, unknown> | null)?.base_model);
  return names;
}

/** A run whose numbers may go in the leaderboard: completed and not the labelled simulation. */
export function isRealRun(run: BenchmarkRun): boolean {
  if (run.status !== "completed") return false;
  // `http` and `vllm` score the hash of the answer (no dataset scorer): simulated by design, like `local_sim`.
  if (["local_sim", "http", "vllm"].includes((run.runner_backend ?? "").toLowerCase())) return false;
  if (run.runner_config && (run.runner_config as Record<string, unknown>).mode === "demo") return false;
  if (run.name.startsWith("[demo]")) return false;
  return true;
}

function runTime(run: BenchmarkRun): number {
  const t = Date.parse(run.finished_at ?? run.created_at);
  return Number.isNaN(t) ? 0 : t;
}

/** The most recent real run, or null. */
export function latestRealRun(runs: BenchmarkRun[]): BenchmarkRun | null {
  const real = runs.filter(isRealRun);
  if (real.length === 0) return null;
  return [...real].sort((a, b) => runTime(b) - runTime(a))[0];
}

/** Real runs of the base model: no registry version, target among the base model's names. */
export function baseRuns(model: RegisteredModelDetail, runs: BenchmarkRun[]): BenchmarkRun[] {
  const names = new Set(baseModelNames(model).map(normalizeModelName));
  if (names.size === 0) return [];
  return runs.filter((r) => !r.model_version_id && names.has(normalizeModelName(r.target_model)) && isRealRun(r));
}

/**
 * Columns of the leaderboard: the base model first, then the versions from the oldest to the newest.
 * `runsByVersionId` holds the runs listed for each version (`GET /benchmarks/runs?model_version_id=`);
 * `projectRuns` the project's runs, where the base model's runs are looked for.
 */
export function buildColumns(
  model: RegisteredModelDetail,
  runsByVersionId: Record<string, BenchmarkRun[]>,
  projectRuns: BenchmarkRun[],
): LeaderboardColumn[] {
  const aliases = model.aliases ?? {};
  const names = baseModelNames(model);
  const columns: LeaderboardColumn[] = [
    {
      key: "base",
      kind: "base",
      label: "Base",
      model: names[0] ?? null,
      version: null,
      versionId: null,
      aliases: [],
      run: latestRealRun(baseRuns(model, projectRuns)),
    },
  ];
  const versions = [...(model.versions ?? [])].sort((a, b) => a.version - b.version);
  for (const v of versions) {
    const own = (runsByVersionId[v.id] ?? []).filter((r) => r.model_version_id === v.id);
    columns.push({
      key: `v${v.version}`,
      kind: "version",
      label: `v${v.version}`,
      model: v.serving?.model ?? null,
      version: v.version,
      versionId: v.id,
      aliases: Object.entries(aliases)
        .filter(([, n]) => n === v.version)
        .map(([name]) => name)
        .sort(),
      run: latestRealRun(own),
    });
  }
  return columns;
}

function details(tr: BenchmarkTaskResult): Record<string, unknown> {
  return tr.details && typeof tr.details === "object" ? tr.details : {};
}

/** True when the task's number came from an own fixture (per task when the server says, else per run). */
export function isOwnFixture(run: BenchmarkRun, tr: BenchmarkTaskResult | null): boolean {
  if (tr) {
    const d = details(tr);
    if (typeof d.fixture_label === "string" && d.fixture_label) return true;
    if (d.comparable_with_published === false) return true;
    if (typeof d.fixture === "string" && d.fixture.endsWith("_mini")) return true;
  }
  const s = (run.summary_metrics ?? {}) as Record<string, unknown>;
  return (typeof s.fixture_label === "string" && s.fixture_label !== "") || s.comparable_with_published === false;
}

function numericMetrics(tr: BenchmarkTaskResult): Record<string, number> {
  const out: Record<string, number> = {};
  for (const [k, v] of Object.entries(tr.metrics ?? {})) {
    if (typeof v === "number" && Number.isFinite(v) && !k.toLowerCase().includes("stderr")) out[k] = v;
  }
  if (Number.isFinite(tr.primary_score) && !(tr.primary_metric in out)) out[tr.primary_metric] = tr.primary_score;
  return out;
}

/** Real per-task results of a run: its `task_results` without simulated tasks, or the summary as a fallback. */
export function realTaskResults(run: BenchmarkRun): { task: string; primary: string; metrics: Record<string, number>; tr: BenchmarkTaskResult | null }[] {
  if (run.task_results && run.task_results.length > 0) {
    return run.task_results
      .filter((tr) => !tr.simulated)
      .map((tr) => ({ task: tr.task_name, primary: tr.primary_metric, metrics: numericMetrics(tr), tr }));
  }
  // Summary only (detail not loaded): primary scores of the tasks the engine reports as real.
  const s = (run.summary_metrics ?? {}) as Record<string, unknown>;
  const tasks = s.tasks && typeof s.tasks === "object" ? (s.tasks as Record<string, unknown>) : {};
  const simulated = new Set(Array.isArray(s.simulated_tasks) ? (s.simulated_tasks as string[]) : []);
  return Object.entries(tasks)
    .filter(([task, v]) => typeof v === "number" && Number.isFinite(v) && !simulated.has(task))
    .map(([task, v]) => ({ task, primary: "score", metrics: { score: v as number }, tr: null }));
}

/** Rows task × metric over every column; the primary metric of each task first. */
export function buildRows(columns: LeaderboardColumn[]): LeaderboardRow[] {
  const rows = new Map<string, LeaderboardRow>();
  const primaryOf = new Map<string, string>();
  for (const col of columns) {
    if (!col.run) continue;
    for (const r of realTaskResults(col.run)) {
      if (!primaryOf.has(r.task)) primaryOf.set(r.task, r.primary);
      const own = isOwnFixture(col.run, r.tr);
      for (const [metric, value] of Object.entries(r.metrics)) {
        const key = `${r.task}::${metric}`;
        let row = rows.get(key);
        if (!row) {
          row = { key, task: r.task, metric, primary: false, ownFixture: false, values: {} };
          rows.set(key, row);
        }
        row.values[col.key] = value;
        row.ownFixture = row.ownFixture || own;
      }
    }
  }
  const out = [...rows.values()];
  for (const row of out) {
    row.primary = primaryOf.get(row.task) === row.metric;
    for (const col of columns) if (!(col.key in row.values)) row.values[col.key] = null;
  }
  const taskOrder = (t: string) => {
    const i = VERSION_EVAL_TASKS.findIndex((x) => x.key === t);
    return i === -1 ? VERSION_EVAL_TASKS.length : i;
  };
  return out.sort(
    (a, b) =>
      taskOrder(a.task) - taskOrder(b.task) ||
      a.task.localeCompare(b.task) ||
      Number(b.primary) - Number(a.primary) ||
      a.metric.localeCompare(b.metric),
  );
}

export function scoreDelta(baseline: number | null | undefined, candidate: number | null | undefined): number | null {
  if (baseline === null || baseline === undefined || candidate === null || candidate === undefined) return null;
  if (!Number.isFinite(baseline) || !Number.isFinite(candidate)) return null;
  return candidate - baseline;
}

export function formatMetricValue(v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return MISSING;
  return Number.isInteger(v) ? String(v) : v.toFixed(3);
}

/** Signed difference with a real minus sign, "0.000" when equal, "—" when either side is missing. */
export function formatDelta(d: number | null): string {
  if (d === null || !Number.isFinite(d)) return MISSING;
  const rounded = Math.round(d * 1000) / 1000;
  if (rounded === 0) return "0.000";
  return `${rounded > 0 ? "+" : "\u2212"}${Math.abs(rounded).toFixed(3)}`;
}

/**
 * The pair compared by default: the base model (or, without base numbers, the oldest version with numbers)
 * against `@champion` (or the newest other version with numbers). Null keys when there is nothing to compare.
 */
export function defaultComparison(columns: LeaderboardColumn[]): { baseline: string | null; candidate: string | null } {
  const withRuns = columns.filter((c) => c.run);
  const baseline = withRuns.find((c) => c.kind === "base") ?? withRuns.find((c) => c.kind === "version") ?? null;
  const others = withRuns.filter((c) => c.kind === "version" && c.key !== baseline?.key);
  const champion = others.find((c) => c.aliases.includes("champion"));
  const candidate = champion ?? others[others.length - 1] ?? null;
  return { baseline: baseline?.key ?? null, candidate: candidate?.key ?? null };
}

/** Who judged an experiment, in words. `null` fields from older servers read as "—". */
export function judgeProvenanceText(exp: Pick<Experiment, "judge_kind" | "judge_model" | "simulated"> | null): string {
  if (!exp) return MISSING;
  if (exp.judge_kind === "llm") return exp.judge_model ? `${exp.judge_model} (local LLM judge)` : "local LLM judge (model not reported)";
  if (exp.judge_kind === "heuristic" || exp.simulated) return "offline heuristic (simulated, not an LLM judge)";
  return MISSING;
}

/** First 12 characters of a digest ("sha256:" dropped), or "—". */
export function shortDigest(digest: string | null | undefined): string {
  if (!digest) return MISSING;
  const d = digest.replace(/^sha256:/, "");
  return d.length > 12 ? d.slice(0, 12) : d;
}
