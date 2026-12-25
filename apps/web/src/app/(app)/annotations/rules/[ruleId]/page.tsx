import Link from "next/link";
import { notFound } from "next/navigation";
import { apiGet, isNotFound } from "@/lib/api";
import { describeCondition } from "@/lib/annotation-form";
import { formatTimestamp } from "@/lib/format";
import { isDotParam } from "@/lib/path-segment";
import { DELIVERY_STATUSES, deliveryError, MAX_ATTEMPTS, type DeliveryStatus, type RuleDelivery } from "@/lib/rule-webhook";
import type { ListResponse, Rule } from "@/lib/types";
import { StatusPoller } from "@/components/evals/status-poller";
import { secondaryBtn } from "@/components/evals/ui";
import { EmptyState, Mono, td, th } from "@/components/ui";

export const dynamic = "force-dynamic";

type SP = { status?: string; cursor?: string };

const STATUS: Record<DeliveryStatus, { cls: string; mark: string }> = {
  queued: { cls: "border-sky-800/70 bg-sky-950/40 text-sky-300", mark: "…" },
  delivered: { cls: "border-emerald-800/60 bg-emerald-950/40 text-emerald-300", mark: "✓" },
  failed: { cls: "border-red-800/70 bg-red-950/50 text-red-300", mark: "✗" },
  skipped: { cls: "border-amber-600/60 bg-amber-950/50 text-amber-100", mark: "!" },
};

function DeliveryBadge({ status }: { status: DeliveryStatus }) {
  const s = STATUS[status];
  return (
    <span className={`inline-flex items-center gap-1 rounded-sm border px-1.5 text-[11px] leading-4 ${s?.cls ?? "border-zinc-700 text-zinc-300"}`}>
      <span aria-hidden className="font-mono">
        {s?.mark ?? "?"}
      </span>
      {status}
    </span>
  );
}

