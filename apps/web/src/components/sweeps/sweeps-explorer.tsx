"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { SweepsTab } from "@/components/training/sweeps-tab";
import { InlineErrorAlert, PageHeader } from "@/components/ui";
import { proxy } from "@/lib/proxy-client";
import { canonicalSweepDetailToSweepDetail, canonicalSweepToMLOpsSweep } from "@/lib/training-canonical";
import type { CanonicalSweep, CanonicalSweepDetail, SweepDetail } from "@/lib/types";

/** Parallel coordinates with a filter per axis, one sweep at a time (it was the sweeps tab of the training screen). */
export function SweepsExplorer({ sweeps, initialError }: { sweeps: CanonicalSweep[]; initialError: string | null }) {
  const router = useRouter();
  const [selected, setSelected] = useState<string | null>(sweeps[0]?.id ?? null);
  const [details, setDetails] = useState<Record<string, SweepDetail>>({});
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (id: string) => {
    setError(null);
    try {
      const detail = canonicalSweepDetailToSweepDetail(await proxy<CanonicalSweepDetail>("GET", `sweeps/${encodeURIComponent(id)}`));
      setDetails((prev) => ({ ...prev, [id]: detail }));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load sweep detail.");
    }
  }, []);

  const detail = selected ? (details[selected] ?? null) : null;
  useEffect(() => {
    if (selected && !details[selected]) void load(selected);
    // Once per selected sweep: a failure waits for Retry.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selected, load]);

  return (
    <div className="space-y-4">
      <PageHeader title="Sweeps" subtitle="Filter the trials of one sweep by any parameter, on the chart or with minimum and maximum" />
      {(initialError || error) && (
        <InlineErrorAlert
          title="Sweep not loaded"
          message={(initialError ?? error)!}
          onRetry={() => (initialError ? router.refresh() : selected && void load(selected))}
        />
      )}
      <SweepsTab
        sweeps={sweeps.map((s) => canonicalSweepToMLOpsSweep(s))}
        selectedSweepId={selected}
        sweepDetail={detail}
        loadingSweep={!!selected && !detail && !error}
        onSelectSweep={setSelected}
        onInspectRun={(id) => router.push(`/runs/${encodeURIComponent(id)}`)}
      />
    </div>
  );
}
