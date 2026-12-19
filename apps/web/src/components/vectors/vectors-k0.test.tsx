// @vitest-environment jsdom
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { VectorProjector } from "./vector-projector";
import { ClusterGapList } from "./cluster-gap-list";
import { DriftMonitor } from "./drift-monitor";
import { VectorsDashboard } from "./vectors-dashboard";
import { adaptVectorsData, filterKnowledgeGaps, gapSeverity, isForbidden } from "@/lib/vectors";
import type { KnowledgeGap, VectorPoint } from "@/lib/types";

afterEach(cleanup);

const points: VectorPoint[] = [
  { id: "q1", label: "query one", type: "query", x: 0, y: 0, cluster_id: "0" },
  { id: "d1", label: "doc one", type: "document", x: 1, y: 1, cluster_id: "0" },
  { id: "g1", label: "gap one", type: "gap", x: 2, y: 0.5, cluster_id: "0" },
];

const plotPoints = () =>
  within(screen.getByRole("group", { name: /Vector embedding projection scatter plot/ })).getAllByRole("button");

describe("VectorProjector keyboard (Z1-M11)", () => {
  it("is a single Tab stop whose focus moves with the arrow keys", () => {
    render(<VectorProjector points={points} clusters={[]} simulated={false} engine="umap+hdbscan" embedding="minilm" />);
    const marks = plotPoints();
    expect(marks).toHaveLength(3);
    expect(marks.map((m) => m.getAttribute("tabindex"))).toEqual(["0", "-1", "-1"]);

    marks[0].focus();
    fireEvent.keyDown(marks[0], { key: "ArrowRight" });
    expect(document.activeElement).toBe(marks[1]);
    expect(plotPoints().map((m) => m.getAttribute("tabindex"))).toEqual(["-1", "0", "-1"]);

    fireEvent.keyDown(marks[1], { key: "End" });
    expect(document.activeElement).toBe(marks[2]);
    fireEvent.keyDown(marks[2], { key: "ArrowRight" }); // stays on the last one
    expect(document.activeElement).toBe(marks[2]);
    fireEvent.keyDown(marks[2], { key: "Home" });
    expect(document.activeElement).toBe(marks[0]);
    fireEvent.keyDown(marks[0], { key: "ArrowLeft" });
    expect(document.activeElement).toBe(marks[0]);
  });
});

describe("VectorProjector provenance (Z1-L16)", () => {
  it("shows the server's engine and embedding as sent, and — when they are missing", () => {
    const { rerender } = render(<VectorProjector points={points} clusters={[]} simulated={false} engine="umap+hdbscan" embedding="minilm" />);
    expect(screen.getByTitle("engine · embedding").textContent).toBe("Engine umap+hdbscan · , embedding minilm");
    expect(screen.queryByTitle(/^Simulated/)).toBeNull();

    rerender(<VectorProjector points={points} clusters={[]} />);
    expect(screen.getByTitle("engine · embedding").textContent).toBe("Engine — · , embedding —");
    expect(screen.getByText(/^Simulated:/).textContent).toContain("—");

    rerender(<VectorProjector points={points} clusters={[]} simulated engine="pca-lite" />);
    expect(screen.getByTitle("Simulated (hash embedding, not a real model)")).toBeTruthy();
  });
});

