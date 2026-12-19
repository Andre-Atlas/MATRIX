import type { GatewayProviderStats } from "@/lib/types";
import { formatLatencyOrNull, formatRate, formatWindowHours, metricsProvenance } from "@/lib/gateway";
import { SimulatedBadge, td, th } from "@/components/ui";

export interface ProviderMetricsTableProps {
  /** `providers[]` from `GET /gateway/stats`; `undefined` on servers before M1. */
  providers: GatewayProviderStats[] | undefined;
  windowHours: number;
  unattributedErrors?: number;
  /** `provider_errors_scope` of the stats; `all_attempts` makes Erros count failed attempts, not requests. */
  errorsScope?: "all_attempts" | "final_attempt";
}

function Cell({ value }: { value: string | null }) {
  return value == null ? <span className="italic text-zinc-400">sem dados</span> : <span>{value}</span>;
}

/** Provenance of one provider's numbers, in text (never colour alone). */
export function ProvenanceTag({ p }: { p: GatewayProviderStats }) {
  const kind = metricsProvenance(p.requests, p.simulated_requests, p.simulated);
  if (kind === "none") return <span className="italic text-zinc-400">sem chamadas</span>;
  if (kind === "real") {
    return (
      <span className="inline-flex items-center gap-1 rounded border border-emerald-800/60 bg-emerald-950/40 px-1.5 py-0.5 text-[11px] font-semibold text-emerald-300">
        Real
      </span>
    );
  }
  if (kind === "simulated") return <SimulatedBadge reason="todas as chamadas simuladas" />;
  const reason = `${p.simulated_requests} de ${p.requests} chamadas simuladas`;
  return (
    <>
      <SimulatedBadge label="Real + simulado" reason={reason} />
      <span className="sr-only"> ({reason})</span>
    </>
  );
}

export function ProviderMetricsTable({ providers, windowHours, unattributedErrors, errorsScope }: ProviderMetricsTableProps) {
  const windowLabel = formatWindowHours(windowHours);
  return (
    <section
      aria-labelledby="gw-provider-metrics-title"
      className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-5 shadow-sm"
    >
      <h2 id="gw-provider-metrics-title" className="text-base font-semibold text-zinc-100">
        Métricas por provedor
      </h2>
      <p className="mt-0.5 text-xs text-zinc-400">
        Calculadas sobre as chamadas registradas nas últimas {windowLabel}. Latência só das chamadas bem-sucedidas;
        acertos de cache não entram (o cache vale para o projeto).
        {errorsScope === "all_attempts"
          ? " Erros contam toda tentativa que falhou, inclusive as recuperadas por fallback; por isso podem passar das chamadas."
          : ""}
      </p>

      {providers === undefined ? (
        <p className="mt-4 text-sm text-zinc-400">
          Este servidor não envia métricas por provedor (anterior ao contrato de <code className="font-mono">/gateway/stats</code> com <code className="font-mono">providers</code>).
        </p>
      ) : providers.length === 0 ? (
        <p className="mt-4 text-sm text-zinc-400">Nenhum provedor registrado nem chamado nas últimas {windowLabel}.</p>
      ) : (
        <div className="mt-4 overflow-x-auto" tabIndex={0} role="region" aria-label="Tabela de métricas por provedor">
          <table className="w-full text-xs text-zinc-300">
            <caption className="sr-only">Métricas por provedor nas últimas {windowLabel}</caption>
            <thead>
              <tr className="border-b border-zinc-800">
                <th scope="col" className={th}>Provedor</th>
                <th scope="col" className={`${th} text-right`}>Chamadas</th>
                <th scope="col" className={`${th} text-right`}>Sucesso / Erro</th>
                <th scope="col" className={`${th} text-right`}>Taxa de erro</th>
                <th scope="col" className={`${th} text-right`}>Disponibilidade</th>
                <th scope="col" className={`${th} text-right`}>p50</th>
                <th scope="col" className={`${th} text-right`}>p99</th>
                <th scope="col" className={th}>Origem</th>
                <th scope="col" className={th}>Circuito</th>
              </tr>
            </thead>
            <tbody className="font-mono tabular-nums">
              {providers.map((p) => (
                <tr key={p.name} className="border-b border-zinc-800/60">
                  <th scope="row" className={`${td} text-left font-sans font-medium text-zinc-100`}>
                    {p.name}
                  </th>
                  <td className={`${td} text-right`}>{p.requests.toLocaleString("pt-BR")}</td>
                  <td className={`${td} text-right`}>
                    {p.successes.toLocaleString("pt-BR")} / {p.errors.toLocaleString("pt-BR")}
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
                    {p.latency_sampled && <span className="sr-only"> (amostra)</span>}
                  </td>
                  <td className={`${td} font-sans`}>
                    <ProvenanceTag p={p} />
                  </td>
                  <td className={`${td} font-sans`}>{p.circuit_breaker ?? <span className="italic text-zinc-400">não criado</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {providers.some((p) => p.latency_sampled) && (
            <p className="mt-2 text-[11px] text-zinc-400">
              Percentis calculados sobre as 5000 chamadas mais recentes de cada provedor.
            </p>
          )}
        </div>
      )}
      {unattributedErrors ? (
        <p className="mt-3 text-xs text-amber-300">
          {unattributedErrors.toLocaleString("pt-BR")} erro(s) sem provedor (nenhum configurado ou todos falharam antes da escolha).
        </p>
      ) : null}
    </section>
  );
}
