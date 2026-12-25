import Link from "next/link";
import { formatShare, shortTime, type Timeline, type TimelinePoint } from "@/lib/drift";
import { VerdictBadge, verdictLabel } from "./ui";

/** One bar per report, oldest first, on a fixed 0 to 100% scale; the same values as text for who does not see them. */
export function TimelineBars({ label, points, dates = true }: { label: string; points: TimelinePoint[]; dates?: boolean }) {
  return (
    <>
      <ul className="sr-only" aria-label={`Drift over time of ${label}`}>
        {points.map((p) => (
          <li key={p.id}>
            {shortTime(p.at)}: {p.share === null ? verdictLabel(p.verdict) : `${formatShare(p.share)} of the tested columns drifted (${p.drifted} of ${p.tested})`}
          </li>
        ))}
      </ul>
      <div aria-hidden className={`flex items-end gap-0.5 border-b border-zinc-700 ${dates ? "h-14" : "h-8"}`}>
        {points.map((p) => (
          <div key={p.id} title={`${shortTime(p.at)} UTC\n${p.share === null ? verdictLabel(p.verdict) : `${p.drifted} of ${p.tested} columns drifted`}`} className="flex h-full max-w-8 flex-1 items-end justify-center hover:bg-zinc-800/60">
            {p.share === null ? (
              <span className="pb-0.5 font-mono text-[10px] leading-none text-zinc-400">—</span>
            ) : (
              <span className="w-full max-w-6 rounded-t-xs bg-sky-400/80" style={{ height: `max(2px, ${p.share * 100}%)` }} />
            )}
          </div>
        ))}
      </div>
      {dates && points.length > 0 && (
        <div aria-hidden className="mt-1 flex justify-between font-mono text-[10px] text-zinc-400">
          <span>{shortTime(points[0].at)}</span>
          {points.length > 1 && <span>{shortTime(points.at(-1)!.at)}</span>}
        </div>
      )}
    </>
  );
}

/** Share of drifted columns of each report of the same comparison, oldest to newest, on a fixed 0 to 100% scale. */
export function DriftTimeline({ line }: { line: Timeline }) {
  const last = line.points.at(-1)!;
  return (
    <li className="grid items-center gap-x-4 gap-y-2 rounded-md border border-zinc-800 bg-zinc-900/40 px-3 py-2.5 md:grid-cols-[14rem_1fr_13rem]">
      <div className="min-w-0">
        <p className="truncate font-medium text-zinc-100" title={line.label}>
          {line.label}
        </p>
        <p className="text-xs text-zinc-400">{line.points.length} reports</p>
      </div>
      <div className="min-w-0">
        <TimelineBars label={line.label} points={line.points} />
      </div>
      <div className="flex flex-wrap items-center gap-2 md:justify-end">
        <span className="text-xs text-zinc-400">
          Latest{" "}
          <Link href={`/drift/${encodeURIComponent(last.id)}`} aria-label={`Latest report of ${line.label}: ${formatShare(last.share)} drifted`} className="inline-block py-1 font-mono text-sm text-emerald-300 hover:underline">
            {formatShare(last.share)}
          </Link>
        </span>
        <VerdictBadge verdict={last.verdict} />
      </div>
    </li>
  );
}
