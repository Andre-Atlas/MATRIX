"use client";

import type { DriftMetricStatus, DriftMetricValue, VectorDriftResponse } from "@/lib/types";
import { formatDriftMetric } from "@/lib/vectors";

interface DriftMonitorProps {
  driftData: VectorDriftResponse;
}

const STATUS_BADGE_STYLE: Record<DriftMetricStatus, { text: string; bg: string; dot: string; label: string }> = {
  healthy: {
    text: "text-emerald-300",
    bg: "border-emerald-800/60 bg-emerald-950/40",
    dot: "bg-emerald-400",
    label: "Healthy",
  },
  warning: {
    text: "text-amber-300",
    bg: "border-amber-800/70 bg-amber-950/50",
    dot: "bg-amber-400",
    label: "Warning",
  },
  critical: {
    text: "text-red-300",
    bg: "border-red-800/80 bg-red-950/60",
    dot: "bg-red-400",
    label: "Critical",
  },
};

function DriftStatusBadge({ status }: { status: DriftMetricStatus | null }) {
  const s = status ? STATUS_BADGE_STYLE[status] : undefined;
  if (!s) {
    // No status from the server (no threshold, or the metric was not sent): a dash, never "Healthy".
    return (
      <span className="inline-flex items-center gap-1.5 rounded-sm border border-zinc-700 bg-zinc-900 px-2 py-0.5 text-xs font-medium text-zinc-400">
        <span aria-hidden>—</span>
        <span className="sr-only">status not reported</span>
      </span>
    );
  }
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-sm border px-2 py-0.5 text-xs font-medium ${s.bg} ${s.text}`}
    >
      <span aria-hidden className={`h-1.5 w-1.5 rounded-full ${s.dot}`} />
      {s.label}
    </span>
  );
}

function ThresholdBar({
  value,
  thresholdWarning,
  thresholdCritical,
  status,
}: {
  value: number | null;
  thresholdWarning: number | null;
  thresholdCritical: number | null;
  status: DriftMetricStatus | null;
}) {
  if (thresholdWarning === null || thresholdCritical === null) {
    // The server sends no threshold for this metric: no made-up scale or limits.
    return <p className="mt-2.5 text-[11px] text-zinc-400">No threshold from the server: status —</p>;
  }
  const v = value ?? 0;
  const maxScale = Math.max(thresholdCritical * 1.5, v * 1.2, 0.25);
  const percentValue = value === null ? 0 : Math.min(100, Math.max(0, (value / maxScale) * 100));
  const percentWarn = Math.min(100, Math.max(0, (thresholdWarning / maxScale) * 100));
  const percentCrit = Math.min(100, Math.max(0, (thresholdCritical / maxScale) * 100));

  const barColor =
    status === "critical" ? "bg-red-500" : status === "warning" ? "bg-amber-400" : status === "healthy" ? "bg-emerald-400" : "bg-zinc-500";

  return (
    <div className="mt-2.5">
      <div className="flex items-center justify-between text-[11px] text-zinc-400 font-mono">
        <span>0</span>
        <span className="text-amber-400/90">warn: {thresholdWarning.toFixed(2)}</span>
        <span className="text-red-400/90">crit: {thresholdCritical.toFixed(2)}</span>
        <span>{maxScale.toFixed(2)}</span>
      </div>
      <div className="relative mt-1 h-2 w-full overflow-hidden rounded-full bg-zinc-800">
        {/* Warning threshold vertical marker */}
        <div
          className="absolute top-0 bottom-0 w-0.5 bg-amber-400/80 z-10"
          style={{ left: `${percentWarn}%` }}
        />
        {/* Critical threshold vertical marker */}
        <div
          className="absolute top-0 bottom-0 w-0.5 bg-red-400/80 z-10"
          style={{ left: `${percentCrit}%` }}
        />
        {/* Value progress fill */}
        <div
          className={`h-full rounded-full transition-all duration-500 ${barColor}`}
          style={{ width: `${percentValue}%` }}
        />
      </div>
    </div>
  );
}

function MetricCard({
  metric,
  sublabel,
}: {
  metric: DriftMetricValue;
  sublabel?: string;
}) {
  return (
    <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 shadow-xs flex flex-col justify-between">
      <div>
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
            {metric.name}
          </h2>
          <DriftStatusBadge status={metric.status} />
        </div>
        {sublabel && <p className="mt-0.5 text-[11px] text-zinc-400">{sublabel}</p>}

        <div className="mt-3 flex items-baseline gap-2">
          <span className="font-mono text-2xl font-semibold tabular-nums text-zinc-100">
            {formatDriftMetric(metric.value, { decimals: 3 })}
          </span>
          <span className="text-xs text-zinc-400 font-mono">drift</span>
        </div>

        {metric.description && (
          <p className="mt-2 text-xs leading-relaxed text-zinc-400">
            {metric.description}
          </p>
        )}
      </div>

      <div className="mt-4 border-t border-zinc-800/80 pt-3">
        <div className="text-[11px] font-medium text-zinc-400">Threshold Monitoring</div>
        <ThresholdBar
          value={metric.value}
          thresholdWarning={metric.threshold_warning}
          thresholdCritical={metric.threshold_critical}
          status={metric.status}
        />
      </div>
    </div>
  );
}

export function DriftMonitor({ driftData }: DriftMonitorProps) {
  const { metrics, timeline, clusters_drifting, top_drifting_clusters } = driftData;

  // Primary statistical metrics
  const primaryMetrics: { key: string; item: DriftMetricValue; sublabel: string }[] = [
    {
      key: "js",
      item: metrics.jensen_shannon,
      sublabel: "Jensen-Shannon divergence between baseline and recent query embeddings",
    },
    {
      key: "psi",
      item: metrics.psi,
      sublabel: "Population Stability Index over latent density buckets",
    },
    {
      key: "cosine",
      item: metrics.centroid_cosine,
      sublabel: "Cosine distance (1 - cos_sim) between document and query centroids",
    },
  ];

  if (metrics.wasserstein) {
    primaryMetrics.push({
      key: "wasserstein",
      item: metrics.wasserstein,
      sublabel: "Earth Mover's Distance across latent vector activations",
    });
  }

  // Mini timeline points calculation
  // A value the server did not send is null: no bar and "—" (W1, Z1-L3). 0.2 is only the chart's scale floor.
  const maxJS = Math.max(
    ...timeline.flatMap((t) => [t.jensen_shannon, t.psi]).filter((v): v is number => v !== null),
    0.2,
  );
  const fmt = (v: number | null) => (v === null ? "—" : v.toFixed(3));
  const barHeight = (v: number | null) => (v === null ? 0 : Math.min(100, Math.round((v / maxJS) * 100)));

  return (
    <div className="space-y-4">
      {/* Observatory Overview Card */}
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-zinc-800 bg-zinc-900/60 p-4">
        <div className="flex items-center gap-3">
          <div className="flex flex-col">
            <span className="text-xs uppercase tracking-wider text-zinc-400">Drift Observatory</span>
            <div className="mt-1 flex items-center gap-2">
              <span className="text-base font-semibold text-zinc-100">Embedding Distribution Drift</span>
              <DriftStatusBadge status={metrics.overall_status} />
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-6 text-xs">
          <div>
            <span className="text-zinc-400">Baseline Window:</span>
            <div className="font-mono text-zinc-300">{metrics.baseline_period ?? "—"}</div>
          </div>
          <div>
            <span className="text-zinc-400">Evaluation Target:</span>
            <div className="font-mono text-zinc-300">{metrics.target_period ?? "—"}</div>
          </div>
          <div>
            <span className="text-zinc-400">Analyzed Queries:</span>
            <div className="font-mono text-zinc-300">
              {(metrics.total_queries_analyzed ?? 0).toLocaleString("en-US")}
            </div>
          </div>
          <div>
            <span className="text-zinc-400">Drifting Clusters:</span>
            <div className="font-mono font-medium text-amber-300">
              {clusters_drifting} clusters
            </div>
          </div>
        </div>
      </div>

      {/* Grid of Statistical Metric Cards */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
        {primaryMetrics.map(({ key, item, sublabel }) => (
          <MetricCard key={key} metric={item} sublabel={sublabel} />
        ))}
      </div>

      {/* Cluster Drift Summary & Historical Timeline Sparkline */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        {/* Top Drifting Clusters */}
        <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 lg:col-span-1">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
            Cluster Drift Ranking
          </h2>
          <p className="mt-0.5 text-xs text-zinc-400">
            Clusters with the highest semantic shift rate
          </p>

          <div className="mt-3 space-y-2">
            {top_drifting_clusters.length === 0 ? (
              <p className="rounded-sm border border-zinc-800/80 bg-zinc-950/60 px-3 py-2 text-xs text-zinc-400">
                No drifting cluster metrics reported yet.
              </p>
            ) : (
              top_drifting_clusters.map((c) => (
                <div
                  key={c.cluster_id}
                  className="flex items-center justify-between rounded-sm border border-zinc-800/80 bg-zinc-950/60 p-2 text-xs"
                >
                  <div className="min-w-0 pr-2">
                    <div className="truncate font-medium text-zinc-200">{c.cluster_name}</div>
                    <div className="font-mono text-[11px] text-zinc-400">{c.cluster_id}</div>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <span className="font-mono text-xs tabular-nums text-zinc-200">
                      {c.drift_score.toFixed(3)}
                    </span>
                    <DriftStatusBadge status={c.status} />
                  </div>
                </div>
              ))
            )}
          </div>
        </div>

        {/* 7-Day Drift Timeline Sparkline Chart */}
        <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 lg:col-span-2">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
                Drift Progression Timeline
              </h2>
              <p className="mt-0.5 text-xs text-zinc-400">
                Daily Jensen-Shannon Divergence trend (7 days)
              </p>
            </div>
            <div className="flex items-center gap-3 text-xs text-zinc-400">
              <span className="inline-flex items-center gap-1.5 font-mono text-[11px]">
                <span className="h-2 w-2 rounded-full bg-sky-400" />
                JS Div
              </span>
              <span className="inline-flex items-center gap-1.5 font-mono text-[11px]">
                <span className="h-2 w-2 rounded-full bg-amber-400" />
                PSI
              </span>
            </div>
          </div>

          {/* The bars are drawn for the eye; the same values are listed for screen readers (W1, Z1-L3). */}
          <ul className="sr-only" aria-label="Daily drift values">
            {timeline.map((point, index) => (
              <li key={point.timestamp ?? `point-${index}`}>
                {point.timestamp ? point.timestamp.split("T")[0] : "date not reported"}: Jensen-Shannon{" "}
                {point.jensen_shannon === null ? "not reported" : fmt(point.jensen_shannon)}, PSI{" "}
                {point.psi === null ? "not reported" : fmt(point.psi)}
              </li>
            ))}
          </ul>
          <div aria-hidden="true" className="mt-4 flex h-32 items-end gap-2 border-b border-zinc-800 pb-2">
            {timeline.map((point, index) => {
              const heightPercentJS = barHeight(point.jensen_shannon);
              const heightPercentPSI = barHeight(point.psi);
              const dateStr = point.timestamp ? point.timestamp.split("T")[0]?.slice(5) : "—";
              // A value the server did not send shows a visible "—" where its bar would be.
              const bar = (value: number | null, height: number, color: string, name: string) =>
                value === null ? (
                  <span className="w-2.5 text-center font-mono text-[10px] leading-none text-zinc-400">—</span>
                ) : (
                  <div className={`w-2.5 rounded-t transition-all ${color}`} style={{ height: `${height}%` }} title={`${name}: ${fmt(value)}`} />
                );

              return (
                <div
                  key={point.timestamp ?? `point-${index}`}
                  className="flex flex-1 flex-col items-center gap-1 h-full justify-end group relative"
                >
                  {/* Tooltip on hover */}
                  <div className="opacity-0 group-hover:opacity-100 transition-opacity absolute -top-12 z-20 pointer-events-none rounded-sm bg-zinc-800 px-2 py-1 text-[10px] font-mono shadow-sm text-zinc-200 whitespace-nowrap">
                    JS: {fmt(point.jensen_shannon)} | PSI: {fmt(point.psi)}
                  </div>

                  <div className="flex items-end gap-1 w-full justify-center h-24">
                    {bar(point.jensen_shannon, heightPercentJS, "bg-sky-400/80 hover:bg-sky-400", "JS")}
                    {bar(point.psi, heightPercentPSI, "bg-amber-400/80 hover:bg-amber-400", "PSI")}
                  </div>
                  <span className="font-mono text-[10px] text-zinc-400">{dateStr}</span>
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
}
