// In-memory drift reports for MATRIX_MOCK=1 (W1, ciclo 11). Same shapes as server/src/matrix_server/api/drift.py;
// the numbers are made up and stay the same between runs.
import { ApiError } from "./api-error";
import { dataSetsGet } from "./mock-data-sets";
import { evalGet } from "./mock-evals";
import {
  isTablePath,
  type DriftColumn,
  type DriftDescriptor,
  type DriftNulls,
  type DriftOutcome,
  type DriftReport,
  type DriftReportDetail,
  type DriftSummary,
  type DriftVerdict,
  type PinnedSource,
  type SourceRequest,
} from "./drift";
import type { DatasetDetail, DataSetVersionDetail } from "./types";

type Params = Record<string, string | number | undefined>;
type Rec = DriftReportDetail;
type Store = { recs: Rec[]; seq: number };

const BASE = "/api/v1/drift/reports";
const HOUR = 3_600_000;
/** A new report waits, runs and finishes on its own, so the screen goes through every state. */
const RUNS_AFTER_MS = 1_000;
const DONE_AFTER_MS = 3_000;

function bad(detail: string, status = 422): never {
  throw new ApiError(status, JSON.stringify({ detail }));
}

const round = (v: number, digits = 4) => Number(v.toFixed(digits));
const iso = (ms: number) => new Date(ms).toISOString().replace(/\.\d{3}Z$/, "Z");

// ── made-up results ────────────────────────────────────────────────────────────────────────

const NONE: DriftOutcome = { test: null, statistic: null, p_value: null, p_adjusted: null, threshold: null, verdict: null, drifted: null, reason: null };

const byLimit = (test: string, statistic: number, threshold: number): DriftOutcome => ({
  ...NONE,
  test,
  statistic,
  threshold,
  verdict: statistic > threshold ? "drift" : "no_drift",
  drifted: statistic > threshold,
});
const byP = (test: string, statistic: number, p: number, tests = 12): DriftOutcome => {
  const p_adjusted = Math.min(1, round(p * tests, 6));
  return { ...NONE, test, statistic, p_value: p, p_adjusted, verdict: p_adjusted < 0.05 ? "drift" : "no_drift", drifted: p_adjusted < 0.05 };
};
const tooFew = (n: number): DriftOutcome => ({ ...NONE, verdict: "insufficient_data", reason: `${n} values on one side; at least 30 are needed on both` });

/** A bell curve over `edges`, as counts that add up to `n`. */
function bell(edges: number[], mean: number, sd: number, n: number): number[] {
  const weights = edges.slice(1).map((hi, i) => Math.exp(-0.5 * (((hi + edges[i]) / 2 - mean) / sd) ** 2) + 0.002);
  const total = weights.reduce((a, b) => a + b, 0);
  const counts = weights.map((w) => Math.floor((w / total) * n));
  counts[counts.indexOf(Math.max(...counts))] += n - counts.reduce((a, b) => a + b, 0);
  return counts;
}

type Bell = { mean: number; sd: number; n: number; nulls?: number };

function numbers(ref: Bell, cur: Bell) {
  const low = Math.max(0, Math.min(ref.mean - 3 * ref.sd, cur.mean - 3 * cur.sd));
  const high = Math.max(ref.mean + 3 * ref.sd, cur.mean + 3 * cur.sd);
  const count = 24;
  const edges = Array.from({ length: count + 1 }, (_, i) => round(low + ((high - low) * i) / count, 6));
  const side = (b: Bell) => ({
    count: b.n,
    nulls: b.nulls ?? 0,
    invalid: 0,
    mean: b.mean,
    std: b.sd,
    min: round(Math.max(0, b.mean - 3.2 * b.sd), 6),
    p25: round(b.mean - 0.674 * b.sd, 6),
    median: b.mean,
    p75: round(b.mean + 0.674 * b.sd, 6),
    max: round(b.mean + 3.4 * b.sd, 6),
  });
  return { reference: side(ref), current: side(cur), histogram: { edges, reference: bell(edges, ref.mean, ref.sd, ref.n), current: bell(edges, cur.mean, cur.sd, cur.n) } };
}

