"use client";

// L1 (Ciclo 9, AND-115): the version's evaluation. How it is served (S1), a button that runs the real
// evaluation (A1: benchmark on the own fixtures against the served tag, and optionally an experiment judged by
// the local judge), and the latest real result with the judge's provenance. A version that is not served
// cannot be evaluated: nothing is simulated in its place.

import Link from "next/link";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { formatTimestamp } from "@/lib/format";
import {
  formatMetricValue,
  isOwnFixture,
  isRealRun,
  judgeProvenanceText,
  MISSING,
  OWN_FIXTURE_BADGE,
  OWN_FIXTURE_LABEL,
  realTaskResults,
  shortDigest,
  taskLabel,
  VERSION_EVAL_TASKS,
} from "@/lib/leaderboard";
import { adaptLineageGraph } from "@/lib/mlops";
import { PRIMARY_BTN_CLASS } from "@/lib/mlops-tokens";
import { explain, proxy } from "@/lib/proxy-client";
import type {
  BenchmarkRun,
  Dataset,
  Experiment,
  ExperimentDetail,
  LineageGraph,
  MetricAggregate,
  ModelVersion,
  RegisteredModelDetail,
  VersionEvaluateRequest,
  VersionEvaluateResponse,
} from "@/lib/types";

const POLL_MS = 4000;
/** The real engine's cap of samples per task (`local_engine.MAX_SAMPLES`). */
const MAX_EVAL_SAMPLES = 50;
const ACTIVE = new Set(["queued", "running"]);

type RunList = { runs?: BenchmarkRun[]; items?: BenchmarkRun[] };

export interface VersionEvaluationPanelProps {
  model: RegisteredModelDetail;
  version: ModelVersion;
  onClose: () => void;
}

function Field({ label, value, mono = false }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="min-w-0">
      <dt className="text-[11px] font-medium uppercase tracking-wider text-zinc-400">{label}</dt>
      <dd className={`mt-0.5 truncate text-xs text-zinc-100 ${mono ? "font-mono" : ""}`} title={value}>
        {value}
      </dd>
    </div>
  );
}

function variantMetrics(exp: Experiment | null): [string, MetricAggregate][] {
  const summary = exp?.summary;
  if (!summary) return [];
  for (const [label, val] of Object.entries(summary)) {
    if (label === "_meta") continue;
    return Object.entries(val as Record<string, MetricAggregate>);
  }
  return [];
}

