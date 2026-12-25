"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { buildMonitor, defaultMonitor, EVERY_CHOICES, minutesText, type MonitorDraft } from "@/lib/drift-monitors";
import { explain, proxy } from "@/lib/proxy-client";
import type { Dataset, DataSetSummary } from "@/lib/types";
import { useCan } from "@/components/auth/role-context";
import { field, label, primaryBtn } from "@/components/evals/ui";
import { ReportOptions } from "./report-options";
import { SourceFields } from "./source-fields";

/** A report on a schedule. Admins only; the first run starts right away. */
export function NewMonitorForm({ dataSets, datasets }: { dataSets: DataSetSummary[]; datasets: Dataset[] }) {
  const router = useRouter();
  const isAdmin = useCan("admin");
  const [draft, setDraft] = useState<MonitorDraft>(defaultMonitor);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!isAdmin) return <p className="text-zinc-300">Creating a monitor needs the admin role in this project. You can read the ones that exist.</p>;

  const set = (over: Partial<MonitorDraft>) => setDraft((d) => ({ ...d, ...over }));

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const built = buildMonitor(draft);
    if ("error" in built) return setError(built.error);
    setBusy(true);
    setError(null);
    try {
      const created = await proxy<{ id: string }>("POST", "drift/monitors", built.body);
      router.push(`/drift/monitors/${encodeURIComponent(created.id)}`);
    } catch (err) {
      setError(explain(err));
      setBusy(false);
    }
  }

  return (
    <form noValidate onSubmit={submit} aria-label="New drift monitor" className="max-w-5xl space-y-4">
      <div className="flex flex-wrap items-end gap-4">
        <label className={`${label} w-full max-w-md`}>
          Name (optional)
          <input value={draft.name} maxLength={200} onChange={(e) => set({ name: e.target.value })} className={`${field} normal-case tracking-normal`} />
        </label>
        <label className={label}>
          Runs every
          <select value={draft.every} onChange={(e) => set({ every: e.target.value })} className={`${field} w-40 normal-case tracking-normal`}>
            {EVERY_CHOICES.map((n) => (
              <option key={n} value={n}>
                {minutesText(n)}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        <SourceFields monitor legend="Reference" hint="What you trust: the data as it should look." value={draft.reference} onChange={(reference) => set({ reference })} dataSets={dataSets} datasets={datasets} />
        <SourceFields monitor legend="Current" hint="What you want to watch." value={draft.current} onChange={(current) => set({ current })} dataSets={dataSets} datasets={datasets} />
      </div>
      <label className="flex min-h-6 items-center gap-2 text-sm text-zinc-200">
        <input type="checkbox" checked={draft.embedding} onChange={(e) => set({ embedding: e.target.checked })} className="h-4 w-4 accent-emerald-500" />
        Also compare what the texts mean, with the local embedding model
      </label>
      <ReportOptions draft={draft} onChange={set} />
      <div className="flex flex-wrap items-center gap-3">
        <button type="submit" disabled={busy} className={primaryBtn}>
          {busy ? "Creating…" : "Create monitor"}
        </button>
        <p className="text-xs text-zinc-400">The first run starts right away. If the computer sleeps, one run catches up when it wakes.</p>
      </div>
      {error && (
        <p role="alert" className="text-xs text-red-300">
          {error}
        </p>
      )}
    </form>
  );
}
