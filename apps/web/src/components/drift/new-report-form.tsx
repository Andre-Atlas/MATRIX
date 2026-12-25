"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { buildReport, DEFAULT_SAMPLE, emptySource, MAX_SAMPLE, windowsOf, type ReportDraft, type SourceDraft } from "@/lib/drift";
import { explain, proxy } from "@/lib/proxy-client";
import type { Dataset, DataSetSummary } from "@/lib/types";
import { useCan } from "@/components/auth/role-context";
import { area, field, label, primaryBtn, secondaryBtn } from "@/components/evals/ui";
import { SourceFields } from "./source-fields";

const PRESETS: [number, string][] = [
  [1, "Last 24 hours against the 24 before"],
  [7, "Last 7 days against the 7 before"],
  [30, "Last 30 days against the 30 before"],
];

/** Compare two sources. Members only; the worker does the work and the page of the report shows it. */
export function NewReportForm({ dataSets, datasets }: { dataSets: DataSetSummary[]; datasets: Dataset[] }) {
  const router = useRouter();
  const canWrite = useCan("member");
  const [draft, setDraft] = useState<ReportDraft>(() => ({
    reference: emptySource("traces"),
    current: emptySource("traces"),
    name: "",
    sample: "",
    columns: "",
    textColumns: "",
    patterns: "",
  }));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!canWrite) return <p className="text-zinc-300">Creating a report needs the member role in this project. You can read the ones that exist.</p>;

  const set = (over: Partial<ReportDraft>) => setDraft((d) => ({ ...d, ...over }));
  const text = (key: "name" | "sample" | "columns" | "textColumns" | "patterns") => ({
    value: draft[key],
    onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => set({ [key]: e.target.value }),
  });

  function preset(days: number) {
    const w = windowsOf(days, Date.now());
    // The trace name already typed is kept, on both sides.
    const traceName = draft.current.traceName || draft.reference.traceName;
    const side = (over: Partial<SourceDraft>): SourceDraft => ({ ...emptySource("traces"), traceName, ...over });
    set({ reference: side(w.reference), current: side(w.current) });
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const built = buildReport(draft);
    if ("error" in built) return setError(built.error);
    setBusy(true);
    setError(null);
    try {
      const created = await proxy<{ id: string }>("POST", "drift/reports", built.body);
      router.push(`/drift/${encodeURIComponent(created.id)}`);
    } catch (err) {
      setError(explain(err));
      setBusy(false);
    }
  }

  return (
    <form noValidate onSubmit={submit} aria-label="New drift report" className="max-w-5xl space-y-4">
      <div role="group" aria-label="Compare traces" className="flex flex-wrap items-center gap-2">
        <span className="text-xs text-zinc-400">Traces, filled in for you:</span>
        {PRESETS.map(([days, name]) => (
          <button key={days} type="button" onClick={() => preset(days)} className={`${secondaryBtn} text-xs`}>
            {name}
          </button>
        ))}
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        <SourceFields legend="Reference" hint="What you trust: the data as it should look." value={draft.reference} onChange={(reference) => set({ reference })} dataSets={dataSets} datasets={datasets} />
        <SourceFields legend="Current" hint="What you want to check against it." value={draft.current} onChange={(current) => set({ current })} dataSets={dataSets} datasets={datasets} />
      </div>
      <label className={`${label} max-w-md`}>
        Name (optional)
        <input {...text("name")} maxLength={200} className={`${field} normal-case tracking-normal`} />
      </label>
      <details className="rounded-md border border-zinc-800 p-3">
        <summary className="cursor-pointer py-1 text-sm text-zinc-200">Options</summary>
        <div className="mt-3 grid gap-4 md:grid-cols-2">
          <label className={label}>
            Columns to compare, one per line (blank: all)
            <textarea {...text("columns")} rows={4} className={`${area} normal-case tracking-normal`} />
          </label>
          <label className={label}>
            Columns to read as text, one per line
            <textarea {...text("textColumns")} rows={4} className={`${area} normal-case tracking-normal`} />
          </label>
          <label className={label}>
            Forbidden patterns in texts, one regular expression per line
            <textarea {...text("patterns")} rows={4} spellCheck={false} className={`${area} normal-case tracking-normal`} />
          </label>
          <label className={label}>
            Rows per side (blank: {DEFAULT_SAMPLE.toLocaleString("en-US")})
            <input {...text("sample")} type="number" min={1} max={MAX_SAMPLE} step={1} className={`${field} w-40 font-mono`} />
          </label>
        </div>
      </details>
      <div className="flex flex-wrap items-center gap-3">
        <button type="submit" disabled={busy} className={primaryBtn}>
          {busy ? "Creating…" : "Create report"}
        </button>
        <p className="text-xs text-zinc-400">A column needs at least 30 values on each side for a verdict.</p>
      </div>
      {error && (
        <p role="alert" className="text-xs text-red-300">
          {error}
        </p>
      )}
    </form>
  );
}
