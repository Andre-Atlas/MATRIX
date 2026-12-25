import Link from "next/link";
import { notFound } from "next/navigation";
import { apiGet, isNotFound } from "@/lib/api";
import {
  byVerdict,
  descriptorLabel,
  driftedText,
  embeddingNote,
  formatNumber,
  formatP,
  formatShare,
  isActive,
  nullRows,
  schemaIssues,
  shortTime,
  sourceDetail,
  sourceHref,
  sourceTitle,
  type DriftQuality,
  type DriftReportDetail,
  type DriftRows,
  type DriftVerdict,
  type PinnedSource,
} from "@/lib/drift";
import { isDotParam } from "@/lib/path-segment";
import { Kpi, Mono, PageHeader, td, th } from "@/components/ui";
import { ExperimentStatusBadge } from "@/components/evals/ui";
import { StatusPoller } from "@/components/evals/status-poller";
import { OutcomeTable, type OutcomeRow } from "@/components/drift/outcome-table";
import { EmbeddingResult } from "@/components/drift/embedding";
import { VerdictBadge } from "@/components/drift/ui";

export const dynamic = "force-dynamic";

const h2 = "mb-2 text-sm font-semibold text-zinc-100";

function verdictText(r: DriftReportDetail): string {
  const s = r.summary;
  if (!s) return "";
  const text: Record<DriftVerdict, string> = {
    drift: `${s.drifted} of the ${s.tested} tested columns changed.`,
    no_drift: `None of the ${s.tested} tested columns changed.`,
    insufficient_data: "There is too little data to say whether anything changed.",
    not_tested: "No column could be tested.",
  };
  return text[s.verdict] ?? "";
}

function SourceCard({ side, source, rows }: { side: string; source: PinnedSource; rows: DriftRows | undefined }) {
  return (
    <div className="min-w-0 rounded-md border border-zinc-800 bg-zinc-900/40 px-3 py-2">
      <dt className="text-[11px] uppercase tracking-wider text-zinc-400">{side}</dt>
      <dd className="mt-0.5">
        <Link href={sourceHref(source)} className="block truncate py-0.5 font-medium text-emerald-300 hover:underline" title={sourceTitle(source)}>
          {sourceTitle(source)}
        </Link>
        <span className="block truncate text-xs text-zinc-300" title={sourceDetail(source)}>
          {sourceDetail(source)}
        </span>
        <span className="block text-xs text-zinc-400">
          {rows ? `${rows.sampled.toLocaleString("en-US")} rows${rows.total > rows.sampled ? `, a sample of ${rows.total.toLocaleString("en-US")}` : ""}` : "Rows: —"}
        </span>
      </dd>
    </div>
  );
}

