/**
 * Blind pairwise comparison (ciclo 10, C1): vote on two outputs of the same item without knowing which
 * experiment each came from. The server shuffles the items and flips X/Y per item; the mapping never leaves
 * it before the comparison is done. `results` stays `null` until then (or for an admin session with
 * `reveal: true`); `winRateA`, `ci95` and `p_value` are `null` with no decisive vote (ties are left out).
 */

import { type HttpClient, seg } from "./http.js";

export type BlindChoice = "x" | "y" | "tie";

export interface NewBlindComparison {
  experimentA: string;
  experimentB: string;
  /** Optional when the experiment has a single variant. */
  variantA?: string;
  variantB?: string;
  /** Compare a random part of the items (1..500). */
  sample?: number;
  /** Votes each item needs, from different evaluators, before the comparison is done (1..5, default 1). */
  votesPerItem?: number;
  name?: string;
  /** Reproducible order and sides, for tests: whoever knows it can rebuild the mapping. */
  seed?: number;
}

export interface BlindProgress {
  items: number;
  items_complete: number;
  votes: number;
  my_votes: number;
}

export interface BlindItemResult {
  item_id: string;
  position: number;
  /** Which side was shown as X. */
  x_is: "a" | "b";
  votes: { a: number; b: number; tie: number };
  winner: "a" | "b" | "tie" | null;
  comments: { winner: "a" | "b" | "tie"; comment: string }[];
}

export interface BlindResults {
  wins_a: number;
  wins_b: number;
  ties: number;
  votes: number;
  decisive_votes: number;
  win_rate_a: number | null;
  ci95: { low: number; high: number } | null;
  p_value: number | null;
  by_item: BlindItemResult[];
}

export interface BlindComparison {
  id: string;
  name: string;
  status: "open" | "done" | (string & {});
  dataset_id: string;
  experiment_a: string;
  variant_a: string;
  experiment_b: string;
  variant_b: string;
  votes_per_item: number;
  pair_count: number;
  skipped: number;
  created_by: string | null;
  created_at: string | null;
  completed_at: string | null;
  progress?: BlindProgress;
  revealed?: boolean;
  results?: BlindResults | null;
}

export interface BlindPair {
  comparison_id: string;
  item_id: string;
  position: number;
  input: Record<string, unknown>;
  context: string[];
  expected_output: string | null;
  x: string;
  y: string;
  progress: BlindProgress;
}

export interface BlindVoteResult {
  comparison_id: string;
  item_id: string;
  choice: BlindChoice;
  status: string;
  progress: BlindProgress;
}

export class BlindComparisonsClient {
  readonly #http: HttpClient;

  constructor(http: HttpClient) {
    this.#http = http;
  }

  async create(spec: NewBlindComparison): Promise<BlindComparison> {
    const json: Record<string, unknown> = { experiment_a: spec.experimentA, experiment_b: spec.experimentB };
    if (spec.variantA !== undefined) json.variant_a = spec.variantA;
    if (spec.variantB !== undefined) json.variant_b = spec.variantB;
    if (spec.sample !== undefined) json.sample = spec.sample;
    if (spec.votesPerItem !== undefined) json.votes_per_item = spec.votesPerItem;
    if (spec.name !== undefined) json.name = spec.name;
    if (spec.seed !== undefined) json.seed = spec.seed;
    return this.#http.request("POST", "/api/v1/blind-comparisons", { json });
  }

  async list(options: { limit?: number } = {}): Promise<BlindComparison[]> {
    const opts = options.limit !== undefined ? { query: { limit: options.limit } } : {};
    const res = await this.#http.request<{ items: BlindComparison[] }>("GET", "/api/v1/blind-comparisons", opts);
    return res.items;
  }

  async get(comparisonId: string, options: { reveal?: boolean } = {}): Promise<BlindComparison> {
    const opts = options.reveal ? { query: { reveal: "1" } } : {};
    return this.#http.request("GET", `/api/v1/blind-comparisons/${seg(comparisonId)}`, opts);
  }

  /** The next pair this caller has not voted on, or `null` when nothing is left. */
  async next(comparisonId: string): Promise<BlindPair | null> {
    const res = await this.#http.request<BlindPair | undefined>("GET", `/api/v1/blind-comparisons/${seg(comparisonId)}/next`);
    return res ?? null;
  }

  async vote(comparisonId: string, itemId: string, choice: BlindChoice, comment?: string): Promise<BlindVoteResult> {
    const json: Record<string, unknown> = { item_id: itemId, choice };
    if (comment !== undefined) json.comment = comment;
    return this.#http.request("POST", `/api/v1/blind-comparisons/${seg(comparisonId)}/votes`, { json });
  }
}
