import { describe, expect, it } from "vitest";
import { ApiError } from "./api-error";
import { DEFAULT_VIEW_3D, adaptVectorsData, build3DOption, hasWebGL, stepView3D, vectorBusyInfo } from "./vectors";
import type { VectorPoint } from "./types";

const pts: VectorPoint[] = [
  { id: "q1", label: "how <b>", type: "query", x: 1, y: 2, z: 3, cluster_id: "0" },
  { id: "d1", label: "doc", type: "document", x: 0, y: 0, z: 0, cluster_id: "0" },
  { id: "g1", label: "gap", type: "gap", x: 1, y: 1, cluster_id: "1" },
];

describe("vectorBusyInfo", () => {
  it("reads a 429 local_model_busy with retry_after", () => {
    const err = new ApiError(429, JSON.stringify({ detail: { code: "local_model_busy", message: "local model busy: lane", retry_after: 7 } }));
    expect(vectorBusyInfo(err)).toEqual({ code: "local_model_busy", message: "local model busy: lane", retryAfter: 7 });
  });
  it("prefers the Retry-After header and tolerates non-JSON bodies", () => {
    expect(vectorBusyInfo(new ApiError(429, "busy", 3))).toEqual({ code: "busy", message: "", retryAfter: 3 });
  });
  it("is null for other errors", () => {
    expect(vectorBusyInfo(new ApiError(500, "{}"))).toBeNull();
    expect(vectorBusyInfo(new Error("x"))).toBeNull();
  });
});

describe("3D projector helpers", () => {
  it("has no WebGL in jsdom (2D fallback)", () => {
    expect(hasWebGL()).toBe(false);
    expect(hasWebGL(undefined)).toBe(false);
  });
  it("steps and clamps the camera", () => {
    expect(stepView3D(DEFAULT_VIEW_3D, "right").beta).toBe(55);
    expect(stepView3D({ ...DEFAULT_VIEW_3D, beta: 5 }, "left").beta).toBe(350);
    expect(stepView3D({ ...DEFAULT_VIEW_3D, alpha: 85 }, "up").alpha).toBe(90);
    expect(stepView3D({ ...DEFAULT_VIEW_3D, distance: 90 }, "in").distance).toBe(80);
  });
  it("builds one series per type with distinct symbols and no animation under reduced motion", () => {
    const opt = build3DOption(pts, { reducedMotion: true, view: DEFAULT_VIEW_3D, selectedId: "q1" }) as {
      animation: boolean;
      series: { symbol: string; data: { id: string; value: number[]; symbolSize?: number }[] }[];
      grid3D: { viewControl: { autoRotate: boolean; animation: boolean } };
      tooltip: { formatter: (p: unknown) => string };
    };
    expect(opt.animation).toBe(false);
    expect(opt.grid3D.viewControl).toMatchObject({ autoRotate: false, animation: false });
    expect(opt.series.map((s) => s.symbol)).toEqual(["circle", "rect", "diamond"]);
    expect(opt.series[0].data[0]).toMatchObject({ id: "q1", value: [1, 2, 3], symbolSize: 18 });
    expect(opt.series[2].data[0].value).toEqual([1, 1, 0]);
    expect(opt.tooltip.formatter({ data: { name: "how <b>", kind: "query", cluster: "c" } })).toContain("&lt;b&gt;");
  });
  it("keeps the server's simulated flag, also from metadata", () => {
    expect(adaptVectorsData({ points: [], metadata: { simulated: true, engine: "pca-lite" } }, {}).projection).toMatchObject({ simulated: true, engine: "pca-lite" });
  });
  it("reads the real drift cluster_distribution object ({reference, production}) into top clusters", () => {
    const { drift, projection } = adaptVectorsData(
      { points: [], clusters: [{ id: "0", name: "Billing" }, { id: "1", name: "Auth" }] },
      { status: "critical", cluster_distribution: { reference: { "0": 0.5, "1": 0.5 }, production: { "0": 0.2, "1": 0.8 } } },
    );
    expect(drift.top_drifting_clusters).toHaveLength(2);
    expect(drift.top_drifting_clusters[0]).toMatchObject({ cluster_id: "0", cluster_name: "Billing", drift_score: 0.3, status: "critical" });
    expect(drift.clusters_drifting).toBe(2);
    expect(projection.clusters).toHaveLength(2);
  });
  it("does not invent a confidence rate for clusters that have none", () => {
    const { projection } = adaptVectorsData({ points: [], clusters: [{ id: "0", name: "A" }, { id: "1", name: "B", confidence_rate: 0.5 }] }, {});
    expect(projection.clusters[0].confidence_rate).toBeNull();
    expect(projection.clusters[1].confidence_rate).toBe(0.5);
  });
});
