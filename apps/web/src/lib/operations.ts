// W1 (Ciclo 7): the operations screen, read from the API's `/ready`, the Prometheus `/metrics` of the API and
// the worker (M1) and the backup status file that `make backup` writes for the backup-status exporter (P1 of
// Ciclo 8, `deploy/observability/textfile/matrix_backup.prom`). Pure helpers: parse the exposition, sum it into one
// summary, judge what needs attention. The fetching (server only, with MATRIX_METRICS_TOKEN) lives in `operations-fetch.ts`.
// Names and labels: docs/metrics.md. A value the servers did not report stays null and the screen shows "—".

export type Sample = { name: string; labels: Record<string, string>; value: number };

/** How a `/metrics` source answered: `off` (no token configured, or the endpoint is off), `denied` (401/403),
 * `unreachable` (network error, timeout or an error status). */
export type SourceState = "ok" | "off" | "denied" | "unreachable";

export type Readiness = { status: "ready" | "unavailable"; dependencies: Record<string, string> } | null;

export type OpsInput = {
  /** When the sources were read (ISO). */
  readAt: string;
  /** `/ready` of the API, or null when it could not be reached or answered something else. */
  ready: Readiness;
  api: { state: SourceState; text: string | null };
  worker: { state: SourceState; text: string | null };
  /** The backup status file: `off` when its folder is not mounted here, `ok` with `text: null` when no backup
   * has written it yet. */
  backup: { state: "ok" | "off" | "unreachable"; text: string | null };
};

export type LaneSlots = { lane: string; total: number | null; busy: number | null };
export type KindQueue = { kind: string; queued: number; scheduled: number; running: number; oldestAgeSeconds: number | null };

export type OpsSummary = {
  readAt: string;
  api: {
    ready: "ready" | "unavailable" | "unreachable";
    dependencies: { name: string; state: string }[];
    metrics: SourceState;
    uptimeSeconds: number | null;
    httpRequests: number | null;
    http5xx: number | null;
    inFlight: number | null;
  };
  worker: {
    metrics: SourceState;
    uptimeSeconds: number | null;
    slots: LaneSlots[];
    slotsTotal: number | null;
    slotsBusy: number | null;
    jobsDone: number | null;
    jobsRetried: number | null;
    jobsFailed: number | null;
  };
  queue: {
    queued: number | null;
    scheduled: number | null;
    running: number | null;
    oldestAgeSeconds: number | null;
    oldestKind: string | null;
    byKind: KindQueue[];
  };
  backup: { source: "ok" | "off" | "unreachable"; lastAt: string | null; ageSeconds: number | null; sizeBytes: number | null };
  gateway: { requests: number | null; errors: number | null; attemptErrors: number | null; cacheHits: number | null };
  judge: {
    calls: number | null;
    providerErrors: number | null;
    parseErrors: number | null;
    notEvaluated: number | null;
    notEvaluatedByReason: { reason: string; count: number }[];
  };
  otlp: { spans: number | null; capacity: number | null; rejected: number | null; dropped: number | null };
  /** Scrapes in which a collector of the servers (job queue, worker slots) failed. */
  collectorErrors: number | null;
};

// ------------------------------------------------------------------------------------------------ parsing

const LINE_RE = /^([a-zA-Z_:][a-zA-Z0-9_:]*)(?:\{(.*)\})?\s+(\S+)(?:\s+-?\d+)?\s*$/;
const LABEL_RE = /([a-zA-Z_][a-zA-Z0-9_]*)="((?:[^"\\]|\\.)*)"\s*,?\s*/g;

