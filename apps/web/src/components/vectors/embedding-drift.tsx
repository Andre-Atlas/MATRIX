import type { VectorDriftResponse } from "@/lib/types";
import { EngineProvenanceBadge } from "@/components/ui";
import { DriftMonitor } from "./drift-monitor";

/** The embedding drift as the server measured it, or what is missing to measure it (AND-134). Nothing is made up. */
export function EmbeddingDrift({ drift }: { drift: VectorDriftResponse }) {
  const missing = drift.unavailable
    ? { title: "Local embedding model unavailable", body: drift.unavailable }
    : drift.insufficient_data
      ? {
          title: "Not enough data yet",
          body: `The project has too few traces to compare two windows${
            drift.insufficient_data.missing !== null ? `: ${drift.insufficient_data.missing} more needed` : ""
          }.`,
        }
      : null;
  if (missing) {
    return (
      <div role="status" data-testid="drift-not-ready" className="rounded-lg border border-zinc-700/60 bg-zinc-900/40 px-4 py-6 text-sm text-zinc-200">
        <p className="font-medium">{missing.title}</p>
        <p className="mt-1 text-xs text-zinc-400">{missing.body}</p>
      </div>
    );
  }
  // The server decides what is simulated: PCA over real embeddings is not (Z1, ciclo 11).
  const simulated = drift.simulated === true || drift.mode === "demo";
  return (
    <div className="space-y-4">
      <div
        role="status"
        className={`flex flex-wrap items-center gap-2 rounded-lg border px-3.5 py-2.5 text-xs ${
          simulated ? "border-amber-700/60 bg-amber-950/30 text-amber-200" : "border-emerald-800/60 bg-emerald-950/30 text-emerald-200"
        }`}
      >
        <EngineProvenanceBadge
          simulated={simulated}
          engine={drift.engine}
          embedding={drift.embedding}
          reason={simulated ? drift.engine || "drift demo mode" : undefined}
        />
        <span>{simulated ? "Drift metrics are running in simulated demo mode." : "Drift metrics computed on real embeddings."}</span>
      </div>
      <DriftMonitor driftData={drift} />
    </div>
  );
}
