// @vitest-environment jsdom
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { driftGet, driftSend, resetMockDrift } from "@/lib/mock-drift";
import type { DriftReportDetail, DriftReportList } from "@/lib/drift";
import { ProxyError } from "@/lib/proxy-client";

const push = vi.fn();
const apiGetMock = vi.fn();
const proxyMock = vi.fn();
let canWrite = true;
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof import("@/lib/api")>()),
  apiGet: (...args: unknown[]) => apiGetMock(...args),
}));
vi.mock("@/lib/proxy-client", async (orig) => ({
  ...(await orig<typeof import("@/lib/proxy-client")>()),
  proxy: (...args: unknown[]) => proxyMock(...args),
}));
vi.mock("next/navigation", async (orig) => ({
  ...(await orig<typeof import("next/navigation")>()),
  notFound: () => {
    throw new Error("notFound");
  },
  useRouter: () => ({ push, refresh: vi.fn() }),
}));
vi.mock("@/components/auth/role-context", () => ({ useCan: () => canWrite }));

import DriftPage from "@/app/(app)/drift/page";
import DriftReportPage from "@/app/(app)/drift/[reportId]/page";
import NewDriftReportPage from "@/app/(app)/drift/new/page";
import { NewReportForm } from "./new-report-form";

const get = (id: string) => structuredClone(driftGet(`/api/v1/drift/reports/${id}`, {})) as DriftReportDetail;
const openReport = async (report: DriftReportDetail) => {
  apiGetMock.mockResolvedValue(report);
  return render(await DriftReportPage({ params: Promise.resolve({ reportId: report.id }) }));
};
const openList = async (data: DriftReportList, page?: string) => {
  apiGetMock.mockImplementation(async (path: string, params: Record<string, string> = {}) => (path === "/api/v1/drift/reports" && !params.monitor_id ? data : driftGet(path, params)));
  return render(await DriftPage({ searchParams: Promise.resolve({ page }) }));
};

beforeEach(() => {
  canWrite = true;
  push.mockReset();
  apiGetMock.mockReset();
  proxyMock.mockReset();
  resetMockDrift();
});
afterEach(cleanup);

describe("list of reports", () => {
  it("shows the state, the verdict in words and a dash where there is no result", async () => {
    await openList(driftGet("/api/v1/drift/reports", {}) as DriftReportList);
    const table = screen.getByRole("table", { name: "Reports" });
    const failed = within(table).getByRole("link", { name: "support-corpus, broken file" }).closest("tr")!;
    expect(within(failed).getByText("failed")).toBeTruthy();
    expect(within(failed).getByText("no verdict")).toBeTruthy();
    expect(within(failed).getAllByText("—").length).toBeGreaterThanOrEqual(2);
    const small = within(table).getByRole("link", { name: "Golden set, before and after" }).closest("tr")!;
    expect(within(small).getByText("Insufficient data")).toBeTruthy();
    expect(within(table).getAllByText("Drift").length).toBeGreaterThan(0);
  });

  it("tells the line over time in words too, with the gap named", async () => {
    await openList(driftGet("/api/v1/drift/reports", {}) as DriftReportList);
    const points = within(screen.getByRole("list", { name: "Drift over time of All traces" })).getAllByRole("listitem");
    expect(points).toHaveLength(4);
    expect(points[0].textContent).toMatch(/Insufficient data$/);
    expect(points[1].textContent).toMatch(/0% of the tested columns drifted/);
  });

  it("hides the new report button from a viewer and pages by offset", async () => {
    canWrite = false;
    const data = driftGet("/api/v1/drift/reports", {}) as DriftReportList;
    await openList({ ...data, total: 120 }, "2");
    expect(apiGetMock).toHaveBeenCalledWith("/api/v1/drift/reports", { limit: 50, offset: 50 });
    expect(screen.queryByRole("link", { name: "New report" })).toBeNull();
    expect(screen.getByRole("link", { name: "Newer" }).getAttribute("href")).toBe("/drift");
    expect(screen.getByRole("link", { name: "Older" }).getAttribute("href")).toBe("/drift?page=3");
  });

  it("explains what to do when there is no report", async () => {
    await openList({ items: [], total: 0, limit: 50, offset: 0 });
    expect(screen.getByText("No drift reports yet")).toBeTruthy();
    expect(screen.getByRole("link", { name: "New report" })).toBeTruthy();
  });
});