const numeric = (name: string, outcome: DriftOutcome, ref: Bell, cur: Bell): DriftColumn => ({
  name,
  kind: "numeric",
  type: { reference: "number", current: "number" },
  ...numbers(ref, cur),
  ...outcome,
});

const categorical = (name: string, outcome: DriftOutcome, counts: [string, number, number][]): DriftColumn => {
  const sum = (i: 1 | 2) => counts.reduce((a, c) => a + c[i], 0);
  const distinct = (i: 1 | 2) => counts.filter((c) => c[i] > 0).length;
  return {
    name,
    kind: "categorical",
    type: { reference: "string", current: "string" },
    reference: { count: sum(1), nulls: 0, distinct: distinct(1) },
    current: { count: sum(2), nulls: 0, distinct: distinct(2) },
    histogram: { categories: counts.map((c) => c[0]), reference: counts.map((c) => c[1]), current: counts.map((c) => c[2]) },
    ...outcome,
  };
};

const descriptor = (outcome: DriftOutcome, ref: Bell, cur: Bell): DriftDescriptor => ({ ...numbers(ref, cur), ...outcome });

function textColumn(name: string, descriptors: Record<string, DriftDescriptor>, n: number, m: number): DriftColumn {
  const changed = Object.entries(descriptors).filter(([, d]) => d.verdict === "drift").map(([k]) => k);
  return {
    ...NONE,
    name,
    kind: "text",
    type: { reference: "string", current: "string" },
    reference: { count: n, nulls: 0 },
    current: { count: m, nulls: 0 },
    histogram: null,
    test: "text",
    verdict: changed.length ? "drift" : "no_drift",
    drifted: changed.length > 0,
    reason: changed.length ? `changed: ${changed.join(", ")}` : null,
  };
}

type Result = Pick<Rec, "summary" | "columns" | "text" | "quality" | "warnings">;

function finish(columns: DriftColumn[], rows: DriftSummary["rows"], rest: Partial<Omit<Result, "summary" | "columns">> = {}): Result {
  const count = (v: DriftVerdict) => columns.filter((c) => c.verdict === v).length;
  const [drifted, same, few, skipped] = [count("drift"), count("no_drift"), count("insufficient_data"), count("not_tested")];
  const quality = rest.quality ?? { nulls: {}, schema: { missing: [], extra: [], type_changes: [] }, outliers: {} };
  const { missing, extra, type_changes } = quality.schema;
  return {
    summary: {
      verdict: drifted ? "drift" : same ? "no_drift" : few ? "insufficient_data" : "not_tested",
      columns: columns.length,
      tested: drifted + same,
      drifted,
      share: drifted + same ? drifted / (drifted + same) : null,
      insufficient_data: few,
      not_tested: skipped,
      quality_issues: missing.length + extra.length + type_changes.length + Object.values(quality.nulls).filter((n) => n.verdict === "drift").length,
      drifted_columns: columns.filter((c) => c.verdict === "drift").map((c) => c.name),
      rows,
    },
    columns,
    text: rest.text ?? {},
    quality,
    warnings: rest.warnings ?? [],
  };
}

const nulls = (reference: number, current: number, p: number): DriftNulls => ({ ...byP("chi2", round(Math.abs(reference - current) * 900, 2), p), reference, current });

