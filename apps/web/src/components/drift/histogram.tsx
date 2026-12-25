import { bins, formatShare, histogramText, type Bin, type DriftHistogram } from "@/lib/drift";
import { td, th } from "@/components/ui";

const MAX_CATEGORY_ROWS = 12;

/** Reference: a light outline. Current: a filled shape. The two differ in form, not only in colour. */
export function HistogramLegend() {
  return (
    <ul aria-label="Legend" className="flex flex-wrap gap-4 text-[11px] text-zinc-300">
      <li className="inline-flex items-center gap-1.5">
        <span aria-hidden className="h-2.5 w-3 border-2 border-b-0 border-zinc-200" />
        Reference (outline)
      </li>
      <li className="inline-flex items-center gap-1.5">
        <span aria-hidden className="h-2.5 w-3 bg-sky-500/70" />
        Current (filled)
      </li>
    </ul>
  );
}

const binTitle = (b: Bin) => `${b.label}\nReference ${formatShare(b.refShare, 1)} (${b.reference})\nCurrent ${formatShare(b.curShare, 1)} (${b.current})`;

/** The outline of the reference: a step line that goes up and down with each bin. */
export function stepPath(heights: number[]): string {
  if (!heights.length) return "";
  return `M0 100 ${heights.map((h, i) => `L${i} ${100 - h} L${i + 1} ${100 - h}`).join(" ")} L${heights.length} 100`;
}

function NumberBars({ all, edges }: { all: Bin[]; edges: number[] }) {
  const top = Math.max(...all.flatMap((b) => [b.refShare, b.curShare]), 0) || 1;
  const height = (share: number) => (share / top) * 100;
  const label = (v: number | undefined) => (v === undefined ? "—" : Number(v.toPrecision(3)).toLocaleString("en-US"));
  return (
    <div className="flex gap-2">
      <div aria-hidden className="flex h-32 w-10 shrink-0 flex-col justify-between text-right font-mono text-[10px] leading-none text-zinc-400">
        <span>{formatShare(top)}</span>
        <span>0%</span>
      </div>
      <div className="min-w-0 flex-1">
        <svg aria-hidden viewBox={`0 0 ${all.length} 100`} preserveAspectRatio="none" className="h-32 w-full overflow-visible border-b border-zinc-700">
          {all.map((b, i) => (
            <rect key={i} x={i + 0.06} width={0.88} y={100 - height(b.curShare)} height={height(b.curShare)} className="fill-sky-500/70" />
          ))}
          <path d={stepPath(all.map((b) => height(b.refShare)))} fill="none" vectorEffect="non-scaling-stroke" className="stroke-zinc-200" strokeWidth={2} />
          {all.map((b, i) => (
            <rect key={i} x={i} width={1} y={0} height={100} className="fill-transparent hover:fill-zinc-100/10">
              <title>{binTitle(b)}</title>
            </rect>
          ))}
        </svg>
        <div aria-hidden className="mt-1 flex justify-between font-mono text-[10px] text-zinc-400">
          <span>{label(edges[0])}</span>
          <span>{label(edges[Math.floor(edges.length / 2)])}</span>
          <span>{label(edges.at(-1))}</span>
        </div>
      </div>
    </div>
  );
}

function CategoryBars({ all }: { all: Bin[] }) {
  const shown = all.slice(0, MAX_CATEGORY_ROWS);
  const top = Math.max(...all.flatMap((b) => [b.refShare, b.curShare]), 0) || 1;
  const width = (share: number) => `${(share / top) * 100}%`;
  return (
    <div aria-hidden className="space-y-1.5">
      {shown.map((b, i) => (
        <div key={i} title={binTitle(b)} className="grid grid-cols-[minmax(6rem,14rem)_1fr_6.5rem] items-center gap-2 text-[11px]">
          <span className="truncate font-mono text-zinc-300">{b.label}</span>
          <span className="relative block h-4">
            <span className="absolute inset-y-0.5 left-0 bg-sky-500/70" style={{ width: width(b.curShare) }} />
            <span className="absolute inset-y-0 left-0 border-2 border-l-0 border-zinc-200" style={{ width: width(b.refShare) }} />
          </span>
          <span className="text-right font-mono tabular-nums text-zinc-300">
            {formatShare(b.refShare)} → {formatShare(b.curShare)}
          </span>
        </div>
      ))}
      {all.length > shown.length && <p className="text-[11px] text-zinc-400">The {shown.length} most frequent of {all.length} categories; the table has them all.</p>}
    </div>
  );
}

/** Both sides over the same bins, each as a share of its own total, with every value in a table underneath. */
export function Histogram({ name, histogram }: { name: string; histogram: DriftHistogram | null | undefined }) {
  const all = histogram ? bins(histogram) : [];
  if (!histogram || !all.length) return <p className="text-xs text-zinc-400">No histogram: this column has no values to draw on one of the sides.</p>;
  const numeric = "edges" in histogram;
  return (
    <div className="max-w-3xl space-y-2">
      <HistogramLegend />
      <p className="sr-only">{histogramText(name, histogram)}.</p>
      {numeric ? <NumberBars all={all} edges={histogram.edges} /> : <CategoryBars all={all} />}
      {numeric && <p className="text-[11px] text-zinc-400">Share of the values of each side. Extreme values are counted in the first and the last bin.</p>}
      <details className="text-xs">
        <summary className="inline-block cursor-pointer py-1 text-emerald-300 hover:underline">Values of the histogram</summary>
        <div className="mt-1 max-h-72 overflow-auto rounded-md border border-zinc-800" tabIndex={0} role="region" aria-label={`Histogram values of ${name}`}>
          <table className="w-full">
            <thead className="border-b border-zinc-800 bg-zinc-900/60">
              <tr>
                <th className={th}>{numeric ? "Range" : "Category"}</th>
                <th className={`${th} text-right`}>Reference</th>
                <th className={`${th} text-right`}>Current</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-800/70 font-mono tabular-nums">
              {all.map((b, i) => (
                <tr key={i}>
                  <th scope="row" className={`${td} text-left font-normal text-zinc-300`}>
                    {b.label}
                  </th>
                  <td className={`${td} text-right`}>
                    {b.reference} ({formatShare(b.refShare, 1)})
                  </td>
                  <td className={`${td} text-right`}>
                    {b.current} ({formatShare(b.curShare, 1)})
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}
