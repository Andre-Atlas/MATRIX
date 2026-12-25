// The data sets and golden datasets that a new report or monitor can pick from (server side).
import { unstable_rethrow } from "next/navigation";
import { apiGet } from "./api";
import type { Dataset, DataSetsListResponse, ListResponse } from "./types";

export async function sourceLists() {
  const warnings: string[] = [];
  // One list that fails leaves the other sources usable.
  const orEmpty = <T,>(what: string, items: Promise<{ items: T[] }>) =>
    items
      .then((r) => r.items)
      .catch((e): T[] => {
        unstable_rethrow(e);
        warnings.push(`Could not list the ${what}.`);
        return [];
      });
  const [dataSets, datasets] = await Promise.all([
    orEmpty("data sets", apiGet<DataSetsListResponse>("/api/v1/data-sets", { limit: 200 })),
    orEmpty("golden datasets", apiGet<ListResponse<Dataset>>("/api/v1/datasets")),
  ]);
  return { dataSets, datasets, warnings };
}
