// @vitest-environment jsdom
import React from "react";
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import { mockApiMetrics, mockBackupStatus, mockWorkerMetrics } from "@/lib/mock-operations";
import { summarize, type OpsInput } from "@/lib/operations";
import { OperationsView } from "./operations-view";

const NOW = "2026-12-19T16:00:00.000Z";
const NOW_S = Date.parse(NOW) / 1000;

const input = (over: Partial<OpsInput> = {}): OpsInput => ({
  readAt: NOW,
  ready: { status: "ready", dependencies: { database: "ok", clickhouse: "ok" } },
  api: { state: "ok", text: mockApiMetrics(NOW_S) },
  worker: { state: "ok", text: mockWorkerMetrics(NOW_S) },
  backup: { state: "ok", text: mockBackupStatus(NOW_S) },
  ...over,
});

afterEach(cleanup);

describe("OperationsView", () => {
  it("shows health, queue, backup and errors from the metrics", () => {
    render(<OperationsView s={summarize(input())} />);
    expect(screen.getByRole("heading", { level: 1, name: "Operations" })).toBeTruthy();
    const api = screen.getByRole("region", { name: "API" });
    expect(within(api).getByText("Ready")).toBeTruthy();
    expect(within(api).getByText("1 d 2 h")).toBeTruthy();
    const backup = screen.getByRole("region", { name: "Last backup" });
    expect(within(backup).getByText("2026-12-19 10:48")).toBeTruthy();
    expect(within(backup).getByText("5 h 12 min")).toBeTruthy();
    expect(within(backup).getByText("48.2 MB")).toBeTruthy();
    expect(screen.getByText("The oldest online_eval.score job has waited 6 min to run.")).toBeTruthy();
    const kinds = screen.getByRole("table", { name: "Open jobs by kind" });
    expect(within(kinds).getByRole("rowheader", { name: "online_eval.score" })).toBeTruthy();
    const slots = screen.getByRole("table", { name: "Worker slots by lane" });
    const lane = within(slots).getByRole("row", { name: /1 of 4 busy/ });
    expect(within(lane).getByRole("rowheader")).toBeTruthy();
    const errors = screen.getByRole("table", { name: "Error counts since the processes started" });
    const gatewayRow = within(errors).getByRole("rowheader", { name: "Requests that failed" }).closest("tr") as HTMLElement;
    expect(within(gatewayRow).getByText("2")).toBeTruthy();
    expect(within(gatewayRow).getByText("of 511 requests")).toBeTruthy();
    expect(within(errors).getByText("parse_error 3 · timeout 1")).toBeTruthy();
  });

  it('shows "—" for every field that was not reported, read as "not reported"', () => {
    render(<OperationsView s={summarize(input())} />);
    const errors = screen.getByRole("table", { name: "Error counts since the processes started" });
    // sync OTLP mode: the ingest queue has no series
    const dropped = within(errors).getByRole("rowheader", { name: "Accepted spans never written" }).closest("tr") as HTMLElement;
    expect(dropped.textContent).toContain("—");
    expect(within(dropped).getByText("not reported")).toBeTruthy();
  });

  it("with the metrics off and no backup folder, keeps readiness and explains how to turn them on", () => {
    render(
      <OperationsView
        s={summarize(
          input({ api: { state: "off", text: null }, worker: { state: "off", text: null }, backup: { state: "off", text: null } }),
        )}
      />,
    );
    expect(screen.getByRole("note").textContent).toMatch(/MATRIX_METRICS_TOKEN/);
    expect(within(screen.getByRole("region", { name: "API" })).getByText("Ready")).toBeTruthy();
    expect(screen.getByText("Not enough data to tell")).toBeTruthy();
    const backup = screen.getByRole("region", { name: "Last backup" });
    expect(within(backup).getByText("Unknown")).toBeTruthy();
    expect(within(backup).getAllByText("not reported")).toHaveLength(3);
    expect(backup.textContent).toMatch(/MATRIX_BACKUP_STATUS_DIR/);
    const queued = screen.getByText("ready to run").parentElement as HTMLElement;
    expect(queued.textContent).toContain("—");
    // no number is made up anywhere
    expect(screen.getAllByText("not reported").length).toBeGreaterThan(15);
  });

  it("calls out an API that is down and a refused token", () => {
    render(<OperationsView s={summarize(input({ ready: null, worker: { state: "denied", text: null } }))} />);
    expect(within(screen.getByRole("region", { name: "API" })).getByText("Not answering")).toBeTruthy();
    expect(within(screen.getByRole("region", { name: "Worker" })).getByText("Token refused")).toBeTruthy();
    expect(screen.getByRole("note").textContent).toMatch(/refused the metrics token/);
    expect(screen.getByText("The API did not answer its readiness check.")).toBeTruthy();
  });

  it("says when no backup was ever recorded", () => {
    render(<OperationsView s={summarize(input({ backup: { state: "ok", text: null } }))} />);
    expect(within(screen.getByRole("region", { name: "Last backup" })).getByText("None recorded")).toBeTruthy();
    expect(screen.getByText("No backup has been recorded yet.")).toBeTruthy();
  });
});
