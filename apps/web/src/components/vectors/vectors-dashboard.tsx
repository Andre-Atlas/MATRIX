"use client";

import { useState } from "react";
import type { VectorDriftResponse, VectorProjectionResponse } from "@/lib/types";
import { VectorProjector } from "./vector-projector";
import { DriftMonitor } from "./drift-monitor";
import { ClusterGapList } from "./cluster-gap-list";
import { formatDriftMetric } from "@/lib/vectors";
import { EngineProvenanceBadge, Kpi } from "@/components/ui";

interface VectorsDashboardProps {
  projection: VectorProjectionResponse;
  drift: VectorDriftResponse;
  /** The drift route answered 403: it needs the member role (W1). The projection still shows. */
  driftLocked?: boolean;
}

export function VectorsDashboard({ projection, drift, driftLocked = false }: VectorsDashboardProps) {
  const [selectedClusterId, setSelectedClusterId] = useState<string | null>(null);

  const selectedCluster = selectedClusterId
    ? projection.clusters.find((c) => c.id === selectedClusterId)
    : null;

  // The page banner covers projection and drift together; the projector gets only its own provenance,
  // exactly as the server sent it (no drift conditions, no invented engine; "—" when missing, Z1-L16).
  // The server decides what is simulated: PCA over real embeddings (the compose image has no UMAP) is not.
  const isSimulated = projection.simulated === true || drift.simulated === true || drift.mode === "demo";

  // AND-134: too few real texts, or the local model is down. No made-up points; say what is missing.
  const notReady =
    projection.unavailable ?? drift.unavailable
      ? { title: "Local embedding model unavailable", body: projection.unavailable ?? drift.unavailable ?? "" }
      : projection.insufficient_data
        ? {
            title: "Not enough data yet",
            body: `The project has too few texts in its traces to draw the map${
              projection.insufficient_data.missing !== null
                ? `: ${projection.insufficient_data.missing} more needed`
                : ""
            }. Send traces with queries or retrieved documents.`,
          }
        : null;
  if (notReady && projection.points.length === 0) {
    return (
      <div role="status" data-testid="vectors-not-ready" className="rounded-lg border border-zinc-700/60 bg-zinc-900/40 px-4 py-6 text-sm text-zinc-200">
        <p className="font-medium">{notReady.title}</p>
        <p className="mt-1 text-xs text-zinc-400">{notReady.body}</p>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div
        role="status"
        className={`flex flex-wrap items-center gap-2 rounded-lg border px-3.5 py-2.5 text-xs ${
          isSimulated
            ? "border-amber-700/60 bg-amber-950/30 text-amber-200"
            : "border-emerald-800/60 bg-emerald-950/30 text-emerald-200"
        }`}
      >
        <EngineProvenanceBadge
          simulated={isSimulated}
          engine={projection.engine}
          embedding={projection.embedding}
          reason={isSimulated ? projection.engine || (drift.mode === "demo" ? "drift demo mode" : undefined) : undefined}
        />
        <span>
          {isSimulated
            ? "Vector projection and drift metrics are running in simulated demo mode."
            : `Vector projection and statistical drift metrics computed on real embeddings.${
                projection.engine === "pca-lite"
                  ? " The map uses PCA and k-means, because UMAP and HDBSCAN are not installed on this server."
                  : ""
              }`}
        </span>
      </div>

      {/* Top KPI Cards Row */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Kpi
          label="Total Vectors"
          value={projection.total_points}
          sub={`${projection.points.filter((p) => p.type === "query").length} queries, ${
            projection.points.filter((p) => p.type === "document").length
          } docs`}
        />
        <Kpi
          label="Clusters"
          value={projection.clusters.length}
          sub={
            selectedCluster
              ? `Filtered: ${selectedCluster.name.slice(0, 18)}…`
              : "All clusters active"
          }
        />
        <Kpi
          label="Knowledge Gaps"
          value={projection.gaps.length}
          sub="Uncovered query topics"
          tone={projection.gaps.length > 0 ? "warn" : "default"}
        />
        {driftLocked ? (
          <Kpi label="Drift Status" value="—" sub="Needs the member role" />
        ) : (
          <Kpi
            label="Drift Status"
            value={drift.status ? drift.status.toUpperCase() : "—"}
            sub={`JS: ${formatDriftMetric(drift.metrics.jensen_shannon.value, { decimals: 3 })} | PSI: ${formatDriftMetric(drift.metrics.psi.value, { decimals: 3 })}`}
            tone={drift.status === "critical" ? "error" : drift.status === "warning" ? "warn" : "default"}
          />
        )}
      </div>

      {/* Main Vector Space Canvas */}
      <section aria-label="Vector Space Projection">
        <VectorProjector
          points={projection.points}
          clusters={projection.clusters}
          selectedClusterId={selectedClusterId}
          onClusterSelect={setSelectedClusterId}
          simulated={projection.simulated}
          engine={projection.engine}
          embedding={projection.embedding}
          totalPoints={projection.total_points}
        />
      </section>

      {/* Drift Observatory Panel */}
      <section aria-label="Drift Observatory">
        {driftLocked ? (
          <p className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 text-sm text-zinc-300">
            Drift metrics embed this project&apos;s traces with the local model, so they need the member role
            in this project. Ask a project admin for access.
          </p>
        ) : (
          <DriftMonitor driftData={drift} />
        )}
      </section>

      {/* Clusters and Knowledge Gaps List */}
      <section aria-label="Clusters and Knowledge Gaps">
        <ClusterGapList
          clusters={projection.clusters}
          gaps={projection.gaps}
          selectedClusterId={selectedClusterId}
          onSelectCluster={setSelectedClusterId}
        />
      </section>
    </div>
  );
}
