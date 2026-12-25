// Types and helpers for the drift monitors (W1, ciclo 11; AND-142). API: D2, AND-140; docs/drift.md, "Monitores".
import { buildReport, emptySource, shortTime, type DriftSummary, type ReportDraft, type ReportRequest, type SourceDraft } from "./drift";

export type MonitorWindow = { last_minutes: number; ending_minutes_ago?: number } | { from: string; to: string };

/** A source as the monitor keeps it: worked out again at each run, so nothing is pinned. */
export type MonitorSource =
  | { type: "dataset_version"; ref: string; path?: string | null; sample?: number }
  | { type: "golden_dataset"; ref: string; sample?: number }
  | { type: "traces"; ref?: string | null; window: MonitorWindow; sample?: number };

export type MonitorConfig = { reference: MonitorSource; current: MonitorSource; alpha?: number; embedding?: boolean; columns?: string[] | null };

export type DriftMonitor = {
  id: string;
  name: string;
  config: MonitorConfig;
  every_minutes: number;
  enabled: boolean;
  /** Null until a run gives a verdict. */
  state: "normal" | "drift" | null;
  state_since: string | null;
  running: boolean;
  next_run_at: string | null;
  /** The last run that ended. */
  last_report: { id: string; status: "done" | "failed"; error: string | null; summary: DriftSummary | null; created_at: string; finished_at: string | null } | null;
  created_by: string | null;
  created_at: string;
  updated_at: string;
};

export type MonitorEvent = { id: string; kind: "drift" | "recovered"; rule_id: string | null; report_id: string; share: number | null; created_at: string };
export type DriftMonitorDetail = DriftMonitor & { events: MonitorEvent[] };

export type MonitorDraft = ReportDraft & { every: string; embedding: boolean };
export type MonitorRequest = { name?: string; every_minutes: number; config: Omit<ReportRequest, "name"> & { embedding: boolean } };

const plural = (n: number, unit: string) => `${n} ${unit}${n === 1 ? "" : "s"}`;

/** 10080 → "7 days", 90 → "90 minutes": the largest unit that fits exactly. */
export function minutesText(minutes: number): string {
  if (minutes > 0 && minutes % 1440 === 0) return plural(minutes / 1440, "day");
  if (minutes > 0 && minutes % 60 === 0) return plural(minutes / 60, "hour");
  return plural(minutes, "minute");
}

/** "1 day" → "day", where an article or "every" comes before it. */
const one = (text: string) => text.replace(/^1 /, "");

export const everyText = (minutes: number) => `Every ${one(minutesText(minutes))}`;

export const LAST_CHOICES = [60, 360, 1440, 10_080, 43_200];
export const ENDING_CHOICES = [0, 60, 360, 1440, 10_080, 43_200];
export const EVERY_CHOICES = [15, 60, 360, 1440, 10_080];

/** Title, detail and link of a source of a monitor. `names` gives the names of the golden datasets by id. */
export function monitorSource(s: MonitorSource, names: Map<string, string>): { title: string; detail: string; href: string } {
  if (s.type === "traces") {
    const w = s.window;
    const detail =
      "last_minutes" in w
        ? `the ${one(minutesText(w.last_minutes))} ${w.ending_minutes_ago ? `up to ${minutesText(w.ending_minutes_ago)} before each run` : "before each run"}`
        : `${shortTime(w.from)} to ${shortTime(w.to)} UTC, always the same`;
    return { title: s.ref ? `Traces of ${s.ref}` : "All traces", detail, href: s.ref ? `/traces?${new URLSearchParams({ name: s.ref })}` : "/traces" };
  }
  const [name, version] = s.ref.split("@");
  if (s.type === "golden_dataset") {
    return { title: names.get(name) ?? name, detail: version ? `golden dataset, commit ${version.slice(0, 12)}` : "golden dataset, items at each run", href: `/datasets/${encodeURIComponent(name)}` };
  }
  return { title: s.ref, detail: `${s.path ? `${s.path}, ` : ""}${version ? "always this version" : "the newest version at each run"}`, href: `/data-sets/${encodeURIComponent(name)}` };
}

/** The last day against the week that ends where it starts: what most people watch first. */
export const defaultMonitor = (): MonitorDraft => {
  const side = (over: Partial<SourceDraft>): SourceDraft => ({ ...emptySource("traces"), rolling: true, ...over });
  return {
    reference: side({ last: "10080", ending: "1440" }),
    current: side({ last: "1440", ending: "0" }),
    name: "",
    sample: "",
    columns: "",
    textColumns: "",
    patterns: "",
    every: "1440",
    embedding: true,
  };
};

/** The request body, or the message to show next to the form. */
export function buildMonitor(d: MonitorDraft): { body: MonitorRequest } | { error: string } {
  for (const [side, s] of [["Reference", d.reference], ["Current", d.current]] as const) {
    // Without an end the window would grow at each run.
    if (s.type === "traces" && !s.rolling && !s.to.trim()) return { error: `${side}: a fixed window needs an end.` };
  }
  const built = buildReport(d);
  if ("error" in built) return built;
  const { name, ...config } = built.body;
  return { body: { ...(name ? { name } : {}), every_minutes: Number(d.every), config: { ...config, embedding: d.embedding } } };
}
