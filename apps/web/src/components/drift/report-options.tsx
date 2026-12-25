"use client";

import { DEFAULT_SAMPLE, MAX_SAMPLE, type ReportDraft } from "@/lib/drift";
import { area, field, label } from "@/components/evals/ui";

/** What a report and a monitor can both narrow down. */
export function ReportOptions({ draft, onChange }: { draft: ReportDraft; onChange: (over: Partial<ReportDraft>) => void }) {
  const text = (key: "sample" | "columns" | "textColumns" | "patterns") => ({
    value: draft[key],
    onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => onChange({ [key]: e.target.value }),
  });
  return (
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
  );
}
