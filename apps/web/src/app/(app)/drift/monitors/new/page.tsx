import Link from "next/link";
import { sourceLists } from "@/lib/drift-sources";
import { PageHeader } from "@/components/ui";
import { NewMonitorForm } from "@/components/drift/new-monitor-form";

export const dynamic = "force-dynamic";

export default async function NewDriftMonitorPage() {
  const { dataSets, datasets, warnings } = await sourceLists();
  return (
    <div>
      <nav aria-label="Breadcrumb" className="mb-1 text-xs text-zinc-400">
        <Link href="/drift" className="hover:text-zinc-200">
          Drift
        </Link>{" "}
        / monitors / <span className="text-zinc-300">new</span>
      </nav>
      <PageHeader title="New drift monitor" subtitle="A drift report that runs by itself and remembers whether things are normal" />
      {warnings.length > 0 && (
        <p role="note" className="mb-3 text-xs text-amber-200">
          {warnings.join(" ")}
        </p>
      )}
      <NewMonitorForm dataSets={dataSets} datasets={datasets} />
    </div>
  );
}
