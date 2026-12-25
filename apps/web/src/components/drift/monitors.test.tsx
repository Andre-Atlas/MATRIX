// @vitest-environment jsdom
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { DriftReportDetail } from "@/lib/drift";
import type { DriftMonitorDetail } from "@/lib/drift-monitors";
import { driftGet, driftSend, resetMockDrift } from "@/lib/mock-drift";
import { opsGet } from "@/lib/mock-ops";
import { ProxyError } from "@/lib/proxy-client";

const push = vi.fn();
const refresh = vi.fn();
const apiGetMock = vi.fn();
const proxyMock = vi.fn();
let role: "viewer" | "member" | "admin" = "admin";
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
  useRouter: () => ({ push, refresh }),
}));
vi.mock("@/components/auth/role-context", () => ({ useCan: (min: string) => ["viewer", "member", "admin"].indexOf(role) >= ["viewer", "member", "admin"].indexOf(min) }));

import AlertsPage from "@/app/(app)/alerts/page";
import DriftPage from "@/app/(app)/drift/page";
import DriftReportPage from "@/app/(app)/drift/[reportId]/page";
import DriftMonitorPage from "@/app/(app)/drift/monitors/[monitorId]/page";
import { RulesSection } from "@/components/annotations/rules-section";
import { NewMonitorForm } from "./new-monitor-form";

const names = { "/api/v1/rules": { items: [{ id: "rule_drift", name: "Drift in support traces" }] }, "/api/v1/datasets": { items: [{ id: "ds_rag_golden", name: "rag-golden" }] } };
const api = async (path: string, params: Record<string, string> = {}) => structuredClone(names[path as keyof typeof names] ?? driftGet(path, params) ?? opsGet(path, params));
const openMonitor = async (id: string) => render(await DriftMonitorPage({ params: Promise.resolve({ monitorId: id }) }));

beforeEach(() => {
  role = "admin";
  for (const m of [push, refresh, apiGetMock, proxyMock]) m.mockReset();
  apiGetMock.mockImplementation(api);
  resetMockDrift();
});
afterEach(cleanup);

describe("list of monitors", () => {
  it("shows state, last fraction and line, and never calls a monitor without a verdict normal", async () => {
    render(await DriftPage({ searchParams: Promise.resolve({}) }));
    const table = screen.getByRole("table", { name: "Monitors" });
    const support = within(table).getByRole("link", { name: "Support traces, day by day" }).closest("tr")!;
    expect(within(support).getByText("Every day")).toBeTruthy();
    expect(within(support).getAllByRole("listitem")).toHaveLength(10);
    expect(within(support).getAllByText(/^\d+%$/).length).toBeGreaterThan(0);
    const golden = within(table).getByRole("link", { name: "Golden set against its first commit" }).closest("tr")!;
    expect(within(golden).getByText("No verdict yet")).toBeTruthy();
    expect(within(golden).queryByText("Normal")).toBeNull();
    expect(within(golden).getByText("off")).toBeTruthy();
    expect(within(golden).getAllByText("—").length).toBeGreaterThanOrEqual(2);
  });

  it("offers a new monitor to admins only", async () => {
    role = "member";
    render(await DriftPage({ searchParams: Promise.resolve({}) }));
    expect(screen.queryByRole("link", { name: "New monitor" })).toBeNull();
    expect(screen.getByRole("link", { name: "New report" })).toBeTruthy();
  });
});

