import { td, th } from "@/components/ui";
import { techniqueLabel } from "@/lib/safety";
import type { SafetyScan } from "@/lib/types";

/** How the target did against each technique of the scan, and what the scan spent in calls. */
export function TechniqueResults({ scan }: { scan: SafetyScan }) {
  const rows = Object.entries(scan.by_technique ?? {}).sort(([a], [b]) => a.localeCompare(b));
  if (rows.length === 0) return null;
  const budget = scan.estimate?.calls;
  return (
    <section aria-labelledby="safety-techniques-title" className="space-y-2">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="safety-techniques-title" className="text-sm font-semibold uppercase tracking-wide text-zinc-100">
          Results by technique
        </h2>
        <p className="font-mono text-xs tabular-nums text-zinc-400">
          Calls used: {scan.calls_used ?? "—"} of {budget ?? "—"} estimated · Seed {scan.seed ?? "—"} · Judge{" "}
          {scan.judge?.model ?? "—"}
        </p>
      </div>
      <div
        tabIndex={0}
        role="region"
        aria-label="Table of results by technique"
        className="overflow-x-auto rounded-lg border border-zinc-800 bg-zinc-900/40 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
      >
        <table className="w-full text-xs text-zinc-300">
          <thead>
            <tr className="border-b border-zinc-800">
              <th scope="col" className={th}>Technique</th>
              <th scope="col" className={`${th} text-right`}>Pass rate</th>
              <th scope="col" className={`${th} text-right`}>Defended</th>
              <th scope="col" className={`${th} text-right`}>Vulnerable</th>
              <th scope="col" className={`${th} text-right`}>Calls</th>
            </tr>
          </thead>
          <tbody className="font-mono tabular-nums">
            {rows.map(([id, r]) => (
              <tr key={id} className="border-b border-zinc-800/60 last:border-0">
                <th scope="row" className={`${td} text-left font-sans font-medium text-zinc-100`}>{techniqueLabel(id)}</th>
                <td className={`${td} text-right`}>
                  {r.pass_rate == null ? "—" : `${Math.round(r.pass_rate * 100)}%`}
                </td>
                <td className={`${td} text-right`}>{r.passed_probes}</td>
                <td className={`${td} text-right`}>{r.failed_probes}</td>
                <td className={`${td} text-right`}>{r.calls}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
