import { describe, expect, it } from "vitest";
import { mockApiMetrics, mockBackupStatus, mockWorkerMetrics } from "./mock-operations";
import {
  attention,
  backupTone,
  formatAge,
  formatBytes,
  formatCount,
  parsePrometheus,
  queueTone,
  sumOf,
  summarize,
  type OpsInput,
} from "./operations";

const NOW = "2026-12-19T16:00:00.000Z";
const NOW_S = Date.parse(NOW) / 1000;

const full = (): OpsInput => ({
  readAt: NOW,
  ready: { status: "ready", dependencies: { database: "ok", clickhouse: "ok" } },
  api: { state: "ok", text: mockApiMetrics(NOW_S) },
  worker: { state: "ok", text: mockWorkerMetrics(NOW_S) },
  backup: { state: "ok", text: mockBackupStatus(NOW_S) },
});

describe("parsePrometheus", () => {
  it("reads names, escaped labels, special values and skips comments and junk", () => {
    const samples = parsePrometheus(
      [
        "# HELP x a help line",
        "# TYPE x counter",
        'x{a="1",b="say \\"hi\\"\\\\"} 3',
        "y 4.5 1700000000000",
        "z +Inf",
        "w NaN",
        "not a line at all {",
        "",
      ].join("\n"),
    );
    expect(samples).toHaveLength(4);
    expect(samples[0]).toEqual({ name: "x", labels: { a: "1", b: 'say "hi"\\' }, value: 3 });
    expect(samples[1].value).toBe(4.5);
    expect(samples[2].value).toBe(Infinity);
    expect(Number.isNaN(samples[3].value)).toBe(true);
  });

  it("sums only matching finite samples and tells none from zero", () => {
    const samples = parsePrometheus('m{s="500"} 2\nm{s="200"} 5\nm{s="503"} NaN\n');
    expect(sumOf(samples, "m")).toBe(7);
    expect(sumOf(samples, "m", { s: (v) => v.startsWith("5") })).toBe(2);
    expect(sumOf(samples, "absent")).toBeNull();
  });
});

describe("summarize", () => {
  it("builds the screen from the API and worker expositions", () => {
    const s = summarize(full());
    expect(s.api.ready).toBe("ready");
    expect(s.api.dependencies.map((d) => d.name)).toEqual(["clickhouse", "database"]);
    expect(s.api.uptimeSeconds).toBe(26 * 3600);
    expect(s.api.http5xx).toBe(2);
    expect(s.api.httpRequests).toBe(1840 + 9312 + 3 + 2);
    expect(s.queue).toMatchObject({ queued: 7, running: 1, scheduled: 1, oldestAgeSeconds: 412, oldestKind: "online_eval.score" });
    expect(s.queue.byKind[0].kind).toBe("online_eval.score");
    expect(s.worker.slots).toEqual([
      { lane: "general", total: 4, busy: 1 },
      { lane: "system", total: 1, busy: 0 },
    ]);
    expect(s.worker).toMatchObject({ slotsTotal: 5, slotsBusy: 1, jobsDone: 669, jobsRetried: 6, jobsFailed: 1 });
    expect(s.backup.ageSeconds).toBe(5 * 3600 + 12 * 60);
    expect(s.backup.lastAt).toBe("2026-12-19T10:48:00.000Z");
    expect(s.backup.sizeBytes).toBe(48213504);
    // gateway and judge add up across both processes
    expect(s.gateway).toEqual({ requests: 511, errors: 2, attemptErrors: 3, cacheHits: 97 });
    expect(s.judge).toMatchObject({ calls: 323, providerErrors: 1, parseErrors: 4, notEvaluated: 4 });
    expect(s.judge.notEvaluatedByReason).toEqual([
      { reason: "parse_error", count: 3 },
      { reason: "timeout", count: 1 },
    ]);
    // sync OTLP mode: no queue series, so nothing is reported (not zero)
    expect(s.otlp).toEqual({ spans: null, capacity: null, rejected: null, dropped: null });
    // declared with no sample: counted, and zero
    expect(s.collectorErrors).toBe(0);
  });

  it("leaves every metric field null when the metrics are off", () => {
    const s = summarize({ ...full(), api: { state: "off", text: null }, worker: { state: "off", text: null } });
    expect(s.api.ready).toBe("ready");
    expect(s.api.uptimeSeconds).toBeNull();
    expect(s.queue).toMatchObject({ queued: null, running: null, scheduled: null, oldestAgeSeconds: null });
    // the backup comes from its own status file, read without the token
    expect(s.backup.ageSeconds).toBe(5 * 3600 + 12 * 60);
    expect(s.gateway.errors).toBeNull();
    expect(s.worker.slotsTotal).toBeNull();
    expect(attention(s)).toEqual([]);
  });

  it("ignores a body whose source did not answer ok", () => {
    const s = summarize({ ...full(), worker: { state: "unreachable", text: mockWorkerMetrics(NOW_S) } });
    expect(s.worker.slots).toEqual([]);
    expect(s.judge.calls).toBe(0); // the API declares the counter with no sample
  });

  it("reads an empty queue as zero, not missing", () => {
    const text = "# TYPE matrix_jobs gauge\n# TYPE matrix_jobs_oldest_queued_age_seconds gauge\n";
    const s = summarize({ ...full(), api: { state: "ok", text } });
    expect(s.queue).toMatchObject({ queued: 0, running: 0, scheduled: 0, oldestAgeSeconds: 0, oldestKind: null });
  });

  it("tells no backup yet (a warning) from a status folder that is not there (unknown)", () => {
    const none = summarize({ ...full(), backup: { state: "ok", text: null } });
    expect(none.backup).toEqual({ source: "ok", lastAt: null, ageSeconds: null, sizeBytes: null });
    expect(backupTone(none)).toBe("warn");
    expect(attention(none).map((a) => a.text)).toContain("No backup has been recorded yet.");
    const off = summarize({ ...full(), backup: { state: "off", text: null } });
    expect(backupTone(off)).toBe("unknown");
    expect(attention(off).map((a) => a.text).join(" ")).not.toMatch(/backup/);
  });
});

