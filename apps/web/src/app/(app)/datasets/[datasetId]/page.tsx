import { notFound, unstable_rethrow } from "next/navigation";
import { apiGet, isNotFound } from "@/lib/api";
import { isDotSegment } from "@/lib/path-segment";
import type { DatasetBranch, DatasetCommit, DatasetDetail } from "@/lib/types";
import { DatasetStudioClient } from "@/components/datasets/dataset-studio-client";

export const dynamic = "force-dynamic";

export default async function DatasetPage({ params }: { params: Promise<{ datasetId: string }> }) {
  const { datasetId } = await params;
  let decodedId = datasetId;
  try {
    decodedId = decodeURIComponent(datasetId);
  } catch {
    // keep the raw segment
  }
  if (isDotSegment(decodedId)) notFound();
  const encodedId = encodeURIComponent(datasetId);
  const [detailRes, brRes, comRes] = await Promise.allSettled([
    apiGet<DatasetDetail>(`/api/v1/datasets/${encodedId}`),
    apiGet<{ items: DatasetBranch[] }>(`/api/v1/datasets/${encodedId}/branches`),
    apiGet<{ items: DatasetCommit[] }>(`/api/v1/datasets/${encodedId}/commits`),
  ]);

  if (detailRes.status === "rejected") {
    unstable_rethrow(detailRes.reason);
    if (isNotFound(detailRes.reason)) notFound();
    throw detailRes.reason;
  }
  const detail = detailRes.value;

  const warnings: string[] = [];
  let branches: DatasetBranch[] = [];
  if (brRes.status === "rejected") {
    unstable_rethrow(brRes.reason);
    warnings.push(
      `Branches unavailable (${brRes.reason instanceof Error ? brRes.reason.message : "unknown error"})`,
    );
  } else {
    branches = brRes.value.items || [];
  }

  let commits: DatasetCommit[] = [];
  if (comRes.status === "rejected") {
    unstable_rethrow(comRes.reason);
    warnings.push(
      `Commits unavailable (${comRes.reason instanceof Error ? comRes.reason.message : "unknown error"})`,
    );
  } else {
    commits = comRes.value.items || [];
  }

  return (
    <DatasetStudioClient
      dataset={detail.dataset}
      initialItems={detail.items}
      initialBranches={branches}
      initialCommits={commits}
      initialError={warnings.length > 0 ? warnings.join("; ") : null}
    />
  );
}
