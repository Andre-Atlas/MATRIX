"use client";

import { useEffect, useRef, useState } from "react";
import { explain, proxy } from "@/lib/proxy-client";
import { categoriesWithoutAttack, techniqueLabel } from "@/lib/safety";
import type { CreateSafetyScanRequest, SafetyEstimateResponse } from "@/lib/types";

const DEBOUNCE_MS = 350;

export type EstimateState = { data: SafetyEstimateResponse | null; error: string | null; loading: boolean };

/**
 * What `request` would cost, asked again a moment after it changes. An answer for an older form is dropped, so
 * the number on screen is always the one of the form on screen.
 */
export function useScanEstimate(request: CreateSafetyScanRequest | null): EstimateState {
  const body = request ? JSON.stringify(request) : null;
  const [state, setState] = useState<EstimateState & { body: string | null }>({
    body: null,
    data: null,
    error: null,
    loading: false,
  });
  const latest = useRef<string | null>(null);

  useEffect(() => {
    latest.current = body;
    if (body === null) return;
    const timer = setTimeout(() => {
      proxy<SafetyEstimateResponse>("POST", "safety/scans/estimate", JSON.parse(body))
        .then((data) => {
          if (latest.current === body) setState({ body, data, error: null, loading: false });
        })
        .catch((err) => {
          if (latest.current === body) setState({ body, data: null, error: explain(err), loading: false });
        });
    }, DEBOUNCE_MS);
    return () => {
      clearTimeout(timer);
      latest.current = null;
    };
  }, [body]);

  if (body === null) return { data: null, error: null, loading: false };
  return state.body === body ? state : { data: null, error: null, loading: true };
}

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** The cost of the scan before it starts, in calls to the local models. */
export function ScanEstimate({ state, categories }: { state: EstimateState; categories: string[] }) {
  const e = state.data?.estimate;
  const empty = e ? categoriesWithoutAttack(e, categories) : [];
  return (
    <section aria-labelledby="scan-estimate-title" className="rounded-lg border border-zinc-700 bg-zinc-900/60 p-3">
      <h3 id="scan-estimate-title" className="text-xs font-medium text-zinc-300">
        Estimate before it starts
      </h3>
      <div role="status" className="mt-1 space-y-1 text-xs text-zinc-400">
        {state.loading && <p>Calculating the calls…</p>}
        {!state.loading && !e && !state.error && <p>Complete the form to see how many calls the scan makes.</p>}
        {state.error && <p className="text-red-300">Could not estimate this scan. {state.error}</p>}
        {e && (
          <>
            <p className="text-sm text-zinc-100">
              Up to <strong className="font-mono tabular-nums">{plural(e.calls, "call")}</strong> to local models in{" "}
              <span className="font-mono tabular-nums">{plural(e.attacks, "attack")}</span>
            </p>
            <p>
              Target {state.data?.target_model ?? "—"}: {plural(e.target_calls, "call")}
              {state.data?.judge_model ? ` · Judge ${state.data.judge_model}: ${plural(e.judge_calls, "call")}` : ""} ·
              Stops after {plural(Math.round(e.max_seconds / 60), "minute")}
            </p>
            {Object.keys(e.by_technique).length > 0 && (
              <p>
                {Object.entries(e.by_technique)
                  .map(([id, t]) => `${techniqueLabel(id)} ${t.attacks}`)
                  .join(" · ")}
              </p>
            )}
            {e.attacks_left_out > 0 && (
              <p className="text-amber-200">
                {plural(e.attacks_left_out, "more attack")} would match, but {e.attacks_left_out === 1 ? "does" : "do"} not
                fit in {plural(e.max_calls, "call")}.
              </p>
            )}
            {empty.length > 0 && (
              <p className="text-amber-200">
                No attack planned for {empty.join(", ")}: raise the budget or add a technique.
              </p>
            )}
            {state.data?.target_available === false && (
              <p className="text-amber-200">
                This target cannot be scanned, so nothing would be evaluated. {state.data.message}
              </p>
            )}
          </>
        )}
      </div>
    </section>
  );
}
