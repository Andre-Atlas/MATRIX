"use client";

import { Fragment, useId, useState } from "react";
import { formatNumber, formatP, sideText, testLabel, type DriftHistogram, type DriftOutcome, type DriftSide, type DriftVerdict } from "@/lib/drift";
import { Mono, td, th } from "@/components/ui";
import { Histogram } from "./histogram";
import { VerdictBadge, verdictLabel } from "./ui";

export type OutcomeRow = DriftOutcome & {
  /** Stable name of the row in the data: the column or the descriptor. */
  id: string;
  label: string;
  sub?: string;
  /** The numbers are shares, 0 to 1. */
  ratio?: boolean;
  reference?: DriftSide;
  current?: DriftSide;
  histogram?: DriftHistogram | null;
};

const SIDE_FIELDS: [string, string][] = [
  ["count", "Values"],
  ["nulls", "Missing"],
  ["invalid", "Not a number"],
  ["distinct", "Categories"],
  ["hits", "Matches"],
  ["mean", "Mean"],
  ["std", "Std. deviation"],
  ["min", "Min"],
  ["p25", "25%"],
  ["median", "Median"],
  ["p75", "75%"],
  ["max", "Max"],
];

function SideSummary({ row }: { row: OutcomeRow }) {
  const fields = SIDE_FIELDS.filter(([key]) => (row.reference && key in row.reference) || (row.current && key in row.current));
  if (!fields.length) return null;
  return (
    <div className="overflow-x-auto">
      <table aria-label={`Summary of ${row.label}`} className="text-xs">
        <thead>
          <tr>
            <td />
            {fields.map(([key, name]) => (
              <th key={key} scope="col" className="whitespace-nowrap px-2 py-1 text-right text-[11px] font-medium text-zinc-400">
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {(["reference", "current"] as const).map((side) => (
            <tr key={side}>
              <th scope="row" className="pr-2 text-left font-medium text-zinc-300">
                {side === "reference" ? "Reference" : "Current"}
              </th>
              {fields.map(([key]) => (
                <td key={key} className="whitespace-nowrap px-2 py-1 text-right font-mono tabular-nums text-zinc-200">
                  {formatNumber(row[side]?.[key])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** These say why in the row itself: "insufficient data" alone would leave the reader guessing. */
const withoutVerdict = (r: OutcomeRow) => r.verdict === "insufficient_data" || r.verdict === "not_tested";

const FILTERS: DriftVerdict[] = ["drift", "no_drift", "insufficient_data", "not_tested"];

/** One line per column (or per text descriptor) with its test; each opens to its histogram. The first that drifted starts open. */
export function OutcomeTable({ label, what, rows, filter = false }: { label: string; what: string; rows: OutcomeRow[]; filter?: boolean }) {
  const base = useId();
  const [open, setOpen] = useState<Set<string>>(() => new Set(rows.filter((r) => r.verdict === "drift" && r.histogram).slice(0, 1).map((r) => r.id)));
  const [only, setOnly] = useState<DriftVerdict | null>(null);
  const present = FILTERS.filter((v) => rows.some((r) => r.verdict === v));
  const shown = only ? rows.filter((r) => r.verdict === only) : rows;
  const toggle = (id: string) =>
    setOpen((prev) => {
      const next = new Set(prev);
      if (!next.delete(id)) next.add(id);
      return next;
    });

  return (
    <div className="space-y-2">
      {filter && present.length > 1 && (
        <div role="group" aria-label="Show columns with verdict" className="flex flex-wrap gap-1.5">
          {[null, ...present].map((v) => (
            <button
              key={v ?? "all"}
              type="button"
              aria-pressed={only === v}
              onClick={() => setOnly(v)}
              className={`h-7 rounded-sm border px-2.5 text-xs ${only === v ? "border-zinc-500 bg-zinc-700 text-zinc-50" : "border-zinc-700 bg-zinc-900 text-zinc-300 hover:text-zinc-50"}`}
            >
              {v ? verdictLabel(v) : "All"} ({v ? rows.filter((r) => r.verdict === v).length : rows.length})
            </button>
          ))}
        </div>
      )}
      <div className="overflow-x-auto rounded-md border border-zinc-800">
        <table aria-label={label} className="w-full min-w-[900px]">
          <thead className="border-b border-zinc-800 bg-zinc-900/60">
            <tr>
              <th scope="col" className={th}>{what}</th>
              <th scope="col" className={th}>Verdict</th>
              <th scope="col" className={th}>Test</th>
              <th scope="col" className={`${th} text-right`}>Statistic</th>
              <th scope="col" className={`${th} text-right`}>p-value</th>
              <th scope="col" className={`${th} text-right`}>Reference</th>
              <th scope="col" className={`${th} text-right`}>Current</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-zinc-800/70">
            {shown.map((r) => {
              const isOpen = open.has(r.id);
              const panel = `${base}-${rows.indexOf(r)}`;
              return (
                <Fragment key={r.id}>
                  <tr className="hover:bg-zinc-900/70">
                    <th scope="row" className={`${td} max-w-[22rem] text-left font-normal`}>
                      <button
                        type="button"
                        aria-expanded={isOpen}
                        aria-controls={isOpen ? panel : undefined}
                        onClick={() => toggle(r.id)}
                        className="flex min-h-7 max-w-full items-center gap-2 text-left text-zinc-100 hover:text-emerald-200"
                      >
                        <span aria-hidden className="w-3 shrink-0 font-mono text-zinc-400">
                          {isOpen ? "▾" : "▸"}
                        </span>
                        <span className="truncate font-medium" title={r.label}>
                          {r.label}
                        </span>
                        {r.sub && <span className="max-w-40 shrink-0 truncate text-[11px] text-zinc-400" title={r.sub}>{r.sub}</span>}
                      </button>
                    </th>
                    <td className={td}>
                      <VerdictBadge verdict={r.verdict} />
                      {withoutVerdict(r) && r.reason && <span className="mt-0.5 block max-w-64 whitespace-normal text-[11px] leading-4 text-zinc-400">{r.reason}</span>}
                    </td>
                    <td className={td}>{testLabel(r.test)}</td>
                    <td className={`${td} text-right`}>
                      <Mono>{formatNumber(r.statistic)}</Mono>
                      {typeof r.threshold === "number" && <span className="block text-[11px] text-zinc-400">limit {formatNumber(r.threshold)}</span>}
                    </td>
                    <td className={`${td} text-right`}>
                      <Mono>{formatP(r.p_adjusted ?? r.p_value)}</Mono>
                    </td>
                    <td className={`${td} text-right`}>
                      <Mono>{sideText(r.reference, r.ratio)}</Mono>
                    </td>
                    <td className={`${td} text-right`}>
                      <Mono>{sideText(r.current, r.ratio)}</Mono>
                    </td>
                  </tr>
                  {isOpen && (
                    <tr id={panel}>
                      <td colSpan={7} className="space-y-3 bg-zinc-900/30 px-4 py-3">
                        {r.reason && !withoutVerdict(r) && <p className="max-w-3xl text-xs text-zinc-300">{r.reason.charAt(0).toUpperCase() + r.reason.slice(1)}.</p>}
                        {typeof r.p_value === "number" && typeof r.p_adjusted === "number" && (
                          <p className="text-xs text-zinc-400">
                            p-value before the adjustment: <Mono className="text-zinc-300">{formatP(r.p_value)}</Mono>
                          </p>
                        )}
                        {r.histogram !== undefined && <Histogram name={r.label} histogram={r.histogram} />}
                        <SideSummary row={r} />
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
