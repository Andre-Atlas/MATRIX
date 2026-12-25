// Reads what the API stores in `scores[metric].details` for the metrics of ciclo 10 (N1, N2): shapes set by
// server/src/matrix_server/evals/runner.py and evals/agent_details.py. Everything is checked here, so a field
// the server left out becomes null (shown as "—"), never a made-up value.
import type { MetricScore, MetricType } from "./types";

export type StatementRow = {
  statement: string;
  supported: boolean;
  reason: string | null;
  /** Number of the conversation turn the row is about (conversation metrics). */
  turn: number | null;
  /** Which text the statement came from (factual_correctness). */
  side: "output" | "reference" | null;
  /** noise_sensitivity: the statement enters the value (wrong, and supported by the contexts looked at). */
  counted: boolean | null;
};
export type EntityRow = { entity: string; kind: string; found: boolean };
export type ToolCall = { name: string; arguments: string };
export type CallRow = {
  status: "matched" | "missing" | "extra";
  expected: ToolCall | null;
  actual: ToolCall | null;
  judgeText: string | null;
};
export type PathStep = { node: string; type: string; result: boolean | null; judgeText: string | null };

const isObject = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);
const text = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v : null);
const bool = (v: unknown): boolean | null => (typeof v === "boolean" ? v : null);
const objects = (v: unknown): Record<string, unknown>[] | null => (Array.isArray(v) ? v.filter(isObject) : null);

export function numberDetail(score: MetricScore | undefined, key: string): number | null {
  const v = score?.details?.[key];
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

export function statementRows(score: MetricScore | undefined): StatementRow[] | null {
  const rows = objects(score?.details?.statements);
  return (
    rows?.map((r) => ({
      statement: text(r.statement) ?? "—",
      supported: r.supported === true,
      reason: text(r.reason),
      turn: typeof r.turn === "number" ? r.turn : null,
      side: r.side === "output" || r.side === "reference" ? r.side : null,
      counted: bool(r.counted),
    })) ?? null
  );
}

export function entityRows(score: MetricScore | undefined): EntityRow[] | null {
  const rows = objects(score?.details?.entities);
  return rows?.map((r) => ({ entity: text(r.entity) ?? "—", kind: text(r.kind) ?? "—", found: r.found === true })) ?? null;
}

function toolCall(v: unknown): ToolCall | null {
  if (!isObject(v)) return null;
  // The server stores the arguments as JSON text; an object is accepted too.
  const args = typeof v.arguments === "string" ? v.arguments : JSON.stringify(v.arguments ?? {});
  return { name: text(v.name) ?? "—", arguments: args };
}

export function callRows(score: MetricScore | undefined): CallRow[] | null {
  const rows = objects(score?.details?.calls);
  return (
    rows
      ?.filter((r) => r.status === "matched" || r.status === "missing" || r.status === "extra")
      .map((r) => ({
        status: r.status as CallRow["status"],
        expected: toolCall(r.expected),
        actual: toolCall(r.actual),
        judgeText: text(r.judge_text),
      })) ?? null
  );
}

export function pathSteps(score: MetricScore | undefined): PathStep[] | null {
  const rows = objects(score?.details?.path);
  return (
    rows?.map((r) => ({ node: text(r.node) ?? "—", type: text(r.type) ?? "—", result: bool(r.result), judgeText: text(r.judge_text) })) ?? null
  );
}

/** Words for the two verdicts of a judged row, and the line above the list. */
export type StatementCopy = { yes: string; no: string; line: (yes: number, total: number) => string };

export const STATEMENT_COPY: Partial<Record<MetricType, StatementCopy>> = {
  context_recall: {
    yes: "In the contexts",
    no: "Not in the contexts",
    line: (n, t) => `Reference answer, statement by statement: ${n} of ${t} found in the retrieved contexts`,
  },
  agent_goal_accuracy: { yes: "Reached", no: "Not reached", line: (n) => `Goal of the conversation: ${n > 0 ? "reached" : "not reached"}` },
  knowledge_retention: { yes: "Kept", no: "Lost", line: (n, t) => `Facts the user stated: ${n} of ${t} kept in later turns` },
  role_adherence: { yes: "In role", no: "Out of role", line: (n, t) => `Assistant turns: ${n} of ${t} follow the role` },
  conversation_completeness: { yes: "Met", no: "Not met", line: (n, t) => `Requests from the user: ${n} of ${t} met` },
};

/** What a row of noise_sensitivity says: right, wrong because of the contexts (counted), or wrong on its own. */
export function noiseVerdict(row: StatementRow): "right" | "counted" | "wrong" {
  if (row.supported) return "right";
  return row.counted ? "counted" : "wrong";
}

/** True for a metric where the smaller value wins. The flag comes with the score; the type covers summaries. */
export function lowerIsBetter(metric: string, scores: (MetricScore | undefined)[] = []): boolean {
  return metric === "noise_sensitivity" || scores.some((s) => s?.lower_is_better === true || s?.details?.lower_is_better === true);
}

/** A note when the lists above are not the whole story, or null. */
export function truncationNote(score: MetricScore | undefined, shown: number): string | null {
  const total = numberDetail(score, "statements_total") ?? numberDetail(score, "entities_total");
  if (total !== null && total > shown) return `Only the first ${shown} of ${total} are listed.`;
  return score?.details?.truncated === true ? "The text was too long: only its first part was judged." : null;
}
