"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { actionsFor, buildRuleRequest, changeKind, describeCondition, emptyRuleForm, toggleAction, type ConditionKind, type RuleForm } from "@/lib/annotation-form";
import type { DriftMonitor } from "@/lib/drift-monitors";
import { formatTimestamp } from "@/lib/format";
import { proxy } from "@/lib/proxy-client";
import { useCan } from "@/components/auth/role-context";
import { RULE_OPS, type Dataset, type Rule } from "@/lib/types";
import { Mono, td, th } from "@/components/ui";
import { field, label, primaryBtn } from "@/components/evals/ui";
import { DeleteButton } from "./delete-button";
import { WebhookFields } from "./webhook-fields";

const KINDS: { value: ConditionKind; label: string }[] = [
  { value: "score", label: "Score compares to value" },
  { value: "feedback", label: "Negative user feedback" },
  { value: "latency", label: "Latency at least" },
  { value: "error", label: "Trace status is error" },
  { value: "drift", label: "Drift monitor finds drift" },
];

const ACTION_HELP = { annotate: "Send to queue", add_to_dataset: "Add to dataset", alert: "Raise alert", webhook: "Call a local webhook" } as const;

type Monitor = Pick<DriftMonitor, "id" | "name">;

export function RulesSection({ rules, datasets, monitors = [] }: { rules: Rule[]; datasets: Dataset[]; monitors?: Monitor[] }) {
  const router = useRouter();
  const isAdmin = useCan("admin");
  const [form, setForm] = useState<RuleForm>(emptyRuleForm);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const set = <K extends keyof RuleForm>(k: K, v: RuleForm[K]) => setForm((f) => ({ ...f, [k]: v }));
  const monitorNames = new Map(monitors.map((m) => [m.id, m.name]));
  const datasetName = (id: string | null) => datasets.find((d) => d.id === id)?.name ?? id;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const { body, error: err } = buildRuleRequest(form);
    if (!body) return setError(err);
    setBusy(true);
    setError(null);
    try {
      await proxy("POST", "rules", body);
      setForm(emptyRuleForm());
      router.refresh();
    } catch (e2) {
      setError((e2 as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="rules-h" className="mt-8">
      <h2 id="rules-h" className="text-sm font-semibold text-zinc-100">
        Rules
      </h2>
      <p className="mb-2 text-zinc-400">When a trace or score matches, queue it for review, save it as a regression case, raise an alert, or call a webhook on this machine. A drift monitor can raise an alert or call the webhook.</p>
      {rules.length === 0 ? (
        <p className="mb-3 rounded-md border border-dashed border-zinc-800 px-4 py-5 text-center text-zinc-400">No rules yet. Create the first one below.</p>
      ) : (
        <div className="mb-3 overflow-x-auto rounded-md border border-zinc-800">
          <table className="w-full min-w-[720px]">
            <thead className="border-b border-zinc-800 bg-zinc-900/60">
              <tr>
                <th className={th}>Name</th>
                <th className={th}>Condition</th>
                <th className={th}>Actions</th>
                <th className={th}>Dataset</th>
                <th className={th}>Created (UTC)</th>
                <th className={th}>
                  <span className="sr-only">Delete</span>
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-800/70">
              {rules.map((r) => (
                <tr key={r.id}>
                  <td className={`${td} font-medium text-zinc-100`}>
                    {r.name}
                    {!r.enabled && <span className="ml-2 text-xs text-zinc-400">disabled</span>}
                  </td>
                  <td className={td}>
                    <Mono className="text-xs text-zinc-300">{describeCondition(r.condition, monitorNames)}</Mono>
                  </td>
                  <td className={td}>
                    <span className="flex items-center gap-1">
                      {r.actions.map((a) => (
                        <span key={a} className="rounded-sm bg-zinc-800/80 px-1.5 font-mono text-[11px] leading-5 text-zinc-300">
                          {a}
                        </span>
                      ))}
                      {r.actions.includes("webhook") && (
                        <Link
                          href={`/annotations/rules/${encodeURIComponent(r.id)}`}
                          aria-label={`Webhook deliveries of ${r.name}`}
                          className="ml-1 text-xs text-emerald-300 hover:underline"
                        >
                          Deliveries
                        </Link>
                      )}
                    </span>
                  </td>
                  <td className={`${td} font-mono text-xs text-zinc-400`}>{r.dataset_id ? datasetName(r.dataset_id) : <span className="text-zinc-400">—</span>}</td>
                  <td className={td}>
                    <Mono className="text-xs text-zinc-400">{formatTimestamp(r.created_at)}</Mono>
                  </td>
                  <td className={`${td} text-right`}>
                    <DeleteButton min="admin" path={`rules/${encodeURIComponent(r.id)}`} what={`rule ${r.name}`} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {isAdmin ? (
      <form onSubmit={submit} aria-label="Create rule" className="space-y-3 rounded-md border border-zinc-800 bg-zinc-900/30 p-3">
        <div className="flex flex-wrap items-end gap-2">
          <label className={label}>
            Name
            <input value={form.name} onChange={(e) => set("name", e.target.value)} placeholder="Low faithfulness to queue" className={`${field} w-60 normal-case tracking-normal`} />
          </label>
          <label className={label}>
            When
            <select value={form.kind} onChange={(e) => setForm((f) => changeKind(f, e.target.value as ConditionKind))} className={`${field} normal-case tracking-normal`}>
              {KINDS.map((k) => (
                <option key={k.value} value={k.value}>
                  {k.label}
                </option>
              ))}
            </select>
          </label>
          {form.kind === "score" && (
            <>
              <label className={label}>
                Score name
                <input value={form.scoreName} onChange={(e) => set("scoreName", e.target.value)} placeholder="faithfulness" className={`${field} w-36 font-mono normal-case tracking-normal`} />
              </label>
              <label className={label}>
                Op
                <select value={form.op} onChange={(e) => set("op", e.target.value as RuleForm["op"])} className={`${field} font-mono`}>
                  {RULE_OPS.map((o) => (
                    <option key={o} value={o}>
                      {o}
                    </option>
                  ))}
                </select>
              </label>
              <label className={label}>
                Value
                <input type="number" step="any" value={form.value} onChange={(e) => set("value", e.target.value)} className={`${field} w-20 font-mono tabular-nums`} />
              </label>
            </>
          )}
          {form.kind === "drift" && (
            <>
              <label className={label}>
                Drift monitor
                <select value={form.monitorId} onChange={(e) => set("monitorId", e.target.value)} className={`${field} max-w-72 normal-case tracking-normal`}>
                  <option value="">Select monitor…</option>
                  {monitors.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className={label}>
                Drifted columns, % (blank: any)
                <input type="number" min={0} max={100} step="any" value={form.minSharePct} onChange={(e) => set("minSharePct", e.target.value)} className={`${field} w-24 font-mono tabular-nums`} />
              </label>
            </>
          )}
          {form.kind === "latency" && (
            <label className={label}>
              Min latency (ms)
              <input type="number" min={0} value={form.minLatencyMs} onChange={(e) => set("minLatencyMs", e.target.value)} className={`${field} w-28 font-mono tabular-nums`} />
            </label>
          )}
        </div>
        {form.kind === "drift" && monitors.length === 0 && (
          <p className="text-xs text-zinc-300">
            There is no drift monitor to choose from.{" "}
            <Link href="/drift/monitors/new" className="text-emerald-300 underline hover:text-emerald-200">
              Create one
            </Link>{" "}
            first.
          </p>
        )}
        <fieldset className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <legend className="sr-only">Actions</legend>
          <span className="text-[11px] uppercase tracking-wider text-zinc-400">Then</span>
          {actionsFor(form.kind).map((a) => (
            <label key={a} className="flex cursor-pointer items-center gap-1.5">
              <input type="checkbox" checked={form.actions.includes(a)} onChange={() => set("actions", toggleAction(form.actions, a))} className="accent-emerald-500" />
              {ACTION_HELP[a]}
            </label>
          ))}
          {form.actions.includes("add_to_dataset") && (
            <label className="flex items-center gap-1.5 text-zinc-400">
              into
              <select value={form.datasetId} onChange={(e) => set("datasetId", e.target.value)} aria-label="Dataset" className={`${field} font-mono`}>
                <option value="">Select dataset…</option>
                {datasets.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name}
                  </option>
                ))}
              </select>
            </label>
          )}
        </fieldset>
        {form.actions.includes("webhook") && <WebhookFields value={form.webhook} onChange={(webhook) => set("webhook", webhook)} />}
        {error && (
          <p role="alert" className="rounded-sm border border-red-900/70 bg-red-950/40 px-2.5 py-1.5 text-red-200">
            {error}
          </p>
        )}
        <button type="submit" disabled={busy} className={primaryBtn}>
          {busy ? "Creating…" : "Create rule"}
        </button>
      </form>
      ) : (
        <p className="text-xs text-zinc-400">Creating and deleting these requires the admin role.</p>
      )}
    </section>
  );
}
