import type { GatewayProviderStats } from "@/lib/types";
import { formatLatencyOrNull, formatRate, formatWindowHours, metricsProvenance } from "@/lib/gateway";
import { SimulatedBadge, td, th } from "@/components/ui";

export interface ProviderMetricsTableProps {
  /** `providers[]` from `GET /gateway/stats`; `undefined` on servers before M1. */
  providers: GatewayProviderStats[] | undefined;
  windowHours: number;
  unattributedErrors?: number;
}

function Cell({ value }: { value: string | null }) {
  return value == null ? <span className="italic text-zinc-400">no data</span> : <span>{value}</span>;
}

/** Provenance of one provider's numbers, in text (never colour alone). */
export function ProvenanceTag({ p }: { p: GatewayProviderStats }) {
  const kind = metricsProvenance(p.requests, p.simulated_requests, p.simulated);
  if (kind === "none") return <span className="italic text-zinc-400">no calls</span>;
  if (kind === "unknown") {
    return (
      <span className="text-zinc-400">
        <span aria-hidden="true">—</span>
        <span className="sr-only">origin not reported</span>
      </span>
    );
  }
  if (kind === "real") {
    return (
      <span className="inline-flex items-center gap-1 rounded-sm border border-emerald-800/60 bg-emerald-950/40 px-1.5 py-0.5 text-[11px] font-semibold text-emerald-300">
        Real
      </span>
    );
  }
  if (kind === "simulated") return <SimulatedBadge reason="every call simulated" />;
  return (
    <SimulatedBadge
      label="Real + simulated"
      reason={`${p.simulated_requests} of ${p.requests} calls simulated`}
    />
  );
}

export function ProviderMetricsTable({ providers, windowHours, unattributedErrors }: ProviderMetricsTableProps) {
  const windowLabel = formatWindowHours(windowHours);
  return (
    <section
      aria-labelledby="gw-provider-metrics-title"
      className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-5 shadow-xs"
    >
      <h2 id="gw-provider-metrics-title" className="text-base font-semibold text-zinc-100">
        Metrics per provider
      </h2>
      <p className="mt-0.5 text-xs text-zinc-400">
        Computed from the calls logged in the last {windowLabel}. Latency covers successful calls only;
        cache hits are left out (the cache belongs to the whole project).
      </p>

      {providers === undefined ? (
        <p className="mt-4 text-sm text-zinc-400">
          This server does not send metrics per provider (it predates the <code className="font-mono">/gateway/stats</code> contract with <code className="font-mono">providers</code>).
        </p>
      ) : providers.length === 0 ? (
        <p className="mt-4 text-sm text-zinc-400">No provider registered or called in the last {windowLabel}.</p>
      ) : (
        <div className="mt-4 overflow-x-auto" tabIndex={0} role="region" aria-label="Metrics per provider table">
          <table className="w-full text-xs text-zinc-300">
            <caption className="sr-only">Metrics per provider in the last {windowLabel}</caption>
            <thead>
              <tr className="border-b border-zinc-800">
                <th scope="col" className={th}>Provider</th>
                <th scope="col" className={`${th} text-right`}>Calls</th>
                <th scope="col" className={`${th} text-right`}>Success / Error</th>
                <th scope="col" className={`${th} text-right`}>Error rate</th>
                <th scope="col" className={`${th} text-right`}>Availability</th>
                <th scope="col" className={`${th} text-right`}>p50</th>
                <th scope="col" className={`${th} text-right`}>p99</th>
                <th scope="col" className={th}>Origin</th>
                <th scope="col" className={th}>Circuit</th>
              </tr>
            </thead>
            <tbody className="font-mono tabular-nums">
              {providers.map((p) => (
                <tr key={p.name} className="border-b border-zinc-800/60">
                  <th scope="row" className={`${td} text-left font-sans font-medium text-zinc-100`}>
                    {p.name}
                  </th>
                  <td className={`${td} text-right`}>{p.requests.toLocaleString("en-US")}</td>
                  <td className={`${td} text-right`}>
                    {p.successes.toLocaleString("en-US")} / {p.errors.toLocaleString("en-US")}
                  </td>
                  <td className={`${td} text-right`}>
                    <Cell value={formatRate(p.error_rate)} />
                  </td>
                  <td className={`${td} text-right`}>
                    <Cell value={formatRate(p.availability, 2)} />
                  </td>
                  <td className={`${td} text-right`}>
                    <Cell value={formatLatencyOrNull(p.latency_p50_ms)} />
                  </td>
                  <td className={`${td} text-right`}>
                    <Cell value={formatLatencyOrNull(p.latency_p99_ms)} />
                    {p.latency_sampled && <span className="sr-only"> (sample)</span>}
                  </td>
                  <td className={`${td} font-sans`}>
                    <ProvenanceTag p={p} />
                  </td>
                  <td className={`${td} font-sans`}>{p.circuit_breaker ?? <span className="italic text-zinc-400">not created</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {providers.some((p) => p.latency_sampled) && (
            <p className="mt-2 text-[11px] text-zinc-400">
              Percentiles computed from the 5,000 most recent calls of each provider.
            </p>
          )}
        </div>
      )}
      {unattributedErrors ? (
        <p className="mt-3 text-xs text-amber-300">
          {unattributedErrors.toLocaleString("en-US")} error(s) without a provider (none configured, or all failed before one was picked).
        </p>
      ) : null}
    </section>
  );
}
