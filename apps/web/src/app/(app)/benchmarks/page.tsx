import { unstable_rethrow } from "next/navigation";
import { BenchmarksClient } from "@/components/benchmarks/benchmarks-client";
import { apiGet } from "@/lib/api";
import type {
  BenchmarkCatalogResponse,
  BenchmarkCatalogTask,
  BenchmarkEnginesResponse,
  BenchmarkRun,
} from "@/lib/types";

export const dynamic = "force-dynamic";

export default async function BenchmarksPage() {
  let initialRuns: BenchmarkRun[] = [];
  let initialCatalog: BenchmarkCatalogTask[] = [];
  let initialEngines: BenchmarkEnginesResponse | null = null;
  let initialError: string | null = null;
  let initialCatalogError: string | null = null;

  try {
    const [runsResp, catalogResp, enginesResp] = await Promise.all([
      apiGet<{ runs?: BenchmarkRun[]; items?: BenchmarkRun[] }>(
        "/api/v1/benchmarks/runs",
      ),
      apiGet<BenchmarkCatalogResponse>("/api/v1/benchmarks/catalog").catch((err) => {
        unstable_rethrow(err);
        initialCatalogError =
          err instanceof Error ? err.message : "Could not load benchmark catalog.";
        return {
          tasks: [] as BenchmarkCatalogTask[],
        };
      }),
      apiGet<BenchmarkEnginesResponse>("/api/v1/benchmarks/engines").catch((err) => {
        unstable_rethrow(err);
        return null;
      }),
    ]);

    initialRuns = runsResp.runs ?? runsResp.items ?? [];
    initialCatalog = catalogResp.tasks ?? [];
    initialEngines = enginesResp;
  } catch (err) {
    unstable_rethrow(err);
    initialError =
      err instanceof Error ? err.message : "Could not load benchmark runs.";
  }

  return (
    <BenchmarksClient
      initialRuns={initialRuns}
      initialCatalog={initialCatalog}
      initialEngines={initialEngines}
      initialError={initialError}
      initialCatalogError={initialCatalogError}
    />
  );
}
