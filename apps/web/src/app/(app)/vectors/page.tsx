import Link from "next/link";
import { apiGet } from "@/lib/api";
import type { VectorProjectionResponse } from "@/lib/types";
import { adaptVectorsData, vectorBusyInfo } from "@/lib/vectors";
import { PageHeader } from "@/components/ui";
import { VectorsDashboard } from "@/components/vectors/vectors-dashboard";
import { VectorsBusy } from "@/components/vectors/vectors-busy";

export const dynamic = "force-dynamic";

/** Largest page the projection route serves; the server computes the whole projection anyway. */
const PROJECTION_LIMIT = 1000;

const header = (
  <PageHeader
    title="Vector space"
    subtitle="2D/3D projection of query and document embeddings, cluster health and knowledge gaps."
    actions={
      <Link href="/drift/embeddings" className="text-xs text-emerald-300 hover:underline">
        Embedding drift →
      </Link>
    }
  />
);

export default async function VectorsPage() {
  let raw: VectorProjectionResponse;
  try {
    raw = await apiGet<VectorProjectionResponse>("/api/v1/vectors/projection", { limit: PROJECTION_LIMIT });
  } catch (e) {
    // A 429 (local model or vector lane busy) is a retry message, not an error page. Any other failure,
    // including redirects thrown by apiGet, propagates.
    const busy = vectorBusyInfo(e);
    if (!busy) throw e;
    return (
      <div className="space-y-4">
        {header}
        <VectorsBusy busy={busy} what="projection" />
      </div>
    );
  }
  return (
    <div className="space-y-4">
      {header}
      <VectorsDashboard projection={adaptVectorsData(raw, undefined).projection} />
    </div>
  );
}
