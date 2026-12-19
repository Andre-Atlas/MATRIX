"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { buildOnlineEvalRequest, describeFilter, emptyOnlineEvalForm, type OnlineEvalForm } from "@/lib/annotation-form";
import { formatPercent, formatTimestamp } from "@/lib/format";
import { proxy } from "@/lib/proxy-client";
import { useCan } from "@/components/auth/role-context";
import Link from "next/link";
import { METRIC_TYPES, MODEL_PROVIDERS, SPAN_KINDS, type Alert, type OnlineEval, type OnlineEvalStats, type SpanKind } from "@/lib/types";
import { Mono, NotEvaluatedBadge, SimulatedBadge, td, th } from "@/components/ui";
import { JudgeBadge, field, label, primaryBtn } from "@/components/evals/ui";
import { DeleteButton } from "./delete-button";

/** Who scored the spans so far: real model, offline heuristic, or both. Nothing before the first scored span. */
export function OnlineJudgeProvenance({ ev }: { ev: OnlineEval }) {
  const stats = ev.stats;
  if (!stats || stats.scored === 0) return <span className="text-zinc-400">no spans scored yet</span>;
  const simulated = stats.scored_simulated;
  const real = stats.scored - simulated;
  return (
    <span className="flex flex-wrap items-center gap-1">
      {real > 0 && <JudgeBadge provenance={{ kind: "llm", model: ev.model?.name ?? null, simulated: false }} />}
      {simulated > 0 && <SimulatedBadge label={`${simulated} simulated`} reason="scored by the heuristic judge, not a model" />}
    </span>
  );
}

/** A missing stat: a dash for sighted users, "no data" for screen readers. */
function NoData() {
  return (
    <span className="text-zinc-400">
      <span aria-hidden>—</span>
      <span className="sr-only">no data</span>
    </span>
  );
}

/** The judge could not score too many spans of this eval: says so in words and links to the alert list. */
export function NotEvaluatedAlert({ alert }: { alert: Alert }) {
  return (
    <Link
      href="/alerts"
      title={alert.message}
      className="inline-flex items-center gap-1 rounded-sm border border-amber-500/70 bg-amber-950/70 px-1.5 py-0.5 text-[11px] font-semibold leading-4 text-amber-100 hover:bg-amber-900/70"
    >
      <span aria-hidden>▲</span>
      <span>Alert: too many not evaluated</span>
      {/* The alert's own message is real text for screen readers, not only a mouse tooltip (Z1 do ciclo 5). */}
      {alert.message ? <span className="sr-only">{` (${alert.message})`}</span> : null}
    </Link>
  );
}

/** Spans the judge could not score. Never counted as a score of 0. */
export function OnlineNotEvaluated({ stats, alert }: { stats: OnlineEvalStats | undefined; alert?: Alert }) {
  if (!stats) return alert ? <NotEvaluatedAlert alert={alert} /> : <NoData />;
  if (stats.not_evaluated === 0 && !alert) return <Mono className="text-zinc-400">0</Mono>;
  const rate = stats.not_evaluated_rate;
  return (
    <span className="inline-flex flex-wrap items-center justify-end gap-1.5">
      {stats.not_evaluated > 0 && <NotEvaluatedBadge label={`${stats.not_evaluated} not evaluated`} />}
      {rate !== null && stats.not_evaluated > 0 && <Mono className="text-xs text-zinc-300">{formatPercent(rate, 1)} of attempts</Mono>}
      {alert && <NotEvaluatedAlert alert={alert} />}
    </span>
  );
}

