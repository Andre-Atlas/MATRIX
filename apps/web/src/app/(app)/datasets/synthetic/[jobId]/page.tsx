import Link from "next/link";
import { notFound } from "next/navigation";
import { apiGet, isNotFound } from "@/lib/api";
import { formatTimestamp } from "@/lib/format";
import { isDotParam } from "@/lib/path-segment";
import { discardReason, elapsedSeconds, EVOLUTIONS, secondsText, sourceText, type SyntheticJob } from "@/lib/synthetic";
import type { Dataset, ListResponse } from "@/lib/types";
import { StatusPoller } from "@/components/evals/status-poller";
import { primaryBtn } from "@/components/evals/ui";
import { EstimateFacts, Facts, GeneratorName, SyntheticStatusBadge } from "@/components/synthetic/ui";
import { Mono, td, th } from "@/components/ui";

export const dynamic = "force-dynamic";

/** Discards listed on the page; the server keeps up to 500. */
const SHOWN_DISCARDS = 100;
const h2 = "mb-2 text-[11px] font-medium uppercase tracking-wider text-zinc-400";
const card = "rounded-md border border-zinc-800 bg-zinc-900/30 p-3";

export default async function SyntheticJobPage({ params }: { params: Promise<{ jobId: string }> }) {
  const { jobId } = await params;
  if (isDotParam(jobId)) notFound();
  let job: SyntheticJob;
  try {
    job = await apiGet<SyntheticJob>(`/api/v1/synthetic/jobs/${encodeURIComponent(jobId)}`);
  } catch (e) {
    if (isNotFound(e)) notFound();
    throw e;
  }
  const datasets = await apiGet<ListResponse<Dataset>>("/api/v1/datasets");
  const nameOf = (id: string | null) => datasets.items.find((d) => d.id === id)?.name;
  const active = job.status === "queued" || job.status === "running";
  const elapsed = elapsedSeconds(job, Date.now());
  const { summary, estimate } = job;
  const discards = job.discards ?? [];
  const reasons = Object.entries(summary?.discarded_by_reason ?? {}).sort(([, a], [, b]) => b - a);

  return (
    <div className="space-y-4">
      <nav aria-label="Breadcrumb" className="mb-1 text-xs text-zinc-400">
        <Link href="/datasets" className="hover:text-zinc-200">
          Datasets
        </Link>{" "}
        /{" "}
        <Link href="/datasets/synthetic" className="hover:text-zinc-200">
          Synthetic
        </Link>{" "}
        / <Mono>{job.id}</Mono>
      </nav>
      <header className="flex flex-wrap items-center gap-3 border-b border-zinc-800 pb-3">
        <h1 className="truncate text-base font-semibold text-zinc-50">{job.name}</h1>
        <SyntheticStatusBadge status={job.status} />
        <GeneratorName job={job} />
        {active && <StatusPoller />}
        {job.output.dataset_id && (
          <Link href={`/datasets/${encodeURIComponent(job.output.dataset_id)}`} className={`${primaryBtn} ml-auto leading-7`}>
            Open dataset{nameOf(job.output.dataset_id) ? ` ${nameOf(job.output.dataset_id)}` : ""}
          </Link>
        )}
      </header>

      {job.status === "failed" && (
        <div role="alert" className="rounded-sm border border-red-900/70 bg-red-950/40 px-3 py-2 text-xs">
          <span className="font-medium text-red-300">Generation failed</span>
          <p className="mt-0.5 font-mono text-red-200">{job.error ?? "—"}</p>
        </div>
      )}
      {summary?.stopped === "deadline" && (
        <p className="rounded-sm border border-amber-600/60 bg-amber-950/50 px-3 py-2 text-xs text-amber-100">
          The time limit ended the job early: it kept {summary.kept} of the {summary.requested} pairs asked for.
        </p>
      )}

      <section aria-label="Progress" className={card}>
        <h2 className={h2}>Progress</h2>
        <Facts
          items={[
            ["Pairs kept", `${summary?.kept ?? "—"} / ${job.params.num_samples}`],
            ["Discarded", summary?.discarded ?? "—"],
            ["Attempts", summary?.attempts ?? "—"],
            ["Model calls made", summary?.calls_total ?? "—"],
            [active ? "Running for" : "Took", secondsText(elapsed)],
            ["Created (UTC)", formatTimestamp(job.created_at)],
          ]}
        />
        {active && (
          <p className="mt-2 text-xs text-zinc-400">
            {job.status === "queued" ? "Waiting for a worker." : "Generating."} The server counts pairs and discards only when the job ends.
          </p>
        )}
      </section>

      <section aria-label="Estimate" className={card}>
        <h2 className={h2}>Estimate before starting</h2>
        {estimate ? <EstimateFacts estimate={estimate} simulated={job.simulated} /> : <p className="text-xs text-zinc-400">—</p>}
        <p className="mt-2 text-xs text-zinc-400">
          {sourceText(job.source, job.source.type === "dataset_version" ? nameOf(job.source.dataset_id) : undefined)} · seed{" "}
          <Mono>{job.params.seed}</Mono> · passages of {job.params.chunk_chars} characters
        </p>
      </section>

      {summary && (
        <div className="grid gap-4 md:grid-cols-2">
          <section aria-label="Kept by kind of question" className={card}>
            <h2 className={h2}>Kept by kind of question</h2>
            <ul className="space-y-1 text-xs">
              {EVOLUTIONS.filter((e) => job.params.evolutions.includes(e)).map((e) => (
                <li key={e} className="flex justify-between gap-4">
                  <span className="font-mono text-zinc-200">{e}</span>
                  <Mono>{summary.kept_by_evolution[e] ?? "—"}</Mono>
                </li>
              ))}
            </ul>
          </section>
          <section aria-label="Discarded by reason" className={card}>
            <h2 className={h2}>Discarded by reason</h2>
            {reasons.length === 0 ? (
              <p className="text-xs text-zinc-400">No pair was discarded.</p>
            ) : (
              <ul className="space-y-1 text-xs">
                {reasons.map(([reason, n]) => (
                  <li key={reason} className="flex justify-between gap-4">
                    <span className="text-zinc-200">{discardReason(reason)}</span>
                    <Mono>{n}</Mono>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      )}

      {discards.length > 0 && (
        <section aria-label="Discarded pairs">
          <h2 className={h2}>Discarded pairs</h2>
          <div tabIndex={0} role="region" aria-label="Discarded pairs table" className="overflow-x-auto rounded-md border border-zinc-800 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400">
            <table className="w-full min-w-[820px]">
              <thead className="border-b border-zinc-800 bg-zinc-900/60">
                <tr>
                  <th className={`${th} text-right`}>Attempt</th>
                  <th className={th}>Kind</th>
                  <th className={th}>Why</th>
                  <th className={th}>Question</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-800/70">
                {discards.slice(0, SHOWN_DISCARDS).map((d) => (
                  <tr key={d.attempt}>
                    <td className={`${td} text-right align-top`}>
                      <Mono>{d.attempt + 1}</Mono>
                    </td>
                    <td className={`${td} align-top font-mono text-xs text-zinc-300`}>{d.evolution}</td>
                    <td className="px-3 py-1.5 align-top text-xs text-zinc-200">
                      {discardReason(d.reason)}
                      {d.detail && <span className="block text-[11px] text-zinc-400">{d.detail}</span>}
                    </td>
                    <td className="px-3 py-1.5 align-top text-xs text-zinc-200">{d.question || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {(summary?.discarded ?? discards.length) > Math.min(discards.length, SHOWN_DISCARDS) && (
            <p className="mt-1 text-[11px] text-zinc-400">
              Showing {Math.min(discards.length, SHOWN_DISCARDS)} of {summary?.discarded ?? discards.length}.
            </p>
          )}
        </section>
      )}
    </div>
  );
}
