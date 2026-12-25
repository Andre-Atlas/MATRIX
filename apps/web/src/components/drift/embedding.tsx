import { formatNumber, formatP, type DriftEmbedding } from "@/lib/drift";
import { VerdictBadge } from "./ui";

/** Drift of the meaning of a text column: the texts are grouped by meaning and the groups of each side compared. */
export function EmbeddingResult({ name, result: r }: { name: string; result: DriftEmbedding }) {
  const facts: [string, string][] = [
    [`Distance between the groups (limit ${formatNumber(r.threshold)})`, formatNumber(r.jsd)],
    ["p-value", formatP(r.p_value)],
    ["PSI", formatNumber(r.psi)],
    ["Shift of the centre", formatNumber(r.centroid_drift)],
    ["Texts, reference / current", `${formatNumber(r.reference?.count)} / ${formatNumber(r.current?.count)}`],
  ];
  return (
    <div role="group" aria-label={`Meaning of ${name}`} className="mt-2 rounded-md border border-zinc-800 bg-zinc-900/40 px-3 py-2">
      <p className="flex flex-wrap items-center gap-2 text-sm text-zinc-100">
        <span className="font-medium">Meaning</span>
        <VerdictBadge verdict={r.verdict} />
        {r.reason && <span className="text-xs text-zinc-300">{r.reason}</span>}
      </p>
      <dl className="mt-1 flex flex-wrap gap-x-6 gap-y-1 text-xs">
        {facts.map(([label, value]) => (
          <div key={label} className="flex gap-1.5">
            <dt className="text-zinc-400">{label}</dt>
            <dd className="font-mono tabular-nums text-zinc-200">{value}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