describe("attention", () => {
  it("flags an unreachable API, a silent worker, a stuck queue, an old backup and dropped spans", () => {
    const api = mockApiMetrics(NOW_S)
      .replace('{kind="online_eval.score"} 412', '{kind="online_eval.score"} 4000')
      .concat("# TYPE matrix_otlp_queue_spans gauge\nmatrix_otlp_queue_spans 0\nmatrix_otlp_queue_dropped_spans_total{reason=\"shutdown\"} 5\n");
    const backup = `matrix_backup_last_success_timestamp_seconds ${NOW_S - 8 * 86400}\n`;
    const s = summarize({
      ...full(),
      ready: null,
      api: { state: "ok", text: api },
      worker: { state: "unreachable", text: null },
      backup: { state: "ok", text: backup },
    });
    const items = attention(s);
    expect(items.map((i) => i.tone)).toEqual(["error", "error", "error", "error", "warn"]);
    expect(items[0].text).toMatch(/readiness/);
    expect(items.map((i) => i.text).join(" ")).toMatch(/online_eval\.score job has waited 1 h 06 min/);
    expect(items.map((i) => i.text).join(" ")).toMatch(/last backup is 8 d 0 h old/);
    expect(items.map((i) => i.text).join(" ")).toMatch(/5 accepted spans/);
  });

  it("names the dependency that is down", () => {
    const s = summarize({ ...full(), ready: { status: "unavailable", dependencies: { database: "ok", clickhouse: "unavailable" } } });
    expect(attention(s)[0]).toEqual({ tone: "error", text: "The API is not ready: clickhouse unavailable." });
  });
});

describe("formatting", () => {
  it("formats ages, counts and thresholds", () => {
    expect([formatAge(null), formatAge(9.6), formatAge(600), formatAge(3 * 3600 + 5 * 60), formatAge(2 * 86400 + 7200)]).toEqual([
      "—",
      "10 s",
      "10 min",
      "3 h 05 min",
      "2 d 2 h",
    ]);
    expect([formatCount(null), formatCount(12345.4)]).toEqual(["—", "12 345"]);
    expect([formatBytes(null), formatBytes(512), formatBytes(48213504), formatBytes(2.5e9)]).toEqual(["—", "512 B", "48.2 MB", "2.5 GB"]);
    expect([queueTone(null), queueTone(10), queueTone(300), queueTone(3600)]).toEqual(["unknown", "ok", "warn", "error"]);
  });
});