/** A week of traces against the one before: slower answers, another model and longer questions. */
function traceResult(level: 0 | 1 | 2): Result {
  const [n, m] = [1840, 1912];
  const slow = level > 0;
  const inputs: Record<string, DriftDescriptor> = {
    length: descriptor(byLimit("wasserstein", level === 2 ? 0.412 : 0.031, 0.1), { mean: 182, sd: 61, n }, { mean: level === 2 ? 207 : 183.5, sd: 64, n: m }),
    tokens: descriptor(byLimit("wasserstein", level === 2 ? 0.398 : 0.029, 0.1), { mean: 46, sd: 15, n }, { mean: level === 2 ? 52 : 46.4, sd: 16, n: m }),
    oov: descriptor(byLimit("wasserstein", level === 2 ? 0.267 : 0.044, 0.1), { mean: 0.031, sd: 0.018, n: n / 2 }, { mean: level === 2 ? 0.0358 : 0.0317, sd: 0.021, n: m }),
    readability: descriptor(byLimit("wasserstein", 0.052, 0.1), { mean: 58.2, sd: 11.4, n }, { mean: 57.6, sd: 11.7, n: m }),
    forbidden_pattern_1: {
      ...byP("chi2", 1.24, 0.27),
      pattern: "\\d{3}\\.\\d{3}\\.\\d{3}-\\d{2}",
      reference: { count: n, hits: 4, share: 4 / n },
      current: { count: m, hits: 8, share: 8 / m },
    },
  };
  const outputs: Record<string, DriftDescriptor> = {
    length: descriptor(byLimit("wasserstein", 0.061, 0.1), { mean: 412, sd: 140, n }, { mean: 420, sd: 139, n: m }),
    tokens: descriptor(byLimit("wasserstein", 0.058, 0.1), { mean: 103, sd: 35, n }, { mean: 105, sd: 35, n: m }),
    oov: descriptor(byLimit("wasserstein", 0.071, 0.1), { mean: 0.022, sd: 0.014, n: n / 2 }, { mean: 0.023, sd: 0.014, n: m }),
    readability: descriptor(byLimit("wasserstein", 0.018, 0.1), { mean: 61.4, sd: 9.8, n }, { mean: 61.3, sd: 9.9, n: m }),
  };
  return finish(
    [
      numeric("latency_ms", byLimit("wasserstein", slow ? 0.537 : 0.043, 0.1), { mean: 1180, sd: 390, n }, { mean: slow ? 1390 : 1196, sd: 420, n: m }),
      numeric("input_tokens", byLimit("wasserstein", 0.066, 0.1), { mean: 812, sd: 214, n }, { mean: 826, sd: 218, n: m }),
      numeric("output_tokens", byLimit("wasserstein", 0.058, 0.1), { mean: 103, sd: 35, n }, { mean: 105, sd: 35, n: m }),
      {
        ...NONE,
        name: "cost_usd",
        kind: "numeric",
        type: { reference: "number", current: "number" },
        reference: { count: n, nulls: 0, invalid: 0, mean: 0, std: 0, min: 0, p25: 0, median: 0, p75: 0, max: 0 },
        current: { count: m, nulls: 0, invalid: 0, mean: 0, std: 0, min: 0, p25: 0, median: 0, p75: 0, max: 0 },
        histogram: { edges: [-0.5, 0, 0.5], reference: [0, n], current: [0, m] },
        test: "wasserstein",
        verdict: "not_tested",
        reason: "the reference is constant, so the distance has no scale; use ks or psi",
      },
      categorical("status", byLimit("psi", 0.004, 0.2), [["ok", 1798, 1853], ["error", 42, 59]]),
      categorical("model", byLimit("psi", slow ? 0.463 : 0.012, 0.2), slow ? [["qwen2.5:7b", 1104, 1702], ["qwen2.5:0.5b", 736, 191], ["llama3.2:3b", 0, 19]] : [["qwen2.5:7b", 1104, 1170], ["qwen2.5:0.5b", 736, 742]]),
      textColumn("input", inputs, n, m),
      textColumn("output", outputs, n, m),
    ],
    { reference: { sampled: n, total: n }, current: { sampled: m, total: m } },
    {
      text: { input: { descriptors: inputs }, output: { descriptors: outputs } },
      quality: {
        nulls: { latency_ms: nulls(0, 0, 1), model: nulls(0.012, slow ? 0.043 : 0.013, slow ? 0.0000004 : 0.8), output: nulls(0.022, 0.026, 0.4) },
        schema: { missing: [], extra: [], type_changes: [] },
        outliers: { latency_ms: { reference: 0.021, current: slow ? 0.064 : 0.023, lower: 128, upper: 2232 }, input_tokens: { reference: 0.008, current: 0.009, lower: 235, upper: 1389 } },
      },
    },
  );
}

