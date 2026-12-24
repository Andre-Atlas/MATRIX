import type { BlindComparison, BlindProgress, BlindResults } from "@/lib/blind-comparison";
import { completeShare, verdict } from "@/lib/blind-comparison";
import { formatPercent } from "@/lib/format";
import { variantColor } from "@/components/evals/ui";

/** Colour of a side once the result is out; the letter always goes with it. */
export const SIDE_COLOR = { a: variantColor(0), b: variantColor(1) } as const;

export function ComparisonStatusBadge({ status }: { status: BlindComparison["status"] }) {
  const done = status === "done";
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-sm border px-1.5 text-[11px] leading-4 ${
        done ? "border-emerald-800/60 bg-emerald-950/40 text-emerald-300" : "border-sky-800/70 bg-sky-950/40 text-sky-300"
      }`}
    >
      <span aria-hidden className={`h-1.5 w-1.5 rounded-full ${done ? "bg-emerald-400" : "bg-sky-400"}`} />
      {done ? "done" : "voting"}
    </span>
  );
}

export function SideTag({ side }: { side: "a" | "b" }) {
  return (
    <span className="inline-flex items-center gap-1 font-mono text-xs font-semibold text-zinc-100">
      <span aria-hidden className="h-2 w-2 shrink-0 rounded-xs" style={{ background: SIDE_COLOR[side] }} />
      {side.toUpperCase()}
    </span>
  );
}

export function ProgressBar({ progress, label = "Pairs with all their votes" }: { progress: BlindProgress; label?: string }) {
  const share = completeShare(progress);
  return (
    <div className="flex items-center gap-3">
      <div
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={progress.items}
        aria-valuenow={Math.min(progress.items_complete, progress.items)}
        aria-valuetext={`${progress.items_complete} of ${progress.items} pairs`}
        className="h-1.5 min-w-24 flex-1 overflow-hidden rounded-full bg-zinc-800"
      >
        <div className="h-full rounded-full bg-emerald-400" style={{ width: `${share * 100}%` }} />
      </div>
      <span className="shrink-0 font-mono text-xs tabular-nums text-zinc-300">
        {progress.items_complete} of {progress.items} pairs
      </span>
    </div>
  );
}

/** Win rate of A with its 95% interval on a 0 to 100% line; 50% (no preference) is marked. */
export function WinRateInterval({ results }: { results: Pick<BlindResults, "win_rate_a" | "ci95"> }) {
  const { win_rate_a: rate, ci95 } = results;
  if (rate === null || ci95 === null) return null;
  const text = `A won ${formatPercent(rate, 0)} of the decisive votes, 95% interval ${formatPercent(ci95.low, 0)} to ${formatPercent(ci95.high, 0)}`;
  return (
    <div role="img" aria-label={text} className="max-w-xl">
      <div className="relative h-8" aria-hidden>
        <div className="absolute inset-x-0 top-1/2 h-px bg-zinc-700" />
        <div className="absolute inset-y-0 left-1/2 w-px bg-zinc-500" />
        <div
          className="absolute top-1/2 h-2 -translate-y-1/2 rounded-full bg-zinc-400/60"
          style={{ left: `${ci95.low * 100}%`, width: `${Math.max(0.5, (ci95.high - ci95.low) * 100)}%` }}
        />
        <div
          className="absolute top-1/2 h-4 w-1.5 -translate-x-1/2 -translate-y-1/2 rounded-xs bg-zinc-50"
          style={{ left: `${rate * 100}%` }}
        />
      </div>
      <div className="flex justify-between text-[11px] text-zinc-400" aria-hidden>
        <span>0% · all B</span>
        <span>50%</span>
        <span>100% · all A</span>
      </div>
    </div>
  );
}

export function VerdictLine({ results }: { results: BlindResults }) {
  const v = verdict(results);
  return (
    <p className="flex flex-wrap items-center gap-2 text-sm font-medium text-zinc-50">
      {v.winner && <SideTag side={v.winner} />}
      <span>{v.text}</span>
    </p>
  );
}