describe("knowledge gap severity (Z1-L18)", () => {
  const gap = (id: string, severity: KnowledgeGap["severity"]): KnowledgeGap => ({
    id, cluster_id: "0", cluster_name: "C0", query_text: null, missing_topic: `topic ${id}`, frequency: 1,
    severity, suggested_action: null, last_detected: null,
  });

  it("stays null when the server sends none (never a made-up warning)", () => {
    const { projection } = adaptVectorsData(
      { points: [], gaps: [{ id: "a", cluster_id: "0" }, { id: "b", cluster_id: "0", severity: "critical" }, { id: "c", cluster_id: "0", severity: "bogus" }] },
      {},
    );
    expect(projection.gaps.map((g: KnowledgeGap) => g.severity)).toEqual([null, "critical", null]);
    expect(gapSeverity(undefined)).toBeNull();
    expect(gapSeverity("low")).toBe("low");
  });

  it("filters gaps without a severity apart from the warnings", () => {
    const gaps = [gap("a", null), gap("b", "warning")];
    expect(filterKnowledgeGaps(gaps, { severity: "warning" }).map((g) => g.id)).toEqual(["b"]);
    expect(filterKnowledgeGaps(gaps, { severity: "none" }).map((g) => g.id)).toEqual(["a"]);
    expect(filterKnowledgeGaps(gaps, { severity: "all" })).toHaveLength(2);
  });

  it("shows — for a gap without severity", () => {
    render(<ClusterGapList clusters={[]} gaps={[gap("a", null)]} />);
    fireEvent.click(screen.getByRole("button", { name: /Knowledge Gaps/ }));
    const badge = screen.getByText("Severity").closest("span")!;
    expect(badge.textContent).toBe("Severity —not reported");
    expect(screen.queryByText("Warning Gap")).toBeNull();
    expect(screen.getByRole("option", { name: "Not reported (—)" })).toBeTruthy();
  });
});

describe("knowledge gap time (Z1 do Ciclo 7)", () => {
  it("shows the last detection in UTC whatever the browser time zone (no hydration mismatch)", () => {
    const original = process.env.TZ;
    process.env.TZ = "America/Sao_Paulo";
    try {
      const g: KnowledgeGap = {
        id: "tz", cluster_id: "0", cluster_name: "C0", query_text: null, missing_topic: "topic tz", frequency: 1,
        severity: "warning", suggested_action: null, last_detected: "2026-12-19T01:05:00Z",
      };
      render(<ClusterGapList clusters={[]} gaps={[g]} />);
      fireEvent.click(screen.getByRole("button", { name: /Knowledge Gaps/ }));
      expect(screen.getByText(/01:05 UTC/)).toBeTruthy();
    } finally {
      if (original === undefined) delete process.env.TZ;
      else process.env.TZ = original;
    }
  });
});

describe("knowledge gap frequency (Z1 do ciclo 5)", () => {
  it("stays null when the server sends none and reads — instead of a made-up 1", () => {
    const { projection } = adaptVectorsData({ points: [], gaps: [{ id: "a", cluster_id: "0" }, { id: "b", cluster_id: "0", frequency: 7 }] }, {});
    expect(projection.gaps.map((g: KnowledgeGap) => g.frequency)).toEqual([null, 7]);

    render(<ClusterGapList clusters={[]} gaps={projection.gaps} />);
    fireEvent.click(screen.getByRole("button", { name: /Knowledge Gaps/ }));
    expect(screen.getByText("queries sem resposta: sem dado")).toBeTruthy();
    expect(screen.getByText("7 queries sem resposta")).toBeTruthy();
    expect(screen.queryByText(/^1 queries sem resposta/)).toBeNull();
  });
});

