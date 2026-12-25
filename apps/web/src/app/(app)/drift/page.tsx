import Link from "next/link";
import { unstable_rethrow } from "next/navigation";
import { apiGet } from "@/lib/api";
import { isActive, timelinePoint, timelines, type DriftReportList, type TimelinePoint } from "@/lib/drift";
import type { DriftMonitor } from "@/lib/drift-monitors";
import { EmptyState, PageHeader } from "@/components/ui";
import { StatusPoller } from "@/components/evals/status-poller";
import { MonitorsTable } from "@/components/drift/monitors-table";
import { NewMonitorLink, NewReportLink } from "@/components/drift/new-links";
import { ReportsTable } from "@/components/drift/reports-table";
import { DriftTimeline } from "@/components/drift/timeline";
import { SectionTabs } from "@/components/section-tabs";

export const dynamic = "force-dynamic";

const PAGE_SIZE = 50;
const MONITOR_POINTS = 30;

/** The last runs of a monitor, oldest first. A line that cannot be read leaves the rest of the page standing. */
async function runsOf(id: string): Promise<TimelinePoint[]> {
  try {
    const { items } = await apiGet<DriftReportList>("/api/v1/drift/reports", { monitor_id: id, limit: MONITOR_POINTS });
    return items.flatMap((r) => (r.status === "done" && r.summary ? [timelinePoint(r, r.summary)] : [])).reverse();
  } catch (e) {
    unstable_rethrow(e);
    return [];
  }
}

export default async function DriftPage({ searchParams }: { searchParams: Promise<{ page?: string }> }) {
  const { page: raw } = await searchParams;
  const page = Math.min(2000, Math.max(1, Math.trunc(Number(raw)) || 1));
  const [data, { items: monitors }] = await Promise.all([
    apiGet<DriftReportList>("/api/v1/drift/reports", { limit: PAGE_SIZE, offset: (page - 1) * PAGE_SIZE }),
    apiGet<{ items: DriftMonitor[] }>("/api/v1/drift/monitors"),
  ]);
  // Only the monitors that ran have a line, and a project has 50 at most.
  const runs = new Map(await Promise.all(monitors.filter((m) => m.last_report).map(async (m) => [m.id, await runsOf(m.id)] as const)));
  const lines = timelines(data.items);
  const pages = Math.max(1, Math.ceil(data.total / PAGE_SIZE));

  return (
    <div>
      <SectionTabs section="drift" current="reports" />
      <PageHeader
        title="Drift"
        subtitle="What changed between two sources, column by column: tables, texts, traces and data quality"
        actions={
          <div className="flex items-center gap-3">
            {(data.items.some((r) => isActive(r.status)) || monitors.some((m) => m.running)) && <StatusPoller />}
            <NewMonitorLink />
            <NewReportLink />
          </div>
        }
      />
      {page === 1 && monitors.length > 0 && (
        <section aria-labelledby="monitors-h" className="mb-6">
          <h2 id="monitors-h" className="text-sm font-semibold text-zinc-100">
            Monitors
          </h2>
          <p className="mb-2 text-xs text-zinc-400">Reports that run by themselves. The line shows the share of drifted columns of the last {MONITOR_POINTS} runs, from 0 to 100%.</p>
          <MonitorsTable monitors={monitors} runs={runs} labelledBy="monitors-h" />
        </section>
      )}
      {data.items.length === 0 ? (
        <EmptyState title={page > 1 ? "No reports on this page" : "No drift reports yet"}>
          {page > 1 ? (
            <Link href="/drift" className="text-emerald-300 hover:underline">
              Back to the newest reports
            </Link>
          ) : (
            "Compare two versions of a data set, two golden datasets or two windows of traces. A monitor does it on a schedule."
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
            <ReportsTable reports={data.items} labelledBy="reports-h" />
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
