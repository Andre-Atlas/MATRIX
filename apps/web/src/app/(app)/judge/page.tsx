import Link from "next/link";
import { apiGet } from "@/lib/api";
import { calibrationJudge, latestByJudge, METRIC_LABEL, short } from "@/lib/calibration";
import { formatTimestamp } from "@/lib/format";
import { CALIBRATION_METRICS, type Dataset, type JudgeCalibration, type ListResponse } from "@/lib/types";
import { EmptyState, FilterNotice, Mono, PageHeader, td, th } from "@/components/ui";
import { ExperimentStatusBadge, JudgeBadge } from "@/components/evals/ui";
import { StatusPoller } from "@/components/evals/status-poller";
import { AGREEMENT_HEADERS, AgreementCells, ComparisonJudgeLink, DraftSetBadge } from "@/components/evals/calibration";
import { CalibrationForm } from "@/components/evals/calibration-form";

export const dynamic = "force-dynamic";

const STARTER_NAME = "judge-calibration-starter";

export default async function JudgeCalibrationPage({ searchParams }: { searchParams?: Promise<{ model?: string }> } = {}) {
  const model = (await searchParams)?.model?.trim() || null;
  const [data, datasets] = await Promise.all([
    apiGet<{ items: JudgeCalibration[] }>("/api/v1/judge/calibrations", { limit: 100 }),
    apiGet<ListResponse<Dataset>>("/api/v1/datasets"),
  ]);
  const dsName = new Map(datasets.items.map((d) => [d.id, d.name]));
  const starterId =
    datasets.items.find((d) => d.name === STARTER_NAME)?.id ?? data.items.find((c) => c.name.startsWith(STARTER_NAME))?.set.dataset_id ?? null;
  const shown = model ? data.items.filter((c) => c.judge_model === model) : data.items;
  const comparison = latestByJudge(shown);
  const active = data.items.some((c) => c.status === "queued" || c.status === "running");

  return (
    <div>
      <PageHeader
        title="Judge calibration"
        subtitle="How far the LLM judge agrees with human labels, per metric and per judge model"
        actions={active ? <StatusPoller /> : undefined}
      />
      <CalibrationForm datasets={datasets.items} starterId={starterId} />

      {model && (
        <FilterNotice clearHref="/judge" clearLabel="Show every judge">
          Calibrations of the judge <Mono className="text-zinc-100">{model}</Mono>
        </FilterNotice>
      )}
      {shown.length === 0 ? (
        <EmptyState title={model ? "This judge has not been calibrated yet" : "No calibrations yet"}>
          Create the starter set, or label a dataset with <code className="font-mono">metadata.calibration</code>, commit it and calibrate.
        </EmptyState>
      ) : (
        <>
          <section aria-labelledby="by-model-h" className="mb-8">
            <h2 id="by-model-h" className="mb-1 text-sm font-semibold text-zinc-100">
              Agreement by judge model
            </h2>
            <p className="mb-2 text-zinc-400">
              Latest finished calibration of each judge on each set version, per metric. Each row says whether that metric was judged for real or simulated
              (heuristic judge, or a model with the lexical embedder). Higher Spearman and κ, lower MAE is better.
            </p>
            {comparison.length === 0 ? (
              <p className="rounded-md border border-dashed border-zinc-800 px-4 py-5 text-center text-zinc-400">No finished calibration yet.</p>
            ) : (
              <div className="overflow-x-auto rounded-md border border-zinc-800">
                <table className="w-full min-w-[980px]">
                  <thead className="border-b border-zinc-800 bg-zinc-900/60">
                    <tr>
                      <th className={th}>Metric</th>
                      <th className={th}>Judge</th>
                      <th className={th}>Set</th>
                      {AGREEMENT_HEADERS.map((h) => (
                        <th key={h.key} className={`${th} text-right`} title={h.title}>
                          {h.label}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-zinc-800/70">
                    {CALIBRATION_METRICS.flatMap((metric) =>
                      comparison
                        .filter((row) => row.metric === metric)
                        .map((row, i) => (
                          <tr key={`${metric}-${row.key}`}>
                            <th scope="row" className={`${td} text-left font-medium text-zinc-100`}>
                              {i === 0 ? METRIC_LABEL[metric] : <span className="sr-only">{METRIC_LABEL[metric]}</span>}
                            </th>
                            <td className={td}>
                              <ComparisonJudgeLink calibration={row.calibration} judge={row.judge} />
                            </td>
                            <td className={`${td} text-xs`}>
                              <span className="inline-flex items-center gap-1.5">
                                <Mono className="text-zinc-400">{short(row.calibration.set.commit_id)}</Mono>
                                {row.calibration.set.draft && <DraftSetBadge />}
                              </span>
                            </td>
                            <AgreementCells a={row.agreement} td={td} />
                          </tr>
                        )),
                    )}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section aria-labelledby="runs-h">
            <h2 id="runs-h" className="mb-2 text-sm font-semibold text-zinc-100">
              Calibrations
            </h2>
            <div className="overflow-x-auto rounded-md border border-zinc-800">
              <table className="w-full min-w-[900px]">
                <thead className="border-b border-zinc-800 bg-zinc-900/60">
                  <tr>
                    <th className={th}>Name</th>
                    <th className={th}>Status</th>
                    <th className={th}>Judge</th>
                    <th className={th}>Set</th>
                    <th className={`${th} text-right`}>Cases</th>
                    <th className={th}>Created (UTC)</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-zinc-800/70">
                  {shown.map((c) => (
                    <tr key={c.id} className="hover:bg-zinc-900/70">
                      <td className={td}>
                        <Link href={`/judge/${encodeURIComponent(c.id)}`} className="font-medium text-emerald-300 hover:underline">
                          {c.name}
                        </Link>
                      </td>
                      <td className={td}>
                        <ExperimentStatusBadge status={c.status} />
                      </td>
                      <td className={td}>
                        {calibrationJudge(c) ? (
                          <JudgeBadge provenance={calibrationJudge(c)} />
                        ) : (
                          <span className="text-xs text-zinc-400">{c.judge_requested ? `${c.judge_requested.provider}${c.judge_requested.name ? `/${c.judge_requested.name}` : ""}` : "server default"}</span>
                        )}
                      </td>
                      <td className={`${td} text-xs`}>
                        <span className="inline-flex items-center gap-1.5">
                          <Link href={`/datasets/${encodeURIComponent(c.set.dataset_id)}`} className="text-zinc-300 hover:text-emerald-300 hover:underline">
                            {dsName.get(c.set.dataset_id) ?? <Mono className="text-zinc-400">{short(c.set.dataset_id, 12)}</Mono>}
                          </Link>
                          {c.set.draft && <DraftSetBadge />}
                        </span>
                      </td>
                      <td className={`${td} text-right`}>
                        <Mono>{c.set.case_count}</Mono>
                      </td>
                      <td className={td}>
                        <Mono className="text-xs text-zinc-400">{formatTimestamp(c.created_at)}</Mono>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </div>
  );
}