function Quality({ quality }: { quality: DriftQuality }) {
  const issues = schemaIssues(quality);
  const nulls = nullRows(quality);
  const outliers = Object.entries(quality.outliers ?? {}).filter(([, o]) => o.reference > 0 || o.current > 0);
  return (
    <section aria-labelledby="quality-h" className="space-y-4">
      <h2 id="quality-h" className="text-sm font-semibold text-zinc-100">
        Data quality
      </h2>
      <div>
        <h3 className="mb-1 text-xs font-medium text-zinc-300">Columns and types</h3>
        {issues.length === 0 ? (
          <p className="text-xs text-zinc-400">Both sides have the same columns with the same types.</p>
        ) : (
          <ul aria-label="Columns and types that changed" className="list-disc space-y-0.5 pl-5 text-xs text-zinc-200 marker:text-amber-300">
            {issues.map((i) => (
              <li key={i} className="wrap-break-word">
                {i}
              </li>
            ))}
          </ul>
        )}
      </div>
      <div className="grid items-start gap-4 xl:grid-cols-2">
        <div>
          <h3 id="nulls-h" className="mb-1 text-xs font-medium text-zinc-300">
            Missing values
          </h3>
          {nulls.length === 0 ? (
            <p className="text-xs text-zinc-400">No column has missing values.</p>
          ) : (
            <div className="overflow-x-auto rounded-md border border-zinc-800">
              <table aria-labelledby="nulls-h" className="w-full">
                <thead className="border-b border-zinc-800 bg-zinc-900/60">
                  <tr>
                    <th className={th}>Column</th>
                    <th className={`${th} text-right`}>Reference</th>
                    <th className={`${th} text-right`}>Current</th>
                    <th className={`${th} text-right`}>p-value</th>
                    <th className={th}>Verdict</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-zinc-800/70">
                  {nulls.map((r) => (
                    <tr key={r.name}>
                      <th scope="row" className={`${td} max-w-60 truncate text-left font-normal text-zinc-100`} title={r.name}>
                        {r.name}
                      </th>
                      <td className={`${td} text-right`}>
                        <Mono>{formatShare(r.reference, 1)}</Mono>
                      </td>
                      <td className={`${td} text-right`}>
                        <Mono>{formatShare(r.current, 1)}</Mono>
                      </td>
                      <td className={`${td} text-right`}>
                        <Mono>{formatP(r.p_adjusted ?? r.p_value)}</Mono>
                      </td>
                      <td className={td}>
                        <VerdictBadge verdict={r.verdict} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
        <div>
          <h3 id="outliers-h" className="mb-1 text-xs font-medium text-zinc-300">
            Outliers
          </h3>
          {outliers.length === 0 ? (
            <p className="text-xs text-zinc-400">No outlier found in the columns with enough numbers.</p>
          ) : (
            <div className="overflow-x-auto rounded-md border border-zinc-800">
              <table aria-labelledby="outliers-h" className="w-full">
                <thead className="border-b border-zinc-800 bg-zinc-900/60">
                  <tr>
                    <th className={th}>Column</th>
                    <th className={`${th} text-right`}>Reference</th>
                    <th className={`${th} text-right`}>Current</th>
                    <th className={`${th} text-right`}>Expected range</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-zinc-800/70">
                  {outliers.map(([name, o]) => (
                    <tr key={name}>
                      <th scope="row" className={`${td} max-w-60 truncate text-left font-normal text-zinc-100`} title={name}>
                        {name}
                      </th>
                      <td className={`${td} text-right`}>
                        <Mono>{formatShare(o.reference, 1)}</Mono>
                      </td>
                      <td className={`${td} text-right`}>
                        <Mono>{formatShare(o.current, 1)}</Mono>
                      </td>
                      <td className={`${td} text-right`}>
                        <Mono className="text-xs">
                          {formatNumber(o.lower)} to {formatNumber(o.upper)}
                        </Mono>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}

export default async function DriftReportPage({ params }: { params: Promise<{ reportId: string }> }) {
  const { reportId } = await params;
  if (isDotParam(reportId)) notFound();
  let r: DriftReportDetail;
  try {
    r = await apiGet<DriftReportDetail>(`/api/v1/drift/reports/${encodeURIComponent(decodeURIComponent(reportId))}`);
  } catch (e) {
    if (isNotFound(e)) notFound();
    throw e;
  }
  const s = r.summary;
  const columns: OutcomeRow[] = byVerdict(r.columns ?? []).map((c) => ({ ...c, id: c.name, label: c.name, sub: c.kind, histogram: c.kind === "text" ? undefined : c.histogram }));
  const texts = Object.entries(r.text ?? {});
  const meaning = embeddingNote(s?.embedding);

  return (
    <div>
      <nav aria-label="Breadcrumb" className="mb-1 text-xs text-zinc-400">
        <Link href="/drift" className="hover:text-zinc-200">
          Drift
        </Link>{" "}
        / <span className="text-zinc-300">{r.name}</span>
      </nav>
      <PageHeader
        title={r.name}
        subtitle={
          <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <ExperimentStatusBadge status={r.status} />
            <Mono className="text-xs">{shortTime(r.created_at)} UTC</Mono>
            {r.monitor_id && (
              <Link href={`/drift/monitors/${encodeURIComponent(r.monitor_id)}`} className="py-1 text-xs text-emerald-300 hover:underline">
                Run of a monitor
              </Link>
            )}
          </span>
        }
        actions={isActive(r.status) ? <StatusPoller /> : undefined}
      />

      {r.status === "failed" && (
        <p role="alert" className="mb-4 rounded-md border border-red-800/70 bg-red-950/40 px-3 py-2 text-red-200">
          The report failed: {r.error ?? "the server gave no reason"}
        </p>
      )}
      {isActive(r.status) && <p className="mb-4 text-zinc-300">{r.status === "queued" ? "Waiting for the worker." : "The worker is comparing the two sources."} This page updates by itself.{r.error && ` The last attempt failed (${r.error}) and will be tried again.`}</p>}

      {s && (
        <section aria-labelledby="result-h" className="mb-6 space-y-3">
          <h2 id="result-h" className="sr-only">
            Result
          </h2>
          <p className="flex flex-wrap items-center gap-2 text-sm font-medium text-zinc-50">
            <VerdictBadge verdict={s.verdict} />
            <span>{verdictText(r)}</span>
          </p>
          <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
            <Kpi label="Drifted columns" value={formatShare(s.share)} sub={`${driftedText(s)} tested`} />
            <Kpi label="Insufficient data" value={s.insufficient_data ?? "—"} sub="columns" />
            <Kpi label="Not tested" value={s.not_tested ?? "—"} sub="columns" />
            <Kpi label="Quality issues" value={s.quality_issues ?? "—"} sub="columns, types, missing values" />
          </div>
        </section>
      )}

      <dl className="mb-6 grid gap-2 md:grid-cols-2">
        <SourceCard side="Reference" source={r.config.reference} rows={s?.rows?.reference} />
        <SourceCard side="Current" source={r.config.current} rows={s?.rows?.current} />
      </dl>

      {(r.warnings?.length ?? 0) > 0 && (
        <ul aria-label="Warnings" className="mb-6 space-y-0.5 rounded-md border border-amber-800/60 bg-amber-950/30 px-3 py-2 text-xs text-amber-100">
          {r.warnings!.map((w) => (
            <li key={w}>{w}</li>
          ))}
        </ul>
      )}

      {columns.length > 0 && (
        <section aria-labelledby="columns-h" className="mb-6">
          <h2 id="columns-h" className={h2}>
            Columns
          </h2>
          <OutcomeTable label="Columns" what="Column" rows={columns} filter />
          <p className="mt-2 max-w-3xl text-xs text-zinc-400">
            A test with a limit finds drift when the statistic is above it. The others find drift when the p-value, adjusted for the number of tests in the report, is below {formatNumber(r.config.alpha ?? 0.05)}. Reference and
            current show the mean of a number and the number of categories.
          </p>
        </section>
      )}

      {texts.map(([name, { descriptors, embedding }], i) => (
        <section key={name} aria-labelledby={`text-${i}`} className="mb-6">
          <h2 id={`text-${i}`} className={h2}>
            Text of {name}
          </h2>
          <OutcomeTable
            label={`Text of ${name}`}
            what="Descriptor"
            rows={byVerdict(Object.entries(descriptors).map(([id, d]) => ({ ...d, id, label: descriptorLabel(id), sub: d.pattern, ratio: id === "oov" })))}
          />
          {embedding && <EmbeddingResult name={name} result={embedding} />}
        </section>
      ))}

      {meaning && <p className="mb-6 text-xs text-zinc-300">{meaning}</p>}

      {r.quality && <Quality quality={r.quality} />}
    </div>
  );
}