function unescapeLabel(raw: string): string {
  return raw.replace(/\\(["\\n])/g, (_m, c: string) => (c === "n" ? "\n" : c));
}

function parseValue(raw: string): number {
  if (raw === "+Inf" || raw === "Inf") return Infinity;
  if (raw === "-Inf") return -Infinity;
  return Number(raw); // NaN stays NaN and is ignored by the sums
}

/** Prometheus text exposition (0.0.4) into samples. Comments, blank and malformed lines are skipped. */
export function parsePrometheus(text: string): Sample[] {
  const out: Sample[] = [];
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (!line || line.startsWith("#")) continue;
    const m = LINE_RE.exec(line);
    if (!m) continue;
    const labels: Record<string, string> = {};
    if (m[2]) {
      for (const lm of m[2].matchAll(LABEL_RE)) labels[lm[1]] = unescapeLabel(lm[2]);
    }
    out.push({ name: m[1], labels, value: parseValue(m[3]) });
  }
  return out;
}

type Match = Record<string, string | ((v: string) => boolean)>;

function matches(sample: Sample, name: string, where: Match): boolean {
  if (sample.name !== name) return false;
  for (const [k, want] of Object.entries(where)) {
    const got = sample.labels[k] ?? "";
    if (typeof want === "function" ? !want(got) : got !== want) return false;
  }
  return true;
}

/** Sum of the finite samples of `name` that match `where`, or null when there is no such sample at all. */
export function sumOf(samples: Sample[], name: string, where: Match = {}): number | null {
  let seen = false;
  let total = 0;
  for (const s of samples) {
    if (!matches(s, name, where)) continue;
    seen = true;
    if (Number.isFinite(s.value)) total += s.value;
  }
  return seen ? total : null;
}

/** Whether the exposition declares `name` (a `# TYPE` line), even with no sample: "reported as zero" vs "not reported". */
export function declares(text: string | null, name: string): boolean {
  if (!text) return false;
  return text.split("\n").some((l) => l.startsWith(`# TYPE ${name} `));
}

function addNullable(a: number | null, b: number | null): number | null {
  if (a === null) return b;
  if (b === null) return a;
  return a + b;
}

/** A counter or gauge from an exposition that declares it but has no sample (nothing counted yet) reads 0. */
function counter(samples: Sample[], text: string | null, name: string, where: Match = {}): number | null {
  const v = sumOf(samples, name, where);
  if (v !== null) return v;
  return declares(text, name) ? 0 : null;
}

// ------------------------------------------------------------------------------------------------ summary

export function summarize(input: OpsInput): OpsSummary {
  const now = Date.parse(input.readAt);
  const apiText = input.api.state === "ok" ? input.api.text : null;
  const workerText = input.worker.state === "ok" ? input.worker.text : null;
  const api = apiText ? parsePrometheus(apiText) : [];
  const worker = workerText ? parsePrometheus(workerText) : [];

  const uptime = (samples: Sample[]) => {
    const start = sumOf(samples, "matrix_process_start_time_seconds");
    return start === null || !Number.isFinite(now) ? null : Math.max(0, now / 1000 - start);
  };

  // Queue (API only: the queue is shared, the workers do not report it).
  const kinds = new Map<string, KindQueue>();
  const kindRow = (kind: string) => {
    let row = kinds.get(kind);
    if (!row) kinds.set(kind, (row = { kind, queued: 0, scheduled: 0, running: 0, oldestAgeSeconds: null }));
    return row;
  };
  for (const s of api) {
    if (!Number.isFinite(s.value)) continue;
    if (s.name === "matrix_jobs") {
      const row = kindRow(s.labels.kind ?? "other");
      const state = s.labels.state;
      if (state === "queued" || state === "scheduled" || state === "running") row[state] += s.value;
    } else if (s.name === "matrix_jobs_oldest_queued_age_seconds") {
      const row = kindRow(s.labels.kind ?? "other");
      row.oldestAgeSeconds = Math.max(row.oldestAgeSeconds ?? 0, s.value);
    }
  }
  const queueReported = declares(apiText, "matrix_jobs");
  const byKind = [...kinds.values()].sort(
    (a, b) => (b.oldestAgeSeconds ?? -1) - (a.oldestAgeSeconds ?? -1) || a.kind.localeCompare(b.kind),
  );
  let oldestAgeSeconds: number | null = queueReported && declares(apiText, "matrix_jobs_oldest_queued_age_seconds") ? 0 : null;
  let oldestKind: string | null = null;
  for (const row of byKind) {
    if (row.oldestAgeSeconds !== null && row.oldestAgeSeconds > (oldestAgeSeconds ?? -1)) {
      oldestAgeSeconds = row.oldestAgeSeconds;
      oldestKind = row.kind;
    }
  }
  const stateTotal = (state: keyof Pick<KindQueue, "queued" | "scheduled" | "running">) =>
    queueReported ? byKind.reduce((n, r) => n + r[state], 0) : null;

  // Worker slots.
  const lanes = new Map<string, LaneSlots>();
  for (const s of worker) {
    if (s.name !== "matrix_worker_slots" && s.name !== "matrix_worker_slots_busy") continue;
    const lane = s.labels.lane ?? "other";
    const row = lanes.get(lane) ?? { lane, total: null, busy: null };
    if (s.name === "matrix_worker_slots") row.total = (row.total ?? 0) + s.value;
    else row.busy = (row.busy ?? 0) + s.value;
    lanes.set(lane, row);
  }
  const slots = [...lanes.values()].sort((a, b) => a.lane.localeCompare(b.lane));

  // Backup (the status file of `make backup`).
  const backupSamples = input.backup.state === "ok" && input.backup.text ? parsePrometheus(input.backup.text) : [];
  const backupTs = sumOf(backupSamples, "matrix_backup_last_success_timestamp_seconds");
  const backupSize = sumOf(backupSamples, "matrix_backup_last_size_bytes");
  const lastAt = backupTs !== null && Number.isFinite(backupTs) && backupTs > 0 ? new Date(backupTs * 1000).toISOString() : null;

  // Gateway and judge run in both processes: their counters add up.
  const both = (name: string, where: Match = {}) =>
    addNullable(counter(api, apiText, name, where), counter(worker, workerText, name, where));

  const reasons = new Map<string, number>();
  for (const s of [...api, ...worker]) {
    if (s.name === "matrix_judge_not_evaluated_total" && Number.isFinite(s.value) && s.value > 0) {
      const reason = s.labels.reason ?? "other";
      reasons.set(reason, (reasons.get(reason) ?? 0) + s.value);
    }
  }

  const deps = input.ready ? Object.entries(input.ready.dependencies).map(([name, state]) => ({ name, state })) : [];

  return {
    readAt: input.readAt,
    api: {
      ready: input.ready ? input.ready.status : "unreachable",
      dependencies: deps.sort((a, b) => a.name.localeCompare(b.name)),
      metrics: input.api.state,
      uptimeSeconds: uptime(api),
      httpRequests: counter(api, apiText, "matrix_http_requests_total"),
      http5xx: counter(api, apiText, "matrix_http_requests_total", { status: (v) => v.startsWith("5") }),
      inFlight: sumOf(api, "matrix_http_requests_in_flight"),
    },
    worker: {
      metrics: input.worker.state,
      uptimeSeconds: uptime(worker),
      slots,
      slotsTotal: slots.some((s) => s.total !== null) ? slots.reduce((n, s) => n + (s.total ?? 0), 0) : null,
      slotsBusy: slots.some((s) => s.busy !== null) ? slots.reduce((n, s) => n + (s.busy ?? 0), 0) : null,
      jobsDone: counter(worker, workerText, "matrix_worker_jobs_total", { outcome: "done" }),
      jobsRetried: counter(worker, workerText, "matrix_worker_jobs_total", { outcome: "retry" }),
      jobsFailed: counter(worker, workerText, "matrix_worker_jobs_total", { outcome: "failed" }),
    },
    queue: {
      queued: stateTotal("queued"),
      scheduled: stateTotal("scheduled"),
      running: stateTotal("running"),
      oldestAgeSeconds,
      oldestKind,
      byKind,
    },
    backup: {
      source: input.backup.state,
      lastAt,
      ageSeconds: lastAt && Number.isFinite(now) ? Math.max(0, now / 1000 - (backupTs as number)) : null,
      sizeBytes: lastAt && backupSize !== null && Number.isFinite(backupSize) ? backupSize : null,
    },
    gateway: {
      requests: both("matrix_gateway_requests_total"),
      errors: both("matrix_gateway_requests_total", { outcome: "error" }),
      attemptErrors: both("matrix_gateway_attempt_errors_total"),
      cacheHits: both("matrix_gateway_requests_total", { outcome: "cache_hit" }),
    },
    judge: {
      calls: both("matrix_judge_calls_total"),
      providerErrors: both("matrix_judge_calls_total", { outcome: "provider_error" }),
      parseErrors: both("matrix_judge_calls_total", { outcome: "parse_error" }),
      notEvaluated: both("matrix_judge_not_evaluated_total"),
      notEvaluatedByReason: [...reasons.entries()]
        .map(([reason, count]) => ({ reason, count }))
        .sort((a, b) => b.count - a.count || a.reason.localeCompare(b.reason)),
    },
    otlp: {
      spans: sumOf(api, "matrix_otlp_queue_spans"),
      capacity: sumOf(api, "matrix_otlp_queue_capacity_spans"),
      rejected: declares(apiText, "matrix_otlp_queue_spans") ? counter(api, apiText, "matrix_otlp_queue_rejected_spans_total") : null,
      dropped: declares(apiText, "matrix_otlp_queue_spans") ? counter(api, apiText, "matrix_otlp_queue_dropped_spans_total") : null,
    },
    collectorErrors: both("matrix_metrics_collector_errors_total"),
  };
}

// ------------------------------------------------------------------------------------------------ attention

export type Tone = "ok" | "warn" | "error" | "unknown";

/** Past these the screen flags the value (docs/metrics.md suggests 5 minutes for a stuck queue). */
export const QUEUE_WAIT_WARN_SECONDS = 300;
export const QUEUE_WAIT_ERROR_SECONDS = 3600;
export const BACKUP_WARN_SECONDS = 24 * 3600;
export const BACKUP_ERROR_SECONDS = 7 * 24 * 3600;

export function queueTone(ageSeconds: number | null): Tone {
  if (ageSeconds === null) return "unknown";
  if (ageSeconds >= QUEUE_WAIT_ERROR_SECONDS) return "error";
  return ageSeconds >= QUEUE_WAIT_WARN_SECONDS ? "warn" : "ok";
}

/** No backup recorded is a warning, not unknown: the status folder was read and holds none. */
export function backupTone(summary: OpsSummary): Tone {
  if (summary.backup.source !== "ok") return "unknown";
  const age = summary.backup.ageSeconds;
  if (age === null) return "warn";
  if (age >= BACKUP_ERROR_SECONDS) return "error";
  return age >= BACKUP_WARN_SECONDS ? "warn" : "ok";
}

export function countTone(n: number | null): Tone {
  if (n === null) return "unknown";
  return n > 0 ? "warn" : "ok";
}

/** Short lines for what needs a look, most serious first. Empty when all is well (or nothing can be told). */
export function attention(s: OpsSummary): { tone: "warn" | "error"; text: string }[] {
  const out: { tone: "warn" | "error"; text: string }[] = [];
  if (s.api.ready === "unreachable") out.push({ tone: "error", text: "The API did not answer its readiness check." });
  else if (s.api.ready === "unavailable") {
    const down = s.api.dependencies.filter((d) => d.state !== "ok").map((d) => d.name);
    out.push({ tone: "error", text: `The API is not ready: ${down.length ? down.join(", ") : "a dependency"} unavailable.` });
  }
  if (s.worker.metrics === "unreachable") out.push({ tone: "warn", text: "The worker's metrics did not answer: it may be down." });
  const qt = queueTone(s.queue.oldestAgeSeconds);
  if (qt === "warn" || qt === "error") {
    out.push({ tone: qt, text: `The oldest ${s.queue.oldestKind ?? "queued"} job has waited ${formatAge(s.queue.oldestAgeSeconds)} to run.` });
  }
  const bt = backupTone(s);
  if (bt === "warn" || bt === "error") {
    out.push({
      tone: bt,
      text: s.backup.lastAt ? `The last backup is ${formatAge(s.backup.ageSeconds)} old.` : "No backup has been recorded yet.",
    });
  }
  if ((s.otlp.dropped ?? 0) > 0) out.push({ tone: "error", text: `${s.otlp.dropped} accepted spans were never written.` });
  return out.sort((a, b) => (a.tone === b.tone ? 0 : a.tone === "error" ? -1 : 1));
}

// ------------------------------------------------------------------------------------------------ formatting

/** Seconds as "45 s", "12 min", "3 h 05 min", "4 d 6 h". */
export function formatAge(seconds: number | null): string {
  if (seconds === null || !Number.isFinite(seconds)) return "—";
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.floor(s / 60)} min`;
  if (s < 86_400) return `${Math.floor(s / 3600)} h ${String(Math.floor((s % 3600) / 60)).padStart(2, "0")} min`;
  return `${Math.floor(s / 86_400)} d ${Math.floor((s % 86_400) / 3600)} h`;
}

/** Bytes as "512 B", "3.4 MB", "1.2 GB". */
export function formatBytes(n: number | null): string {
  if (n === null || !Number.isFinite(n) || n < 0) return "—";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let v = n;
  let i = 0;
  while (v >= 1000 && i < units.length - 1) {
    v /= 1000;
    i++;
  }
  return i === 0 ? `${Math.round(v)} B` : `${v.toFixed(1)} ${units[i]}`;
}

/** Counts as integers with thin grouping ("12 345"); null as "—". */
export function formatCount(n: number | null): string {
  if (n === null || !Number.isFinite(n)) return "—";
  return Math.round(n).toLocaleString("en-US").replace(/,/g, " ");
}
