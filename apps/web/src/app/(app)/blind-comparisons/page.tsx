import Link from "next/link";
import { apiGet } from "@/lib/api";
import type { BlindComparison } from "@/lib/blind-comparison";
import { formatTimestamp } from "@/lib/format";
import type { ExperimentListItem, ListResponse } from "@/lib/types";
import { EmptyState, Mono, PageHeader, td, th } from "@/components/ui";
import { CreateBlindComparisonForm } from "@/components/blind/create-form";
import { ComparisonStatusBadge } from "@/components/blind/ui";
import { SectionTabs } from "@/components/section-tabs";

export const dynamic = "force-dynamic";

export default async function BlindComparisonsPage({ searchParams }: { searchParams: Promise<{ a?: string }> }) {
  const [{ a }, data, experiments] = await Promise.all([
    searchParams,
    apiGet<{ items: BlindComparison[] }>("/api/v1/blind-comparisons", { limit: 100 }),
    apiGet<ListResponse<ExperimentListItem>>("/api/v1/experiments"),
  ]);
  const expName = new Map(experiments.items.map((e) => [e.id, e.name]));
  const side = (experiment: string, variant: string) => (
    <>
      <span className="block font-mono text-xs text-zinc-100">{variant}</span>
      <span className="block max-w-64 truncate text-[11px] text-zinc-400">{expName.get(experiment) ?? experiment}</span>
    </>
  );

  return (
    <div>
      <SectionTabs section="experiments" current="blind" />
      <PageHeader title="Blind comparison" subtitle="Vote on two answers to the same item without knowing which variant wrote which" />
      <CreateBlindComparisonForm experiments={experiments.items} initialA={typeof a === "string" ? a : undefined} />
      {data.items.length === 0 ? (
        <EmptyState title="No comparisons yet">Pick two variants that ran on the same dataset and start voting.</EmptyState>
      ) : (
        <div className="overflow-x-auto rounded-md border border-zinc-800">
          <table aria-label="Blind comparisons" className="w-full min-w-[980px]">
            <thead className="border-b border-zinc-800 bg-zinc-900/60">
              <tr>
                <th className={th}>Name</th>
                <th className={th}>Status</th>
                <th className={th}>A</th>
                <th className={th}>B</th>
                <th className={`${th} text-right`}>Pairs</th>
                <th className={th}>Created (UTC)</th>
                <th className={th}>Finished (UTC)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-800/70">
              {data.items.map((c) => (
                <tr key={c.id} className="hover:bg-zinc-900/70">
                  <td className={`${td} max-w-[20rem] truncate`} title={c.name}>
                    <Link href={`/blind-comparisons/${encodeURIComponent(c.id)}`} className="font-medium text-emerald-300 hover:underline">
                      {c.name}
                    </Link>
                  </td>
                  <td className={td}>
                    <ComparisonStatusBadge status={c.status} />
                  </td>
                  <td className={td}>{side(c.experiment_a, c.variant_a)}</td>
                  <td className={td}>{side(c.experiment_b, c.variant_b)}</td>
                  <td className={`${td} text-right`}>
                    <Mono>{c.pair_count}</Mono>
                  </td>
                  <td className={td}>
                    <Mono className="text-xs text-zinc-400">{formatTimestamp(c.created_at)}</Mono>
                  </td>
                  <td className={td}>
                    <Mono className="text-xs text-zinc-400">{c.completed_at ? formatTimestamp(c.completed_at) : "—"}</Mono>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
