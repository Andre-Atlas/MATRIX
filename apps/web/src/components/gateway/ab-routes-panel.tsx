"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { useCan } from "@/components/auth/role-context";
import { EmptyState, InlineErrorAlert, TableSkeleton } from "@/components/ui";
import { formatRate } from "@/lib/gateway";
import { modelsPlaygroundHref } from "@/lib/playground";
import { PRIMARY_BTN_CLASS } from "@/lib/mlops-tokens";
import { explain, proxy } from "@/lib/proxy-client";
import type { GatewayRoute, GatewayRoutesResponse } from "@/lib/types";
import { AbRouteForm } from "./ab-route-form";
import { AbRouteResults } from "./ab-route-results";

const BTN =
  "min-h-10 rounded-sm border border-zinc-700 px-3 py-1 text-xs text-zinc-300 hover:bg-zinc-800 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400 disabled:opacity-50";

/** A/B routes between local models (G1, ciclo 11): who is allowed to read the gateway sees them, an admin edits. */
export function AbRoutesPanel({ modelSuggestions, windowHours }: { modelSuggestions: string[]; windowHours: number }) {
  const isAdmin = useCan("admin");
  const [routes, setRoutes] = useState<GatewayRoute[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  /** `""` is the form of a new route; a name is the route being edited. */
  const [editing, setEditing] = useState<string | null>(null);
  const [shown, setShown] = useState<string | null>(null);
  const [confirming, setConfirming] = useState<string | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [notice, setNotice] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);

  const load = useCallback(async () => {
    setError(null);
    setRoutes(null);
    try {
      const got = await proxy<GatewayRoutesResponse>("GET", "gateway/routes");
      setRoutes(got.items);
      setShown((cur) => cur ?? got.items[0]?.name ?? null);
    } catch (err) {
      setError(explain(err));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  function saved(route: GatewayRoute) {
    const isNew = !routes?.some((r) => r.name === route.name);
    setRoutes((prev) =>
      [...(prev ?? []).filter((r) => r.name !== route.name), route].sort((a, b) => a.name.localeCompare(b.name)),
    );
    setNotice(isNew ? `Rota ${route.name} criada.` : `Rota ${route.name} salva.`);
    setShown(route.name);
    setEditing(null);
    heading.current?.focus();
  }

  async function remove(name: string) {
    setDeleting(true);
    setError(null);
    try {
      await proxy<null>("DELETE", `gateway/routes/${encodeURIComponent(name)}`);
      setRoutes((prev) => (prev ?? []).filter((r) => r.name !== name));
      setNotice(`Rota ${name} apagada.`);
      heading.current?.focus();
    } catch (err) {
      setError(explain(err));
    } finally {
      setDeleting(false);
      setConfirming(null);
    }
  }

  return (
    <section aria-labelledby="gw-routes-title" className="space-y-4 rounded-xl border border-zinc-800 bg-zinc-900/60 p-5">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-zinc-800/80 pb-4">
        <div>
          <h2 id="gw-routes-title" ref={heading} tabIndex={-1} className="text-base font-semibold text-zinc-100">
            Rotas A/B
          </h2>
          <p className="mt-0.5 max-w-2xl text-xs text-zinc-400">
            Divide as chamadas entre modelos locais. Cada sessão fica sempre no mesmo braço, e um braço que falha não passa
            a chamada para o outro.
          </p>
        </div>
        {isAdmin && editing !== "" && (
          <button
            type="button"
            onClick={() => {
              setEditing("");
              setNotice("");
            }}
            className={`min-h-10 rounded-md px-3.5 py-2 text-xs font-medium ${PRIMARY_BTN_CLASS}`}
          >
            Nova rota
          </button>
        )}
      </div>
      <p role="status" className={notice ? "text-xs text-emerald-300" : "sr-only"}>
        {notice}
      </p>

      {editing === "" && (
        <AbRouteForm modelSuggestions={modelSuggestions} onSaved={saved} onCancel={() => setEditing(null)} />
      )}
      {error && <InlineErrorAlert title="Rotas A/B" message={error} onRetry={() => void load()} />}

      {routes === null ? (
        error ? null : <TableSkeleton rows={3} />
      ) : routes.length === 0 ? (
        editing === "" ? null : (
          <EmptyState title="Nenhuma rota A/B ainda">
            {isAdmin
              ? "Crie uma rota para comparar dois modelos locais com o uso de verdade."
              : "Um admin do projeto cria as rotas."}
          </EmptyState>
        )
      ) : (
        <ul className="space-y-4">
          {routes.map((r) => {
            const open = shown === r.name;
            const resultsId = `gw-route-${r.name}-results`;
            return (
              <li key={r.name} className="space-y-3 rounded-lg border border-zinc-800 bg-zinc-900/90 p-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0">
                    <h3 className="font-mono text-sm font-semibold text-zinc-100">{r.model}</h3>
                    {r.description && <p className="mt-0.5 text-xs text-zinc-400">{r.description}</p>}
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      aria-expanded={open}
                      aria-controls={open ? resultsId : undefined}
                      aria-label={`${open ? "Ocultar" : "Ver"} resultados da rota ${r.name}`}
                      onClick={() => setShown(open ? null : r.name)}
                      className={BTN}
                    >
                      {open ? "Ocultar resultados" : "Ver resultados"}
                    </button>
                    <Link
                      href={modelsPlaygroundHref(r.arms.map((a) => a.model))}
                      aria-label={`Try the models of ${r.name} in the Playground`}
                      className={`${BTN} inline-flex items-center`}
                    >
                      Try in Playground
                    </Link>
                    {isAdmin && confirming !== r.name && (
                      <>
                        <button
                          type="button"
                          aria-label={`Editar a rota ${r.name}`}
                          onClick={() => {
                            setEditing(r.name);
                            setNotice("");
                          }}
                          className={BTN}
                        >
                          Editar
                        </button>
                        <button
                          type="button"
                          aria-label={`Apagar a rota ${r.name}`}
                          onClick={() => setConfirming(r.name)}
                          className={BTN}
                        >
                          Apagar
                        </button>
                      </>
                    )}
                  </div>
                </div>

                {confirming === r.name && (
                  <div className="flex flex-wrap items-center gap-2 rounded-md border border-red-800/70 bg-red-950/40 p-3 text-xs text-red-200">
                    <p className="mr-auto">Quem chama {r.model} passa a receber erro 404.</p>
                    <button
                      type="button"
                      autoFocus
                      disabled={deleting}
                      onClick={() => void remove(r.name)}
                      className="min-h-10 rounded-sm border border-red-700/80 bg-red-950/70 px-3 py-1 font-medium text-red-100 hover:bg-red-900/70 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-red-400 disabled:opacity-50"
                    >
                      {deleting ? "Apagando…" : `Apagar ${r.name}`}
                    </button>
                    <button type="button" onClick={() => setConfirming(null)} className={BTN}>
                      Manter a rota
                    </button>
                  </div>
                )}

                {editing === r.name ? (
                  <AbRouteForm
                    route={r}
                    modelSuggestions={modelSuggestions}
                    onSaved={saved}
                    onCancel={() => setEditing(null)}
                  />
                ) : (
                  <ul aria-label={`Braços da rota ${r.name}`} className="flex flex-wrap gap-2">
                    {r.arms.map((a) => (
                      <li key={a.name} className="rounded-md border border-zinc-700 bg-zinc-950/60 px-3 py-2 text-xs">
                        <span className="font-mono font-semibold text-zinc-100">{a.name}</span>{" "}
                        <span className="font-mono text-zinc-200">
                          {a.weight === 0 ? "pausado" : (formatRate(a.share, 0) ?? "—")}
                        </span>
                        <span className="block font-mono text-[11px] text-zinc-400">
                          {a.model} · peso {a.weight.toLocaleString("pt-BR")}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}

                {open && (
                  <div id={resultsId}>
                    <AbRouteResults name={r.name} windowHours={windowHours} version={r.updated_at} />
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
