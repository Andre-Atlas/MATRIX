"use client";

import { useEffect, useId, useRef, useState } from "react";
import {
  armsThatRestart,
  buildRouteRequest,
  draftShares,
  emptyRouteDraft,
  formatRate,
  ROUTE_MAX_ARMS,
  routeDraftOf,
  type RouteArmDraft,
} from "@/lib/gateway";
import { PRIMARY_BTN_CLASS } from "@/lib/mlops-tokens";
import { explain, proxy } from "@/lib/proxy-client";
import type { GatewayRoute } from "@/lib/types";

const INPUT =
  "w-full rounded-md border border-zinc-600 bg-zinc-900 px-3 py-2 text-xs text-zinc-100 placeholder:text-zinc-400 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400";
const SECONDARY =
  "min-h-10 rounded-md border border-zinc-700 px-3 py-2 text-xs text-zinc-300 hover:bg-zinc-800 disabled:cursor-not-allowed disabled:opacity-50";

/** Creates a route, or edits `route` (its name is the key of the results and does not change). */
export function AbRouteForm({
  route,
  modelSuggestions,
  onSaved,
  onCancel,
}: {
  route?: GatewayRoute;
  modelSuggestions: string[];
  onSaved: (route: GatewayRoute) => void;
  onCancel: () => void;
}) {
  const id = useId();
  const [draft, setDraft] = useState(() => (route ? routeDraftOf(route) : emptyRouteDraft()));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const shares = draftShares(draft.arms);
  const restarted = route ? armsThatRestart(route, draft) : [];

  useEffect(() => heading.current?.focus(), []);

  const setArm = (i: number, patch: Partial<RouteArmDraft>) =>
    setDraft((d) => ({ ...d, arms: d.arms.map((a, j) => (j === i ? { ...a, ...patch } : a)) }));

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const built = buildRouteRequest(draft);
    if ("error" in built) {
      setError(built.error);
      return;
    }
    setBusy(true);
    setError(null);
    const { name, ...changes } = built.request;
    try {
      onSaved(
        route
          ? await proxy<GatewayRoute>("PATCH", `gateway/routes/${encodeURIComponent(route.name)}`, changes)
          : await proxy<GatewayRoute>("POST", "gateway/routes", { name, ...changes }),
      );
    } catch (err) {
      setError(explain(err));
      setBusy(false);
    }
  }

  const title = route ? `Editar a rota ${route.name}` : "Nova rota A/B";
  return (
    <form
      onSubmit={(e) => void submit(e)}
      aria-labelledby={`${id}-title`}
      noValidate
      className="space-y-4 rounded-md border border-zinc-700 bg-zinc-950/70 p-4"
    >
      <h3 id={`${id}-title`} ref={heading} tabIndex={-1} className="text-sm font-semibold text-zinc-50">
        {title}
      </h3>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        {!route && (
          <label className="block space-y-1 text-xs font-medium text-zinc-300">
            Nome da rota
            <input
              value={draft.name}
              onChange={(e) => setDraft((d) => ({ ...d, name: e.target.value }))}
              maxLength={63}
              autoCapitalize="none"
              spellCheck={false}
              aria-describedby={`${id}-name-hint`}
              className={`${INPUT} font-mono`}
            />
            <span id={`${id}-name-hint`} className="block font-normal text-zinc-400">
              O app chama <code className="font-mono text-zinc-300">route/{draft.name.trim() || "nome"}</code> no lugar do modelo.
            </span>
          </label>
        )}
        <label className="block space-y-1 text-xs font-medium text-zinc-300">
          Descrição (opcional)
          <input
            value={draft.description}
            onChange={(e) => setDraft((d) => ({ ...d, description: e.target.value }))}
            maxLength={500}
            className={INPUT}
          />
        </label>
      </div>

      <fieldset className="space-y-2">
        <legend className="text-xs font-medium text-zinc-300">Braços</legend>
        <p id={`${id}-arms-hint`} className="text-xs text-zinc-400">
          Só modelos locais: <code className="font-mono text-zinc-300">ollama/nome</code> ou{" "}
          <code className="font-mono text-zinc-300">matrix/modelo@alias</code>. Peso 0 pausa o braço.
        </p>
        <datalist id={`${id}-models`}>
          {modelSuggestions.map((m) => (
            <option key={m} value={m} />
          ))}
        </datalist>
        <ul className="space-y-2">
          {draft.arms.map((arm, i) => (
            <li
              key={i}
              className="grid grid-cols-2 items-end gap-2 rounded-md border border-zinc-800 bg-zinc-900/50 p-2 sm:grid-cols-[8rem_1fr_6rem_4rem_auto]"
            >
              <label className="block space-y-1 text-xs text-zinc-300">
                <span>
                  Braço <span className="sr-only">{i + 1}: nome</span>
                </span>
                <input
                  value={arm.name}
                  onChange={(e) => setArm(i, { name: e.target.value })}
                  maxLength={63}
                  autoCapitalize="none"
                  spellCheck={false}
                  className={`${INPUT} font-mono`}
                />
              </label>
              <label className="col-span-2 row-start-2 block space-y-1 text-xs text-zinc-300 sm:col-span-1 sm:row-start-auto">
                <span>
                  Modelo<span className="sr-only"> do braço {i + 1}</span>
                </span>
                <input
                  value={arm.model}
                  onChange={(e) => setArm(i, { model: e.target.value })}
                  list={`${id}-models`}
                  maxLength={200}
                  autoCapitalize="none"
                  spellCheck={false}
                  aria-describedby={`${id}-arms-hint`}
                  className={`${INPUT} font-mono`}
                />
              </label>
              <label className="block space-y-1 text-xs text-zinc-300">
                <span>
                  Peso<span className="sr-only"> do braço {i + 1}</span>
                </span>
                <input
                  value={arm.weight}
                  onChange={(e) => setArm(i, { weight: e.target.value })}
                  inputMode="decimal"
                  className={`${INPUT} text-right font-mono tabular-nums`}
                />
              </label>
              <p className="py-2 text-right font-mono text-xs tabular-nums text-zinc-200">
                <span className="sr-only">Parte das sessões: </span>
                {formatRate(shares[i], 0) ?? "—"}
              </p>
              <button
                type="button"
                disabled={draft.arms.length === 1}
                aria-label={`Remover o braço ${arm.name.trim() || i + 1}`}
                onClick={() => setDraft((d) => ({ ...d, arms: d.arms.filter((_, j) => j !== i) }))}
                className={SECONDARY}
              >
                Remover
              </button>
            </li>
          ))}
        </ul>
        <button
          type="button"
          disabled={draft.arms.length >= ROUTE_MAX_ARMS}
          onClick={() => setDraft((d) => ({ ...d, arms: [...d.arms, { name: "", model: "", weight: "1" }] }))}
          className={SECONDARY}
        >
          Adicionar braço
        </button>
      </fieldset>

      {restarted.length > 0 && (
        <p role="status" className="text-xs text-amber-200">
          {restarted.length === 1 ? `O braço ${restarted[0]} muda` : `Os braços ${restarted.join(", ")} mudam`} de modelo, e a
          contagem dos resultados recomeça do zero.
        </p>
      )}
      {error && (
        <p role="alert" className="rounded-sm border border-red-800/70 bg-red-950/50 px-3 py-2 text-xs text-red-200">
          {error}
        </p>
      )}
      <div className="flex justify-end gap-2">
        <button type="button" onClick={onCancel} className={SECONDARY}>
          Cancelar
        </button>
        <button
          type="submit"
          disabled={busy}
          className={`min-h-10 rounded-md px-4 py-2 text-xs font-medium disabled:opacity-50 ${PRIMARY_BTN_CLASS}`}
        >
          {busy ? "Salvando…" : route ? "Salvar rota" : "Criar rota"}
        </button>
      </div>
    </form>
  );
}
