import Link from "next/link";
import { notFound } from "next/navigation";
import { apiGet, isNotFound } from "@/lib/api";
import { formatPValue, type BlindComparisonDetail, type BlindResults } from "@/lib/blind-comparison";
import { formatPercent, formatTimestamp } from "@/lib/format";
import { isDotParam } from "@/lib/path-segment";
import type { ExperimentListItem, ListResponse } from "@/lib/types";
import { Kpi, Mono, PageHeader, td, th } from "@/components/ui";
import { primaryBtn } from "@/components/evals/ui";
import { ComparisonStatusBadge, ProgressBar, SideTag, VerdictLine, WinRateInterval } from "@/components/blind/ui";

export const dynamic = "force-dynamic";

const outputHref = (experiment: string, item: string, variant: string) =>
  `/experiments/${encodeURIComponent(experiment)}?${new URLSearchParams({ item, variant })}`;

function Results({ c, results }: { c: BlindComparisonDetail; results: BlindResults }) {
  return (
    <>
      <section aria-labelledby="result-h" className="mb-6 space-y-4 rounded-md border border-zinc-800 p-4">
        <h2 id="result-h" className="sr-only">
          Result
        </h2>
        <VerdictLine results={results} />
        <WinRateInterval results={results} />
        <div className="grid grid-cols-2 gap-2 md:grid-cols-3 xl:grid-cols-6">
          <Kpi label="A wins" value={results.wins_a} />
          <Kpi label="B wins" value={results.wins_b} />
          <Kpi label="Ties" value={results.ties} />
          <Kpi label="A win rate" value={results.win_rate_a === null ? "—" : formatPercent(results.win_rate_a, 0)} sub="ties left out" />
          <Kpi
            label="95% interval"
            value={results.ci95 ? `${formatPercent(results.ci95.low, 0)}–${formatPercent(results.ci95.high, 0)}` : "—"}
            sub="Wilson"
          />
          <Kpi label="p-value" value={formatPValue(results.p_value) ?? "—"} sub="sign test" />
        </div>
      </section>

      <section aria-labelledby="items-h">
        <h2 id="items-h" className="mb-2 text-sm font-semibold text-zinc-100">
          Item by item
        </h2>
        <div className="overflow-x-auto rounded-md border border-zinc-800">
          <table className="w-full min-w-[860px]">
            <thead className="border-b border-zinc-800 bg-zinc-900/60">
              <tr>
                <th className={`${th} text-right`}>Pair</th>
                <th className={th}>Item</th>
                <th className={th}>X was</th>
                <th className={th}>Preferred</th>
                <th className={`${th} text-right`}>A / tie / B</th>
                <th className={th}>Outputs</th>
                <th className={th}>Comments</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-800/70">
              {results.by_item.map((r) => (
                <tr key={r.item_id}>
                  <td className={`${td} text-right`}>
                    <Mono>{r.position + 1}</Mono>
                  </td>
                  <td className={td}>
                    <Mono className="text-xs text-zinc-300">{r.item_id}</Mono>
                  </td>
                  <td className={td}>
                    <SideTag side={r.x_is} />
                  </td>
                  <td className={td}>{r.winner === null ? "—" : r.winner === "tie" ? "Tie" : <SideTag side={r.winner} />}</td>
                  <td className={`${td} text-right`}>
                    <Mono>
                      {r.votes.a} / {r.votes.tie} / {r.votes.b}
                    </Mono>
                  </td>
                  <td className={`${td} text-xs`}>
                    <Link href={outputHref(c.experiment_a, r.item_id, c.variant_a)} aria-label={`Output of A for ${r.item_id}`} className="text-emerald-300 hover:underline">
                      A
                    </Link>
                    <span aria-hidden className="px-1.5 text-zinc-400">
                      ·
                    </span>
                    <Link href={outputHref(c.experiment_b, r.item_id, c.variant_b)} aria-label={`Output of B for ${r.item_id}`} className="text-emerald-300 hover:underline">
                      B
                    </Link>
                  </td>
                  <td className="max-w-md px-3 py-1.5 align-middle text-xs text-zinc-300">
                    {r.comments.length === 0
                      ? "—"
                      : r.comments.map((m, i) => (
                          <p key={i} className="wrap-break-word">
                            <span className="text-zinc-400">{m.winner === "tie" ? "Tie" : `For ${m.winner.toUpperCase()}`}:</span> {m.comment}
                          </p>
                        ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}

export default async function BlindComparisonPage({ params }: { params: Promise<{ comparisonId: string }> }) {
  const { comparisonId } = await params;
  if (isDotParam(comparisonId)) notFound();
  const id = decodeURIComponent(comparisonId);
  let c: BlindComparisonDetail;
  let experiments: ListResponse<ExperimentListItem>;
  try {
    [c, experiments] = await Promise.all([
      apiGet<BlindComparisonDetail>(`/api/v1/blind-comparisons/${encodeURIComponent(id)}`),
      apiGet<ListResponse<ExperimentListItem>>("/api/v1/experiments"),
    ]);
  } catch (e) {
    if (isNotFound(e)) notFound();
    throw e;
  }
  const expName = new Map(experiments.items.map((e) => [e.id, e.name]));
  const done = c.status === "done" && c.results !== null;

  return (
    <div>
      <nav aria-label="Breadcrumb" className="mb-1 text-xs text-zinc-400">
        <Link href="/blind-comparisons" className="hover:text-zinc-200">
          Blind comparison
        </Link>{" "}
        / <span className="text-zinc-300">{c.name}</span>
      </nav>
      <PageHeader
        title={c.name}
        subtitle={
          <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <ComparisonStatusBadge status={c.status} />
            <Mono className="text-xs">{formatTimestamp(c.created_at)}</Mono>
          </span>
        }
        actions={
          done ? undefined : (
            <Link href={`/blind-comparisons/${encodeURIComponent(c.id)}/vote`} className={`${primaryBtn} leading-7`}>
              {c.progress.my_votes > 0 ? "Keep voting" : "Vote"}
            </Link>
          )
        }
      />

      <dl className="mb-6 grid gap-2 md:grid-cols-2">
        {(["a", "b"] as const).map((side) => {
          const experiment = side === "a" ? c.experiment_a : c.experiment_b;
          const name = expName.get(experiment) ?? experiment;
          return (
            <div key={side} className="rounded-md border border-zinc-800 bg-zinc-900/40 px-3 py-2">
              <dt>
                <SideTag side={side} />
              </dt>
              <dd className="mt-0.5">
                <span className="block font-mono text-xs text-zinc-100">{side === "a" ? c.variant_a : c.variant_b}</span>
                {done ? (
                  <Link href={`/experiments/${encodeURIComponent(experiment)}`} className="text-xs text-emerald-300 hover:underline">
                    {name}
                  </Link>
                ) : (
                  <span className="text-xs text-zinc-400">{name}</span>
                )}
              </dd>
            </div>
          );
        })}
      </dl>

      {done && c.results ? (
        <Results c={c} results={c.results} />
      ) : (
        <section aria-label="Progress" className="max-w-2xl space-y-3 rounded-md border border-zinc-800 p-4">
          <ProgressBar progress={c.progress} />
          <p className="text-zinc-300">
            <Mono>{c.progress.votes}</Mono> {c.progress.votes === 1 ? "vote" : "votes"} so far, <Mono>{c.progress.my_votes}</Mono> of them yours. The result, and which answer
            was A or B, shows up once every pair has {c.votes_per_item === 1 ? "its vote" : `its ${c.votes_per_item} votes`}.
          </p>
          <p className="text-xs text-zinc-400">
            Until then, leave the outputs of the two experiments closed: seeing them would tell you which answer is which.
          </p>
        </section>
      )}
      {c.skipped > 0 && (
        <p className="mt-4 text-xs text-zinc-400">
          {c.skipped} {c.skipped === 1 ? "item was" : "items were"} left out because only one side answered.
        </p>
      )}
    </div>
  );
}