/** Two versions of a table: the values hold, but a column went away, another came and one changed type. */
function tableResult(): Result {
  const [n, m] = [640, 655];
  return finish(
    [
      categorical("locale", byP("chi2", 2.31, 0.31), [["en", 402, 398], ["pt-BR", 171, 189], ["es", 67, 68]]),
      numeric("turns", byP("ks", 0.041, 0.62), { mean: 4.2, sd: 1.3, n }, { mean: 4.3, sd: 1.3, n: m }),
      { ...NONE, name: "id", kind: "identifier", type: { reference: "string", current: "string" }, reference: { count: n, nulls: 0 }, current: { count: m, nulls: 0 }, histogram: null, verdict: "not_tested", reason: "almost every value is different (an identifier?); name it in text_columns or give it a test to compare it" },
    ],
    { reference: { sampled: n, total: n }, current: { sampled: m, total: m } },
    {
      quality: {
        nulls: { locale: nulls(0, 0, 1) },
        schema: { missing: ["region"], extra: ["channel"], type_changes: [{ column: "turns", from: "string", to: "number" }] },
        outliers: {},
      },
    },
  );
}

function smallResult(): Result {
  return finish(
    [
      { ...numeric("context_chunks", tooFew(12), { mean: 2.4, sd: 0.8, n: 12 }, { mean: 2.5, sd: 0.8, n: 12 }) },
      { ...NONE, ...tooFew(12), name: "input.question", kind: "text", type: { reference: "string", current: "string" }, reference: { count: 12, nulls: 0 }, current: { count: 12, nulls: 0 }, histogram: null, test: "text" },
    ],
    { reference: { sampled: 12, total: 12 }, current: { sampled: 12, total: 12 } },
  );
}

// ── store ──────────────────────────────────────────────────────────────────────────────────

const EMPTY: Result = { summary: null, columns: null, text: null, quality: null, warnings: null };

function seedStore(): Store {
  const now = Math.floor(Date.now() / HOUR) * HOUR;
  const week = 7 * 24 * HOUR;
  const windows = (end: number): Pick<Rec, "config"> => ({
    config: {
      reference: { type: "traces", ref: null, window: { from: iso(end - 2 * week), to: iso(end - week) }, sample: 10_000 },
      current: { type: "traces", ref: null, window: { from: iso(end - week), to: iso(end) }, sample: 10_000 },
      alpha: 0.05,
    },
  });
  const rec = (id: string, name: string, at: number, rest: Partial<Rec> & Pick<Rec, "config">): Rec => ({
    id,
    name,
    status: "done",
    error: null,
    created_by: "demo",
    created_at: iso(at),
    started_at: iso(at + 1000),
    finished_at: iso(at + 9000),
    ...EMPTY,
    ...rest,
  });
  const weekly = (id: string, back: number, result: Result) => rec(id, "Traces, week over week", now - back * week - HOUR, { ...windows(now - back * week - HOUR), ...result });
  const file = (version: number): PinnedSource => ({ type: "dataset_version", ref: `support-corpus@${version}`, path: "eval/golden.jsonl", sample: 10_000 });
  const golden = (commit: string | null): PinnedSource => ({ type: "golden_dataset", ref: "ds_rag_golden", dataset_id: "ds_rag_golden", name: "rag-golden", commit_id: commit, sample: 10_000 });
  return {
    seq: 0,
    recs: [
      weekly("dr_week", 0, traceResult(2)),
      rec("dr_small", "Golden set, before and after", now - 5 * HOUR, { config: { reference: golden("c0ffee0123456789"), current: golden(null), alpha: 0.05 }, ...smallResult() }),
      rec("dr_corpus", "support-corpus@1 → support-corpus@3", now - 26 * HOUR, { config: { reference: file(1), current: file(3), alpha: 0.05 }, ...tableResult() }),
      rec("dr_failed", "support-corpus, broken file", now - 30 * HOUR, { config: { reference: file(1), current: file(2), alpha: 0.05 }, status: "failed", error: "line 212 is not valid JSON" }),
      weekly("dr_week_1", 1, traceResult(1)),
      weekly("dr_week_2", 2, traceResult(0)),
      weekly("dr_week_3", 3, finish([numeric("latency_ms", tooFew(9), { mean: 1100, sd: 300, n: 9 }, { mean: 1180, sd: 390, n: 1840 })], { reference: { sampled: 9, total: 9 }, current: { sampled: 1840, total: 1840 } })),
    ],
  };
}

function store(): Store {
  const g = globalThis as unknown as { __matrixDriftStore?: Store };
  g.__matrixDriftStore ??= seedStore();
  return g.__matrixDriftStore;
}

