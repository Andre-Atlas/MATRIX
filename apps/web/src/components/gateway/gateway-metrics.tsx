import type { GatewayStats } from "@/lib/types";
import {
  fallbackWindowHours,
  formatLatencyOrNull,
  formatRate,
  formatUSD,
  formatWindowHours,
  metricsProvenance,
  sumProviderOutcomes,
} from "@/lib/gateway";
import { SimulatedBadge } from "@/components/ui";

export interface GatewayMetricsProps {
  stats: GatewayStats;
  /** Window asked for; the server's `window_hours` wins when present. */
  windowHours?: number;
}

/** Explicit "no data" marker: a missing metric is never shown as 0. */
export function NoData({ label = "Sem dados" }: { label?: string }) {
  return <span className="text-sm font-medium italic text-zinc-400">{label}</span>;
}

const card = "relative overflow-hidden rounded-xl border border-zinc-800 bg-zinc-900/70 p-4";

export function GatewayMetrics({ stats, windowHours }: GatewayMetricsProps) {
  const hours = stats.window_hours ?? windowHours ?? 24;
  const windowLabel = formatWindowHours(hours);
  const total = stats.total_requests ?? 0;
  const hasCalls = total > 0;

  // Cache: the M1 `cache` block has nulls for "no data"; older servers only send the flat fields.
  const cache = stats.cache;
  const cacheHits = cache?.hits ?? stats.cache_hits ?? null;
  const hitRate = cache ? cache.hit_rate : hasCalls ? stats.cache_hit_rate : null;
  const hitRateLabel = formatRate(hitRate);
  const cacheP50 = formatLatencyOrNull(cache?.latency_p50_ms);
  const cacheP99 = formatLatencyOrNull(cache?.latency_p99_ms);
  // Simulated cache hits replay a mock answer (contract: `cache.simulated`/`cache.simulated_requests`).
  const cacheProvenance = cache ? metricsProvenance(cache.hits, cache.simulated_requests, cache.simulated) : "unknown";

  // Costs only mean something when there were calls in the window.
  const totalCost = stats.total_cost_usd ?? null;
  const savedCost = stats.saved_cost_usd ?? stats.cost_saved_usd ?? null;
  const grossCost = (totalCost ?? 0) + (savedCost ?? 0);
  const savingsPct = hasCalls && grossCost > 0 && savedCost != null ? formatRate(savedCost / grossCost) : null;

  // Overall latency: the server keeps 0.0 for an empty window (compatibility); that is "no data".
  const p50 = hasCalls ? formatLatencyOrNull(stats.latency_p50_ms) : null;
  const p99 = hasCalls ? formatLatencyOrNull(stats.latency_p99_ms) : null;
  const avg = hasCalls ? formatLatencyOrNull(stats.avg_latency_ms) : null;

  // Attempts per provider (cache excluded; attempts a fallback recovered count as errors), not requests:
  // the server sends no per-request status totals (docs/api/gateway-stats.md, Z1-M8).
  const outcomes = sumProviderOutcomes(stats);
  const provenance = metricsProvenance(total, stats.simulated_requests);
  const fallbackLabel = `Fallbacks ${formatWindowHours(fallbackWindowHours(hours))}`;
  const fallbacks = stats.fallback_events_24h;

  return (
    <section aria-label={`Métricas do gateway, janela de ${windowLabel}`} className="space-y-2">
      {provenance === "simulated" || provenance === "mixed" ? (
        <p className="flex flex-wrap items-center gap-2 text-xs text-amber-200">
          <SimulatedBadge
            label={provenance === "mixed" ? "Real + simulado" : "Simulado"}
            reason={`${stats.simulated_requests} de ${total} chamadas simuladas`}
          />
          <span>
            {stats.simulated_requests?.toLocaleString("pt-BR")} de {total.toLocaleString("pt-BR")} chamadas da janela
            foram simuladas (provedor mock); as métricas abaixo {provenance === "mixed" ? "misturam real e simulado" : "não são reais"}.
          </span>
        </p>
      ) : provenance === "unknown" ? (
        <p className="text-xs text-zinc-400">
          Origem das chamadas (real ou simulada): <span aria-hidden="true">—</span>
          <span className="sr-only">não informada pelo servidor</span>
        </p>
      ) : null}

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {/* 1. Requests */}
        <div className={card}>
          <div className="flex items-center justify-between text-xs font-medium text-zinc-400">
            <span>Total de Requisições</span>
            <span className="rounded-sm bg-zinc-800/80 px-1.5 py-0.5 font-mono text-[11px] text-zinc-300">
              últimas {windowLabel}
            </span>
          </div>
          <div className="mt-3 flex items-baseline gap-2">
            <span className="text-2xl font-bold tracking-tight text-zinc-100">{total.toLocaleString("pt-BR")}</span>
            {stats.throughput_rpm ? (
              <span className="font-mono text-xs text-zinc-400">{stats.throughput_rpm} req/min</span>
            ) : null}
          </div>
          <dl className="mt-3 grid grid-cols-3 gap-1 text-xs text-zinc-400">
            <div>
              <dt>Tentativas ok</dt>
              <dd className="font-mono text-zinc-200">{outcomes ? outcomes.successes.toLocaleString("pt-BR") : "—"}</dd>
            </div>
            <div>
              <dt>Tentativas com erro</dt>
              <dd className="font-mono text-zinc-200">{outcomes ? outcomes.errors.toLocaleString("pt-BR") : "—"}</dd>
            </div>
            <div>
              <dt>{fallbackLabel}</dt>
              <dd className="font-mono text-zinc-200">{fallbacks == null ? "—" : fallbacks.toLocaleString("pt-BR")}</dd>
            </div>
          </dl>
          {outcomes && (
            <p className="mt-1 text-[11px] text-zinc-400">
              Tentativas por provedor, sem o cache: os erros incluem as tentativas que falharam e o fallback
              recuperou, mais os pedidos que falharam sem provedor. Não é a contagem de pedidos.
            </p>
          )}
          {!hasCalls && <p className="mt-2 text-xs text-zinc-400">Nenhuma chamada nas últimas {windowLabel}.</p>}
        </div>

        {/* 2. Cache */}
        <div className={card}>
          <div className="flex items-center justify-between text-xs font-medium text-zinc-400">
            <span>Taxa de Cache Hit</span>
            {cacheHits != null && (
              <span className="font-mono text-[11px] text-zinc-400">{cacheHits.toLocaleString("pt-BR")} hits</span>
            )}
          </div>
          {(cacheProvenance === "simulated" || cacheProvenance === "mixed") && cache && (
            <div className="mt-2">
              <SimulatedBadge
                label={cacheProvenance === "mixed" ? "Real + simulado" : "Simulado"}
                reason={
                  cache.simulated_requests != null
                    ? `${cache.simulated_requests} de ${cache.hits} acertos repetiram resposta simulada`
                    : "acertos repetiram resposta simulada (mock)"
                }
              />
            </div>
          )}
          <div className="mt-3 flex items-baseline gap-2">
            {hitRateLabel ? (
              <span className="text-2xl font-bold tracking-tight text-emerald-400">{hitRateLabel}</span>
            ) : (
              <NoData />
            )}
          </div>
          {hitRate != null && (
            <div
              className="mt-3 h-1.5 w-full overflow-hidden rounded-full bg-zinc-800"
              role="progressbar"
              aria-label="Taxa de cache hit"
              aria-valuenow={Math.round(hitRate * 1000) / 10}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuetext={hitRateLabel ?? undefined}
            >
              <div
                className="h-full rounded-full bg-emerald-500"
                style={{ width: `${Math.min(100, Math.max(0, hitRate * 100))}%` }}
              />
            </div>
          )}
          {cache?.semantic_hits != null && cache.hits > 0 && (
            <dl className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-zinc-400">
              <div className="flex gap-1.5">
                <dt>Exatos</dt>
                <dd className="font-mono text-zinc-200">{(cache.hits - cache.semantic_hits).toLocaleString("pt-BR")}</dd>
              </div>
              <div className="flex gap-1.5">
                <dt>Semânticos</dt>
                <dd className="font-mono text-zinc-200">{cache.semantic_hits.toLocaleString("pt-BR")}</dd>
              </div>
            </dl>
          )}
          <div className="mt-2 text-xs text-zinc-400">
            Latência do cache:{" "}
            {cacheP50 ? (
              <span className="font-mono text-zinc-200">
                p50 {cacheP50} · p99 {cacheP99 ?? "—"}
              </span>
            ) : (
              <span className="italic">sem hits na janela</span>
            )}
            {cache?.latency_sampled && <span> (amostra das {cache.latency_samples} mais recentes)</span>}
          </div>
        </div>

        {/* 3. Cost */}
        <div className={card}>
          <div className="flex items-center justify-between text-xs font-medium text-zinc-400">
            <span>Economia em USD</span>
            {savingsPct && (
              <span className="rounded-sm bg-emerald-900/40 px-1.5 py-0.5 text-[11px] font-semibold text-emerald-300">
                −{savingsPct} do custo
              </span>
            )}
          </div>
          <div className="mt-3 flex items-baseline gap-2">
            {hasCalls && savedCost != null ? (
              <>
                <span className="text-2xl font-bold tracking-tight text-emerald-400">{formatUSD(savedCost)}</span>
                <span className="font-mono text-xs text-zinc-400">poupado pelo cache</span>
              </>
            ) : (
              <NoData />
            )}
          </div>
          <div className="mt-3 flex items-center justify-between text-xs text-zinc-400">
            <span>Gasto real:</span>
            <span className="font-mono text-zinc-300">{hasCalls && totalCost != null ? formatUSD(totalCost) : "—"}</span>
          </div>
        </div>

        {/* 4. Latency */}
        <div className={card}>
          <div className="flex items-center justify-between text-xs font-medium text-zinc-400">
            <span>Latência p50 / p99</span>
            {avg && (
              <span className="rounded-sm bg-zinc-800/80 px-1.5 py-0.5 font-mono text-[11px] text-zinc-300">média {avg}</span>
            )}
          </div>
          <div className="mt-3 flex items-baseline gap-3">
            {p50 ? (
              <>
                <div>
                  <span className="mr-1 text-xs font-semibold uppercase text-zinc-400">p50</span>
                  <span className="text-2xl font-bold tracking-tight text-sky-400">{p50}</span>
                </div>
                <div className="text-zinc-500" aria-hidden="true">
                  /
                </div>
                <div>
                  <span className="mr-1 text-xs font-semibold uppercase text-zinc-400">p99</span>
                  <span className="text-xl font-bold tracking-tight text-amber-400">{p99 ?? "—"}</span>
                </div>
              </>
            ) : (
              <NoData />
            )}
          </div>
          <div className="mt-3 flex items-center justify-between text-xs text-zinc-400">
            <span>Todas as chamadas (erros e cache incluídos)</span>
            {stats.active_providers != null && (
              <span className="font-mono">
                {stats.healthy_providers ?? "—"}/{stats.active_providers} saudáveis
              </span>
            )}
          </div>
        </div>
      </div>
    </section>
  );
}
