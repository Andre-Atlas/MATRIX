import { unstable_rethrow } from "next/navigation";
import { apiGet } from "@/lib/api";
import type { CanonicalSweep, ListResponse } from "@/lib/types";
import { SectionTabs } from "@/components/section-tabs";
import { SweepsExplorer } from "@/components/sweeps/sweeps-explorer";
import { SweepsListClient } from "@/components/sweeps/sweeps-list-client";
import { Segmented } from "@/components/ui";

export const dynamic = "force-dynamic";

export default async function SweepsPage({ searchParams }: { searchParams: Promise<{ view?: string }> }) {
  const explore = (await searchParams).view === "explore";
  let initialSweeps: CanonicalSweep[] = [];
  let initialError: string | null = null;

  try {
    const resp = await apiGet<ListResponse<CanonicalSweep>>("/api/v1/sweeps");
    initialSweeps = Array.isArray(resp?.items) ? resp.items : [];
  } catch (err) {
    unstable_rethrow(err);
    initialError = err instanceof Error ? err.message : "Failed to load sweeps.";
  }

  return (
    <div>
      <SectionTabs section="training" current="sweeps" />
      <div className="mb-3">
        <Segmented
          label="Sweeps view"
          options={[
            { href: "/sweeps", label: "list", active: !explore },
            { href: "/sweeps?view=explore", label: "explore trials", active: explore },
          ]}
        />
      </div>
      {explore ? (
        <SweepsExplorer sweeps={initialSweeps} initialError={initialError} />
      ) : (
        <SweepsListClient initialSweeps={initialSweeps} initialError={initialError} />
      )}
    </div>
  );
}
