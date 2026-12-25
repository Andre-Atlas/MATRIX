// Types and pure helpers for the drift report screens (W1, ciclo 11; AND-142).
// API: server/src/matrix_server/api/drift.py (D1, AND-133); docs/drift.md.
import { formatPercent, formatTimestamp } from "./format";

export type DriftVerdict = "drift" | "no_drift" | "insufficient_data" | "not_tested";
export type DriftStatus = "queued" | "running" | "done" | "failed";

/** What one test found. Without a verdict there is no `drifted` either: null, never false. */
export type DriftOutcome = {
  test: string | null;
  statistic: number | null;
  p_value: number | null;
  p_adjusted: number | null;
  threshold: number | null;
  verdict: DriftVerdict | null;
  drifted: boolean | null;
  reason: string | null;
};

/** Numbers of one side: `count`, `nulls`, `mean`, `std`, `min`… or `distinct`, `hits`, `share`, by kind of column. */
export type DriftSide = Record<string, number | null | undefined>;

export type NumberHistogram = { edges: number[]; reference: number[]; current: number[] };
export type CategoryHistogram = { categories: string[]; reference: number[]; current: number[] };
export type DriftHistogram = NumberHistogram | CategoryHistogram;

export type DriftColumn = DriftOutcome & {
  name: string;
  kind: "numeric" | "categorical" | "text" | "identifier";
  type: { reference: string; current: string };
  reference: DriftSide;
  current: DriftSide;
  histogram: DriftHistogram | null;
};

export type DriftDescriptor = DriftOutcome & {
  reference?: DriftSide;
  current?: DriftSide;
  histogram?: DriftHistogram | null;
  pattern?: string;
};

/** Drift of the meaning of a text column, measured on the vectors of the local embedding model. */
export type DriftEmbedding = {
  verdict: DriftVerdict | null;
  reason: string | null;
  jsd: number | null;
  psi: number | null;
  centroid_drift: number | null;
  level: "healthy" | "warning" | "critical" | null;
  p_value: number | null;
  threshold: number | null;
  reference: DriftSide;
  current: DriftSide;
};

export type DriftNulls = DriftOutcome & { reference: number | null; current: number | null };
export type DriftOutliers = { reference: number; current: number; lower: number; upper: number };

export type DriftQuality = {
  nulls: Record<string, DriftNulls>;
  schema: { missing: string[]; extra: string[]; type_changes: { column: string; from: string; to: string }[] };
  outliers: Record<string, DriftOutliers>;
};

export type DriftRows = { sampled: number; total: number };

export type DriftSummary = {
  verdict: DriftVerdict;
  columns: number;
  tested: number;
  drifted: number;
  share: number | null;
  insufficient_data: number;
  not_tested: number;
  quality_issues: number;
  drifted_columns: string[];
  rows: { reference: DriftRows; current: DriftRows };
  /** Only on the runs of a monitor. */
  embedding?: { status: "ok" | "not_configured" | "unavailable" | "no_text"; model: string | null; drifted_columns: string[] };
};

/** A source as the report stores it, with the version, the file and the end of the window pinned. */
export type PinnedSource =
  | { type: "dataset_version"; ref: string; version_id?: string; path: string; sample?: number }
  | { type: "golden_dataset"; ref: string; dataset_id: string; name: string; commit_id: string | null; sample?: number }
  | { type: "traces"; ref: string | null; window: { from: string; to: string }; sample?: number };

export type DriftReportConfig = {
  reference: PinnedSource;
  current: PinnedSource;
  alpha?: number;
  columns?: string[] | null;
  text_columns?: string[];
  forbidden_patterns?: string[];
};

export type DriftReport = {
  id: string;
  /** Set on the runs of a monitor; the list of reports only has the ones people asked for. */
  monitor_id?: string | null;
  name: string;
  status: DriftStatus;
  error: string | null;
  config: DriftReportConfig;
  summary: DriftSummary | null;
  created_by: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
};

export type DriftReportDetail = DriftReport & {
  columns: DriftColumn[] | null;
  text: Record<string, { descriptors: Record<string, DriftDescriptor>; embedding?: DriftEmbedding }> | null;
  quality: DriftQuality | null;
  warnings: string[] | null;
};

export type DriftReportList = { items: DriftReport[]; total: number; limit: number; offset: number };

export const isActive = (status: DriftStatus) => status === "queued" || status === "running";

// ── text of the values ─────────────────────────────────────────────────────────────────────

const isNumber = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

/** A value with up to four significant digits and no exponent for everyday sizes; "—" when there is none. */
export function formatNumber(v: number | null | undefined): string {
  if (!isNumber(v)) return "—";
  if (v === 0) return "0";
  const abs = Math.abs(v);
  if (abs >= 1e9 || abs < 1e-4) return v.toExponential(2);
  if (abs >= 1000) return Math.round(v).toLocaleString("en-US");
  return String(Number(v.toPrecision(4)));
}

