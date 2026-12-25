import Link from "next/link";
import { notFound, unstable_rethrow } from "next/navigation";
import { apiGet, isNotFound } from "@/lib/api";
import { driftedText, formatShare, shortTime, timelinePoint, type DriftReportList } from "@/lib/drift";
import { everyText, monitorSource, type DriftMonitorDetail, type MonitorSource } from "@/lib/drift-monitors";
import { isDotParam } from "@/lib/path-segment";
import type { Dataset, Rule } from "@/lib/types";
import { Kpi, Mono, PageHeader, td, th } from "@/components/ui";
import { StatusPoller } from "@/components/evals/status-poller";
import { MonitorActions } from "@/components/drift/monitor-actions";
import { ReportsTable } from "@/components/drift/reports-table";
import { TimelineBars } from "@/components/drift/timeline";
import { MonitorStateBadge, MonitorSwitch } from "@/components/drift/ui";

export const dynamic = "force-dynamic";

const RUNS = 30;

/** Names that only make the page easier to read: without them the ids are shown. */
async function names(path: string): Promise<Map<string, string>> {
  try {
    const { items } = await apiGet<{ items: Pick<Dataset | Rule, "id" | "name">[] }>(path);
    return new Map(items.map((i) => [i.id, i.name]));
  } catch (e) {
    unstable_rethrow(e);
    return new Map();
  }
}

function SourceCard({ side, source, datasets }: { side: string; source: MonitorSource; datasets: Map<string, string> }) {
  const { title, detail, href } = monitorSource(source, datasets);
  return (
    <div className="min-w-0 rounded-md border border-zinc-800 bg-zinc-900/40 px-3 py-2">
      <dt className="text-[11px] uppercase tracking-wider text-zinc-400">{side}</dt>
      <dd className="mt-0.5">
        <Link href={href} className="block truncate py-0.5 font-medium text-emerald-300 hover:underline" title={title}>
          {title}
        </Link>
        <span className="block text-xs text-zinc-300">{detail}</span>
      </dd>
    </div>
  );
}

