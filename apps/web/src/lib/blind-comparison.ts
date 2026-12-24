// Types and pure helpers for the blind pairwise comparison screens (W1, ciclo 10; AND-126).
// API: server/src/matrix_server/api/blind_comparisons.py (C1, AND-121).
import { summaryVariants } from "./eval-matrix";
import type { ExperimentListItem } from "./types";

export type VoteChoice = "x" | "y" | "tie";
export type Winner = "a" | "b" | "tie";

/** Which variants are compared. Never says which output is X or Y. */
export type BlindComparison = {
  id: string;
  name: string;
  status: "open" | "done";
  dataset_id: string;
  experiment_a: string;
  variant_a: string;
  experiment_b: string;
  variant_b: string;
  votes_per_item: number;
  pair_count: number;
  skipped: number;
  created_by: string | null;
  created_at: string;
  completed_at: string | null;
};

export type BlindProgress = { items: number; items_complete: number; votes: number; my_votes: number };

export type BlindItemResult = {
  item_id: string;
  position: number;
  x_is: "a" | "b";
  votes: Record<Winner, number>;
  winner: Winner | null;
  comments: { winner: Winner; comment: string }[];
};

export type BlindResults = {
  wins_a: number;
  wins_b: number;
  ties: number;
  votes: number;
  decisive_votes: number;
  win_rate_a: number | null;
  ci95: { low: number; high: number } | null;
  p_value: number | null;
  by_item: BlindItemResult[];
};

export type BlindComparisonDetail = BlindComparison & {
  progress: BlindProgress;
  revealed: boolean;
  results: BlindResults | null;
};

/** One pair to vote on, as `GET /{id}/next` sends it: two outputs and the item, no side. */
export type BlindPair = {
  comparison_id: string;
  item_id: string;
  position: number;
  input: Record<string, unknown>;
  context: string[];
  expected_output: string | null;
  x: string;
  y: string;
  progress: BlindProgress;
};

export type VoteResponse = {
  comparison_id: string;
  item_id: string;
  choice: VoteChoice;
  status: BlindComparison["status"];
  progress: BlindProgress;
};

export type CreateBlindComparisonRequest = {
  name?: string;
  experiment_a: string;
  variant_a: string;
  experiment_b: string;
  variant_b: string;
  sample?: number;
  votes_per_item?: number;
};

export const MAX_PAIRS = 500;
export const MAX_VOTES_PER_ITEM = 5;
export const MAX_COMMENT_CHARS = 2000;

/** One side the form can pick: a variant of a finished experiment. */
export type SideOption = {
  key: string;
  experimentId: string;
  experimentName: string;
  datasetId: string;
  variant: string;
};

/** Every variant of every finished experiment, in the order given. */
export function sideOptions(experiments: ExperimentListItem[]): SideOption[] {
  return experiments
    .filter((e) => e.status === "done")
    .flatMap((e) =>
      summaryVariants(e.summary).map(([variant]) => ({
        key: JSON.stringify([e.id, variant]),
        experimentId: e.id,
        experimentName: e.name,
        datasetId: e.dataset_id,
        variant,
      })),
    );
}

/** What can be compared with `a`: another variant on the same dataset. */
export function opponentsOf(a: SideOption | undefined, options: SideOption[]): SideOption[] {
  return a ? options.filter((o) => o.datasetId === a.datasetId && o.key !== a.key) : [];
}

const KEY_CHOICE: Record<string, VoteChoice> = { ArrowLeft: "x", ArrowRight: "y", ArrowDown: "tie" };

type KeyLike = Pick<KeyboardEvent, "key" | "repeat" | "altKey" | "ctrlKey" | "metaKey" | "shiftKey">;

/** The vote an arrow key stands for, or null. A held key and browser shortcuts (Alt+←) are not votes. */
export function choiceForKey(e: KeyLike): VoteChoice | null {
  if (e.repeat || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return null;
  return KEY_CHOICE[e.key] ?? null;
}

/** The item's input as text: the value itself when there is only one text field, otherwise `field: value` lines. */
export function inputText(input: Record<string, unknown> | null | undefined): string {
  const entries = Object.entries(input ?? {});
  if (entries.length === 0) return "—";
  if (entries.length === 1 && typeof entries[0][1] === "string") return entries[0][1] || "—";
  return entries.map(([k, v]) => `${k}: ${typeof v === "string" ? v : JSON.stringify(v, null, 2)}`).join("\n");
}

export type Verdict = { winner: "a" | "b" | null; text: string };

/**
 * The result in words. The sign test decides (p < 0.05); the interval alone is only a lean, because on few
 * votes the Wilson interval can leave 50% out while the exact test does not reject it.
 */
export function verdict(r: Pick<BlindResults, "win_rate_a" | "ci95" | "p_value" | "votes">): Verdict {
  if (!r.votes) return { winner: null, text: "No votes." };
  if (r.win_rate_a === null || r.ci95 === null) return { winner: null, text: "Every vote was a tie: no preference between A and B." };
  const side = r.win_rate_a > 0.5 ? "a" : r.win_rate_a < 0.5 ? "b" : null;
  if (side && r.p_value !== null && r.p_value < 0.05) {
    return { winner: side, text: `${side.toUpperCase()} was preferred: the difference is unlikely to be chance.` };
  }
  if (side && (r.ci95.low > 0.5 || r.ci95.high < 0.5)) {
    return { winner: null, text: `The votes lean to ${side.toUpperCase()}, but there are too few to rule out chance.` };
  }
  return { winner: null, text: "No clear preference: the 95% interval includes 50%." };
}

/** Two-sided p-value for display, or null when the server sent none. */
export function formatPValue(p: number | null | undefined): string | null {
  if (typeof p !== "number" || !Number.isFinite(p)) return null;
  return p < 0.001 ? "< 0.001" : p.toFixed(3);
}

/** Share of pairs that have all their votes, 0..1. */
export function completeShare(p: BlindProgress): number {
  return p.items > 0 ? Math.min(1, p.items_complete / p.items) : 0;
}
