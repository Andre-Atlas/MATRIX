"use client";

// L1 (Ciclo 9, AND-115): task × metric × version for one registered model, and the difference between a
// baseline (the base model, or an older version) and a candidate (a fine-tune). Numbers come only from real
// benchmark runs; the labelled simulation never fills a cell, and a missing number shows "—".

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { InlineErrorAlert } from "@/components/ui";
import {
  buildColumns,
  buildRows,
  defaultComparison,
  formatDelta,
  formatMetricValue,
  MISSING,
  OWN_FIXTURE_BADGE,
  OWN_FIXTURE_LABEL,
  scoreDelta,
  taskLabel,
  type LeaderboardColumn,
} from "@/lib/leaderboard";
import { getAliasStyle } from "@/lib/mlops-tokens";
import { explain, proxy } from "@/lib/proxy-client";
import type { BenchmarkRun, RegisteredModelDetail } from "@/lib/types";

/** Versions whose runs are fetched (newest first); older ones stay out of the table. */
const MAX_VERSIONS = 12;

type RunList = { runs?: BenchmarkRun[]; items?: BenchmarkRun[] };

function listOf(data: RunList | null): BenchmarkRun[] {
  return data?.runs ?? data?.items ?? [];
}

export interface LeaderboardTabProps {
  model: RegisteredModelDetail;
}

