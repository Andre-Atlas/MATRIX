import Link from "next/link";
import { notFound } from "next/navigation";
import { isDotParam } from "@/lib/path-segment";
import { apiGet, isNotFound } from "@/lib/api";
import { calibrationJudge, divergentCases, fixed, METRIC_LABEL, metricRows, short } from "@/lib/calibration";
import { formatTimestamp } from "@/lib/format";
import { CALIBRATION_METRICS, type CalibrationMetric, type JudgeCalibration } from "@/lib/types";
import { Mono, NotEvaluatedBadge, PageHeader, Segmented, td, th } from "@/components/ui";
import { ExperimentStatusBadge, JudgeBadge } from "@/components/evals/ui";
import { StatusPoller } from "@/components/evals/status-poller";
import { AGREEMENT_HEADERS, AgreementCells, Dash, DraftSetBadge, Value } from "@/components/evals/calibration";

export const dynamic = "force-dynamic";

const DIVERGENT_LIMIT = 25;

function Fact({ term, children }: { term: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-[11px] uppercase tracking-wider text-zinc-400">{term}</dt>
      <dd className="mt-0.5 truncate text-zinc-200">{children}</dd>
    </div>
  );
}

function Hash({ value }: { value: string | null }) {
  if (!value) return <Dash />;
  return (
    <span title={value} aria-label={value}>
      <Mono className="text-xs">{short(value, 12)}…</Mono>
    </span>
  );
}

