import { unstable_rethrow } from "next/navigation";
import { apiGet } from "@/lib/api";
import type { DataSetsListResponse } from "@/lib/types";
import { DataSetsListClient } from "@/components/data-sets/data-sets-list-client";

export const dynamic = "force-dynamic";

export default async function DataSetsPage() {
  let items: DataSetsListResponse["items"] = [];
  let nextCursor: string | null = null;
  let initialError: string | null = null;

  try {
    const res = await apiGet<DataSetsListResponse>("/api/v1/data-sets", { limit: 50 });
    items = res.items ?? [];
    nextCursor = res.next_cursor ?? null;
  } catch (err) {
    unstable_rethrow(err);
    initialError = err instanceof Error ? err.message : "Failed to load data sets.";
  }

  return (
    <DataSetsListClient
      initialItems={items}
      initialNextCursor={nextCursor}
      initialError={initialError}
    />
  );
}
