import { unstable_rethrow } from "next/navigation";
import { ModelsRegistryClient } from "@/components/models/models-registry-client";
import { apiGet, isNotFound } from "@/lib/api";
import { adaptLineageGraph } from "@/lib/mlops";
import type {
  ArtifactRecord,
  LineageGraph,
  ModelStageHistoryItem,
  RegisteredModel,
  RegisteredModelDetail,
} from "@/lib/types";

export const dynamic = "force-dynamic";

async function modelOfVersion(versionId: string): Promise<string | null> {
  const ref = `model_version:${versionId}`;
  try {
    const graph = adaptLineageGraph(await apiGet<LineageGraph>("/api/v1/lineage", { node: ref, depth: 0 }));
    const id = graph.nodes.find((n) => n.id === ref)?.metadata.model_id;
    return typeof id === "string" ? id : null;
  } catch (err) {
    unstable_rethrow(err);
    return null;
  }
}

export default async function ModelsPage({
  searchParams,
}: {
  searchParams?: Promise<{
    model?: string;
    /** A model version by its own id: selects the model it belongs to. */
    version?: string;
    tab?: "versions" | "leaderboard" | "history" | "webhooks" | "lineage" | "card";
  }>;
}) {
  const sp = searchParams ? await searchParams : {};
  let initialModels: RegisteredModel[] = [];
  let initialArtifacts: ArtifactRecord[] = [];
  let initialError: string | null = null;
  const initialWarnings: string[] = [];

  try {
    const [modelsResp, artifactsResp] = await Promise.all([
      apiGet<{ items: RegisteredModel[] }>("/api/v1/mlops/models"),
      apiGet<{ items: ArtifactRecord[] }>("/api/v1/artifacts").catch((err) => {
        unstable_rethrow(err);
        initialWarnings.push(
          `Artifacts unavailable (${err instanceof Error ? err.message : "unknown error"})`,
        );
        return {
          items: [] as ArtifactRecord[],
        };
      }),
    ]);
    initialModels = modelsResp.items ?? [];
    initialArtifacts = artifactsResp.items ?? [];
  } catch (err) {
    unstable_rethrow(err);
    initialError =
      err instanceof Error ? err.message : "Could not load registered models.";
  }

  const linkedVersionId = sp?.version?.trim() || null;
  const requestedId = sp?.model?.trim() || (linkedVersionId ? await modelOfVersion(linkedVersionId) : null);
  if (linkedVersionId && !requestedId && !initialError) initialWarnings.push("That model version is not in this project's registry");
  const initialSelectedId =
    requestedId && initialModels.some((m) => m.id === requestedId)
      ? requestedId
      : initialModels[0]?.id ?? null;

  let initialDetail: RegisteredModelDetail | null = null;
  let initialLineage: LineageGraph | null = null;
  let initialLineageError: string | null = null;
  let initialHistory: ModelStageHistoryItem[] = [];

  if (initialSelectedId) {
    const [detailResult, historyResult] = await Promise.all([
      apiGet<RegisteredModelDetail>(
        `/api/v1/mlops/models/${encodeURIComponent(initialSelectedId)}`,
      ).catch((err) => {
        unstable_rethrow(err);
        initialWarnings.push(
          `Model details unavailable (${err instanceof Error ? err.message : "unknown error"})`,
        );
        return null;
      }),
      apiGet<{ items: ModelStageHistoryItem[] }>(
        `/api/v1/models/${encodeURIComponent(initialSelectedId)}/history`,
      )
        .then((r) => r.items ?? [])
        .catch((err) => {
          unstable_rethrow(err);
          initialWarnings.push(
            `Stage history unavailable (${err instanceof Error ? err.message : "unknown error"})`,
          );
          return [] as ModelStageHistoryItem[];
        }),
    ]);
    initialDetail = detailResult;
    initialHistory = historyResult;

    const latestVersion = detailResult?.versions?.find((v) => v.id === linkedVersionId) ?? detailResult?.versions?.[0];
    if (latestVersion?.id) {
      try {
        const rawLineage = await apiGet<LineageGraph>("/api/v1/lineage", {
          node: `model_version:${latestVersion.id}`,
          direction: "both",
          depth: 3,
        });
        initialLineage = adaptLineageGraph(rawLineage);
      } catch (err) {
        unstable_rethrow(err);
        if (!isNotFound(err)) {
          initialLineageError =
            err instanceof Error ? err.message : "Could not load model lineage.";
        }
      }
    }
    if (!initialLineage && !initialLineageError) {
      try {
        const rawModelLineage = await apiGet<LineageGraph>(
          `/api/v1/mlops/models/${encodeURIComponent(initialSelectedId)}/lineage`,
        );
        initialLineage = adaptLineageGraph(rawModelLineage);
      } catch (err) {
        unstable_rethrow(err);
        initialLineageError =
          err instanceof Error ? err.message : "Could not load model lineage.";
      }
    }
  }

  return (
    <ModelsRegistryClient
      key={`${sp.tab ?? "versions"}:${initialSelectedId ?? ""}:${linkedVersionId ?? ""}`}
      linkedVersionId={linkedVersionId}
      initialModels={initialModels}
      initialDetail={initialDetail}
      initialLineage={initialLineage}
      initialLineageError={initialLineageError}
      initialHistory={initialHistory}
      initialArtifacts={initialArtifacts}
      initialSelectedId={initialSelectedId}
      initialError={initialError}
      initialWarnings={initialWarnings}
      initialTab={sp.tab}
    />
  );
}
