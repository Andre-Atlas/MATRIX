import Link from "next/link";
import { unstable_rethrow } from "next/navigation";
import { apiGet } from "@/lib/api";
import type { Dataset, DataSetsListResponse, ListResponse } from "@/lib/types";
import { PageHeader } from "@/components/ui";
import { NewReportForm } from "@/components/drift/new-report-form";

export const dynamic = "force-dynamic";

export default async function NewDriftReportPage() {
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
  return (
    <div>
      <nav aria-label="Breadcrumb" className="mb-1 text-xs text-zinc-400">
        <Link href="/drift" className="hover:text-zinc-200">
          Drift
        </Link>{" "}
        / <span className="text-zinc-300">new</span>
      </nav>
      <PageHeader title="New drift report" subtitle="Compare a current source with a reference and see what changed in each column" />
      {warnings.length > 0 && (
        <p role="note" className="mb-3 text-xs text-amber-200">
          {warnings.join(" ")}
        </p>
      )}
      <NewReportForm dataSets={dataSets} datasets={datasets} />
    </div>
  );
}
