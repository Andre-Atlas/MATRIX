import { apiGet } from "@/lib/api";
import type { VectorDriftResponse, VectorProjectionResponse } from "@/lib/types";
import { adaptVectorsData } from "@/lib/vectors";
import { PageHeader } from "@/components/ui";
import { VectorsDashboard } from "@/components/vectors/vectors-dashboard";

export const dynamic = "force-dynamic";

export default async function VectorsPage() {
  const [rawProj, rawDrift] = await Promise.all([
    apiGet<VectorProjectionResponse>("/api/v1/vectors/projection"),
    apiGet<VectorDriftResponse>("/api/v1/vectors/drift"),
  ]);

  const { projection, drift } = adaptVectorsData(rawProj, rawDrift);

  return (
    <div className="space-y-4">
      <PageHeader
        title="Vector Space & Drift Observatory"
        subtitle="Interactive 2D/3D projection of query and document embeddings, cluster health, knowledge gaps, and statistical drift metrics."
      />
      <VectorsDashboard projection={projection} drift={drift} />
    </div>
  );
}