export function LeaderboardTab({ model }: LeaderboardTabProps) {
  const [columns, setColumns] = useState<LeaderboardColumn[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [baseline, setBaseline] = useState<string | null>(null);
  const [candidate, setCandidate] = useState<string | null>(null);
  const [primaryOnly, setPrimaryOnly] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const versions = [...(model.versions ?? [])].sort((a, b) => b.version - a.version).slice(0, MAX_VERSIONS);
      const shown: RegisteredModelDetail = { ...model, versions };
      const [projectRuns, ...perVersion] = await Promise.all([
        proxy<RunList>("GET", "benchmarks/runs?status=completed&limit=200").then(listOf),
        ...versions.map((v) =>
          proxy<RunList>("GET", `benchmarks/runs?model_version_id=${encodeURIComponent(v.id)}&limit=20`).then(listOf),
        ),
      ]);
      const byVersion: Record<string, BenchmarkRun[]> = {};
      versions.forEach((v, i) => {
        byVersion[v.id] = perVersion[i] ?? [];
      });
      const cols = buildColumns(shown, byVersion, projectRuns);
      // Per-task metrics live in the run's detail; the list only has the primary scores.
      const detailed = await Promise.all(
        cols.map(async (c) => {
          if (!c.run) return c;
          try {
            const run = await proxy<BenchmarkRun>("GET", `benchmarks/runs/${encodeURIComponent(c.run.id)}`);
            return { ...c, run: run ?? c.run };
          } catch {
            return c; // the summary still gives the primary scores
          }
        }),
      );
      setColumns(detailed);
      const pair = defaultComparison(detailed);
      setBaseline(pair.baseline);
      setCandidate(pair.candidate);
    } catch (err) {
      setError(explain(err));
      setColumns([]);
    } finally {
      setLoading(false);
    }
  }, [model]);

  useEffect(() => {
    void load();
  }, [load]);

  const rows = useMemo(() => {
    const all = buildRows(columns);
    return primaryOnly ? all.filter((r) => r.primary) : all;
  }, [columns, primaryOnly]);

  const withRuns = columns.filter((c) => c.run);
  const baseCol = columns.find((c) => c.kind === "base");
  const baselineCol = columns.find((c) => c.key === baseline) ?? null;
  const candidateCol = columns.find((c) => c.key === candidate) ?? null;
  const anyOwnFixture = rows.some((r) => r.ownFixture);

  const colName = (c: LeaderboardColumn) =>
    c.kind === "base" ? `Base${c.model ? ` (${c.model})` : ""}` : `${c.label}${c.aliases.length ? ` @${c.aliases.join(" @")}` : ""}`;

  if (loading) {
    return (
      <p role="status" className="py-6 text-xs text-zinc-400">
        Loading benchmark results…
      </p>
    );
  }

  if (error) {
    return <InlineErrorAlert title="Leaderboard unavailable" message={error} onRetry={() => void load()} />;
  }

  return (
    <div className="space-y-4">
      <div className="space-y-1">
        <h2 className="text-sm font-semibold text-zinc-100">Leaderboard: base × fine-tune</h2>
        <p className="max-w-3xl text-xs text-zinc-400">
          Latest real benchmark of each version of <span className="font-mono text-zinc-200">{model.name}</span>, per
          task and metric. Simulated numbers are never shown; a cell without a real number reads {MISSING}.
        </p>
      </div>

      {withRuns.length === 0 ? (
        <div className="rounded-md border border-dashed border-zinc-800 px-6 py-8 text-center">
          <p className="text-sm font-medium text-zinc-200">No real benchmark results yet</p>
          <p className="mx-auto mt-1 max-w-lg text-xs text-zinc-400">
            Serve a version on the local Ollama and run its evaluation from Versions &amp; Promotion. For the base
            model, launch a benchmark on {baseCol?.model ? <span className="font-mono">{baseCol.model}</span> : "it"}{" "}
            from <Link href="/benchmarks" className="text-sky-300 underline underline-offset-2">Benchmarks</Link>.
          </p>
        </div>
      ) : (
        <>
          <fieldset className="flex flex-wrap items-end gap-3 rounded-md border border-zinc-800 bg-zinc-950/60 px-3 py-2.5">
            <legend className="px-1 text-[11px] font-medium uppercase tracking-wider text-zinc-400">Compare</legend>
            <label className="flex flex-col gap-1 text-xs text-zinc-300">
              Baseline
              <select
                value={baseline ?? ""}
                onChange={(e) => setBaseline(e.target.value || null)}
                className="h-8 rounded-md border border-zinc-700 bg-zinc-900 px-2 text-xs text-zinc-100"
              >
                {withRuns.map((c) => (
                  <option key={c.key} value={c.key}>
                    {colName(c)}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1 text-xs text-zinc-300">
              Candidate
              <select
                value={candidate ?? ""}
                onChange={(e) => setCandidate(e.target.value || null)}
                className="h-8 rounded-md border border-zinc-700 bg-zinc-900 px-2 text-xs text-zinc-100"
              >
                <option value="">None</option>
                {withRuns.map((c) => (
                  <option key={c.key} value={c.key}>
                    {colName(c)}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex h-8 items-center gap-2 text-xs text-zinc-300">
              <input
                type="checkbox"
                checked={!primaryOnly}
                onChange={(e) => setPrimaryOnly(!e.target.checked)}
                className="h-4 w-4 rounded-sm border-zinc-700 bg-zinc-900"
              />
              Show every metric
            </label>
          </fieldset>

          {!baseCol?.run && (
            <p className="text-xs text-zinc-400">
              The base model{baseCol?.model ? <> (<span className="font-mono">{baseCol.model}</span>)</> : null} has no
              real benchmark yet: its column reads {MISSING}. Launch one from{" "}
              <Link href="/benchmarks" className="text-sky-300 underline underline-offset-2">Benchmarks</Link> to compare
              the fine-tune with it.
            </p>
          )}

          <div
            role="region"
            aria-label="Leaderboard table"
            tabIndex={0}
            className="overflow-x-auto rounded-md border border-zinc-800 bg-zinc-950/60 focus-visible:outline focus-visible:outline-2 focus-visible:outline-emerald-400"
          >
            <table className="w-full border-collapse text-left text-xs">
              <caption className="sr-only">
                Benchmark results of {model.name} by task and metric, one column per version
                {baselineCol && candidateCol ? `, with the difference ${candidateCol.label} minus ${baselineCol.label}` : ""}
              </caption>
              <thead>
                <tr className="border-b border-zinc-800 bg-zinc-900/60">
                  <th scope="col" className="whitespace-nowrap px-3 py-2 text-[11px] font-medium uppercase tracking-wider text-zinc-400">
                    Task
                  </th>
                  <th scope="col" className="whitespace-nowrap px-3 py-2 text-[11px] font-medium uppercase tracking-wider text-zinc-400">
                    Metric
                  </th>
                  {columns.map((c) => (
                    <th key={c.key} scope="col" className="whitespace-nowrap px-3 py-2 text-right align-bottom">
                      <span className="block text-[11px] font-medium uppercase tracking-wider text-zinc-300">{c.label}</span>
                      {c.aliases.map((a) => (
                        <span key={a} className={`ml-1 inline-flex px-1.5 font-mono text-[10px] normal-case ${getAliasStyle(a)}`}>
                          @{a}
                        </span>
                      ))}
                      <span className="block font-mono text-[10px] font-normal normal-case text-zinc-400">
                        {c.model ?? MISSING}
                      </span>
                    </th>
                  ))}
                  <th scope="col" className="whitespace-nowrap px-3 py-2 text-right text-[11px] font-medium uppercase tracking-wider text-zinc-300">
                    {baselineCol && candidateCol ? `Δ ${candidateCol.label} − ${baselineCol.label}` : "Δ"}
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-800/70">
                {rows.length === 0 ? (
                  <tr>
                    <td colSpan={columns.length + 3} className="px-3 py-4 text-center text-zinc-400">
                      The runs finished without real task results.
                    </td>
                  </tr>
                ) : (
                  rows.map((row) => {
                    const d =
                      baselineCol && candidateCol
                        ? scoreDelta(row.values[baselineCol.key], row.values[candidateCol.key])
                        : null;
                    const tone =
                      d === null || Math.round(d * 1000) === 0
                        ? "text-zinc-300"
                        : d > 0
                          ? "text-emerald-300"
                          : "text-red-300";
                    return (
                      <tr key={row.key} className="hover:bg-zinc-900/40">
                        <th scope="row" className="whitespace-nowrap px-3 py-2 text-left align-middle font-medium text-zinc-100">
                          {taskLabel(row.task)}
                          {row.ownFixture && (
                            <span
                              title={OWN_FIXTURE_LABEL}
                              className="ml-2 inline-flex items-center rounded-sm border border-amber-700/60 bg-amber-950/40 px-1.5 py-0.5 text-[10px] font-medium text-amber-200"
                            >
                              {OWN_FIXTURE_BADGE}
                            </span>
                          )}
                        </th>
                        <td className="whitespace-nowrap px-3 py-2 align-middle font-mono text-zinc-300">
                          {row.metric}
                          {row.primary && <span className="ml-1 text-[10px] text-zinc-400">(primary)</span>}
                        </td>
                        {columns.map((c) => (
                          <td key={c.key} className="whitespace-nowrap px-3 py-2 text-right align-middle font-mono tabular-nums text-zinc-100">
                            {formatMetricValue(row.values[c.key])}
                          </td>
                        ))}
                        <td className={`whitespace-nowrap px-3 py-2 text-right align-middle font-mono font-semibold tabular-nums ${tone}`}>
                          {formatDelta(d)}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>

          <div className="space-y-1 text-[11px] text-zinc-400">
            {anyOwnFixture && (
              <p>
                <span className="font-medium text-amber-200">{OWN_FIXTURE_BADGE}:</span> {OWN_FIXTURE_LABEL}. These small
                fixtures prove the path and compare versions with each other; they do not rank the models against public
                leaderboards.
              </p>
            )}
            <p>Higher is better for every metric shown. Δ is the candidate minus the baseline.</p>
          </div>

          <nav aria-label="Lineage of the compared versions" className="flex flex-wrap gap-2">
            {columns
              .filter((c) => c.kind === "version" && c.versionId && c.run)
              .map((c) => (
                <Link
                  key={c.key}
                  href={`/lineage?node=${encodeURIComponent(`model_version:${c.versionId}`)}&direction=both&depth=3`}
                  className="inline-flex h-7 items-center rounded-sm border border-sky-800/60 bg-sky-950/30 px-2 font-mono text-[11px] text-sky-300 transition hover:bg-sky-950/60"
                >
                  Lineage of {c.label}
                </Link>
              ))}
          </nav>
        </>
      )}
    </div>
  );
}
