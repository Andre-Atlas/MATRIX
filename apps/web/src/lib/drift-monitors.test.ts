import { beforeEach, describe, expect, it } from "vitest";
import { ApiError } from "./api-error";
import type { DriftReportList } from "./drift";
import { buildMonitor, defaultMonitor, everyText, minutesText, monitorSource, type DriftMonitor, type DriftMonitorDetail } from "./drift-monitors";
import { NO_CONTENT } from "./mock-auth";
import { driftGet, driftSend, resetMockDrift } from "./mock-drift";

const MONITORS = "/api/v1/drift/monitors";
const none = new Map<string, string>();

describe("words", () => {
  it("uses the largest unit that fits exactly", () => {
    expect([15, 60, 90, 1440, 10_080].map(minutesText)).toEqual(["15 minutes", "1 hour", "90 minutes", "1 day", "7 days"]);
    expect([60, 360].map(everyText)).toEqual(["Every hour", "Every 6 hours"]);
  });

  it("says what each source takes at a run", () => {
    expect(monitorSource({ type: "traces", ref: "a&b", window: { last_minutes: 10_080, ending_minutes_ago: 1440 } }, none)).toEqual({
      title: "Traces of a&b",
      detail: "the 7 days that end 1 day before each run",
      href: "/traces?name=a%26b",
    });
    expect(monitorSource({ type: "traces", window: { last_minutes: 1440 } }, none).detail).toBe("the 1 day before each run");
    expect(monitorSource({ type: "traces", window: { from: "2026-12-01T00:00:00Z", to: "2026-12-08T00:00:00Z" } }, none).detail).toMatch(/always the same$/);
    expect(monitorSource({ type: "golden_dataset", ref: "ds_1" }, new Map([["ds_1", "rag-golden"]])).title).toBe("rag-golden");
    expect(monitorSource({ type: "dataset_version", ref: "corpus@3", path: "a.csv" }, none)).toEqual({ title: "corpus@3", detail: "a.csv, always this version", href: "/data-sets/corpus" });
  });
});

describe("new monitor", () => {
  it("starts with the last day against the week before it", () => {
    expect(buildMonitor(defaultMonitor())).toEqual({
      body: {
        every_minutes: 1440,
        config: {
          reference: { type: "traces", window: { last_minutes: 10_080, ending_minutes_ago: 1440 } },
          current: { type: "traces", window: { last_minutes: 1440, ending_minutes_ago: 0 } },
          embedding: true,
        },
      },
    });
  });

  it("refuses a fixed window without an end", () => {
    const d = defaultMonitor();
    expect(buildMonitor({ ...d, reference: { ...d.reference, rolling: false, from: "2026-12-01T00:00" } })).toEqual({ error: "Reference: a fixed window needs an end." });
  });
});

describe("mock monitors", () => {
  beforeEach(resetMockDrift);
  const one = (id: string) => driftGet(`${MONITORS}/${id}`, {}) as DriftMonitorDetail;

  it("keeps the runs out of the list of reports, and gives them by monitor", () => {
    expect((driftGet("/api/v1/drift/reports", {}) as DriftReportList).items.some((r) => r.monitor_id)).toBe(false);
    expect((driftGet("/api/v1/drift/reports", { monitor_id: "dm_support" }) as DriftReportList).total).toBe(10);
  });

  it("changes state only when a run gives a verdict", () => {
    const m = one("dm_support");
    expect(m.state).toBe("drift");
    expect(m.events.filter((e) => !e.rule_id).map((e) => e.kind)).toEqual(["drift", "recovered", "drift"]);
    expect(one("dm_golden")).toMatchObject({ state: null, state_since: null, enabled: false, next_run_at: null, events: [] });
  });

  it("creates, turns off and deletes a monitor with its reports", () => {
    const built = buildMonitor(defaultMonitor());
    if ("error" in built) throw new Error(built.error);
    const made = driftSend("POST", MONITORS, built.body) as DriftMonitor;
    expect(made).toMatchObject({ enabled: true, running: true, state: null, last_report: null });
    expect(driftSend("PATCH", `${MONITORS}/${made.id}`, { enabled: false })).toMatchObject({ enabled: false });
    expect(driftSend("DELETE", `${MONITORS}/${made.id}`, undefined)).toBe(NO_CONTENT);
    expect(() => one(made.id)).toThrow(ApiError);
    expect((driftGet("/api/v1/drift/reports", { monitor_id: made.id }) as DriftReportList).total).toBe(0);
    expect(() => driftSend("POST", MONITORS, { ...built.body, every_minutes: 5 })).toThrow(/15 to 10080/);
  });
});