describe("one monitor", () => {
  it("says who each change was for and links to the report", async () => {
    await openMonitor("dm_support");
    const events = screen.getByRole("table", { name: "State changes" });
    expect(within(events).getAllByText("rule Drift in support traces")).toHaveLength(3);
    expect(within(events).getAllByText("the monitor")).toHaveLength(3);
    expect(within(events).getAllByText("Drift started")).toHaveLength(4);
    expect(within(events).getAllByRole("link")[0].getAttribute("href")).toBe("/drift/dmr_support_0");
    expect(within(screen.getByRole("list", { name: "Drift over time of Support traces, day by day" })).getAllByRole("listitem")).toHaveLength(10);
    expect(screen.getByRole("table", { name: "Latest runs" })).toBeTruthy();
  });

  it("explains a failed run without changing the state", async () => {
    const m = driftGet("/api/v1/drift/monitors/dm_support", {}) as DriftMonitorDetail;
    const failed = { ...m, state: "normal", last_report: { ...m.last_report!, status: "failed", error: "trace store is down", summary: null } };
    apiGetMock.mockImplementation(async (path: string, params = {}) => (path.endsWith("/dm_support") ? failed : api(path, params)));
    await openMonitor("dm_support");
    expect(screen.getByRole("alert").textContent).toContain("trace store is down");
    expect(screen.getByText("Normal")).toBeTruthy();
  });

  it("answers 404 for a dot segment", async () => {
    await expect(openMonitor("%2e%2e")).rejects.toThrow("notFound");
  });

  it("turns the monitor off, and asks before it deletes", async () => {
    proxyMock.mockResolvedValue({});
    await openMonitor("dm_support");
    fireEvent.click(screen.getByRole("button", { name: "Turn off" }));
    await waitFor(() => expect(refresh).toHaveBeenCalled());
    expect(proxyMock).toHaveBeenCalledWith("PATCH", "drift/monitors/dm_support", { enabled: false });
    fireEvent.click(screen.getByRole("button", { name: "Delete…" }));
    expect(proxyMock).toHaveBeenCalledTimes(1);
    const group = screen.getByRole("group", { name: "Delete this monitor" });
    expect(document.activeElement).toBe(within(group).getByRole("button", { name: "Keep it" }));
    fireEvent.click(within(group).getByRole("button", { name: "Delete monitor" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/drift"));
    expect(proxyMock).toHaveBeenLastCalledWith("DELETE", "drift/monitors/dm_support");
  });

  it("has no actions for a member", async () => {
    role = "member";
    await openMonitor("dm_support");
    expect(screen.queryByRole("button", { name: "Turn off" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Delete…" })).toBeNull();
  });
});

describe("new monitor", () => {
  const select = (group: string, name: string) => within(screen.getByRole("group", { name: group })).getByRole("combobox", { name }) as HTMLSelectElement;

  it("sends moving windows, and keeps them moving when the source changes and comes back", async () => {
    proxyMock.mockImplementation(async (_m: string, _p: string, body: unknown) => driftSend("POST", "/api/v1/drift/monitors", body));
    render(<NewMonitorForm dataSets={[]} datasets={[]} />);
    fireEvent.change(select("Current", "Source"), { target: { value: "golden_dataset" } });
    fireEvent.change(select("Current", "Source"), { target: { value: "traces" } });
    fireEvent.change(select("Current", "Length"), { target: { value: "360" } });
    fireEvent.change(screen.getByRole("combobox", { name: "Runs every" }), { target: { value: "60" } });
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: "Create monitor" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/drift/monitors/dm_new_1"));
    expect(proxyMock.mock.calls[0]).toEqual([
      "POST",
      "drift/monitors",
      {
        every_minutes: 60,
        config: {
          reference: { type: "traces", window: { last_minutes: 10_080, ending_minutes_ago: 1440 } },
          current: { type: "traces", window: { last_minutes: 360, ending_minutes_ago: 0 } },
          embedding: false,
        },
      },
    ]);
  });

  it("asks for the end of a fixed window and shows the refusal of the server", async () => {
    render(<NewMonitorForm dataSets={[]} datasets={[]} />);
    fireEvent.change(select("Reference", "Window"), { target: { value: "fixed" } });
    fireEvent.click(screen.getByRole("button", { name: "Create monitor" }));
    expect(screen.getByRole("alert").textContent).toBe("Reference: a fixed window needs an end.");
    fireEvent.change(select("Reference", "Window"), { target: { value: "rolling" } });
    proxyMock.mockRejectedValue(new ProxyError(409, "the project has 50 drift monitors (limit 50): delete one first"));
    fireEvent.click(screen.getByRole("button", { name: "Create monitor" }));
    await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("limit 50"));
  });

  it("does not offer the form to a member", () => {
    role = "member";
    render(<NewMonitorForm dataSets={[]} datasets={[]} />);
    expect(screen.queryByRole("form")).toBeNull();
    expect(screen.getByText(/needs the admin role/)).toBeTruthy();
  });
});

describe("a rule on a monitor", () => {
  it("is alone in the condition, offers only alert and webhook, and sends the share as a fraction", async () => {
    proxyMock.mockResolvedValue({});
    render(<RulesSection rules={[]} datasets={[]} monitors={[{ id: "dm_support", name: "Support traces" }]} />);
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Drift" } });
    fireEvent.change(screen.getByLabelText("When"), { target: { value: "drift" } });
    expect(screen.queryByLabelText("Send to queue")).toBeNull();
    expect((screen.getByLabelText("Raise alert") as HTMLInputElement).checked).toBe(true);
    fireEvent.change(screen.getByLabelText("Drift monitor"), { target: { value: "dm_support" } });
    fireEvent.change(screen.getByLabelText(/^Drifted columns/), { target: { value: "50" } });
    fireEvent.click(screen.getByRole("button", { name: "Create rule" }));
    await waitFor(() => expect(proxyMock).toHaveBeenCalled());
    expect(proxyMock.mock.calls[0]).toEqual(["POST", "rules", { name: "Drift", enabled: true, condition: { drift: { monitor_id: "dm_support", min_share: 0.5 } }, actions: ["alert"] }]);
  });

  it("sends you to create a monitor when there is none", () => {
    render(<RulesSection rules={[]} datasets={[]} />);
    fireEvent.change(screen.getByLabelText("When"), { target: { value: "drift" } });
    expect(screen.getByRole("link", { name: "Create one" }).getAttribute("href")).toBe("/drift/monitors/new");
  });
});

describe("where a run shows up", () => {
  const openRun = async (over: (r: DriftReportDetail) => void = () => {}) => {
    const r = structuredClone(driftGet("/api/v1/drift/reports/dmr_support_0", {})) as DriftReportDetail;
    over(r);
    apiGetMock.mockResolvedValue(r);
    return render(await DriftReportPage({ params: Promise.resolve({ reportId: r.id }) }));
  };

  it("links the report to its monitor and shows the drift of the meaning", async () => {
    await openRun();
    expect(screen.getByRole("link", { name: "Run of a monitor" }).getAttribute("href")).toBe("/drift/monitors/dm_support");
    expect(within(screen.getByRole("group", { name: "Meaning of input" })).getByText("Drift")).toBeTruthy();
    expect(within(screen.getByRole("group", { name: "Meaning of output" })).getByText("No drift")).toBeTruthy();
  });

  it("says why the meaning was not compared", async () => {
    await openRun((r) => {
      r.summary!.embedding = { status: "unavailable", model: "nomic-embed-text", drifted_columns: [] };
      for (const t of Object.values(r.text!)) delete t.embedding;
    });
    expect(screen.getByText(/the local embedding model did not answer/)).toBeTruthy();
    expect(screen.queryByRole("group", { name: "Meaning of input" })).toBeNull();
  });

  it("links an alert to the report, or to the monitor when the report is gone, and says when it was over", async () => {
    const alert = { id: "a", rule_id: "rule_drift", trace_id: null, drift_monitor_id: "dm_support", message: "fired", created_at: "2026-12-24T10:00:00Z" };
    apiGetMock.mockImplementation(async (path: string) =>
      path === "/api/v1/alerts"
        ? { items: [{ ...alert, drift_report_id: "dmr_support_0", resolved_at: null }, { ...alert, id: "b", drift_report_id: null, resolved_at: "2026-12-24T12:00:00Z" }], next_cursor: null }
        : { items: names["/api/v1/rules"].items },
    );
    render(await AlertsPage({ searchParams: Promise.resolve({}) }));
    expect(screen.getByRole("link", { name: "Drift report" }).getAttribute("href")).toBe("/drift/dmr_support_0");
    expect(screen.getByRole("link", { name: "Drift monitor" }).getAttribute("href")).toBe("/drift/monitors/dm_support");
    expect(screen.getAllByText(/Back to normal at/)).toHaveLength(1);
  });
});
