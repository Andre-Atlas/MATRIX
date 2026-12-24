"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { InlineErrorAlert, TableSkeleton, td, th } from "@/components/ui";
import { formatScore, formatTimestamp } from "@/lib/format";
import { formatLatencyOrNull, formatRate, formatWindowHours, routeScoreKeys } from "@/lib/gateway";
import { explain, proxy } from "@/lib/proxy-client";
import type { GatewayRouteArmResults, GatewayRouteResults } from "@/lib/types";

const count = (n: number) => n.toLocaleString("pt-BR");
const samples = (n: number) => `${count(n)} ${n === 1 ? "amostra" : "amostras"}`;

function Measure({ value, n }: { value: string | null; n: number }) {
  if (value === null) return <>—</>;
  return (
    <>
      {value} <span className="block text-[11px] text-zinc-400">{samples(n)}</span>
    </>
  );
}

/** The arms side by side, one per column. `version` changes when the route is edited, and the numbers are read again. */
export function AbRouteResults({ name, windowHours, version }: { name: string; windowHours: number; version: string }) {
  const [data, setData] = useState<GatewayRouteResults | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(
    async (isCancelled: () => boolean = () => false) => {
      setError(null);
      setData(null);
      try {
        const got = await proxy<GatewayRouteResults>(
          "GET",
          `gateway/routes/${encodeURIComponent(name)}/results?window_hours=${windowHours}`,
        );
        if (!isCancelled()) setData(got);
      } catch (err) {
        if (!isCancelled()) setError(explain(err));
      }
    },
    [name, windowHours],
  );

  useEffect(() => {
    let cancelled = false;
    void load(() => cancelled);
    return () => {
      cancelled = true;
    };
  }, [load, version]);

  if (error) return <InlineErrorAlert title="Resultados da rota" message={error} onRetry={() => void load()} />;
  if (!data) return <TableSkeleton rows={4} />;

  const rows: [string, (a: GatewayRouteArmResults) => React.ReactNode][] = [
    ["Conta desde (UTC)", (a) => formatTimestamp(a.since).slice(0, 16)],
    [
      "Chamadas",
      (a) => (
        <>
          {count(a.requests)}
          {(a.cache_hits > 0 || a.cancelled > 0) && (
            <span className="block text-[11px] text-zinc-400">
              {[
                a.cache_hits > 0 ? `${count(a.cache_hits)} do cache` : null,
                a.cancelled > 0 ? `${count(a.cancelled)} cancelada${a.cancelled === 1 ? "" : "s"}` : null,
              ]
                .filter(Boolean)
                .join(", ")}
            </span>
          )}
        </>
      ),
    ],
    [
      "Taxa de erro",
      (a) => (
        <>
          <Measure value={formatRate(a.error_rate)} n={a.successes + a.errors} />
          {a.errors > 0 && (
            <span className="block text-[11px] text-zinc-400">
              {count(a.errors)} erro{a.errors === 1 ? "" : "s"}
              {a.errors_not_called > 0 ? `, ${count(a.errors_not_called)} sem chegar ao modelo` : ""}
            </span>
          )}
        </>
      ),
    ],
    ["Latência p50", (a) => <Measure value={formatLatencyOrNull(a.latency_p50_ms)} n={a.latency_samples} />],
    ["Latência p95", (a) => <Measure value={formatLatencyOrNull(a.latency_p95_ms)} n={a.latency_samples} />],
    ["Primeiro token p50", (a) => <Measure value={formatLatencyOrNull(a.ttft_p50_ms)} n={a.ttft_samples} />],
    ["Primeiro token p95", (a) => <Measure value={formatLatencyOrNull(a.ttft_p95_ms)} n={a.ttft_samples} />],
    [
      "Tokens (entrada / saída)",
      (a) => (a.successes > 0 ? `${count(a.input_tokens)} / ${count(a.output_tokens)}` : "—"),
    ],
  ];
  const scores = routeScoreKeys(data);

  return (
    <div className="space-y-2">
      <div
        tabIndex={0}
        role="region"
        aria-label={`Resultados da rota ${data.route}`}
        className="overflow-x-auto rounded-md border border-zinc-800 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
      >
        <table className="w-full text-xs text-zinc-300">
          <caption className="sr-only">
            Resultados por braço da rota {data.route} na janela de {formatWindowHours(data.window_hours)}
          </caption>
          <thead>
            <tr className="border-b border-zinc-800">
              <th scope="col" className={th}>Medida</th>
              {data.arms.map((a) => (
                <th key={a.arm} scope="col" className={`${td} text-right align-bottom`}>
                  <span className="block font-mono text-xs font-semibold text-zinc-100">{a.arm}</span>
                  <span className="block font-mono text-[11px] font-normal text-zinc-400">{a.model}</span>
                  {a.models.some((m) => m.model !== a.model.replace(/^ollama\//, "") && m.model !== a.model) && (
                    <span className="block text-[11px] font-normal text-zinc-400">
                      chamou {a.models.map((m) => `${m.model} (${count(m.requests)})`).join(", ")}
                    </span>
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map(([label, cell]) => (
              <tr key={label} className="border-b border-zinc-800/60">
                <th scope="row" className={`${td} text-left font-medium text-zinc-300`}>{label}</th>
                {data.arms.map((a) => (
                  <td key={a.arm} className={`${td} text-right font-mono tabular-nums text-zinc-100`}>
                    {cell(a)}
                  </td>
                ))}
              </tr>
            ))}
            {scores.map((s) => (
              <tr key={JSON.stringify([s.name, s.judge_model])} className="border-b border-zinc-800/60">
                <th scope="row" className={`${td} text-left font-medium text-zinc-300`}>
                  Nota: {s.name}{" "}
                  {s.judge_model && <span className="block text-[11px] font-normal text-zinc-400">juiz {s.judge_model}</span>}
                </th>
                {data.arms.map((a) => {
                  const got = a.scores.find((x) => x.name === s.name && x.judge_model === s.judge_model);
                  return (
                    <td key={a.arm} className={`${td} text-right font-mono tabular-nums text-zinc-100`}>
                      <Measure value={got ? formatScore(got.mean) : null} n={got?.samples ?? 0} />
                    </td>
                  );
                })}
              </tr>
            ))}
            {scores.length === 0 && (
              <tr className="border-b border-zinc-800/60">
                <th scope="row" className={`${td} text-left font-medium text-zinc-300`}>Notas</th>
                {data.arms.map((a) => (
                  <td key={a.arm} className={`${td} text-right font-mono text-zinc-100`}>—</td>
                ))}
              </tr>
            )}
            <tr>
              <th scope="row" className={`${td} text-left font-medium text-zinc-300`}>Traces recentes</th>
              {data.arms.map((a) => (
                <td key={a.arm} className={`${td} text-right align-top`}>
                  {a.recent_traces && a.recent_traces.length > 0 ? (
                    <ul className="space-y-1">
                      {a.recent_traces.map((t) => (
                        <li key={t.trace_id}>
                          <Link
                            href={`/traces/${encodeURIComponent(t.trace_id)}`}
                            aria-label={`Trace ${t.trace_id.slice(0, 8)} do braço ${a.arm}, ${formatTimestamp(t.ts)} UTC`}
                            className="inline-flex min-h-6 items-center font-mono text-emerald-300 underline hover:text-emerald-200"
                          >
                            {t.trace_id.slice(0, 8)}
                          </Link>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    "—"
                  )}
                </td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>
      <p className="text-[11px] text-zinc-400">
        Últimas {formatWindowHours(data.window_hours)}. Com poucas amostras, a diferença entre os braços pode ser acaso.
        {data.arms.some((a) => a.latency_sampled) && " Percentis das 5.000 respostas mais recentes de cada braço."}
        {data.arms.some((a) => a.simulated_scores > 0) &&
          ` Fora das médias: ${count(data.arms.reduce((n, a) => n + a.simulated_scores, 0))} notas simuladas.`}
        {data.mixed_traces > 0 &&
          ` ${count(data.mixed_traces)} ${data.mixed_traces === 1 ? "trace passou" : "traces passaram"} por mais de um braço e não ${data.mixed_traces === 1 ? "entra" : "entram"} nas notas.`}
      </p>
    </div>
  );
}