export function VersionEvaluationPanel({ model, version, onClose }: VersionEvaluationPanelProps) {
  const headingId = useId();
  const serving = version.serving ?? null;
  const served = serving !== null && serving.provider === "ollama" && !!serving.model;

  const [tasks, setTasks] = useState<string[]>(VERSION_EVAL_TASKS.filter((t) => t.defaultOn).map((t) => t.key));
  const [limit, setLimit] = useState("");
  const [datasetId, setDatasetId] = useState("");
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [queued, setQueued] = useState<VersionEvaluateResponse | null>(null);

  const [run, setRun] = useState<BenchmarkRun | null>(null);
  const [lastReal, setLastReal] = useState<BenchmarkRun | null>(null);
  const [experimentId, setExperimentId] = useState<string | null>(null);
  const [experiment, setExperiment] = useState<Experiment | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const refresh = useCallback(
    async (expId: string | null) => {
      try {
        const data = await proxy<RunList>(
          "GET",
          `benchmarks/runs?model_version_id=${encodeURIComponent(version.id)}&limit=20`,
        );
        const own = (data?.runs ?? data?.items ?? []).filter(
          (r) => r.model_version_id === version.id && !r.name.startsWith("[demo]") && r.runner_backend !== "local_sim",
        );
        const newest = own[0] ?? null;
        const real = own.find(isRealRun) ?? null;
        const detailOf = async (r: BenchmarkRun | null) =>
          r ? await proxy<BenchmarkRun>("GET", `benchmarks/runs/${encodeURIComponent(r.id)}`).catch(() => r) : null;
        const [newestDetail, realDetail] = await Promise.all([
          detailOf(newest),
          real && newest && real.id === newest.id ? Promise.resolve(null) : detailOf(real),
        ]);
        setRun(newestDetail);
        setLastReal(realDetail ?? (newestDetail && isRealRun(newestDetail) ? newestDetail : null));

        let exp = expId;
        if (!exp) {
          // The judged experiment hangs off the version in the lineage (`evaluated_by`).
          const raw = await proxy<LineageGraph>(
            "GET",
            `lineage?node=${encodeURIComponent(`model_version:${version.id}`)}&direction=down&depth=1`,
          ).catch(() => null);
          const g = adaptLineageGraph(raw);
          const edges = g.edges.filter(
            (e) =>
              e.relation === "evaluated_by" &&
              e.target_type === "experiment" &&
              (e.source_id === version.id || e.source === `model_version:${version.id}`),
          );
          exp = edges.length ? edges[edges.length - 1].target_id : null;
        }
        setExperimentId(exp);
        if (exp) {
          const detail = await proxy<ExperimentDetail>("GET", `experiments/${encodeURIComponent(exp)}`).catch(() => null);
          setExperiment(detail?.experiment ?? null);
        } else {
          setExperiment(null);
        }
        setLoadError(null);
      } catch (err) {
        setLoadError(explain(err));
      } finally {
        setLoading(false);
      }
    },
    [version.id],
  );

  useEffect(() => {
    setLoading(true);
    setQueued(null);
    setSubmitError(null);
    void refresh(null);
    proxy<{ items?: Dataset[] }>("GET", "datasets")
      .then((d) => setDatasets(d?.items ?? []))
      .catch(() => setDatasets([]));
  }, [refresh]);

  // Poll while the benchmark or the judged experiment is still queued or running.
  const active = (run && ACTIVE.has(run.status)) || (experiment && ACTIVE.has(experiment.status));
  useEffect(() => {
    if (!active) return;
    timer.current = setTimeout(() => void refresh(experimentId), POLL_MS);
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, [active, experimentId, refresh, run, experiment]);

  const toggleTask = (key: string) =>
    setTasks((prev) => (prev.includes(key) ? prev.filter((t) => t !== key) : [...prev, key]));

  const limitNum = limit.trim() === "" ? null : Number(limit);
  const limitInvalid = limitNum !== null && (!Number.isInteger(limitNum) || limitNum < 1 || limitNum > MAX_EVAL_SAMPLES);
  const nothing = tasks.length === 0 && !datasetId;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!served || nothing || limitInvalid) return;
    setSubmitting(true);
    setSubmitError(null);
    const body: VersionEvaluateRequest = { tasks };
    if (limitNum !== null) body.limit = limitNum;
    if (datasetId) body.dataset_id = datasetId;
    try {
      const res = await proxy<VersionEvaluateResponse>(
        "POST",
        `models/${encodeURIComponent(model.id)}/versions/${version.version}/evaluate`,
        body,
      );
      setQueued(res);
      await refresh(res.experiment_id);
    } catch (err) {
      setSubmitError(explain(err));
    } finally {
      setSubmitting(false);
    }
  }

  const results = lastReal ? realTaskResults(lastReal) : [];
  const metrics = variantMetrics(experiment);

  return (
    <section
      aria-labelledby={headingId}
      className="space-y-4 rounded-md border border-zinc-800 bg-zinc-950/60 p-4"
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 id={headingId} className="text-sm font-semibold text-zinc-100">
            Evaluation of {model.name} v{version.version}
          </h2>
          <p className="mt-0.5 text-xs text-zinc-400">
            Real runs against the model that serves this version on the local Ollama. Nothing is simulated.
          </p>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="inline-flex h-7 items-center rounded-sm border border-zinc-700 bg-zinc-900 px-2.5 text-[11px] font-medium text-zinc-200 hover:bg-zinc-800"
        >
          Close evaluation
        </button>
      </div>

      <div>
        <h3 className="mb-2 text-xs font-semibold text-zinc-200">How it is served</h3>
        {served ? (
          <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <Field label="Local model" value={serving!.model} mono />
            <Field label="Digest" value={shortDigest(serving!.digest)} mono />
            <Field label="Bound (UTC)" value={serving!.bound_at ? formatTimestamp(serving!.bound_at) : MISSING} mono />
            <Field label="Bound by" value={serving!.bound_by ?? MISSING} />
          </dl>
        ) : (
          <p className="rounded-md border border-amber-800/60 bg-amber-950/30 px-3 py-2 text-xs text-amber-100">
            Not served. On the Mac, run{" "}
            <code className="font-mono">
              matrix-admin serve-version {model.id} {version.version}
            </code>{" "}
            to create the model on the local Ollama and bind it. The evaluation needs it: nothing is simulated in its
            place.
          </p>
        )}
      </div>

      <form onSubmit={submit} className="space-y-3" aria-label={`Run the evaluation of v${version.version}`}>
        <fieldset className="space-y-2">
          <legend className="text-xs font-semibold text-zinc-200">Benchmark tasks (own fixtures)</legend>
          <div className="flex flex-wrap gap-3">
            {VERSION_EVAL_TASKS.map((t) => (
              <label key={t.key} className="flex items-center gap-1.5 text-xs text-zinc-200">
                <input
                  type="checkbox"
                  checked={tasks.includes(t.key)}
                  onChange={() => toggleTask(t.key)}
                  disabled={!served}
                  className="h-4 w-4 rounded-sm border-zinc-700 bg-zinc-900"
                />
                {t.label}
                {t.note && <span className="text-[11px] text-zinc-400">({t.note})</span>}
              </label>
            ))}
          </div>
        </fieldset>
        <div className="flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1 text-xs text-zinc-300">
            Samples per task (1 to {MAX_EVAL_SAMPLES}, optional)
            <input
              type="number"
              min={1}
              max={MAX_EVAL_SAMPLES}
              inputMode="numeric"
              value={limit}
              onChange={(e) => setLimit(e.target.value)}
              disabled={!served}
              aria-invalid={limitInvalid || undefined}
              className="h-8 w-28 rounded-md border border-zinc-700 bg-zinc-900 px-2 font-mono text-xs text-zinc-100"
            />
          </label>
          <label className="flex flex-col gap-1 text-xs text-zinc-300">
            Golden dataset for the judged experiment (optional)
            <select
              value={datasetId}
              onChange={(e) => setDatasetId(e.target.value)}
              disabled={!served}
              className="h-8 min-w-56 rounded-md border border-zinc-700 bg-zinc-900 px-2 text-xs text-zinc-100"
            >
              <option value="">No judged experiment</option>
              {datasets.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name} ({d.item_count} items)
                </option>
              ))}
            </select>
          </label>
          <button
            type="submit"
            disabled={!served || submitting || nothing || limitInvalid}
            className={`inline-flex h-8 items-center rounded-md px-3 text-xs font-medium transition disabled:cursor-not-allowed disabled:opacity-40 ${PRIMARY_BTN_CLASS}`}
          >
            {submitting ? "Queuing…" : "Run evaluation"}
          </button>
        </div>
        {limitInvalid && <p className="text-xs text-red-300">Samples per task must be a whole number from 1 to {MAX_EVAL_SAMPLES}.</p>}
        {nothing && served && <p className="text-xs text-zinc-400">Pick a task or a dataset to evaluate.</p>}
        {submitError && (
          <p role="alert" className="rounded-md border border-red-800/70 bg-red-950/40 px-3 py-2 text-xs text-red-200">
            {submitError}
          </p>
        )}
        {queued && (
          <p role="status" className="text-xs text-emerald-200">
            Evaluation queued against <span className="font-mono">{queued.served?.model ?? MISSING}</span>
            {queued.experiment_id ? ", with a judged experiment." : "."}
          </p>
        )}
      </form>

      <div className="space-y-2">
        <h3 className="text-xs font-semibold text-zinc-200">Latest real result</h3>
        {loading ? (
          <p role="status" className="text-xs text-zinc-400">
            Loading results…
          </p>
        ) : loadError ? (
          <p role="alert" className="text-xs text-red-200">
            {loadError}
          </p>
        ) : (
          <>
            {run && ACTIVE.has(run.status) && (
              <p role="status" className="text-xs text-sky-200">
                Benchmark {run.status}
                {run.progress ? `: ${run.progress.tasks_done} of ${run.progress.tasks_total} tasks` : ""}.
              </p>
            )}
            {run && run.status === "failed" && (
              <p className="rounded-md border border-red-800/70 bg-red-950/40 px-3 py-2 text-xs text-red-200">
                The latest benchmark failed: {run.error ?? MISSING}
              </p>
            )}
            {lastReal && results.length > 0 ? (
              <div
                role="region"
                aria-label={`Benchmark results of v${version.version}`}
                tabIndex={0}
                className="overflow-x-auto rounded-md border border-zinc-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-emerald-400"
              >
                <table className="w-full border-collapse text-left text-xs">
                  <caption className="sr-only">
                    Benchmark of v{version.version} on {lastReal.target_model}, finished{" "}
                    {lastReal.finished_at ? formatTimestamp(lastReal.finished_at) : MISSING}
                  </caption>
                  <thead>
                    <tr className="border-b border-zinc-800 bg-zinc-900/60">
                      <th scope="col" className="px-3 py-2 text-[11px] font-medium uppercase tracking-wider text-zinc-400">Task</th>
                      <th scope="col" className="px-3 py-2 text-[11px] font-medium uppercase tracking-wider text-zinc-400">Metric</th>
                      <th scope="col" className="px-3 py-2 text-right text-[11px] font-medium uppercase tracking-wider text-zinc-400">Score</th>
                      <th scope="col" className="px-3 py-2 text-right text-[11px] font-medium uppercase tracking-wider text-zinc-400">Samples</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-zinc-800/70">
                    {results.map((r) => (
                      <tr key={r.task}>
                        <th scope="row" className="whitespace-nowrap px-3 py-2 text-left font-medium text-zinc-100">
                          {taskLabel(r.task)}
                          {isOwnFixture(lastReal, r.tr) && (
                            <span
                              title={OWN_FIXTURE_LABEL}
                              className="ml-2 inline-flex rounded-sm border border-amber-700/60 bg-amber-950/40 px-1.5 py-0.5 text-[10px] font-medium text-amber-200"
                            >
                              {OWN_FIXTURE_BADGE}
                            </span>
                          )}
                        </th>
                        <td className="px-3 py-2 font-mono text-zinc-300">{r.primary}</td>
                        <td className="px-3 py-2 text-right font-mono tabular-nums text-zinc-100">
                          {formatMetricValue(r.metrics[r.primary])}
                        </td>
                        <td className="px-3 py-2 text-right font-mono tabular-nums text-zinc-300">
                          {r.tr?.sample_count ?? MISSING}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              !(run && ACTIVE.has(run.status)) && (
                <p className="text-xs text-zinc-400">No real benchmark result for this version yet.</p>
              )
            )}
            {lastReal && (
              <p className="text-[11px] text-zinc-400">
                Model called: <span className="font-mono text-zinc-300">{lastReal.target_model}</span> · finished{" "}
                <span className="font-mono">{lastReal.finished_at ? formatTimestamp(lastReal.finished_at) : MISSING}</span>{" "}
                UTC
              </p>
            )}

            <div className="rounded-md border border-zinc-800 px-3 py-2.5">
              <h4 className="text-xs font-semibold text-zinc-200">Judged experiment</h4>
              {experimentId ? (
                <dl className="mt-2 grid grid-cols-2 gap-3 sm:grid-cols-4">
                  <Field label="Status" value={experiment?.status ?? MISSING} />
                  <Field label="Judge" value={judgeProvenanceText(experiment)} />
                  {metrics.length > 0 ? (
                    metrics.slice(0, 2).map(([name, agg]) => (
                      <Field key={name} label={name} value={formatMetricValue(agg.mean)} mono />
                    ))
                  ) : (
                    <Field label="Mean" value={MISSING} mono />
                  )}
                </dl>
              ) : (
                <p className="mt-1 text-xs text-zinc-400">
                  None yet. Pick a golden dataset above to have the local judge score this version.
                </p>
              )}
              {experimentId && (
                <Link
                  href={`/experiments/${encodeURIComponent(experimentId)}`}
                  className="mt-2 inline-flex text-xs text-sky-300 underline underline-offset-2"
                >
                  Open the experiment
                </Link>
              )}
            </div>

            <Link
              href={`/lineage?node=${encodeURIComponent(`model_version:${version.id}`)}&direction=both&depth=3`}
              className="inline-flex text-xs text-sky-300 underline underline-offset-2"
            >
              Lineage of v{version.version}
            </Link>
          </>
        )}
      </div>
    </section>
  );
}
