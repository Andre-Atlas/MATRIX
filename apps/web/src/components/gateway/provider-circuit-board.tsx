import type { GatewayProviderStats, GatewayProviderStatus } from "@/lib/types";
import {
  formatLatencyOrNull,
  formatRate,
  getCircuitStateConfig,
  getProviderHealthConfig,
} from "@/lib/gateway";
import { ProvenanceTag } from "./provider-metrics-table";
import { SimulatedBadge } from "@/components/ui";

export interface ProviderCircuitBoardProps {
  providers: GatewayProviderStatus[];
  /** Real per-provider metrics from `GET /gateway/stats` (`providers[]`), keyed by provider name. */
  metrics?: GatewayProviderStats[];
}

function MetricValue({ value, className }: { value: string | null; className: string }) {
  return value == null ? (
    <div className="mt-0.5 text-xs italic text-zinc-400">sem dados</div>
  ) : (
    <div className={`mt-0.5 font-mono text-xs font-bold ${className}`}>{value}</div>
  );
}

export function ProviderCircuitBoard({ providers, metrics }: ProviderCircuitBoardProps) {
  const byName = new Map((metrics ?? []).map((m) => [m.name, m]));
  const getCircuit = (p: GatewayProviderStatus) => {
    return p.circuit_state ?? (p.circuit_breaker as any) ?? "closed";
  };

  const closedCount = providers.filter((p) => String(getCircuit(p)).toLowerCase().includes("closed")).length;
  const halfOpenCount = providers.filter((p) => String(getCircuit(p)).toLowerCase().includes("half")).length;
  const openCount = providers.filter((p) => String(getCircuit(p)).toLowerCase() === "open").length;

  return (
    <div className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-5 shadow-xs">
      {/* Header with summary counts */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between border-b border-zinc-800/80 pb-4">
        <div>
          <h2 className="text-base font-semibold text-zinc-100 flex items-center gap-2">
            Saúde dos Provedores & Circuit Breakers
          </h2>
          <p className="mt-0.5 text-xs text-zinc-400">
            Estado atual do disjuntor por provedor e métricas da janela selecionada (latência das chamadas bem-sucedidas).
          </p>
        </div>

        {/* Status badges summary */}
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-800/60 bg-emerald-950/40 px-2.5 py-1 text-xs font-medium text-emerald-300">
            <span className="h-2 w-2 rounded-full bg-emerald-400" />
            {closedCount} Closed (Normal)
          </span>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-800/60 bg-amber-950/40 px-2.5 py-1 text-xs font-medium text-amber-300">
            <span className="h-2 w-2 rounded-full bg-amber-400" />
            {halfOpenCount} Half-Open (Canary)
          </span>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-rose-800/60 bg-rose-950/40 px-2.5 py-1 text-xs font-medium text-rose-300">
            <span className="h-2 w-2 rounded-full bg-rose-400" />
            {openCount} Open (Tripped)
          </span>
        </div>
      </div>

      {providers.length === 0 && (
        <p className="mt-4 text-sm text-zinc-400">Nenhum provedor configurado neste servidor.</p>
      )}

      {/* Grid of Providers */}
      <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
        {providers.map((p) => {
          const circuitState = getCircuit(p);
          const circuit = getCircuitStateConfig(circuitState);
          const healthStatus =
            p.status ??
            (circuit.key === "open" ? "outage" : circuit.key === "half_open" ? "degraded" : "healthy");
          const health = getProviderHealthConfig(healthStatus);
          const isTripped = circuit.key === "open";
          const isWarning = circuit.key === "half_open";
          const failureThreshold = p.failure_threshold ?? null;
          const m = byName.get(p.name) ?? (p.provider ? byName.get(p.provider) : undefined);
          // Real metrics come from /gateway/stats; the fixture-only fields are kept for MATRIX_MOCK.
          const p50 = formatLatencyOrNull(m ? m.latency_p50_ms : p.latency_p50_ms);
          const p99 = formatLatencyOrNull(m ? m.latency_p99_ms : p.latency_p99_ms);
          const availability = m
            ? formatRate(m.availability, 2)
            : p.uptime_percentage != null
              ? `${p.uptime_percentage.toFixed(2)}%`
              : null;
          const models = p.models ?? [p.name];
          const modelCount = p.model_count ?? models.length;

          return (
            <div
              key={p.id ?? p.name}
              className={`relative flex flex-col justify-between rounded-xl border bg-zinc-900/90 p-4 transition-all hover:border-zinc-700 ${
                isTripped
                  ? "border-rose-900/50 bg-rose-950/10 shadow-rose-950/20"
                  : isWarning
                    ? "border-amber-900/50 bg-amber-950/10"
                    : "border-zinc-800"
              }`}
            >
              {/* Card Header: Provider & Circuit State */}
              <div>
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="truncate text-sm font-semibold text-zinc-100">
                        {p.name}
                      </span>
                      <span className="rounded-sm bg-zinc-800 px-1.5 py-0.5 text-[10px] font-mono text-zinc-400">
                        {p.provider ?? p.name.toLowerCase()}
                      </span>
                      {m && m.requests > 0 ? (
                        <ProvenanceTag p={m} />
                      ) : (
                        (p.simulated === true || (p.provider ?? p.name).toLowerCase() === "mock") && (
                          <SimulatedBadge reason="mock provider" />
                        )
                      )}
                    </div>
                    {p.endpoint && (
                      <p className="mt-0.5 truncate text-[11px] font-mono text-zinc-400" title={p.endpoint}>
                        {p.endpoint}
                      </p>
                    )}
                  </div>

                  {/* Circuit Breaker Badge */}
                  <span
                    className={`inline-flex shrink-0 items-center gap-1.5 rounded-sm border px-2 py-0.5 text-xs font-semibold uppercase tracking-wider ${circuit.badgeClass}`}
                    title={circuit.description}
                  >
                    <span aria-hidden="true" className={`h-2 w-2 rounded-full ${circuit.dotClass} ${isWarning ? "animate-pulse motion-reduce:animate-none" : ""}`} />
                    {circuit.label}
                  </span>
                </div>

                {/* Error Banner if tripped or degraded */}
                {p.error_message && (
                  <div
                    className={`mt-3 rounded-lg border p-2 text-xs ${
                      isTripped
                        ? "border-rose-900/60 bg-rose-950/40 text-rose-300"
                        : "border-amber-900/60 bg-amber-950/40 text-amber-300"
                    }`}
                  >
                    <div className="flex items-center gap-1.5 font-medium">
                      <span>Diagnostic:</span>
                    </div>
                    <p className="mt-0.5 text-[11px] leading-relaxed text-zinc-300">
                      {p.error_message}
                    </p>
                  </div>
                )}

                {/* Metrics Grid */}
                <div className="mt-3 grid grid-cols-3 gap-2 rounded-lg bg-zinc-950/60 p-2.5 text-center border border-zinc-800/60">
                  <div>
                    <div className="text-[10px] uppercase font-semibold text-zinc-400">p50 Latência</div>
                    <MetricValue value={p50} className="text-sky-400" />
                  </div>
                  <div>
                    <div className="text-[10px] uppercase font-semibold text-zinc-400">p99 Latência</div>
                    <MetricValue value={p99} className="text-amber-400" />
                  </div>
                  <div>
                    <div className="text-[10px] uppercase font-semibold text-zinc-400">Disponibilidade</div>
                    <MetricValue value={availability} className="text-emerald-400" />
                  </div>
                </div>

                {/* Failure Threshold Progress (only when the server reports the threshold) */}
                <div className="mt-3">
                  <div className="flex items-center justify-between text-[11px]">
                    <span className="text-zinc-400">Falhas consecutivas</span>
                    <span
                      className={`font-mono font-semibold ${
                        failureThreshold != null && p.failure_count >= failureThreshold
                          ? "text-rose-400"
                          : p.failure_count > 0
                            ? "text-amber-400"
                            : "text-emerald-400"
                      }`}
                    >
                      {p.failure_count}
                      {failureThreshold != null ? ` / ${failureThreshold} máx` : ""}
                    </span>
                  </div>
                  {failureThreshold != null && failureThreshold > 0 && (
                    <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-zinc-800" aria-hidden="true">
                      <div
                        className={`h-full rounded-full ${
                          p.failure_count >= failureThreshold
                            ? "bg-rose-500"
                            : p.failure_count > 0
                              ? "bg-amber-500"
                              : "bg-emerald-500"
                        }`}
                        style={{
                          width: `${Math.min(100, (p.failure_count / failureThreshold) * 100)}%`,
                        }}
                      />
                    </div>
                  )}
                </div>
              </div>

              {/* Models list & Health tag */}
              <div className="mt-3 border-t border-zinc-800/80 pt-2.5">
                <div className="flex items-center justify-between text-[11px] text-zinc-400 mb-1.5">
                  <span>Modelos Registrados ({modelCount}):</span>
                  <span className={`inline-flex items-center gap-1 rounded-sm px-1.5 py-0.5 text-[10px] ${health.badgeClass}`}>
                    <span className={`h-1.5 w-1.5 rounded-full ${health.dotClass}`} />
                    {health.label}
                  </span>
                </div>
                <div
                  tabIndex={0}
                  role="region"
                  aria-label={`Modelos registrados para ${p.name}`}
                  className="flex flex-wrap gap-1 max-h-16 overflow-y-auto focus-visible:outline-hidden focus-visible:ring-1 focus-visible:ring-emerald-400"
                >
                  {models.map((m) => (
                    <span
                      key={m}
                      className="inline-block rounded-sm bg-zinc-800/80 px-1.5 py-0.5 text-[10px] font-mono text-zinc-300 hover:text-zinc-100"
                    >
                      {m}
                    </span>
                  ))}
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

