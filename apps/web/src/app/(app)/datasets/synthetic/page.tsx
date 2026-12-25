import Link from "next/link";
import { apiGet } from "@/lib/api";
import { formatTimestamp } from "@/lib/format";
import { sourceText, type SyntheticJob } from "@/lib/synthetic";
import type { Dataset, ListResponse } from "@/lib/types";
import { StatusPoller } from "@/components/evals/status-poller";
import { CreateSyntheticForm } from "@/components/synthetic/create-form";
import { GeneratorName, SyntheticStatusBadge } from "@/components/synthetic/ui";
import { EmptyState, Mono, PageHeader, td, th } from "@/components/ui";

export const dynamic = "force-dynamic";

export default async function SyntheticJobsPage() {
  const [jobs, datasets] = await Promise.all([
    apiGet<{ items: SyntheticJob[] }>("/api/v1/synthetic/jobs", { limit: 100 }),
    apiGet<ListResponse<Dataset>>("/api/v1/datasets"),
  ]);
  const names = new Map(datasets.items.map((d) => [d.id, d.name]));
  const active = jobs.items.some((j) => j.status === "queued" || j.status === "running");
  return (
    <div>
      <nav aria-label="Breadcrumb" className="mb-1 text-xs text-zinc-400">
        <Link href="/datasets" className="hover:text-zinc-200">
          Datasets
        </Link>{" "}
        / Synthetic
      </nav>
      <PageHeader
        title="Synthetic datasets"
        subtitle="Questions and reference answers written by a local model from your own texts, each one checked before it is kept"
        actions={active ? <StatusPoller /> : undefined}
      />
      <CreateSyntheticForm datasets={datasets.items} />
      {jobs.items.length === 0 ? (
        <EmptyState title="No jobs yet">Paste a text above and estimate the calls to start the first one.</EmptyState>
      ) : (
        <div tabIndex={0} role="region" aria-label="Jobs" className="overflow-x-auto rounded-md border border-zinc-800 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400">
          <table aria-label="Synthetic jobs" className="w-full min-w-[980px]">
            <thead className="border-b border-zinc-800 bg-zinc-900/60">
              <tr>
                <th className={th}>Name</th>
                <th className={th}>Status</th>
                <th className={th}>Source</th>
                <th className={th}>Generator</th>
                <th className={`${th} text-right`}>Kept / asked</th>
                <th className={`${th} text-right`}>Discarded</th>
                <th className={th}>Created (UTC)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-800/70">
              {jobs.items.map((j) => (
                <tr key={j.id} className="hover:bg-zinc-900/70">
                  <td className={`${td} max-w-[20rem] truncate`} title={j.name}>
                    <Link href={`/datasets/synthetic/${encodeURIComponent(j.id)}`} className="font-medium text-emerald-300 hover:underline">
                      {j.name}
                    </Link>
                  </td>
                  <td className={td}>
                    <SyntheticStatusBadge status={j.status} />
                  </td>
                  <td className={`${td} max-w-[18rem] truncate text-xs text-zinc-300`}>
                    {sourceText(j.source, j.source.type === "dataset_version" ? names.get(j.source.dataset_id) : undefined)}
                  </td>
                  <td className={td}>
                    <GeneratorName job={j} />
                  </td>
                  <td className={`${td} text-right`}>
                    <Mono>
                      {j.summary?.kept ?? "—"} / {j.params.num_samples}
                    </Mono>
                  </td>
                  <td className={`${td} text-right`}>
                    <Mono>{j.summary?.discarded ?? "—"}</Mono>
                  </td>
                  <td className={td}>
                    <Mono className="text-xs text-zinc-400">{formatTimestamp(j.created_at)}</Mono>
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
