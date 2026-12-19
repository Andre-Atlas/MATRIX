import { notFound, unstable_rethrow } from "next/navigation";
import { apiGet, isNotFound } from "@/lib/api";
import { isDotSegment } from "@/lib/path-segment";
import type {
  DataSetDetail,
  DataSetVersionDetail,
  DataSetVersionsListResponse,
} from "@/lib/types";
import { DataSetDetailClient } from "@/components/data-sets/data-set-detail-client";

export const dynamic = "force-dynamic";

function safeDecode(value: string): string {
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

export default async function DataSetDetailPage({
  params,
}: {
  params: Promise<{ name: string }>;
}) {
  const { name } = await params;
  const decodedName = safeDecode(name);
  if (isDotSegment(decodedName)) notFound();
  const encName = encodeURIComponent(decodedName);

  const [detailRes, versionsRes] = await Promise.allSettled([
    apiGet<DataSetDetail>(`/api/v1/data-sets/${encName}`),
    apiGet<DataSetVersionsListResponse>(`/api/v1/data-sets/${encName}/versions`, { limit: 50 }),
  ]);

  if (detailRes.status === "rejected") {
    unstable_rethrow(detailRes.reason);
    if (isNotFound(detailRes.reason)) notFound();
    throw detailRes.reason;
  }

  const warnings: string[] = [];
  let versions: DataSetVersionsListResponse["items"] = [];
  let versionsNextCursor: number | null = null;
  if (versionsRes.status === "rejected") {
    unstable_rethrow(versionsRes.reason);
    warnings.push(
      `Versions unavailable (${versionsRes.reason instanceof Error ? versionsRes.reason.message : "unknown error"})`,
    );
  } else {
    versions = versionsRes.value.items ?? [];
    versionsNextCursor = versionsRes.value.next_cursor ?? null;
  }

  const latestVersionNum =
    detailRes.value.latest_version?.version ?? versions[0]?.version ?? null;
  let initialVersionDetail: DataSetVersionDetail | null = null;

  if (latestVersionNum !== null) {
    try {
      initialVersionDetail = await apiGet<DataSetVersionDetail>(
        `/api/v1/data-sets/${encName}/versions/${latestVersionNum}`,
        { limit: 50 },
      );
    } catch (err) {
      unstable_rethrow(err);
      warnings.push(
        `Files unavailable for v${latestVersionNum} (${err instanceof Error ? err.message : "unknown error"})`,
      );
    }
  }

  return (
    <DataSetDetailClient
      initialDataSet={detailRes.value}
      initialVersions={versions}
      initialVersionsNextCursor={versionsNextCursor}
      initialVersionDetail={initialVersionDetail}
      initialWarning={warnings.length > 0 ? warnings.join("; ") : null}
    />
  );
}
