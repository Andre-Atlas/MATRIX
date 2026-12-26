import Link from "next/link";
import { apiGet } from "@/lib/api";
import type { VectorDriftResponse } from "@/lib/types";
import { adaptVectorsData, isForbidden, vectorBusyInfo } from "@/lib/vectors";
import { SectionTabs } from "@/components/section-tabs";
import { PageHeader } from "@/components/ui";
import { EmbeddingDrift } from "@/components/vectors/embedding-drift";
import { VectorsBusy } from "@/components/vectors/vectors-busy";

export const dynamic = "force-dynamic";

/** Drift of the embeddings of this project's traces, next to the drift of its tables and texts. */
export default async function EmbeddingDriftPage() {
  let body: React.ReactNode;
  try {
    const raw = await apiGet<VectorDriftResponse>("/api/v1/vectors/drift");
    body = <EmbeddingDrift drift={adaptVectorsData(undefined, raw).drift} />;
  } catch (e) {
    // 403: drift needs the member role (W1). 429: the local model is busy. Anything else, redirects included, propagates.
    const busy = vectorBusyInfo(e);
    if (isForbidden(e)) {
      body = (
        <p role="status" className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 text-sm text-zinc-300">
          Drift metrics embed this project&apos;s traces with the local model, so they need the member role in this project. Ask a
          project admin for access.
        </p>
      );
    } else if (busy) {
      body = <VectorsBusy busy={busy} what="drift" />;
    } else {
      throw e;
    }
  }
  return (
    <div>
      <SectionTabs section="drift" current="embeddings" />
      <PageHeader
        title="Embedding drift"
        subtitle="How far the queries of the last days moved from the baseline, in the space of their embeddings"
        actions={
          <Link href="/vectors" className="text-xs text-emerald-300 hover:underline">
            Vector space →
          </Link>
        }
      />
      {body}
    </div>
  );
}
