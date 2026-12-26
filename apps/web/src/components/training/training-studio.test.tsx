// @vitest-environment jsdom
import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { mockGet } from "@/lib/mock-api";
import {
  canonicalRunMetricKeys,
  canonicalRunToTrainingRun,
  canonicalSeriesToTrainingSeries,
  canonicalSweepDetailToSweepDetail,
  canonicalSweepToMLOpsSweep,
  groupReportsByRun,
  reportsQuery,
  RUNS_WITH_REPORTS,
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
import { TrainingStudioClient } from "./training-studio-client";
import { SweepsTab } from "./sweeps-tab";
import { ClassicMlTab } from "./classic-ml-tab";

vi.mock("@/components/ui", async () => {
  const actual = await vi.importActual<typeof import("@/components/ui")>("@/components/ui");
  return {
    ...actual,
    PageHeader: ({
      title,
      subtitle,
      actions,
    }: {
      title: React.ReactNode;
      subtitle?: React.ReactNode;
      actions?: React.ReactNode;
    }) => (
      <header>
        <h1>{title}</h1>
        {subtitle}
        {actions}
      </header>
    ),
  };
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

async function loadFixtures() {
  const runsResp = await mockGet<ListResponse<Run>>("/api/v1/runs", { limit: 100 });
  const sweepsResp = await mockGet<ListResponse<CanonicalSweep>>("/api/v1/sweeps");

  const runs: TrainingRun[] = [];
  for (const r of runsResp.items) {
    const reportsResp = await mockGet<{ items: Report[] }>(`/api/v1/runs/${r.id}/reports`).catch(
      () => ({ items: [] as Report[] }),
    );
    runs.push(canonicalRunToTrainingRun(r, reportsResp.items));
  }
  const sweeps: MLOpsSweep[] = sweepsResp.items.map((s) => canonicalSweepToMLOpsSweep(s));

  const seriesByRun: Record<string, Record<string, TrainingMetricPoint[]>> = {};
  for (const r of runs.slice(0, 3)) {
    const keyResp = await mockGet<{ keys: MetricKeyStat[] }>(`/api/v1/runs/${r.id}/metric-keys`);
    const keys = canonicalRunMetricKeys(r, keyResp.keys);
    const s = await mockGet<SeriesResponse>(`/api/v1/runs/${r.id}/metrics`, {
      keys: keys.join(","),
    });
    seriesByRun[r.id] = canonicalSeriesToTrainingSeries(s);
  }
  const rawSweepDetail = await mockGet<CanonicalSweepDetail>(`/api/v1/sweeps/${sweeps[0].id}`);
  const sweepDetail: SweepDetail = canonicalSweepDetailToSweepDetail(rawSweepDetail);
  return { runs, sweeps, seriesByRun, sweepDetail };
}

describe("TrainingStudioClient", () => {
  it("renders 4 KPIs and shows the view the address asks for", async () => {
    const { runs, seriesByRun } = await loadFixtures();
    const { rerender } = render(<TrainingStudioClient initialRuns={runs} initialSeriesByRun={seriesByRun} />);

    expect(screen.getByText("Active Runs")).toBeTruthy();
    expect(screen.getByText("Completed (7d)")).toBeTruthy();
    expect(screen.getByText("Best Eval Loss")).toBeTruthy();
    expect(screen.getByText("Avg GPU VRAM")).toBeTruthy();
    expect(screen.getByRole("heading", { level: 1, name: "Live curves" })).toBeTruthy();
    expect(screen.getByLabelText("Training Metric Curves")).toBeTruthy();
    expect(screen.queryByText("ROC-AUC Curve")).toBeNull();

    rerender(<TrainingStudioClient tab="classic" initialRuns={runs} initialSeriesByRun={seriesByRun} />);
    expect(screen.getByRole("heading", { level: 1, name: "Classic ML" })).toBeTruthy();
    expect(screen.getByText("ROC-AUC Curve")).toBeTruthy();
    expect(screen.queryByLabelText("Training Metric Curves")).toBeNull();
  });

  it("renders empty state when no runs exist", () => {
    render(
      <TrainingStudioClient
        initialRuns={[]}
        initialSeriesByRun={{}}
      />,
    );
    expect(screen.getByText("No training runs recorded yet")).toBeTruthy();
  });

  it("renders error alert with Retry button when initialError is present", () => {
    render(
      <TrainingStudioClient
        initialRuns={[]}
        initialSeriesByRun={{}}
        initialError="Backend unavailable"
      />,
    );
    const alert = screen.getByRole("alert");
    expect(alert.textContent).toContain("Backend unavailable");
    expect(within(alert).getByRole("button", { name: "Retry" })).toBeTruthy();
  });

  it("toggles Chart/Data Table and opens/closes CompareDrawer with Escape", async () => {
    const { runs, seriesByRun } = await loadFixtures();
    render(
      <TrainingStudioClient
        initialRuns={runs}
        initialSeriesByRun={seriesByRun}
      />,
    );

    const curvesSection = screen.getByLabelText("Training Metric Curves");
    const toggleBtn = within(curvesSection).getByRole("button", { name: "Data Table" });
    fireEvent.click(toggleBtn);
    expect(within(curvesSection).getByRole("table")).toBeTruthy();
    expect(within(curvesSection).getByRole("button", { name: "Chart View" })).toBeTruthy();

    const compareBtn = screen.getByRole("button", { name: /Compare Selected/i });
    fireEvent.click(compareBtn);
    const dialog = screen.getByRole("dialog");
    expect(dialog.getAttribute("aria-modal")).toBe("true");
    expect(within(dialog).getByText(/Compare Training Runs/i)).toBeTruthy();

    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("shows Retry alert when loading run metrics fails and succeeds on Retry without caching {}", async () => {
    const { runs, seriesByRun } = await loadFixtures();
    expect(runs.length).toBeGreaterThanOrEqual(4);
    const targetRun = runs[3];

    let metricKeyCalls = 0;
    let metricsCalls = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/metric-keys")) {
        metricKeyCalls += 1;
        return {
          ok: true,
          status: 200,
          headers: new Headers(),
          text: async () => JSON.stringify({ keys: [{ key: "train/loss" }] }),
        } as Response;
      }
      if (url.includes("/metrics")) {
        metricsCalls += 1;
        if (metricsCalls === 1) {
          return {
            ok: false,
            status: 500,
            headers: new Headers(),
            text: async () => JSON.stringify({ detail: "ClickHouse timeout" }),
          } as Response;
        }
        return {
          ok: true,
          status: 200,
          headers: new Headers(),
          text: async () =>
            JSON.stringify({ series: { "train/loss": [{ step: 1, value: 0.42 }] } }),
        } as Response;
      }
      throw new Error(`Unexpected fetch URL: ${url}`);
    });

    render(
      <TrainingStudioClient
        initialRuns={runs}
        initialSeriesByRun={seriesByRun}
      />,
    );

    const checkbox = screen.getByLabelText(`Select run ${targetRun.name}`);
    fireEvent.click(checkbox);

    const alert = await waitFor(() => screen.getByRole("alert"));
    expect(alert.textContent).toContain("ClickHouse timeout");
    const retryBtn = within(alert).getByRole("button", { name: "Retry" });

    fireEvent.click(retryBtn);
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    expect(metricKeyCalls).toBe(2);
    expect(metricsCalls).toBe(2);
  });
});

describe("SweepsTab", () => {
  it("filters trials in real time using keyboard min/max axis inputs", async () => {
    const { sweeps, sweepDetail } = await loadFixtures();
    render(
      <SweepsTab
        sweeps={sweeps}
        selectedSweepId={sweeps[0].id}
        sweepDetail={sweepDetail}
        loadingSweep={false}
        onSelectSweep={vi.fn()}
      />,
    );

    const initialCount = sweepDetail.analysis.parallel_coordinates.trials.length;
    expect(screen.getByText(`Filtered Trials (${initialCount})`)).toBeTruthy();

    const lossMaxInput = screen.getByLabelText("eval/loss maximum") as HTMLInputElement;
    fireEvent.change(lossMaxInput, { target: { value: "0.5" } });

    const filteredHeading = screen.getByText(/Filtered Trials \(/);
    const match = filteredHeading.textContent?.match(/\((\d+)\)/);
    const filteredCount = match ? Number(match[1]) : -1;
    expect(filteredCount).toBeGreaterThan(0);
    expect(filteredCount).toBeLessThan(initialCount);
  });
});

describe("ClassicMlTab", () => {
  it("renders ROC-AUC, Confusion Matrix Counts/Row % toggle, and empty state for non-classic run", async () => {
    const { runs } = await loadFixtures();
    const classicRun = runs.find((r) => Boolean(r.classic_eval))!;
    const loraRun = runs.find((r) => !r.classic_eval)!;

    const { rerender } = render(
      <ClassicMlTab runs={runs} selectedRunId={classicRun.id} onSelectRun={vi.fn()} />,
    );

    const grid = screen.getByRole("grid");
    const firstCell = String(classicRun.classic_eval?.confusion_matrix?.matrix?.[0]?.[0] ?? "");
    expect(firstCell).not.toBe("");
    expect(grid.textContent).toContain(firstCell);

    fireEvent.click(screen.getByRole("button", { name: "Row %" }));
    expect(grid.textContent).toContain("%");

    rerender(<ClassicMlTab runs={runs} selectedRunId={loraRun.id} onSelectRun={vi.fn()} />);
    expect(screen.getByText(/No classic evaluation metrics/i)).toBeTruthy();
  });
});

describe("reports of the training screen", () => {
  it("come in one call, for the newest runs, grouped by run", async () => {
    const { items: runs } = await mockGet<ListResponse<Run>>("/api/v1/runs", { limit: 100 });
    const query = reportsQuery(runs);
    expect(query.split(",")).toHaveLength(Math.min(runs.length, RUNS_WITH_REPORTS));
    const { items } = await mockGet<{ items: Report[] }>("/api/v1/runs/reports", { run_ids: query });
    const byRun = groupReportsByRun(items);
    expect(Object.keys(byRun).length).toBeGreaterThan(0);
    for (const r of runs.slice(0, RUNS_WITH_REPORTS)) {
      const alone = await mockGet<{ items: Report[] }>(`/api/v1/runs/${r.id}/reports`);
      expect(byRun[r.id] ?? []).toEqual(alone.items);
    }
  });
});
