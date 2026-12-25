// @vitest-environment jsdom
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import axe from "axe-core";
import { VectorsDashboard } from "./vectors-dashboard";
import { adaptVectorsData } from "@/lib/vectors";

afterEach(cleanup);

// AND-134: what the server now sends when it has nothing real to show.
const rawProj = (extra: Record<string, unknown>) => ({
  points: [], clusters: [], engine: "none", embedding: "none", simulated: false,
  metadata: { total_points: 0, simulated: false }, ...extra,
});
const rawDrift = (extra: Record<string, unknown>) => ({
  status: "insufficient_data", engine: "none", embedding: "none", simulated: false, history: [],
  metrics: { jsd: 0, psi: 0, centroid_drift: 0, drift_level: "healthy" }, thresholds: {}, ...extra,
});

describe("vectors with nothing real to show (AND-134)", () => {
  it("says how many texts are missing and draws no map or demo banner", async () => {
    const { projection, drift } = adaptVectorsData(
      rawProj({ insufficient_data: { what: "texts", required: 6, available: 2, missing: 4 } }),
      rawDrift({ insufficient_data: { what: "traces", missing: 8 } }),
    );
    const { container } = render(<VectorsDashboard projection={projection} drift={drift} />);
    const box = screen.getByTestId("vectors-not-ready");
    expect(box.textContent).toContain("Not enough data yet");
    expect(box.textContent).toContain("4 more needed");
    expect(screen.queryByText(/simulated demo mode/)).toBeNull();
    const results = await axe.run(container);
    expect(results.violations.filter((v) => v.impact !== "minor").map((v) => v.id)).toEqual([]);
  });

  it("tells the user when the local embedding model is down", () => {
    const reason = "the local embedding model (Ollama) is not answering";
    const { projection, drift } = adaptVectorsData(rawProj({ unavailable: reason }), rawDrift({ status: "unavailable", unavailable: reason }));
    render(<VectorsDashboard projection={projection} drift={drift} />);
    expect(screen.getByTestId("vectors-not-ready").textContent).toContain("Local embedding model unavailable");
    expect(screen.getByTestId("vectors-not-ready").textContent).toContain(reason);
  });
});

// Z1, ciclo 11: the compose image has no UMAP; PCA of the local model's embeddings is real, and the page called it a demo.
describe("vectors drawn with PCA", () => {
  const points = [{ id: "q1", kind: "query", label: "refund", x: 0, y: 0, z: 0, cluster_id: 0 }];
  const metrics = rawDrift({ status: "healthy", engine: "pca-lite", embedding: "ollama/all-minilm" });

  it("reads as real over real embeddings, and says which method drew the map", () => {
    const { projection, drift } = adaptVectorsData(
      rawProj({ points, engine: "pca-lite", embedding: "ollama/all-minilm" }), metrics,
    );
    render(<VectorsDashboard projection={projection} drift={drift} />);
    expect(screen.queryByText("Simulated")).toBeNull();
    expect(screen.queryByText(/simulated demo mode/)).toBeNull();
    expect(screen.getByText(/computed on real embeddings.*PCA and k-means/)).toBeTruthy();
  });

  it("still reads as simulated over the hash embedding", () => {
    const { projection, drift } = adaptVectorsData(
      rawProj({ points, engine: "pca-lite", embedding: "hash-3gram (demo)", simulated: true }), metrics,
    );
    render(<VectorsDashboard projection={projection} drift={drift} />);
    expect(screen.getAllByText("Simulated").length).toBeGreaterThan(0);
    expect(screen.getByText(/simulated demo mode/)).toBeTruthy();
  });
});