/** Webhook deliveries of one rule, newest first, each with every attempt (U1, W2 of ciclo 10). */
export default async function RuleDeliveriesPage({ params, searchParams }: { params: Promise<{ ruleId: string }>; searchParams: Promise<SP> }) {
  const [{ ruleId }, sp] = await Promise.all([params, searchParams]);
  if (isDotParam(ruleId)) notFound();
  const status = DELIVERY_STATUSES.find((s) => s === sp.status);
  let deliveries: ListResponse<RuleDelivery>;
  try {
    deliveries = await apiGet<ListResponse<RuleDelivery>>(`/api/v1/rules/${encodeURIComponent(ruleId)}/deliveries`, { status, cursor: sp.cursor, limit: 50 });
  } catch (e) {
    if (isNotFound(e)) notFound();
    throw e;
  }
  const rule = (await apiGet<{ items: Rule[] }>("/api/v1/rules")).items.find((r) => r.id === ruleId);
  const base = `/annotations/rules/${encodeURIComponent(ruleId)}`;
  const href = (next: SP) => {
    const p = new URLSearchParams(Object.entries(next).filter((e): e is [string, string] => !!e[1]));
    return p.size ? `${base}?${p}` : base;
  };
  return (
    <div className="space-y-4">
      <nav aria-label="Breadcrumb" className="mb-1 text-xs text-zinc-400">
        <Link href="/annotations" className="hover:text-zinc-200">
          Annotations
        </Link>{" "}
        / Rules / <Mono>{ruleId}</Mono>
      </nav>
      <header className="flex flex-wrap items-center gap-3 border-b border-zinc-800 pb-3">
        <h1 className="text-base font-semibold text-zinc-50">Webhook deliveries{rule ? ` · ${rule.name}` : ""}</h1>
        {deliveries.items.some((d) => d.status === "queued") && <StatusPoller />}
      </header>
      {rule && (
        <dl className="flex flex-wrap gap-x-6 gap-y-2 text-xs">
          {[
            ["When", describeCondition(rule.condition)],
            ["Receiver", rule.webhook?.url ?? "—"],
            ["Secret variable", rule.webhook?.secret_ref ?? "—"],
            ["Format", rule.webhook?.template ?? "—"],
          ].map(([k, v]) => (
            <div key={k}>
              <dt className="text-[11px] text-zinc-400">{k}</dt>
              <dd className="font-mono text-zinc-100 wrap-anywhere">{v}</dd>
            </div>
          ))}
        </dl>
      )}
      <nav aria-label="Status" className="inline-flex flex-wrap rounded-md border border-zinc-800 bg-zinc-900 p-0.5">
        {[undefined, ...DELIVERY_STATUSES].map((s) => (
          <Link
            key={s ?? "all"}
            href={href({ status: s })}
            aria-current={status === s ? "true" : undefined}
            className={`rounded px-2 py-0.5 text-xs ${status === s ? "bg-zinc-700 text-zinc-50" : "text-zinc-400 hover:text-zinc-100"}`}
          >
            {s ?? "all"}
          </Link>
        ))}
      </nav>
      {deliveries.items.length === 0 ? (
        <EmptyState title="No deliveries">{status ? "None with this status." : "The rule has not matched a trace since it got the webhook."}</EmptyState>
      ) : (
        <div tabIndex={0} role="region" aria-label="Deliveries" className="overflow-x-auto rounded-md border border-zinc-800 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400">
          <table aria-label="Webhook deliveries" className="w-full min-w-[980px]">
            <thead className="border-b border-zinc-800 bg-zinc-900/60">
              <tr>
                <th className={th}>Status</th>
                <th className={th}>Fired by</th>
                <th className={th}>Why</th>
                <th className={th}>Attempts</th>
                <th className={th}>Last answer</th>
                <th className={th}>Fired (UTC)</th>
                <th className={th}>Delivered (UTC)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-800/70">
              {deliveries.items.map((d) => (
                <tr key={d.id} className="align-top">
                  <td className={td}>
                    <DeliveryBadge status={d.status} />
                  </td>
                  <td className={td}>
                    {d.trace_id ? (
                      <Link href={`/traces/${encodeURIComponent(d.trace_id)}`} className="font-mono text-xs text-emerald-300 hover:underline">
                        {d.trace_id.slice(0, 8)}
                        <span className="sr-only"> (open trace)</span>
                      </Link>
                    ) : d.drift_report_id ? (
                      <Link href={`/drift/${encodeURIComponent(d.drift_report_id)}`} className="text-xs text-emerald-300 hover:underline">
                        drift report <Mono>{d.drift_report_id.slice(0, 8)}</Mono>
                      </Link>
                    ) : (
                      "—"
                    )}
                  </td>
                  <td className="max-w-72 px-3 py-1.5 text-xs text-zinc-200 wrap-anywhere">{d.reason || "—"}</td>
                  <td className="px-3 py-1.5 text-xs">
                    {d.attempt_log.length === 0 ? (
                      <Mono>
                        {d.attempts} of {MAX_ATTEMPTS}
                      </Mono>
                    ) : (
                      <details>
                        <summary className="w-fit cursor-pointer font-mono text-zinc-200 hover:text-zinc-50">
                          {d.attempts} of {MAX_ATTEMPTS}
                          <span className="sr-only"> attempts, show each</span>
                        </summary>
                        <ol className="mt-1 space-y-0.5 text-[11px] text-zinc-300">
                          {d.attempt_log.map((a, i) => (
                            <li key={i}>
                              <span className="font-mono">
                                {a.attempt}. {formatTimestamp(a.at)}
                              </span>{" "}
                              {deliveryError(a.error) ?? (a.status_code !== null ? `HTTP ${a.status_code}` : "—")}
                            </li>
                          ))}
                        </ol>
                      </details>
                    )}
                  </td>
                  <td className="max-w-72 px-3 py-1.5 text-xs text-zinc-200">{deliveryError(d.last_error) ?? (d.last_status_code !== null ? `HTTP ${d.last_status_code}` : "—")}</td>
                  <td className={td}>
                    <Mono className="text-xs text-zinc-400">{formatTimestamp(d.created_at)}</Mono>
                  </td>
                  <td className={td}>
                    <Mono className="text-xs text-zinc-400">{d.delivered_at ? formatTimestamp(d.delivered_at) : "—"}</Mono>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {(sp.cursor || deliveries.next_cursor) && (
        <nav aria-label="Pages" className="flex gap-2">
          {sp.cursor && (
            <Link href={href({ status })} className={`${secondaryBtn} leading-7`}>
              Newest
            </Link>
          )}
          {deliveries.next_cursor && (
            <Link href={href({ status, cursor: deliveries.next_cursor })} className={`${secondaryBtn} leading-7`}>
              Older
            </Link>
          )}
        </nav>
      )}
    </div>
  );
}