export default async function CalibrationPage({
  params,
  searchParams,
}: {
  params: Promise<{ calibrationId: string }>;
  searchParams: Promise<{ metric?: string }>;
}) {
  const { calibrationId } = await params;
  if (isDotParam(calibrationId)) notFound(); // `.`/`..` would call another API path (Z1 do ciclo 5)
  const sp = await searchParams;
  let cal: JudgeCalibration;
  try {
    cal = await apiGet<JudgeCalibration>(`/api/v1/judge/calibrations/${encodeURIComponent(calibrationId)}`);
  } catch (e) {
    if (isNotFound(e)) notFound();
    throw e;
  }
  const judge = calibrationJudge(cal);
  const rows = metricRows(cal);
  const metric = (CALIBRATION_METRICS as readonly string[]).includes(sp.metric ?? "") && cal.metrics.includes(sp.metric as CalibrationMetric)
    ? (sp.metric as CalibrationMetric)
    : undefined;
  const divergent = divergentCases(cal.cases, DIVERGENT_LIMIT, metric);
  const meta = cal.summary?._meta;
  const base = `/judge/${encodeURIComponent(cal.id)}`;
  const active = cal.status === "queued" || cal.status === "running";

  return (
    <div>
      <nav aria-label="Breadcrumb" className="mb-2 text-xs text-zinc-400">
        <Link href="/judge" className="hover:text-zinc-100">
          Judge calibration
        </Link>{" "}
        / <span className="text-zinc-300">{cal.name}</span>
      </nav>
      <PageHeader
        title={cal.name}
        subtitle={
          <span className="inline-flex flex-wrap items-center gap-2">
            <ExperimentStatusBadge status={cal.status} />
            <JudgeBadge provenance={judge} />
            {cal.set.draft && <DraftSetBadge />}
          </span>
        }
        actions={active ? <StatusPoller /> : undefined}
      />

      {cal.set.draft && (
        <p className="mb-4 rounded-md border border-amber-800/60 bg-amber-950/30 px-3 py-2 text-amber-100">
          The labels of this set version are a draft, not reviewed by a person. These numbers measure the mechanism, not how far the judge agrees with a human.
        </p>
      )}
      {cal.status === "failed" && cal.error && (
        <p role="alert" className="mb-4 rounded-md border border-red-800/70 bg-red-950/40 px-3 py-2 text-red-200">
          {cal.error}
        </p>
      )}

      <section aria-labelledby="prov-h" className="mb-6">
        <h2 id="prov-h" className="mb-2 text-sm font-semibold text-zinc-100">
          Provenance
        </h2>
        <dl className="grid grid-cols-2 gap-x-6 gap-y-3 rounded-md border border-zinc-800 bg-zinc-900/30 p-3 sm:grid-cols-4">
          <Fact term="Golden dataset">
            <Link href={`/datasets/${encodeURIComponent(cal.set.dataset_id)}`} className="text-emerald-300 hover:underline">
              Open the labeled cases
            </Link>
          </Fact>
          <Fact term="Set version (commit)">
            <Hash value={cal.set.commit_id} />
          </Fact>
          <Fact term="Set content hash">
            <Hash value={cal.set.tree_hash} />
          </Fact>
          <Fact term="Judge model">{cal.judge_model ? <Mono className="text-xs">{cal.judge_model}</Mono> : <Dash />}</Fact>
          <Fact term="Judge prompt hash">
            <Hash value={cal.prompt_hash} />
          </Fact>
          <Fact term="Simulated">
            {cal.simulated === null ? <Dash /> : cal.simulated ? "yes, in at least one metric (see per metric below)" : "no"}
          </Fact>
          <Fact term="Embedder">{meta?.embedder ? <Mono className="text-xs">{meta.embedder}</Mono> : <Dash />}</Fact>
          <Fact term="Labeled cases">
            <Mono>{cal.set.case_count}</Mono>
          </Fact>
          <Fact term="Finished (UTC)">{cal.finished_at ? <Mono className="text-xs">{formatTimestamp(cal.finished_at)}</Mono> : <Dash />}</Fact>
        </dl>
      </section>

      <section aria-labelledby="agree-h" className="mb-6">
        <h2 id="agree-h" className="mb-2 text-sm font-semibold text-zinc-100">
          Agreement per metric
        </h2>
        <div className="overflow-x-auto rounded-md border border-zinc-800">
          <table className="w-full min-w-[820px]">
            <thead className="border-b border-zinc-800 bg-zinc-900/60">
              <tr>
                <th className={th}>Metric</th>
                <th className={th} title="Real model or simulated, for this metric">
                  Judged
                </th>
                {AGREEMENT_HEADERS.map((h) => (
                  <th key={h.key} className={`${th} text-right`} title={h.title}>
                    {h.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-800/70">
              {rows.map((r) => (
                <tr key={r.metric}>
                  <th scope="row" className={`${td} text-left font-medium text-zinc-100`}>
                    {r.label}
                  </th>
                  <td className={td}>{r.judge ? <JudgeBadge provenance={r.judge} /> : <Dash />}</td>
                  <AgreementCells a={r.agreement} td={td} />
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section aria-labelledby="div-h">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <h2 id="div-h" className="text-sm font-semibold text-zinc-100">
            Where judge and human disagree
          </h2>
          <Segmented
            label="Filter disagreements by metric"
            options={[
              { href: base, label: "all", active: !metric },
              ...cal.metrics.map((m) => ({ href: `${base}?metric=${m}`, label: m, active: metric === m })),
            ]}
          />
        </div>
        {divergent.length === 0 ? (
          <p className="rounded-md border border-dashed border-zinc-800 px-4 py-5 text-center text-zinc-400">
            {cal.status === "done" ? "Judge and human agree on every scored case." : "No cases yet."}
          </p>
        ) : (
          <div className="overflow-x-auto rounded-md border border-zinc-800">
            <table className="w-full min-w-[900px]">
              <caption className="sr-only">Largest disagreements first, then the cases the judge could not score</caption>
              <thead className="border-b border-zinc-800 bg-zinc-900/60">
                <tr>
                  <th className={th}>Case</th>
                  <th className={th}>Metric</th>
                  <th className={`${th} text-right`}>Human</th>
                  <th className={`${th} text-right`}>Judge</th>
                  <th className={`${th} text-right`}>Difference</th>
                  <th className={th}>Judge reason</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-800/70">
                {divergent.map((c) => (
                  <tr key={`${c.item_key}-${c.metric}`}>
                    <td className={`${td} font-mono text-xs text-zinc-300`}>{c.item_key}</td>
                    <td className={`${td} text-xs text-zinc-300`}>{METRIC_LABEL[c.metric] ?? c.metric}</td>
                    <td className={`${td} text-right`}>
                      <Mono>{fixed(c.human)}</Mono>
                    </td>
                    <td className={`${td} text-right`}>
                      {c.judge !== null ? (
                        <Mono>{fixed(c.judge)}</Mono>
                      ) : c.not_evaluated ? (
                        <NotEvaluatedBadge />
                      ) : (
                        <span className="text-xs text-red-300">error</span>
                      )}
                    </td>
                    <td className={`${td} text-right`}>
                      <Value text={fixed(c.abs_error ?? (c.judge === null ? null : Math.abs(c.judge - c.human)))} />
                    </td>
                    <td className="max-w-md px-3 py-1.5 align-middle text-xs text-zinc-400">
                      <span className="line-clamp-2 whitespace-normal">{c.reason || <Dash />}</span>
                      {c.judge_text ? (
                        <span className="mt-0.5 line-clamp-2 whitespace-normal italic text-zinc-400">
                          <span className="not-italic text-zinc-400">Judge&apos;s text (model output): </span>
                          {c.judge_text}
                        </span>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