export function OnlineEvalsSection({ evals, alerts = {} }: { evals: OnlineEval[]; alerts?: Record<string, Alert> }) {
  const router = useRouter();
  const isAdmin = useCan("admin");
  const [form, setForm] = useState<OnlineEvalForm>(emptyOnlineEvalForm);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const set = <K extends keyof OnlineEvalForm>(k: K, v: OnlineEvalForm[K]) => setForm((f) => ({ ...f, [k]: v }));

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const { body, error: err } = buildOnlineEvalRequest(form);
    if (!body) return setError(err);
    setBusy(true);
    setError(null);
    try {
      await proxy("POST", "online-evals", body);
      setForm(emptyOnlineEvalForm());
      router.refresh();
    } catch (e2) {
      setError((e2 as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="oe-h" className="mt-8">
      <h2 id="oe-h" className="text-sm font-semibold text-zinc-100">
        Online evals
      </h2>
      <p className="mb-2 text-zinc-400">Score a sample of live traffic with a metric as spans arrive. Judge API keys come from the server environment. A span the judge could not score is counted as not evaluated, never as 0.</p>
      {evals.length === 0 ? (
        <p className="mb-3 rounded-md border border-dashed border-zinc-800 px-4 py-5 text-center text-zinc-400">No online evals yet.</p>
      ) : (
        <div className="mb-3 overflow-x-auto rounded-md border border-zinc-800">
          <table className="w-full min-w-[1000px]">
            <thead className="border-b border-zinc-800 bg-zinc-900/60">
              <tr>
                <th className={th}>Name</th>
                <th className={th}>Metric</th>
                <th className={`${th} text-right`}>Sampling</th>
                <th className={th}>Filter</th>
                <th className={th}>Judge</th>
                <th className={`${th} text-right`}>Scored</th>
                <th className={`${th} text-right`}>Not evaluated</th>
                <th className={th}>Created (UTC)</th>
                <th className={th}>
                  <span className="sr-only">Delete</span>
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-800/70">
              {evals.map((ev) => (
                <tr key={ev.id}>
                  <td className={`${td} font-medium text-zinc-100`}>{ev.name}</td>
                  <td className={`${td} font-mono text-xs text-zinc-300`}>{ev.metric}</td>
                  <td className={`${td} text-right`}>
                    <Mono>{formatPercent(ev.sampling_rate, 0)}</Mono>
                  </td>
                  <td className={`${td} text-xs text-zinc-400`}>{describeFilter(ev.filter)}</td>
                  <td className={`${td} text-xs`}>
                    <div className="font-mono text-zinc-400">{ev.model ? `${ev.model.provider}/${ev.model.name}` : <span className="text-zinc-400">server default</span>}</div>
                    <div className="mt-1">
                      <OnlineJudgeProvenance ev={ev} />
                    </div>
                  </td>
                  <td className={`${td} text-right`}>{ev.stats ? <Mono>{ev.stats.scored}</Mono> : <NoData />}</td>
                  <td className={`${td} text-right`}>
                    <OnlineNotEvaluated stats={ev.stats} alert={alerts[ev.id]} />
                  </td>
                  <td className={td}>
                    <Mono className="text-xs text-zinc-400">{formatTimestamp(ev.created_at)}</Mono>
                  </td>
                  <td className={`${td} text-right`}>
                    <DeleteButton min="admin" path={`online-evals/${encodeURIComponent(ev.id)}`} what={`online eval ${ev.name}`} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {isAdmin ? (
      <form onSubmit={submit} aria-label="Create online eval" className="space-y-3 rounded-md border border-zinc-800 bg-zinc-900/30 p-3">
        <div className="flex flex-wrap items-end gap-2">
          <label className={label}>
            Name
            <input value={form.name} onChange={(e) => set("name", e.target.value)} placeholder="Faithfulness sample" className={`${field} w-52 normal-case tracking-normal`} />
          </label>
          <label className={label}>
            Metric
            <select value={form.metric} onChange={(e) => set("metric", e.target.value)} className={`${field} font-mono normal-case tracking-normal`}>
              {METRIC_TYPES.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
          </label>
          <label className={label}>
            Params (JSON, optional)
            <input value={form.params} onChange={(e) => set("params", e.target.value)} placeholder='{"criteria": "concise"}' className={`${field} w-56 font-mono normal-case tracking-normal`} />
          </label>
          <label className={`${label} w-52`}>
            <span className="flex justify-between">
              Sampling rate <Mono className="normal-case tracking-normal text-zinc-200">{form.samplingPct}%</Mono>
            </span>
            <input type="range" min={0} max={100} step={1} value={form.samplingPct} onChange={(e) => set("samplingPct", Number(e.target.value))} className="h-7 accent-emerald-500" />
          </label>
        </div>
        <div className="flex flex-wrap items-end gap-2">
          <label className={label}>
            Filter: span kind
            <select value={form.kind} onChange={(e) => set("kind", e.target.value as SpanKind | "")} className={`${field} normal-case tracking-normal`}>
              <option value="">any</option>
              {SPAN_KINDS.map((k) => (
                <option key={k} value={k}>
                  {k}
                </option>
              ))}
            </select>
          </label>
          <label className={label}>
            Filter: span name
            <input value={form.spanName} onChange={(e) => set("spanName", e.target.value)} placeholder="answer" className={`${field} w-36 font-mono normal-case tracking-normal`} />
          </label>
          <label className={label}>
            Judge provider
            <select value={form.provider} onChange={(e) => set("provider", e.target.value)} className={`${field} font-mono normal-case tracking-normal`}>
              {MODEL_PROVIDERS.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </label>
          <label className={label}>
            Judge model
            <input value={form.model} onChange={(e) => set("model", e.target.value)} placeholder="gpt-4o-mini (optional)" className={`${field} w-44 font-mono normal-case tracking-normal`} />
          </label>
          <button type="submit" disabled={busy} className={primaryBtn}>
            {busy ? "Creating…" : "Create online eval"}
          </button>
        </div>
        {error && (
          <p role="alert" className="rounded-sm border border-red-900/70 bg-red-950/40 px-2.5 py-1.5 text-red-200">
            {error}
          </p>
        )}
      </form>
      ) : (
        <p className="text-xs text-zinc-400">Creating and deleting these requires the admin role.</p>
      )}
    </section>
  );
}