export default async function DriftMonitorPage({ params }: { params: Promise<{ monitorId: string }> }) {
  const { monitorId } = await params;
  if (isDotParam(monitorId)) notFound();
  const id = decodeURIComponent(monitorId);
  let m: DriftMonitorDetail;
  try {
    m = await apiGet<DriftMonitorDetail>(`/api/v1/drift/monitors/${encodeURIComponent(id)}`);
  } catch (e) {
    if (isNotFound(e)) notFound();
    throw e;
  }
  const usesGolden = [m.config.reference, m.config.current].some((s) => s.type === "golden_dataset");
  const [runs, rules, datasets] = await Promise.all([
    apiGet<DriftReportList>("/api/v1/drift/reports", { monitor_id: m.id, limit: RUNS }),
    m.events.some((e) => e.rule_id) ? names("/api/v1/rules") : new Map<string, string>(),
    usesGolden ? names("/api/v1/datasets") : new Map<string, string>(),
  ]);
  const points = runs.items.flatMap((r) => (r.status === "done" && r.summary ? [timelinePoint(r, r.summary)] : [])).reverse();
  const last = m.last_report;

  return (
    <div>
      <nav aria-label="Breadcrumb" className="mb-1 text-xs text-zinc-400">
        <Link href="/drift" className="hover:text-zinc-200">
          Drift
        </Link>{" "}
        / monitors / <span className="text-zinc-300">{m.name}</span>
      </nav>
      <PageHeader
        title={m.name}
        subtitle={
          <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <MonitorStateBadge monitor={m} />
            {m.state && m.state_since && <span className="text-xs">since {shortTime(m.state_since)} UTC</span>}
            <MonitorSwitch monitor={m} />
          </span>
        }
        actions={
          <div className="flex flex-wrap items-center gap-3">
            {m.running && <StatusPoller />}
            <MonitorActions monitor={m} />
          </div>
        }
      />
      {last?.status === "failed" && (
        <p role="alert" className="mb-4 rounded-md border border-red-800/70 bg-red-950/40 px-3 py-2 text-red-200">
          The last run failed: {last.error ?? "the server gave no reason"}. The state is still the one from the run before.
        </p>
      )}

      <div className="mb-4 grid grid-cols-2 gap-2 md:grid-cols-4">
        <Kpi label="Last drifted columns" value={formatShare(last?.summary?.share)} sub={`${driftedText(last?.summary)} tested`} />
        <Kpi label="Runs" value={<span className="font-sans text-base">{everyText(m.every_minutes)}</span>} />
        <Kpi label="Next run (UTC)" value={<span className="text-base">{m.next_run_at ? shortTime(m.next_run_at) : "—"}</span>} sub={m.enabled ? undefined : "the monitor is off"} />
        <Kpi label="Last run (UTC)" value={<span className="text-base">{last?.finished_at ? shortTime(last.finished_at) : "—"}</span>} />
      </div>
      <dl className="mb-6 grid gap-2 md:grid-cols-2">
        <SourceCard side="Reference" source={m.config.reference} datasets={datasets} />
        <SourceCard side="Current" source={m.config.current} datasets={datasets} />
      </dl>

      <section aria-labelledby="time-h" className="mb-6">
        <h2 id="time-h" className="text-sm font-semibold text-zinc-100">
          Drift over time
        </h2>
        <p className="mb-2 text-xs text-zinc-400">Share of the tested columns that drifted in the last {RUNS} runs, from 0 to 100%. “—” had too little data.</p>
        {points.length ? <TimelineBars label={m.name} points={points} /> : <p className="text-xs text-zinc-400">No run has finished yet.</p>}
      </section>

      <section aria-labelledby="events-h" className="mb-6">
        <h2 id="events-h" className="mb-2 text-sm font-semibold text-zinc-100">
          State changes
        </h2>
        {m.events.length === 0 ? (
          <p className="text-xs text-zinc-400">
            The state has not changed yet. To be told when it does, add a rule on this monitor on the{" "}
            <Link href="/annotations" className="text-emerald-300 underline hover:text-emerald-200">
              Annotations
            </Link>{" "}
            page.
          </p>
        ) : (
          <div className="overflow-x-auto rounded-md border border-zinc-800">
            <table aria-labelledby="events-h" className="w-full min-w-[640px]">
              <thead className="border-b border-zinc-800 bg-zinc-900/60">
                <tr>
                  <th className={th}>Time (UTC)</th>
                  <th className={th}>Change</th>
                  <th className={th}>For</th>
                  <th className={`${th} text-right`}>Drifted columns</th>
                  <th className={th}>Report</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-800/70">
                {m.events.map((e) => (
                  <tr key={e.id}>
                    <td className={td}>
                      <Mono className="text-xs text-zinc-400">{shortTime(e.created_at)}</Mono>
                    </td>
                    <td className={td}>
                      <span aria-hidden className={`mr-1.5 font-mono ${e.kind === "drift" ? "text-amber-300" : "text-emerald-300"}`}>
                        {e.kind === "drift" ? "▲" : "✓"}
                      </span>
                      {e.kind === "drift" ? "Drift started" : "Back to normal"}
                    </td>
                    <td className={`${td} text-xs text-zinc-300`}>{e.rule_id ? `rule ${rules.get(e.rule_id) ?? "(deleted)"}` : "the monitor"}</td>
                    <td className={`${td} text-right`}>
                      <Mono>{formatShare(e.share)}</Mono>
                    </td>
                    <td className={td}>
                      <Link href={`/drift/${encodeURIComponent(e.report_id)}`} aria-label={`Report of ${shortTime(e.created_at)}`} className="text-emerald-300 hover:underline">
                        Open report
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {runs.items.length > 0 && (
        <section aria-labelledby="runs-h">
          <h2 id="runs-h" className="mb-2 text-sm font-semibold text-zinc-100">
            Latest runs
          </h2>
          <ReportsTable reports={runs.items} labelledBy="runs-h" />
        </section>
      )}
    </div>
  );
}