export function formatP(p: number | null | undefined): string {
  if (!isNumber(p)) return "—";
  return p < 0.001 ? "< 0.001" : p.toFixed(3);
}

export function formatShare(v: number | null | undefined, digits = 0): string {
  return isNumber(v) ? formatPercent(v, digits) : "—";
}

const TEST_LABEL: Record<string, string> = {
  ks: "KS",
  psi: "PSI",
  wasserstein: "Wasserstein",
  kl: "KL",
  chi2: "χ²",
  text: "Text descriptors",
};
export const testLabel = (test: string | null | undefined) => (test ? (TEST_LABEL[test] ?? test) : "—");

const DESCRIPTOR_LABEL: Record<string, string> = {
  length: "Length (characters)",
  tokens: "Tokens (estimate)",
  oov: "Words new to the reference",
  readability: "Reading ease (Flesch)",
};
export function descriptorLabel(key: string): string {
  const pattern = /^forbidden_pattern_(\d+)$/.exec(key);
  return pattern ? `Forbidden pattern ${pattern[1]}` : (DESCRIPTOR_LABEL[key] ?? key);
}

/** The number that stands for one side in the table: the mean, the number of categories or the share of matches. */
export function sideText(side: DriftSide | null | undefined, ratio = false): string {
  if (!side) return "—";
  if ("hits" in side) return formatShare(side.share, 1);
  if ("mean" in side) return ratio ? formatShare(side.mean, 1) : formatNumber(side.mean);
  if ("distinct" in side) return isNumber(side.distinct) ? `${side.distinct} ${side.distinct === 1 ? "category" : "categories"}` : "—";
  return "—";
}

/** "2 of 8 columns", or "—" while there is no summary. */
export function driftedText(s: DriftSummary | null | undefined): string {
  return s && isNumber(s.drifted) && isNumber(s.tested) ? `${s.drifted} of ${s.tested}` : "—";
}

// ── sources ────────────────────────────────────────────────────────────────────────────────

/** "2026-12-17 00:00", without the seconds when they are zero. UTC. */
export function shortTime(iso: string): string {
  return formatTimestamp(iso).replace(/:00$/, "");
}

export function sourceTitle(s: PinnedSource): string {
  if (s.type === "traces") return s.ref ? `Traces of ${s.ref}` : "All traces";
  return s.type === "golden_dataset" ? s.name : s.ref;
}

export function sourceDetail(s: PinnedSource): string {
  if (s.type === "traces") return `${shortTime(s.window.from)} to ${shortTime(s.window.to)} UTC`;
  if (s.type === "golden_dataset") return s.commit_id ? `golden dataset, commit ${s.commit_id.slice(0, 12)}` : "golden dataset, items as they were";
  return s.path;
}

export function sourceHref(s: PinnedSource): string {
  if (s.type === "traces") return s.ref ? `/traces?${new URLSearchParams({ name: s.ref })}` : "/traces";
  if (s.type === "golden_dataset") return `/datasets/${encodeURIComponent(s.dataset_id)}`;
  return `/data-sets/${encodeURIComponent(s.ref.split("@")[0])}`;
}

/** The source without what changes from one report to the next (version, commit, window). */
function sourceSeries(s: PinnedSource): { key: string; label: string } {
  if (s.type === "traces") return { key: `t:${s.ref ?? ""}`, label: sourceTitle(s) };
  if (s.type === "golden_dataset") return { key: `g:${s.dataset_id}`, label: s.name };
  const name = s.ref.split("@")[0];
  return { key: `d:${name}:${s.path}`, label: name };
}

// ── drift over time ────────────────────────────────────────────────────────────────────────

export type TimelinePoint = { id: string; at: string; share: number | null; verdict: DriftVerdict; drifted: number; tested: number };
/** Why the meaning of the texts was not measured, or null when it was (or nobody asked). */
export function embeddingNote(e: DriftSummary["embedding"]): string | null {
  if (e?.status === "not_configured") return "The meaning of the texts was not compared: no local embedding model is configured.";
  if (e?.status === "unavailable") return "The meaning of the texts was not compared: the local embedding model did not answer.";
  return null;
}

export type Timeline = { key: string; label: string; points: TimelinePoint[] };

export const MAX_TIMELINE_POINTS = 30;

export const timelinePoint = (r: DriftReport, s: DriftSummary): TimelinePoint => ({
  id: r.id,
  at: r.created_at,
  share: isNumber(s.share) ? s.share : null,
  verdict: s.verdict,
  drifted: s.drifted,
  tested: s.tested,
});

