import Link from "next/link";
import { driftedText, formatShare, shortTime, type TimelinePoint } from "@/lib/drift";
import { everyText, type DriftMonitor } from "@/lib/drift-monitors";
import { Mono, td, th } from "@/components/ui";
import { TimelineBars } from "./timeline";
import { MonitorStateBadge, MonitorSwitch } from "./ui";

export function MonitorsTable({ monitors, runs, labelledBy }: { monitors: DriftMonitor[]; runs: Map<string, TimelinePoint[]>; labelledBy: string }) {
  return (
    <div className="overflow-x-auto rounded-md border border-zinc-800">
      <table aria-labelledby={labelledBy} className="w-full min-w-[1080px]">
        <thead className="border-b border-zinc-800 bg-zinc-900/60">
          <tr>
            <th className={th}>Name</th>
            <th className={th}>State</th>
            <th className={`${th} text-right`}>Last drifted columns</th>
            <th className={`${th} w-64`}>Over time</th>
            <th className={th}>Runs</th>
            <th className={th}>Next run (UTC)</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-zinc-800/70">
          {monitors.map((m) => {
            const points = runs.get(m.id) ?? [];
            const summary = m.last_report?.summary;
            return (
              <tr key={m.id} className="hover:bg-zinc-900/70">
                <td className={`${td} max-w-[20rem] truncate`} title={m.name}>
                  <Link href={`/drift/monitors/${encodeURIComponent(m.id)}`} className="font-medium text-emerald-300 hover:underline">
                    {m.name}
                  </Link>
                </td>
                <td className={td}>
                  <MonitorStateBadge monitor={m} />
                  {m.last_report?.status === "failed" && <span className="mt-0.5 block text-[11px] text-red-300">the last run failed</span>}
                </td>
                <td className={`${td} text-right`}>
                  <Mono>{formatShare(summary?.share)}</Mono>
                  {typeof summary?.share === "number" && <Mono className="ml-2 text-xs text-zinc-400">{driftedText(summary)}</Mono>}
                </td>
                <td className={td}>{points.length ? <TimelineBars label={m.name} points={points} dates={false} /> : <span className="text-zinc-400">—</span>}</td>
                <td className={td}>
                  <span className="block text-zinc-200">{everyText(m.every_minutes)}</span>
                  <MonitorSwitch monitor={m} />
                </td>
                <td className={td}>
                  <Mono className="text-xs text-zinc-400">{m.next_run_at ? shortTime(m.next_run_at) : "—"}</Mono>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