export function resetMockDrift() {
  (globalThis as unknown as { __matrixDriftStore?: Store }).__matrixDriftStore = undefined;
}

/** Moves a created report along with the clock. */
function settle(rec: Rec): Rec {
  if (rec.status !== "queued" && rec.status !== "running") return rec;
  const age = Date.now() - Date.parse(rec.created_at);
  if (age >= RUNS_AFTER_MS) Object.assign(rec, { status: "running", started_at: rec.started_at ?? new Date().toISOString() });
  if (age >= DONE_AFTER_MS) Object.assign(rec, { status: "done", finished_at: new Date().toISOString() }, rec.config.current.type === "traces" ? traceResult(2) : rec.config.current.type === "golden_dataset" ? smallResult() : tableResult());
  return rec;
}

const listed = ({ columns: _c, text: _t, quality: _q, warnings: _w, ...r }: Rec): DriftReport => r;

export function driftGet(p: string, params: Params): unknown {
  if (p === BASE) {
    const limit = Math.min(100, Math.max(1, Number(params.limit ?? 50)));
    const offset = Math.max(0, Number(params.offset ?? 0));
    const items = store().recs.map(settle);
    return { items: items.slice(offset, offset + limit).map(listed), total: items.length, limit, offset };
  }
  const m = /^\/api\/v1\/drift\/reports\/([^/]+)$/.exec(p);
  if (!m) return undefined;
  return settle(store().recs.find((r) => r.id === decodeURIComponent(m[1])) ?? bad("drift report not found", 404));
}

function pin(source: SourceRequest | undefined, side: string): PinnedSource {
  if (!source || typeof source !== "object") return bad(`${side}: field required`);
  const sample = source.sample ?? 10_000;
  if (source.type === "traces") {
    const { from, to } = source.window ?? {};
    if (!from) return bad(`${side}: window.from is required`);
    return { type: "traces", ref: source.ref ?? null, window: { from, to: to ?? iso(Date.now()) }, sample };
  }
  const [name, version] = source.ref.split("@");
  if (source.type === "golden_dataset") {
    let detail: DatasetDetail;
    try {
      detail = evalGet(`/api/v1/datasets/${name}`) as DatasetDetail;
    } catch {
      return bad(`${side}: dataset not found`, 404);
    }
    return { type: "golden_dataset", ref: source.ref, dataset_id: name, name: detail.dataset.name, commit_id: version ?? null, sample };
  }
  let found: DataSetVersionDetail;
  try {
    found = dataSetsGet(`/api/v1/data-sets/${name}/versions/${version ?? "latest"}`, { limit: 1000 }) as DataSetVersionDetail;
  } catch {
    return bad(`${side}: data set not found`, 404);
  }
  const tables = found.files.items.map((f) => f.path).filter(isTablePath);
  if (source.path && !tables.includes(source.path)) bad(`${side}: file not found in ${name}@${found.version.version}`, 404);
  if (!source.path && tables.length !== 1) bad(`${side}: ${name}@${found.version.version} has ${tables.length} CSV, TSV or JSONL files: give the \`path\` of one`);
  return { type: "dataset_version", ref: `${name}@${found.version.version}`, path: source.path ?? tables[0], sample };
}

export function driftSend(method: string, p: string, body: unknown): unknown {
  if (method !== "POST" || p !== BASE) return undefined;
  const b = (body && typeof body === "object" ? body : {}) as { reference?: SourceRequest; current?: SourceRequest; name?: string };
  const config = { reference: pin(b.reference, "reference"), current: pin(b.current, "current"), alpha: 0.05 };
  const s = store();
  s.seq += 1;
  const title = (x: PinnedSource) => (x.type === "traces" ? (x.ref ?? "traces") : x.type === "golden_dataset" ? x.name : x.ref);
  const rec: Rec = {
    id: `dr_new_${s.seq}`,
    name: b.name || `${title(config.reference)} → ${title(config.current)}`,
    status: "queued",
    error: null,
    config,
    created_by: "demo",
    created_at: new Date().toISOString(),
    started_at: null,
    finished_at: null,
    ...EMPTY,
  };
  s.recs.unshift(rec);
  return { id: rec.id, status: rec.status };
}
