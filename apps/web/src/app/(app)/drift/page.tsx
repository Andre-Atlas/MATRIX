import Link from "next/link";
import { apiGet } from "@/lib/api";
import { driftedText, formatShare, isActive, shortTime, sourceDetail, sourceTitle, timelines, type DriftReportList, type PinnedSource } from "@/lib/drift";
import { EmptyState, Mono, PageHeader, td, th } from "@/components/ui";
import { ExperimentStatusBadge } from "@/components/evals/ui";
import { StatusPoller } from "@/components/evals/status-poller";
import { NewReportLink } from "@/components/drift/new-report-link";
import { DriftTimeline } from "@/components/drift/timeline";
import { VerdictBadge } from "@/components/drift/ui";

export const dynamic = "force-dynamic";

const PAGE_SIZE = 50;

function Source({ source }: { source: PinnedSource }) {
  return (
    <>
      <span className="block max-w-64 truncate text-zinc-200" title={sourceTitle(source)}>
        {sourceTitle(source)}
      </span>
      <span className="block max-w-64 truncate text-[11px] text-zinc-400" title={sourceDetail(source)}>
        {sourceDetail(source)}
      </span>
    </>
  );
}

export default async function DriftPage({ searchParams }: { searchParams: Promise<{ page?: string }> }) {
  const { page: raw } = await searchParams;
  const page = Math.min(2000, Math.max(1, Math.trunc(Number(raw)) || 1));
  const data = await apiGet<DriftReportList>("/api/v1/drift/reports", { limit: PAGE_SIZE, offset: (page - 1) * PAGE_SIZE });
  const lines = timelines(data.items);
  const pages = Math.max(1, Math.ceil(data.total / PAGE_SIZE));

  return (
    <div>
      <PageHeader
        title="Drift"
        subtitle="What changed between two sources, column by column: tables, texts, traces and data quality"
        actions={
          <div className="flex items-center gap-3">
            {data.items.some((r) => isActive(r.status)) && <StatusPoller />}
            <NewReportLink />
          </div>
        }
      />
      {data.items.length === 0 ? (
        <EmptyState title={page > 1 ? "No reports on this page" : "No drift reports yet"}>
          {page > 1 ? (
            <Link href="/drift" className="text-emerald-300 hover:underline">
              Back to the newest reports
            </Link>
          ) : (
            "Compare two versions of a data set, two golden datasets or two windows of traces."
          )}
        </EmptyState>
      ) : (
        <>
          {lines.length > 0 && (
            <section aria-labelledby="time-h" className="mb-6">
              <h2 id="time-h" className="text-sm font-semibold text-zinc-100">
                Drift over time
              </h2>
              <p className="mb-2 text-xs text-zinc-400">Share of the tested columns that drifted, from 0 to 100%, in the reports below that compare the same sources. “—” had too little data.</p>
              <ul className="space-y-2">
                {lines.map((line) => (
                  <DriftTimeline key={line.key} line={line} />
                ))}
              </ul>
            </section>
          )}
          <section aria-labelledby="reports-h">
            <h2 id="reports-h" className="mb-2 text-sm font-semibold text-zinc-100">
              Reports
            </h2>
            <div className="overflow-x-auto rounded-md border border-zinc-800">
              <table aria-labelledby="reports-h" className="w-full min-w-[1080px]">
                <thead className="border-b border-zinc-800 bg-zinc-900/60">
                  <tr>
                    <th className={th}>Name</th>
                    <th className={th}>Status</th>
                    <th className={th}>Verdict</th>
                    <th className={`${th} text-right`}>Drifted columns</th>
                    <th className={`${th} text-right`}>Quality issues</th>
                    <th className={th}>Reference</th>
                    <th className={th}>Current</th>
                    <th className={th}>Created (UTC)</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-zinc-800/70">
                  {data.items.map((r) => (
                    <tr key={r.id} className="hover:bg-zinc-900/70">
                      <td className={`${td} max-w-[20rem] truncate`} title={r.name}>
                        <Link href={`/drift/${encodeURIComponent(r.id)}`} className="font-medium text-emerald-300 hover:underline">
                          {r.name}
                        </Link>
                      </td>
                      <td className={td}>
                        <ExperimentStatusBadge status={r.status} />
                      </td>
                      <td className={td}>
                        <VerdictBadge verdict={r.summary?.verdict} />
                      </td>
                      <td className={`${td} text-right`}>
                        <Mono>{driftedText(r.summary)}</Mono>
                        {typeof r.summary?.share === "number" && <Mono className="ml-2 text-xs text-zinc-400">{formatShare(r.summary.share)}</Mono>}
                      </td>
                      <td className={`${td} text-right`}>
                        <Mono>{r.summary?.quality_issues ?? "—"}</Mono>
                      </td>
                      <td className={td}>
                        <Source source={r.config.reference} />
                      </td>
                      <td className={td}>
                        <Source source={r.config.current} />
                      </td>
                      <td className={td}>
                        <Mono className="text-xs text-zinc-400">{shortTime(r.created_at)}</Mono>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {pages > 1 && (
              <nav aria-label="Pages of reports" className="mt-3 flex items-center gap-4 text-xs text-zinc-300">
                {page > 1 && (
                  <Link href={page === 2 ? "/drift" : `/drift?page=${page - 1}`} className="py-1 text-emerald-300 hover:underline">
                    Newer
                  </Link>
                )}
                <span>
                  Page {page} of {pages}
                </span>
                {page < pages && (
                  <Link href={`/drift?page=${page + 1}`} className="py-1 text-emerald-300 hover:underline">
                    Older
                  </Link>
                )}
              </nav>
            )}
          </section>
        </>
      )}
    </div>
  );
}
