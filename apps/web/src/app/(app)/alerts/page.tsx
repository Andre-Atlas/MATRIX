import Link from "next/link";
import { apiGet } from "@/lib/api";
import { formatTimestamp } from "@/lib/format";
import type { Alert, ListResponse, OnlineEval, Rule } from "@/lib/types";
import { EmptyState, Mono, PageHeader, td, th } from "@/components/ui";
import { SectionTabs } from "@/components/section-tabs";

export const dynamic = "force-dynamic";

export default async function AlertsPage({ searchParams }: { searchParams: Promise<{ cursor?: string }> }) {
  const sp = await searchParams;
  const [alerts, rules, evals] = await Promise.all([
    apiGet<ListResponse<Alert>>("/api/v1/alerts", { cursor: sp.cursor, limit: 50 }),
    apiGet<{ items: Rule[] }>("/api/v1/rules"),
    apiGet<{ items: OnlineEval[] }>("/api/v1/online-evals"),
  ]);
  const ruleName = (id: string | null) => (id ? (rules.items.find((r) => r.id === id)?.name ?? "deleted rule") : null);
  const evalName = (id: string | null | undefined) =>
    id ? `online eval ${evals.items.find((e) => e.id === id)?.name ?? "(deleted)"}` : null;

  return (
    <div>
      <SectionTabs section="alerts" current="alerts" />
      <PageHeader title="Alerts" subtitle="Raised by rules when a trace matches or a drift monitor changes, and by online evals when the judge could not score too many spans. Most recent first" />
      {alerts.items.length === 0 ? (
        <EmptyState title="No alerts">
          Add a rule with the “Raise alert” action in <Link href="/alerts/rules" className="text-emerald-300 underline underline-offset-2 hover:text-emerald-200">Rules</Link>.
        </EmptyState>
      ) : (
        <div className="overflow-x-auto rounded-md border border-zinc-800">
          <table className="w-full min-w-[800px]">
            <thead className="border-b border-zinc-800 bg-zinc-900/60">
              <tr>
                <th className={th}>Time (UTC)</th>
                <th className={th}>Message</th>
                <th className={th}>Source</th>
                <th className={th}>Trace or report</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-800/70">
              {alerts.items.map((a) => (
                <tr key={a.id} className="hover:bg-zinc-900/70">
                  <td className={td}>
                    <Mono className="text-xs text-zinc-400">{formatTimestamp(a.created_at)}</Mono>
                  </td>
                  <td className="px-3 py-1.5 align-middle">
                    <span className={`mr-2 inline-block h-1.5 w-1.5 rounded-full align-middle ${a.resolved_at ? "border border-zinc-400" : "bg-amber-400"}`} aria-hidden />
                    {a.message}
                    {a.resolved_at && <span className="mt-0.5 block pl-3.5 text-xs text-emerald-300">✓ Back to normal at {formatTimestamp(a.resolved_at)}</span>}
                  </td>
                  <td className={`${td} text-xs text-zinc-400`}>
                    {ruleName(a.rule_id) ?? evalName(a.online_eval_id) ?? <span className="text-zinc-400">—</span>}
                  </td>
                  <td className={td}>
                    {a.trace_id ? (
                      <Link href={`/traces/${encodeURIComponent(a.trace_id)}`} className="font-mono text-emerald-300 hover:underline">
                        {a.trace_id.slice(0, 12)}…
                      </Link>
                    ) : a.drift_report_id || a.drift_monitor_id ? (
                      <Link
                        href={a.drift_report_id ? `/drift/${encodeURIComponent(a.drift_report_id)}` : `/drift/monitors/${encodeURIComponent(a.drift_monitor_id!)}`}
                        className="text-emerald-300 hover:underline"
                      >
                        {a.drift_report_id ? "Drift report" : "Drift monitor"}
                      </Link>
                    ) : (
                      <span className="text-zinc-400">
                        <span aria-hidden>—</span>
                        <span className="sr-only">no trace or report</span>
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {(sp.cursor || alerts.next_cursor) && (
        <nav aria-label="Pagination" className="mt-3 flex gap-3 text-xs">
          {sp.cursor && (
            <Link href="/alerts" className="text-zinc-400 hover:text-zinc-100">
              ← First page
            </Link>
          )}
          {alerts.next_cursor && (
            <Link href={`/alerts?cursor=${encodeURIComponent(alerts.next_cursor)}`} className="text-emerald-300 hover:underline">
              Older →
            </Link>
          )}
        </nav>
      )}
    </div>
  );
}
