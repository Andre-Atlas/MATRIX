import Link from "next/link";
import { notFound } from "next/navigation";
import { apiGet, isNotFound } from "@/lib/api";
import { isDotParam } from "@/lib/path-segment";
import { PageHeader } from "@/components/ui";
import { BlindVoting } from "@/components/blind/voting";

export const dynamic = "force-dynamic";

/** Only the id reaches this screen: the name, the experiments and the variants stay out of the page and its payload. */
export default async function BlindVotePage({ params }: { params: Promise<{ comparisonId: string }> }) {
  const { comparisonId } = await params;
  if (isDotParam(comparisonId)) notFound();
  const id = decodeURIComponent(comparisonId);
  try {
    await apiGet<unknown>(`/api/v1/blind-comparisons/${encodeURIComponent(id)}`);
  } catch (e) {
    if (isNotFound(e)) notFound();
    throw e;
  }
  return (
    <div>
      <PageHeader
        title="Which answer is better?"
        subtitle="X and Y were drawn at random for this pair. The next pair can be the other way round."
        actions={
          <Link href={`/blind-comparisons/${encodeURIComponent(id)}`} className="text-xs text-zinc-300 hover:text-zinc-100 hover:underline">
            Stop for now
          </Link>
        }
      />
      <BlindVoting comparisonId={id} />
    </div>
  );
}