/** Finished reports that compare the same two sources, oldest first. One report alone has no line to draw. */
export function timelines(reports: DriftReport[]): Timeline[] {
  const found = new Map<string, Timeline>();
  for (const r of [...reports].sort((a, b) => a.created_at.localeCompare(b.created_at))) {
    if (r.status !== "done" || !r.summary) continue;
    const [ref, cur] = [sourceSeries(r.config.reference), sourceSeries(r.config.current)];
    const key = JSON.stringify([ref.key, cur.key]);
    const line = found.get(key) ?? { key, label: ref.key === cur.key ? cur.label : `${ref.label} → ${cur.label}`, points: [] };
    line.points.push(timelinePoint(r, r.summary));
    found.set(key, line);
  }
  return [...found.values()]
    .filter((t) => t.points.length > 1)
    .map((t) => ({ ...t, points: t.points.slice(-MAX_TIMELINE_POINTS) }))
    .sort((a, b) => b.points.at(-1)!.at.localeCompare(a.points.at(-1)!.at));
}

// ── columns ────────────────────────────────────────────────────────────────────────────────

const VERDICT_ORDER: DriftVerdict[] = ["drift", "no_drift", "insufficient_data", "not_tested"];
const rank = (v: DriftVerdict | null) => (v ? VERDICT_ORDER.indexOf(v) : VERDICT_ORDER.length);

/** What changed first; within a verdict, the order of the source. */
export function byVerdict<T extends { verdict: DriftVerdict | null }>(rows: T[]): T[] {
  return [...rows].sort((a, b) => rank(a.verdict) - rank(b.verdict));
}

/** Null shares worth a line: a column with some missing value on either side. */
export function nullRows(q: DriftQuality): ({ name: string } & DriftNulls)[] {
  return byVerdict(Object.entries(q.nulls ?? {}).map(([name, o]) => ({ name, ...o }))).filter((r) => Boolean(r.reference) || Boolean(r.current) || r.verdict === "drift");
}

export function schemaIssues(q: DriftQuality): string[] {
  const { missing = [], extra = [], type_changes = [] } = q.schema ?? {};
  return [
    ...missing.map((c) => `${c}: only in the reference`),
    ...extra.map((c) => `${c}: only in the current source`),
    ...type_changes.map((t) => `${t.column}: changed from ${t.from} to ${t.to}`),
  ];
}

// ── histograms ─────────────────────────────────────────────────────────────────────────────

export type Bin = { label: string; reference: number; current: number; refShare: number; curShare: number };

/** The bins with each side as a share of its own total, so samples of different sizes compare. */
export function bins(h: DriftHistogram): Bin[] {
  const sum = (v: number[]) => v.reduce((a, b) => a + b, 0) || 1;
  const [n, m] = [sum(h.reference), sum(h.current)];
  const label = (i: number) => ("categories" in h ? h.categories[i] || "(empty)" : `${formatNumber(h.edges[i])} to ${formatNumber(h.edges[i + 1])}`);
  return h.reference.map((r, i) => ({ label: label(i), reference: r, current: h.current[i] ?? 0, refShare: r / n, curShare: (h.current[i] ?? 0) / m }));
}

/** One sentence for whoever does not see the drawing: where each side peaks. */
export function histogramText(name: string, h: DriftHistogram): string {
  const all = bins(h);
  const peak = (side: "refShare" | "curShare") => all.reduce((a, b) => (b[side] > a[side] ? b : a), all[0]);
  if (!all.length) return `${name}: no values`;
  const [r, c] = [peak("refShare"), peak("curShare")];
  return `${name}: the reference peaks at ${r.label} (${formatShare(r.refShare)}), the current source at ${c.label} (${formatShare(c.curShare)})`;
}

// ── new report ─────────────────────────────────────────────────────────────────────────────

export type SourceType = PinnedSource["type"];

/** What the form holds for one side. Times are `datetime-local` values read as UTC. */
export type SourceDraft = {
  type: SourceType;
  dataSet: string;
  version: string;
  path: string;
  dataset: string;
  commit: string;
  traceName: string;
  from: string;
  to: string;
  /** Monitors only: a window that moves with each run, in minutes. */
  rolling: boolean;
  last: string;
  ending: string;
};

export type ReportDraft = {
  reference: SourceDraft;
  current: SourceDraft;
  name: string;
  sample: string;
  columns: string;
  textColumns: string;
  patterns: string;
};

export type SourceRequest =
  | { type: "dataset_version"; ref: string; path?: string; sample?: number }
  | { type: "golden_dataset"; ref: string; sample?: number }
  | { type: "traces"; ref?: string; window: { from: string; to?: string } | { last_minutes: number; ending_minutes_ago: number }; sample?: number };

export type ReportRequest = {
  reference: SourceRequest;
  current: SourceRequest;
  name?: string;
  columns?: string[];
  text_columns?: string[];
  forbidden_patterns?: string[];
};

