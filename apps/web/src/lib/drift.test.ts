import { beforeEach, describe, expect, it } from "vitest";
import {
  bins,
  buildReport,
  byVerdict,
  emptySource,
  formatNumber,
  formatP,
  histogramText,
  nullRows,
  schemaIssues,
  sideText,
  sourceDetail,
  sourceHref,
  timelines,
  utcFromInput,
  windowsOf,
  type DriftReportDetail,
  type DriftReportList,
  type ReportDraft,
  type SourceDraft,
} from "./drift";
import { mockFetch } from "./mock-api";
import { driftGet, driftSend, resetMockDrift } from "./mock-drift";

const side = (over: Partial<SourceDraft>): SourceDraft => ({ ...emptySource("traces"), ...over });
const draft = (over: Partial<ReportDraft> = {}): ReportDraft => ({
  reference: side({ from: "2026-12-10T00:00", to: "2026-12-17T00:00" }),
  current: side({ from: "2026-12-17T00:00" }),
  name: "",
  sample: "",
  columns: "",
  textColumns: "",
  patterns: "",
  ...over,
});
const error = (d: ReportDraft) => (buildReport(d) as { error?: string }).error;

describe("values", () => {
  it("shows a dash for what the server did not send, never zero", () => {
    expect([formatNumber(null), formatNumber(undefined), formatNumber(NaN), formatP(null), sideText(undefined), sideText({ mean: null })]).toEqual(Array(6).fill("—"));
    expect(formatNumber(0)).toBe("0");
    expect(formatNumber(0.53712)).toBe("0.5371");
    expect(formatNumber(123456.7)).toBe("123,457");
    expect(formatP(0.0002)).toBe("< 0.001");
  });

  it("describes a side by what it holds", () => {
    expect(sideText({ mean: 0.031 }, true)).toBe("3.1%");
    expect(sideText({ mean: 0.031 })).toBe("0.031");
    expect(sideText({ distinct: 1 })).toBe("1 category");
    expect(sideText({ count: 10, hits: 2, share: 0.2 })).toBe("20.0%");
    expect(sideText({ count: 10, nulls: 0 })).toBe("—");
  });
});

describe("sources", () => {
  it("links to the source without letting its name change the path", () => {
    expect(sourceHref({ type: "dataset_version", ref: "sales@3", path: "a.csv" })).toBe("/data-sets/sales");
    expect(sourceHref({ type: "traces", ref: "a&b", window: { from: "", to: "" } })).toBe("/traces?name=a%26b");
    expect(sourceHref({ type: "golden_dataset", ref: "x", dataset_id: "x/y", name: "n", commit_id: null })).toBe("/datasets/x%2Fy");
  });

  it("gives the window in UTC", () => {
    expect(sourceDetail({ type: "traces", ref: null, window: { from: "2026-12-10T00:00:00Z", to: "2026-12-17T08:30:15Z" } })).toBe("2026-12-10 00:00 to 2026-12-17 08:30:15 UTC");
  });
});

describe("new report", () => {
  it("reads times as UTC and leaves out what is blank", () => {
    expect(buildReport(draft())).toEqual({
      body: {
        reference: { type: "traces", window: { from: "2026-12-10T00:00:00Z", to: "2026-12-17T00:00:00Z" } },
        current: { type: "traces", window: { from: "2026-12-17T00:00:00Z" } },
      },
    });
    expect(utcFromInput("2026-13-40T00:00")).toBeNull();
  });

  it("pins the chosen version, file and commit", () => {
    const built = buildReport(
      draft({
        reference: side({ type: "dataset_version", dataSet: "sales", version: "2", path: "a.csv" }),
        current: side({ type: "golden_dataset", dataset: "d1", commit: "c1" }),
        name: " week ",
        sample: "500",
        columns: "price\nnote\nprice",
        textColumns: "note",
        patterns: "foo \n\n^bar",
      }),
    );
    expect(built).toEqual({
      body: {
        reference: { type: "dataset_version", ref: "sales@2", path: "a.csv", sample: 500 },
        current: { type: "golden_dataset", ref: "d1@c1", sample: 500 },
        name: "week",
        columns: ["price", "note"],
        text_columns: ["note"],
        forbidden_patterns: ["foo ", "^bar"],
      },
    });
  });

  it("says which side is incomplete", () => {
    expect(error(draft({ reference: side({}) }))).toBe("Reference: say when the window starts.");
    expect(error(draft({ current: side({ type: "dataset_version" }) }))).toBe("Current: choose a data set.");
    expect(error(draft({ current: side({ type: "golden_dataset" }) }))).toBe("Current: choose a golden dataset.");
    expect(error(draft({ current: side({ from: "2026-12-17T00:00", to: "2026-12-17T00:00" }) }))).toMatch(/must end after/);
    expect(error(draft({ sample: "0" }))).toMatch(/1 to 50,000/);
    expect(error(draft({ columns: "a", textColumns: "b" }))).toMatch(/“b” is not among/);
    expect(error(draft({ current: draft().reference }))).toMatch(/same source/);
  });

  it("the preset windows touch and do not overlap", () => {
    const w = windowsOf(7, Date.parse("2026-12-24T12:00:30Z"));
    expect(w).toEqual({ reference: { from: "2026-12-10T12:00", to: "2026-12-17T12:00" }, current: { from: "2026-12-17T12:00", to: "2026-12-24T12:00" } });
  });
});

