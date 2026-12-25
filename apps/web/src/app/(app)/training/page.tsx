import { redirect, unstable_rethrow } from "next/navigation";
import { apiGet } from "@/lib/api";
import {
  canonicalRunMetricKeys,
  canonicalRunToTrainingRun,
  canonicalSeriesToTrainingSeries,
} from "@/lib/training-canonical";
import type { MetricKeyStat, Report, Run, SeriesResponse } from "@/lib/runs/types";
import type {
  ListResponse,
  TrainingMetricPoint,
  TrainingRun,
} from "@/lib/types";
import { SectionTabs } from "@/components/section-tabs";
import { TrainingStudioClient } from "@/components/training/training-studio-client";

export const dynamic = "force-dynamic";

type TrainingPageProps = {
  searchParams: Promise<{ run?: string; tab?: string }>;
};

export default async function TrainingPage({ searchParams }: TrainingPageProps) {
  const sp = await searchParams;
  const initialRunId = typeof sp.run === "string" ? sp.run : undefined;
  // The sweeps tab moved to the sweeps screen; old links keep working.
  if (sp.tab === "sweeps") redirect("/sweeps?view=explore");
  const tab = sp.tab === "classic" ? "classic" : "curves";

  let rawRuns: Run[] = [];
  let initialError: string | null = null;

  try {
    const runsResp = await apiGet<ListResponse<Run>>("/api/v1/runs", { limit: 100 });
    rawRuns = Array.isArray(runsResp?.items) ? runsResp.items : [];
  } catch (err) {
    unstable_rethrow(err);
    initialError = err instanceof Error ? err.message : "Failed to load training runs.";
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
  const [reportResults, seriesResults] = await Promise.all([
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
    <div>
      <SectionTabs section="training" current={tab} />
      <TrainingStudioClient
        key={`${tab}:${initialRunId ?? ""}`}
        tab={tab}
        initialRuns={runs}
        initialSeriesByRun={initialSeriesByRun}
        initialRunId={initialRunId}
        initialError={initialError}
      />
    </div>
  );
}