export const MAX_SAMPLE = 50_000;
export const DEFAULT_SAMPLE = 10_000;
export const MAX_COLUMNS = 200;
export const MAX_PATTERNS = 20;

export const emptySource = (type: SourceType): SourceDraft => ({
  type,
  dataSet: "",
  version: "",
  path: "",
  dataset: "",
  commit: "",
  traceName: "",
  from: "",
  to: "",
  rolling: false,
  last: "1440",
  ending: "0",
});

/** `datetime-local` text read as UTC, or null when it is not a time. */
export function utcFromInput(value: string): string | null {
  const m = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})(:\d{2})?$/.exec(value.trim());
  if (!m) return null;
  const d = new Date(`${m[1]}T${m[2]}${m[3] ?? ":00"}Z`);
  return Number.isNaN(d.getTime()) ? null : d.toISOString().replace(".000Z", "Z");
}

export const utcToInput = (ms: number) => new Date(ms).toISOString().slice(0, 16);

/** The last `days` days against the `days` before them, as two trace windows. */
export function windowsOf(days: number, now: number): { reference: Pick<SourceDraft, "from" | "to">; current: Pick<SourceDraft, "from" | "to"> } {
  const day = 86_400_000;
  const [start, middle, end] = [now - 2 * days * day, now - days * day, now].map(utcToInput);
  return { reference: { from: start, to: middle }, current: { from: middle, to: end } };
}

/** Files of a data-set version that a report can read. */
export const isTablePath = (path: string) => /\.(csv|tsv|jsonl|ndjson)$/i.test(path);

const lines = (text: string) => [...new Set(text.split("\n").map((l) => l.trim()).filter(Boolean))];

function sourceRequest(s: SourceDraft, side: string, sample: number | undefined): SourceRequest | string {
  const extra = sample === undefined ? {} : { sample };
  if (s.type === "dataset_version") {
    if (!s.dataSet) return `${side}: choose a data set.`;
    return { type: s.type, ref: s.version ? `${s.dataSet}@${s.version}` : s.dataSet, ...(s.path ? { path: s.path } : {}), ...extra };
  }
  if (s.type === "golden_dataset") {
    if (!s.dataset) return `${side}: choose a golden dataset.`;
    return { type: s.type, ref: s.commit ? `${s.dataset}@${s.commit}` : s.dataset, ...extra };
  }
  const ref = s.traceName.trim() ? { ref: s.traceName.trim() } : {};
  if (s.rolling) return { type: s.type, ...ref, window: { last_minutes: Number(s.last), ending_minutes_ago: Number(s.ending) }, ...extra };
  const from = utcFromInput(s.from);
  if (!from) return `${side}: say when the window starts.`;
  const to = s.to.trim() ? utcFromInput(s.to) : undefined;
  if (to === null) return `${side}: the end of the window is not a valid time.`;
  if (to && to <= from) return `${side}: the window must end after it starts.`;
  return { type: s.type, ...ref, window: { from, ...(to ? { to } : {}) }, ...extra };
}

/** The request body, or the message to show next to the form. */
export function buildReport(d: ReportDraft): { body: ReportRequest } | { error: string } {
  const sample = d.sample.trim() ? Number(d.sample) : undefined;
  if (sample !== undefined && (!Number.isInteger(sample) || sample < 1 || sample > MAX_SAMPLE)) {
    return { error: `Rows per side: a whole number from 1 to ${MAX_SAMPLE.toLocaleString("en-US")}.` };
  }
  const reference = sourceRequest(d.reference, "Reference", sample);
  if (typeof reference === "string") return { error: reference };
  const current = sourceRequest(d.current, "Current", sample);
  if (typeof current === "string") return { error: current };
  if (JSON.stringify(reference) === JSON.stringify(current)) return { error: "Reference and current are the same source: there is nothing to compare." };
  const columns = lines(d.columns);
  const texts = lines(d.textColumns);
  // A space at either end of a regular expression means something, so patterns are not trimmed.
  const patterns = [...new Set(d.patterns.split(/\r?\n/).filter((l) => l.trim()))];
  if (columns.length > MAX_COLUMNS || texts.length > MAX_COLUMNS) return { error: `At most ${MAX_COLUMNS} columns.` };
  if (patterns.length > MAX_PATTERNS) return { error: `At most ${MAX_PATTERNS} forbidden patterns.` };
  const stray = columns.length ? texts.find((c) => !columns.includes(c)) : undefined;
  if (stray) return { error: `Text column “${stray}” is not among the columns to compare.` };
  return {
    body: {
      reference,
      current,
      ...(d.name.trim() ? { name: d.name.trim() } : {}),
      ...(columns.length ? { columns } : {}),
      ...(texts.length ? { text_columns: texts } : {}),
      ...(patterns.length ? { forbidden_patterns: patterns } : {}),
    },
  };
}
