import { unstable_rethrow } from "next/navigation";
import { apiGet } from "@/lib/api";
import {
  canonicalRunMetricKeys,
  canonicalRunToTrainingRun,
  canonicalSeriesToTrainingSeries,
  canonicalSweepDetailToSweepDetail,
  canonicalSweepToMLOpsSweep,
} from "@/lib/training-canonical";
import type { MetricKeyStat, Report, Run, SeriesResponse } from "@/lib/runs/types";
import type {
  CanonicalSweep,
  CanonicalSweepDetail,
  ListResponse,
  MLOpsSweep,
  SweepDetail,
  TrainingMetricPoint,
  TrainingRun,
} from "@/lib/types";
import { TrainingStudioClient } from "@/components/training/training-studio-client";

export const dynamic = "force-dynamic";

type TrainingPageProps = {
  searchParams: Promise<{ run?: string; tab?: string }>;
};

export default async function TrainingPage({ searchParams }: TrainingPageProps) {
  const sp = await searchParams;
  const initialRunId = typeof sp.run === "string" ? sp.run : undefined;
  const initialTab =
    sp.tab === "sweeps" || sp.tab === "classic" || sp.tab === "runs" ? sp.tab : "runs";

  let rawRuns: Run[] = [];
  let sweeps: MLOpsSweep[] = [];
  let initialError: string | null = null;

  try {
    const [runsResp, sweepsResp] = await Promise.all([
      apiGet<ListResponse<Run>>("/api/v1/runs", { limit: 100 }),
      apiGet<ListResponse<CanonicalSweep | MLOpsSweep>>("/api/v1/sweeps"),
    ]);
    rawRuns = Array.isArray(runsResp?.items) ? runsResp.items : [];
    const rawSweeps = Array.isArray(sweepsResp?.items) ? sweepsResp.items : [];
    sweeps = rawSweeps.map((s) => canonicalSweepToMLOpsSweep(s));
  } catch (err) {
    unstable_rethrow(err);
    initialError = err instanceof Error ? err.message : "Failed to load training runs and sweeps.";
  }

  const candidateRawRuns: Run[] = [];
  if (initialRunId) {
    const target = rawRuns.find((r) => r.id === initialRunId);
    if (target) candidateRawRuns.push(target);
  }
  for (const r of rawRuns) {
    if (candidateRawRuns.length >= 3) break;
    if (!candidateRawRuns.some((c) => c.id === r.id)) {
      candidateRawRuns.push(r);
    }
  }

  const reportSlice = rawRuns.slice(0, 12);
  const [reportResults, seriesResults, initialSweepDetail] = await Promise.all([
    reportSlice.length > 0
      ? Promise.allSettled(
          reportSlice.map((r) =>
            apiGet<{ items: Report[] }>(`/api/v1/runs/${encodeURIComponent(r.id)}/reports`),
          ),
        )
      : Promise.resolve([] as PromiseSettledResult<{ items: Report[] }>[]),
    candidateRawRuns.length > 0
      ? Promise.allSettled(
          candidateRawRuns.map(async (rawRun) => {
            const keyStats = await apiGet<{ keys: MetricKeyStat[] }>(
              `/api/v1/runs/${encodeURIComponent(rawRun.id)}/metric-keys`,
            )
              .then((r) => r.keys)
              .catch((err) => {
                unstable_rethrow(err);
                return undefined;
              });
            const preRun = canonicalRunToTrainingRun(rawRun);
            const keys = canonicalRunMetricKeys(preRun, keyStats);
            const seriesResp = await apiGet<SeriesResponse>(
              `/api/v1/runs/${encodeURIComponent(rawRun.id)}/metrics`,
              { keys: keys.join(",") },
            );
            return { runId: rawRun.id, series: canonicalSeriesToTrainingSeries(seriesResp) };
          }),
        )
      : Promise.resolve([] as PromiseSettledResult<{ runId: string; series: Record<string, TrainingMetricPoint[]> }>[]),
    sweeps.length > 0
      ? apiGet<CanonicalSweepDetail | SweepDetail>(
          `/api/v1/sweeps/${encodeURIComponent(sweeps[0].id)}`,
        )
          .then((rawDetail) => canonicalSweepDetailToSweepDetail(rawDetail))
          .catch((err) => {
            unstable_rethrow(err);
            return null;
          })
      : Promise.resolve(null),
  ]);

  const reportsByRun: Record<string, Report[]> = {};
  reportResults.forEach((res, idx) => {
    if (res.status === "rejected") {
      unstable_rethrow(res.reason);
    } else if (Array.isArray(res.value?.items)) {
      reportsByRun[reportSlice[idx].id] = res.value.items;
    }
  });

  const runs: TrainingRun[] = rawRuns.map((r) =>
    canonicalRunToTrainingRun(r, reportsByRun[r.id]),
  );

  const initialSeriesByRun: Record<string, Record<string, TrainingMetricPoint[]>> = {};
  for (const res of seriesResults) {
    if (res.status === "rejected") {
      unstable_rethrow(res.reason);
    } else {
      initialSeriesByRun[res.value.runId] = res.value.series;
    }
  }

  return (
    <TrainingStudioClient
      key={`${initialTab ?? "runs"}:${initialRunId ?? ""}`}
      initialRuns={runs}
      initialSweeps={sweeps}
      initialSeriesByRun={initialSeriesByRun}
      initialSweepDetail={initialSweepDetail}
      initialRunId={initialRunId}
      initialTab={initialTab}
      initialError={initialError}
    />
  );
}