describe("drift status from the server only (Z1 do ciclo 5)", () => {
  // The server's real format (vectors/drift.py): flat metrics, drift_level for the JSD, thresholds for the JSD.
  const serverDrift = {
    status: "warning",
    simulated: true,
    metrics: { jsd: 0.12, psi: 0.9, centroid_drift: 0.5, drift_level: "warning" },
    thresholds: { healthy_max: 0.1, warning_max: 0.25 },
  };

  it("takes the JSD status and thresholds from the server and leaves PSI/centroid without a status", () => {
    const { drift } = adaptVectorsData({ points: [] }, serverDrift);
    expect(drift.status).toBe("warning");
    expect(drift.metrics.overall_status).toBe("warning");
    expect(drift.metrics.jensen_shannon).toMatchObject({ value: 0.12, threshold_warning: 0.1, threshold_critical: 0.25, status: "warning" });
    // PSI 0.9 would be "critical" under a made-up 0.25 limit; the server sends no PSI threshold.
    expect(drift.metrics.psi).toMatchObject({ value: 0.9, threshold_warning: null, threshold_critical: null, status: null });
    expect(drift.metrics.centroid_cosine).toMatchObject({ value: 0.5, threshold_warning: null, threshold_critical: null, status: null });
  });

  it("uses the server's thresholds, not its own, when there is no drift_level", () => {
    const { drift } = adaptVectorsData({ points: [] }, { metrics: { jsd: 0.2 }, thresholds: { healthy_max: 0.3, warning_max: 0.5 } });
    expect(drift.metrics.jensen_shannon.status).toBe("healthy");
    expect(drift.status).toBeNull();
  });

  it("shows a missing metric as — (null), never 0 and healthy", () => {
    const { drift } = adaptVectorsData({ points: [] }, { metrics: { jsd: 0.02 } });
    expect(drift.metrics.psi).toMatchObject({ value: null, status: null });
    expect(drift.metrics.centroid_cosine).toMatchObject({ value: null, status: null });
    expect(drift.metrics.jensen_shannon).toMatchObject({ value: 0.02, status: null });
    expect(drift.status).toBeNull();
    expect(drift.metrics.overall_status).toBeNull();

    render(<DriftMonitor driftData={drift} />);
    const psi = screen.getByRole("heading", { name: "Population Stability Index (PSI)" }).closest("div.rounded-lg")!;
    expect(psi.textContent).toContain("—");
    expect(psi.textContent).toContain("status not reported");
    expect(psi.textContent).toContain("No threshold from the server");
    expect(psi.textContent).not.toMatch(/Healthy|0\.000/);
  });

  it("draws a timeline point with no value as — and no bar, with no invented date (W1, Z1-L3)", () => {
    const { drift } = adaptVectorsData(
      { points: [] },
      { metrics: { jsd: 0.02 }, history: [{ timestamp: "2026-12-18T00:00:00Z", jsd: 0.05 }, { psi: 0.04 }] },
    );
    render(<DriftMonitor driftData={drift} />);
    const first = screen.getByTitle("JS: 0.050");
    expect(first).toBeTruthy();
    // A value the server did not send has no bar: a visible "—" where the bar would be, never 0.000.
    expect(screen.queryByTitle("PSI: —")).toBeNull();
    expect(screen.queryByTitle("JS: —")).toBeNull();
    expect(screen.getByTitle("PSI: 0.040")).toBeTruthy();
    expect(screen.getByText("12-18")).toBeTruthy();
    // Every daily value is also listed for screen readers, not only in the hover tooltip (W1, Z1 W-L3).
    const list = screen.getByRole("list", { name: "Daily drift values" });
    const items = within(list).getAllByRole("listitem").map((li) => li.textContent);
    expect(items).toEqual([
      "2026-12-18: Jensen-Shannon 0.050, PSI not reported",
      "date not reported: Jensen-Shannon not reported, PSI 0.040",
    ]);
    expect(screen.queryByText(/0\.000/)).toBeNull();
  });
});

describe("drift needs the member role (W1)", () => {
  it("shows the projection and a note instead of drift numbers when the drift answered 403", () => {
    const { projection, drift } = adaptVectorsData({ points: [] }, undefined);
    render(<VectorsDashboard projection={projection} drift={drift} driftLocked />);
    expect(screen.getByText("Needs the member role")).toBeTruthy();
    const section = screen.getByRole("region", { name: "Drift Observatory" });
    expect(section.textContent).toMatch(/need the member role/);
    expect(within(section).queryByText(/Jensen-Shannon/)).toBeNull();
  });

  it("tells a 403 apart from other errors", () => {
    expect(isForbidden({ status: 403 })).toBe(true);
    expect(isForbidden({ status: 429 })).toBe(false);
    expect(isForbidden(undefined)).toBe(false);
  });
});