describe("one report", () => {
  it("puts the drifted columns first, opens the first one and shows both sides in a table", async () => {
    await openReport(get("dr_week"));
    const table = screen.getByRole("table", { name: "Columns" });
    const buttons = within(table).getAllByRole("button");
    expect(buttons[0].getAttribute("aria-expanded")).toBe("true");
    expect(buttons[0].textContent).toContain("latency_ms");
    expect(document.getElementById(buttons[0].getAttribute("aria-controls")!)).toBeTruthy();
    expect(within(table).getByRole("region", { name: "Histogram values of latency_ms" })).toBeTruthy();
    expect(within(table).getByRole("table", { name: "Summary of latency_ms" })).toBeTruthy();
    fireEvent.click(buttons[0]);
    expect(within(table).queryByRole("region")).toBeNull();
    expect(screen.getByText(/of the 7 tested columns changed/)).toBeTruthy();
  });

  it("filters the columns by verdict", async () => {
    await openReport(get("dr_week"));
    const group = screen.getByRole("group", { name: "Show columns with verdict" });
    fireEvent.click(within(group).getByRole("button", { name: /^Not tested/ }));
    const table = screen.getByRole("table", { name: "Columns" });
    expect(within(table).getAllByRole("button")).toHaveLength(1);
    expect(within(table).getByText(/the reference is constant/)).toBeTruthy();
  });

  it("has a state of its own for too little data, with the reason, and never says there is no drift", async () => {
    await openReport(get("dr_small"));
    expect(screen.getByText("There is too little data to say whether anything changed.")).toBeTruthy();
    expect(screen.getAllByText("12 values on one side; at least 30 are needed on both")).toHaveLength(2);
    expect(screen.queryByText("No drift")).toBeNull();
    // The share of nothing tested is a dash, not 0%.
    expect(screen.getByText("Drifted columns").parentElement!.textContent).toContain("—");
  });

  it("shows text descriptors, schema changes and missing values", async () => {
    await openReport(get("dr_week"));
    const text = screen.getByRole("table", { name: "Text of input" });
    expect(within(text).getByRole("button", { name: /Forbidden pattern 1/ })).toBeTruthy();
    expect(within(text).getByText("3.1%")).toBeTruthy(); // share of new words, not 0.031
    expect(within(screen.getByRole("table", { name: "Missing values" })).getByText("model")).toBeTruthy();
    cleanup();
    await openReport(get("dr_corpus"));
    expect(within(screen.getByRole("list", { name: "Columns and types that changed" })).getAllByRole("listitem")).toHaveLength(3);
  });

  it("waits for the worker, and says why a report failed", async () => {
    const traces = { type: "traces", window: { from: "2026-12-10T00:00:00Z" } };
    const { id } = driftSend("POST", "/api/v1/drift/reports", { reference: traces, current: traces }) as { id: string };
    await openReport(get(id));
    expect(screen.getByText(/Waiting for the worker/)).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
    cleanup();
    await openReport(get("dr_failed"));
    expect(screen.getByRole("alert").textContent).toContain("line 212 is not valid JSON");
  });

  it("survives fields that an older server did not send", async () => {
    const r = get("dr_week");
    const bare = { ...r, summary: { verdict: "drift" }, columns: [{ name: "x", kind: "numeric", verdict: null }], text: null, quality: {}, warnings: null } as unknown as DriftReportDetail;
    await openReport(bare);
    const row = within(screen.getByRole("table", { name: "Columns" })).getByRole("button").closest("tr")!;
    expect(within(row).getAllByText("—").length).toBeGreaterThanOrEqual(5);
  });

  it("answers 404 for a dot segment without calling the API", async () => {
    await expect(DriftReportPage({ params: Promise.resolve({ reportId: "%2E%2E" }) })).rejects.toThrow("notFound");
    expect(apiGetMock).not.toHaveBeenCalled();
  });
});