describe("histograms", () => {
  it("compares shares, so samples of different sizes line up", () => {
    const b = bins({ edges: [0, 1, 2], reference: [1, 3], current: [20, 20] });
    expect(b.map((x) => [x.label, x.refShare, x.curShare])).toEqual([
      ["0 to 1", 0.25, 0.5],
      ["1 to 2", 0.75, 0.5],
    ]);
    expect(bins({ categories: [""], reference: [0], current: [0] })[0]).toMatchObject({ label: "(empty)", refShare: 0, curShare: 0 });
    expect(histogramText("price", { edges: [0, 1, 2], reference: [1, 3], current: [3, 1] })).toBe("price: the reference peaks at 1 to 2 (75%), the current source at 0 to 1 (75%)");
  });
});

describe("mock reports", () => {
  beforeEach(resetMockDrift);
  const list = () => driftGet("/api/v1/drift/reports", {}) as DriftReportList;
  const get = (id: string) => driftGet(`/api/v1/drift/reports/${id}`, {}) as DriftReportDetail;

  it("lists without the results and keeps the summary equal to the columns", () => {
    const { items, total } = list();
    expect(total).toBe(items.length);
    expect(items[0]).not.toHaveProperty("columns");
    for (const { id } of items) {
      const r = get(id);
      if (!r.summary) continue;
      expect(r.summary.columns).toBe(r.columns!.length);
      expect(r.summary.drifted_columns).toEqual(r.columns!.filter((c) => c.drifted).map((c) => c.name));
      for (const c of r.columns!) {
        expect(c.drifted).toBe(c.verdict === "drift" ? true : c.verdict === "no_drift" ? false : null);
        if (c.histogram) expect(c.histogram.reference.reduce((a, b) => a + b, 0)).toBe(c.reference.count);
      }
    }
  });

  it("draws the line of the reports that compare the same sources, oldest first, with a gap for too little data", () => {
    const [weekly, ...rest] = timelines(list().items);
    expect(rest).toEqual([]);
    expect(weekly.points.map((p) => p.id)).toEqual(["dr_week_3", "dr_week_2", "dr_week_1", "dr_week"]);
    expect(weekly.points[0]).toMatchObject({ share: null, verdict: "insufficient_data" });
    expect(weekly.points[1].share).toBe(0);
    expect(weekly.points[3].share).toBeGreaterThan(0);
  });

  it("puts what changed first and lists the quality problems", () => {
    const week = get("dr_week");
    expect(byVerdict(week.columns!)[0].verdict).toBe("drift");
    expect(nullRows(week.quality!).map((r) => r.name)).toEqual(["model", "output"]);
    expect(schemaIssues(get("dr_corpus").quality!)).toEqual(["region: only in the reference", "channel: only in the current source", "turns: changed from string to number"]);
  });

  it("creates a report, and refuses a version with several tables and no file", () => {
    const traces = { type: "traces", window: { from: "2026-12-10T00:00:00Z" } };
    const made = driftSend("POST", "/api/v1/drift/reports", { reference: traces, current: traces }) as { id: string; status: string };
    expect(made.status).toBe("queued");
    expect(get(made.id)).toMatchObject({ status: "queued", columns: null, summary: null });
    expect(() => driftSend("POST", "/api/v1/drift/reports", { reference: { type: "dataset_version", ref: "support-corpus" }, current: traces })).toThrow(/give the `path`/);
  });

  it("answers 404 through the proxy for a report that does not exist", async () => {
    expect((await mockFetch("GET", "/api/v1/drift/reports/nope", {}, null)).status).toBe(404);
  });
});
