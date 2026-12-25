import Link from "next/link";
import { driftedText, formatShare, shortTime, sourceDetail, sourceTitle, type DriftReport, type PinnedSource } from "@/lib/drift";
import { Mono, td, th } from "@/components/ui";
import { ExperimentStatusBadge } from "@/components/evals/ui";
import { VerdictBadge } from "./ui";

function Source({ source }: { source: PinnedSource }) {
  return (
    <>
      <span className="block max-w-64 truncate text-zinc-200" title={sourceTitle(source)}>
        {sourceTitle(source)}
      </span>
      <span className="block max-w-64 truncate text-[11px] text-zinc-400" title={sourceDetail(source)}>
        {sourceDetail(source)}
      </span>
    </>
  );
}

export function ReportsTable({ reports, labelledBy }: { reports: DriftReport[]; labelledBy: string }) {
  return (
    <div className="overflow-x-auto rounded-md border border-zinc-800">
      <table aria-labelledby={labelledBy} className="w-full min-w-[1080px]">
        <thead className="border-b border-zinc-800 bg-zinc-900/60">
          <tr>
            <th className={th}>Name</th>
            <th className={th}>Status</th>
            <th className={th}>Verdict</th>
            <th className={`${th} text-right`}>Drifted columns</th>
            <th className={`${th} text-right`}>Quality issues</th>
            <th className={th}>Reference</th>
            <th className={th}>Current</th>
            <th className={th}>Created (UTC)</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-zinc-800/70">
          {reports.map((r) => (
            <tr key={r.id} className="hover:bg-zinc-900/70">
              <td className={`${td} max-w-[20rem] truncate`} title={r.name}>
                <Link href={`/drift/${encodeURIComponent(r.id)}`} className="font-medium text-emerald-300 hover:underline">
                  {r.name}
                </Link>
              </td>
              <td className={td}>
                <ExperimentStatusBadge status={r.status} />
              </td>
              <td className={td}>
                <VerdictBadge verdict={r.summary?.verdict} />
              </td>
              <td className={`${td} text-right`}>
                <Mono>{driftedText(r.summary)}</Mono>
                {typeof r.summary?.share === "number" && <Mono className="ml-2 text-xs text-zinc-400">{formatShare(r.summary.share)}</Mono>}
              </td>
              <td className={`${td} text-right`}>
                <Mono>{r.summary?.quality_issues ?? "—"}</Mono>
              </td>
              <td className={td}>
                <Source source={r.config.reference} />
              </td>
              <td className={td}>
                <Source source={r.config.current} />
              </td>
              <td className={td}>
                <Mono className="text-xs text-zinc-400">{shortTime(r.created_at)}</Mono>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