describe("new report", () => {
  const dataSets = [{ id: "1", name: "sales", kind: "files", description: null, version_count: 2, latest_version: null, created_at: "", created_by: null }];
  const datasets = [{ id: "d1", name: "golden", description: null, item_count: 3, created_at: "" }];
  const lists = (path: string) => {
    if (path.includes("/versions?")) return { items: [{ id: "v2", version: 2, tags: ["prod"] }, { id: "v1", version: 1, tags: [] }], next_cursor: null };
    if (path.includes("/versions/2")) return { files: { items: [{ path: "a.csv" }, { path: "b.jsonl" }, { path: "README.md" }], next_cursor: null } };
    if (path.includes("/versions/1")) return { files: { items: [{ path: "a.csv" }], next_cursor: null } };
    if (path.includes("/commits")) return { items: [{ id: "c1", message: "first", created_at: "2026-12-20T00:00:00Z" }] };
    return { id: "dr_9", status: "queued" };
  };
  const reference = () => within(screen.getByRole("group", { name: "Reference" }));
  const current = () => within(screen.getByRole("group", { name: "Current" }));

  it("picks a version and a file on one side and a golden commit on the other", async () => {
    proxyMock.mockImplementation(async (_m: string, path: string) => lists(path));
    render(<NewReportForm dataSets={dataSets} datasets={datasets} />);
    fireEvent.change(reference().getByLabelText("Source"), { target: { value: "dataset_version" } });
    fireEvent.change(reference().getByLabelText("Data set"), { target: { value: "sales" } });
    const file = await reference().findByLabelText("File");
    expect(within(file).queryByText("README.md")).toBeNull();
    fireEvent.change(file, { target: { value: "b.jsonl" } });
    fireEvent.change(reference().getByLabelText("Version"), { target: { value: "1" } });
    // Another version has another file: the choice made before is gone.
    await reference().findByText("a.csv");
    expect(reference().queryByLabelText("File")).toBeNull();
    fireEvent.change(current().getByLabelText("Source"), { target: { value: "golden_dataset" } });
    fireEvent.change(current().getByLabelText("Golden dataset"), { target: { value: "d1" } });
    await current().findByText(/first$/);
    fireEvent.change(current().getByLabelText("Items"), { target: { value: "c1" } });
    fireEvent.click(screen.getByRole("button", { name: "Create report" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/drift/dr_9"));
    expect(proxyMock).toHaveBeenLastCalledWith("POST", "drift/reports", {
      reference: { type: "dataset_version", ref: "sales@1" },
      current: { type: "golden_dataset", ref: "d1@c1" },
    });
  });

  it("fills two windows of traces that touch, and sends them in UTC", async () => {
    proxyMock.mockImplementation(async (_m: string, path: string) => lists(path));
    render(<NewReportForm dataSets={[]} datasets={[]} />);
    fireEvent.change(current().getByLabelText(/^Trace name/), { target: { value: "support" } });
    fireEvent.click(screen.getByRole("button", { name: /^Last 7 days/ }));
    fireEvent.click(screen.getByRole("button", { name: "Create report" }));
    await waitFor(() => expect(push).toHaveBeenCalled());
    const body = proxyMock.mock.calls.at(-1)![2];
    expect(body.reference.ref).toBe("support");
    expect(body.reference.window.to).toBe(body.current.window.from);
    expect(body.current.window.to).toMatch(/Z$/);
  });

  it("says what is missing and shows the refusal of the server next to the button", async () => {
    render(<NewReportForm dataSets={[]} datasets={[]} />);
    fireEvent.click(screen.getByRole("button", { name: "Create report" }));
    expect(screen.getByRole("alert").textContent).toBe("Reference: say when the window starts.");
    expect(proxyMock).not.toHaveBeenCalled();
    proxyMock.mockRejectedValue(new ProxyError(422, "current: the window starts in the future"));
    fireEvent.click(screen.getByRole("button", { name: /^Last 24 hours/ }));
    fireEvent.click(screen.getByRole("button", { name: "Create report" }));
    await waitFor(() => expect(screen.getByRole("alert").textContent).toBe("Current: the window starts in the future."));
    expect((screen.getByRole("button", { name: "Create report" }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("does not offer the form to a viewer", () => {
    canWrite = false;
    render(<NewReportForm dataSets={dataSets} datasets={datasets} />);
    expect(screen.queryByRole("form")).toBeNull();
    expect(screen.getByText(/needs the member role/)).toBeTruthy();
  });

  it("stays usable when one of the lists cannot be read", async () => {
    apiGetMock.mockImplementation(async (path: string) => {
      if (path.includes("data-sets")) throw new Error("down");
      return { items: datasets };
    });
    render(await NewDriftReportPage());
    expect(screen.getByRole("note").textContent).toBe("Could not list the data sets.");
    expect(screen.getByRole("form", { name: "New drift report" })).toBeTruthy();
  });
});
