import { apiGet } from "@/lib/api";
import type { VectorDriftResponse, VectorProjectionResponse } from "@/lib/types";
import { adaptVectorsData, isForbidden, vectorBusyInfo } from "@/lib/vectors";
import { PageHeader } from "@/components/ui";
import { VectorsDashboard } from "@/components/vectors/vectors-dashboard";
import { VectorsBusy } from "@/components/vectors/vectors-busy";

export const dynamic = "force-dynamic";

/** Largest page the projection route serves; the server computes the whole projection anyway. */
const PROJECTION_LIMIT = 1000;

const header = (
  <PageHeader
    title="Vector Space & Drift Observatory"
    subtitle="2D/3D projection of query and document embeddings, cluster health, knowledge gaps, and statistical drift metrics."
  />
);

export default async function VectorsPage() {
  const [projRes, driftRes] = await Promise.allSettled([
    apiGet<VectorProjectionResponse>("/api/v1/vectors/projection", { limit: PROJECTION_LIMIT }),
    apiGet<VectorDriftResponse>("/api/v1/vectors/drift"),
  ]);

  // A 429 (local model or vector lane busy) is a retry message, not an error page. A 403 on the drift
  // means a VIEWER: drift needs the member role (W1), the projection still shows. Any other failure,
  // including redirects thrown by apiGet, propagates.
  const driftLocked = driftRes.status === "rejected" && isForbidden(driftRes.reason);
  for (const r of [projRes, driftRes]) {
    if (r === driftRes && driftLocked) continue;
    if (r.status === "rejected" && !vectorBusyInfo(r.reason)) throw r.reason;
  }
  const busy = [projRes, driftRes]
    .map((r) => (r.status === "rejected" ? vectorBusyInfo(r.reason) : null))
    .find((b) => b !== null);
  if (busy || projRes.status === "rejected" || (driftRes.status === "rejected" && !driftLocked)) {
    return (
      <div className="space-y-4">
        {header}
        <VectorsBusy busy={busy ?? { code: "busy", message: "", retryAfter: null }} />
      </div>
    );
  }

  const { projection, drift } = adaptVectorsData(
    projRes.value,
    driftRes.status === "fulfilled" ? driftRes.value : undefined,
  );

  return (
    <div className="space-y-4">
      {header}
      <VectorsDashboard projection={projection} drift={drift} driftLocked={driftLocked} />
    </div>
  );
}
