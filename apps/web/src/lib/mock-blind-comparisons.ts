// In-memory blind comparisons for MATRIX_MOCK=1 (W1, ciclo 10). Mirrors
// server/src/matrix_server/api/blind_comparisons.py closely enough for the UI: the side of X stays in this store
// and leaves it only in the results of a finished comparison.
import { ApiError } from "./api-error";
import {
  MAX_COMMENT_CHARS,
  MAX_PAIRS,
  MAX_VOTES_PER_ITEM,
  type BlindComparison,
  type BlindComparisonDetail,
  type BlindItemResult,
  type BlindPair,
  type BlindProgress,
  type BlindResults,
  type VoteChoice,
  type VoteResponse,
  type Winner,
} from "./blind-comparison";
import { NO_CONTENT } from "./mock-auth";
import { evalGet, MOCK_BASELINE_ID, MOCK_EXPERIMENT_ID } from "./mock-evals";
import type { DatasetDetail, ExperimentDetail } from "./types";

type Pair = {
  item_id: string;
  x_side: "a" | "b";
  output_a: string;
  output_b: string;
  input: Record<string, unknown>;
  context: string[];
  expected_output: string | null;
};
type Vote = { item_id: string; evaluator: string; choice: VoteChoice; comment: string | null };
type Rec = { c: BlindComparison; pairs: Pair[]; votes: Vote[] };
type Store = { recs: Rec[]; seq: number };

const ME = "user:mock";
const BASE = "/api/v1/blind-comparisons";

function bad(detail: string, status = 422): never {
  throw new ApiError(status, JSON.stringify({ detail }));
}

function experiment(id: string, side: "a" | "b"): ExperimentDetail {
  let detail: ExperimentDetail;
  try {
    detail = evalGet(`/api/v1/experiments/${id}`) as ExperimentDetail;
  } catch {
    return bad(`experiment_${side} not found`, 404);
  }
  if (detail.experiment.status !== "done") bad(`experiment_${side} is not finished (status ${detail.experiment.status})`);
  return detail;
}

function outputs(detail: ExperimentDetail, variant: string): Map<string, string> {
  return new Map(
    detail.results.filter((r) => r.variant === variant && !r.error && r.output?.trim()).map((r) => [r.item_id, r.output as string]),
  );
}

function shuffle<T>(items: T[], rnd: () => number): T[] {
  const out = [...items];
  for (let i = out.length - 1; i > 0; i--) {
    const j = Math.floor(rnd() * (i + 1));
    [out[i], out[j]] = [out[j], out[i]];
  }
  return out;
}

/** Small deterministic generator for the seeded comparisons (screenshots stay the same between runs). */
function seeded(seed: number): () => number {
  let s = seed;
  return () => {
    s = (Math.imul(s, 1664525) + 1013904223) >>> 0;
    return s / 4294967296;
  };
}

function create(s: Store, body: Record<string, unknown>, rnd: () => number, over: Partial<BlindComparison> = {}): Rec {
  const { experiment_a: idA, experiment_b: idB } = body;
  if (typeof idA !== "string" || typeof idB !== "string") bad("experiment_a and experiment_b are required");
  const a = experiment(idA as string, "a");
  const b = experiment(idB as string, "b");
  if (a.experiment.dataset_id !== b.experiment.dataset_id) bad("experiment_a and experiment_b must run on the same dataset");
  const pick = (d: ExperimentDetail, v: unknown, side: string) => {
    const labels = d.experiment.variants.map((x) => x.label);
    if (v === undefined || v === null) return labels.length === 1 ? labels[0] : bad(`experiment_${side} has ${labels.length} variants: name one in variant_${side}`);
    return labels.includes(v as string) ? (v as string) : bad(`variant_${side} is not a variant of experiment_${side}`);
  };
  const variantA = pick(a, body.variant_a, "a");
  const variantB = pick(b, body.variant_b, "b");
  if (idA === idB && variantA === variantB) bad("compare two different variants: A and B are the same");
  const votesPerItem = Number(body.votes_per_item ?? 1);
  if (!Number.isInteger(votesPerItem) || votesPerItem < 1 || votesPerItem > MAX_VOTES_PER_ITEM) bad(`votes_per_item: 1 to ${MAX_VOTES_PER_ITEM}`);
  const sample = body.sample === undefined ? null : Number(body.sample);
  if (sample !== null && (!Number.isInteger(sample) || sample < 1 || sample > MAX_PAIRS)) bad(`sample: 1 to ${MAX_PAIRS}`);

  const outA = outputs(a, variantA);
  const outB = outputs(b, variantB);
  const dataset = evalGet(`/api/v1/datasets/${a.experiment.dataset_id}`) as DatasetDetail;
  const common = dataset.items.filter((i) => outA.has(i.id) && outB.has(i.id));
  if (common.length === 0) bad("no item has an output from both variants (errored or empty cells are left out)");
  const chosen = shuffle(common, rnd).slice(0, sample ?? undefined);
  s.seq += 1;
  const rec: Rec = {
    c: {
      id: `bc_${s.seq}`,
      name: typeof body.name === "string" && body.name ? body.name : `${a.experiment.name} [${variantA}] vs ${b.experiment.name} [${variantB}]`.slice(0, 200),
      status: "open",
      dataset_id: a.experiment.dataset_id,
      experiment_a: a.experiment.id,
      variant_a: variantA,
      experiment_b: b.experiment.id,
      variant_b: variantB,
      votes_per_item: votesPerItem,
      pair_count: chosen.length,
      skipped: new Set([...outA.keys(), ...outB.keys()]).size - common.length,
      created_by: "demo",
      created_at: new Date().toISOString(),
      completed_at: null,
      ...over,
    },
    pairs: chosen.map((i) => ({
      item_id: i.id,
      x_side: rnd() < 0.5 ? "a" : "b",
      output_a: outA.get(i.id)!,
      output_b: outB.get(i.id)!,
      input: i.input,
      context: i.context,
      expected_output: i.expected_output,
    })),
    votes: [],
  };
  s.recs.unshift(rec);
  return rec;
}

const winnerOf = (choice: VoteChoice, xSide: "a" | "b"): Winner =>
  choice === "tie" ? "tie" : choice === "x" ? xSide : xSide === "a" ? "b" : "a";

const choiceFor = (winner: Winner, xSide: "a" | "b"): VoteChoice => (winner === "tie" ? "tie" : winner === xSide ? "x" : "y");

/** Wilson 95% interval and two-sided exact sign test over the decisive votes, as `evals/pairwise.py`. */
export function summarizeVotes(winners: Winner[]): Omit<BlindResults, "by_item"> {
  const wins_a = winners.filter((w) => w === "a").length;
  const wins_b = winners.filter((w) => w === "b").length;
  const n = wins_a + wins_b;
  const base = { wins_a, wins_b, ties: winners.length - n, votes: winners.length, decisive_votes: n };
  if (n === 0) return { ...base, win_rate_a: null, ci95: null, p_value: null };
  const p = wins_a / n;
  const z = 1.959963984540054;
  const d = 1 + (z * z) / n;
  const mid = (p + (z * z) / (2 * n)) / d;
  const half = (z * Math.sqrt((p * (1 - p)) / n + (z * z) / (4 * n * n))) / d;
  let tail = 0;
  let comb = 1;
  for (let k = 0; k <= Math.min(wins_a, wins_b); k++) {
    tail += comb / 2 ** n;
    comb = (comb * (n - k)) / (k + 1);
  }
  return { ...base, win_rate_a: p, ci95: { low: Math.max(0, mid - half), high: Math.min(1, mid + half) }, p_value: Math.min(1, 2 * tail) };
}

function results(rec: Rec): BlindResults {
  const all: Winner[] = [];
  const by_item: BlindItemResult[] = rec.pairs.map((p, position) => {
    const mine = rec.votes.filter((v) => v.item_id === p.item_id).map((v) => ({ won: winnerOf(v.choice, p.x_side), comment: v.comment }));
    const votes = { a: 0, b: 0, tie: 0 };
    for (const v of mine) votes[v.won] += 1;
    all.push(...mine.map((v) => v.won));
    return {
      item_id: p.item_id,
      position,
      x_is: p.x_side,
      votes,
      winner: mine.length === 0 ? null : votes.a > votes.b ? "a" : votes.b > votes.a ? "b" : "tie",
      comments: mine.flatMap((v) => (v.comment ? [{ winner: v.won, comment: v.comment }] : [])),
    };
  });
  return { ...summarizeVotes(all), by_item };
}

const votesOn = (rec: Rec, itemId: string) => rec.votes.filter((v) => v.item_id === itemId).length;

function progress(rec: Rec): BlindProgress {
  return {
    items: rec.pairs.length,
    items_complete: rec.pairs.filter((p) => votesOn(rec, p.item_id) >= rec.c.votes_per_item).length,
    votes: rec.votes.length,
    my_votes: rec.votes.filter((v) => v.evaluator === ME).length,
  };
}

function finishIfFull(rec: Rec, at = new Date().toISOString()) {
  const p = progress(rec);
  if (rec.c.status === "open" && p.items_complete >= p.items) Object.assign(rec.c, { status: "done", completed_at: at });
}

function seedStore(): Store {
  const s: Store = { recs: [], seq: 0 };
  const hour = 3_600_000;
  const at = (h: number) => new Date(Date.now() - h * hour).toISOString();
  const v = { a: "v1 · gpt-4o-mini", b: "v2 · gpt-4o-mini" };
  const done = create(
    s,
    { name: "Prompt v1 or v2, blind", experiment_a: MOCK_BASELINE_ID, variant_a: v.a, experiment_b: MOCK_EXPERIMENT_ID, variant_b: v.b },
    seeded(7),
    { id: "bc_done", created_at: at(20) },
  );
  const won: Winner[] = ["b", "b", "a", "b", "tie", "b"];
  done.votes = done.pairs.map((p, i) => ({
    item_id: p.item_id,
    evaluator: ME,
    choice: choiceFor(won[i % won.length], p.x_side),
    comment: i === 0 ? "The other answer invents a limit that is not in the context." : null,
  }));
  finishIfFull(done, at(19));
  const open = create(
    s,
    { name: "Two models on prompt v2", experiment_a: MOCK_EXPERIMENT_ID, variant_a: v.b, experiment_b: MOCK_EXPERIMENT_ID, variant_b: "v2 · claude-haiku-4.5" },
    seeded(21),
    { id: "bc_open", created_at: at(2) },
  );
  open.votes = open.pairs.slice(0, 2).map((p) => ({ item_id: p.item_id, evaluator: ME, choice: "x", comment: null }));
  return s;
}

function store(): Store {
  const g = globalThis as unknown as { __matrixBlindStore?: Store };
  g.__matrixBlindStore ??= seedStore();
  return g.__matrixBlindStore;
}

export function resetMockBlindComparisons() {
  (globalThis as unknown as { __matrixBlindStore?: Store }).__matrixBlindStore = undefined;
}

function find(id: string): Rec {
  return store().recs.find((r) => r.c.id === id) ?? bad("blind comparison not found", 404);
}

export function blindGet(p: string): unknown {
  if (p === BASE) return { items: store().recs.map((r) => ({ ...r.c })) };
  const m = /^\/api\/v1\/blind-comparisons\/([^/]+)(\/next)?$/.exec(p);
  if (!m) return undefined;
  const rec = find(m[1]);
  if (!m[2]) {
    const done = rec.c.status === "done";
    return { ...rec.c, progress: progress(rec), revealed: done, results: done ? results(rec) : null } satisfies BlindComparisonDetail;
  }
  const position = rec.pairs.findIndex(
    (x) => votesOn(rec, x.item_id) < rec.c.votes_per_item && !rec.votes.some((v) => v.item_id === x.item_id && v.evaluator === ME),
  );
  if (rec.c.status !== "open" || position < 0) return NO_CONTENT;
  const pair = rec.pairs[position];
  const [x, y] = pair.x_side === "a" ? [pair.output_a, pair.output_b] : [pair.output_b, pair.output_a];
  return {
    comparison_id: rec.c.id,
    item_id: pair.item_id,
    position,
    input: pair.input,
    context: pair.context,
    expected_output: pair.expected_output,
    x,
    y,
    progress: progress(rec),
  } satisfies BlindPair;
}

export function blindSend(method: string, p: string, body: unknown): unknown {
  if (method !== "POST") return undefined;
  const b = (body && typeof body === "object" ? body : {}) as Record<string, unknown>;
  if (p === BASE) {
    const rec = create(store(), b, Math.random);
    return { ...rec.c, progress: progress(rec) };
  }
  const m = /^\/api\/v1\/blind-comparisons\/([^/]+)\/votes$/.exec(p);
  if (!m) return undefined;
  const rec = find(m[1]);
  if (rec.c.status !== "open") bad("the comparison is done: no more votes", 409);
  const { item_id: itemId, choice, comment } = b;
  if (choice !== "x" && choice !== "y" && choice !== "tie") bad("choice: must be x, y or tie");
  if (typeof comment === "string" && comment.length > MAX_COMMENT_CHARS) bad(`comment: at most ${MAX_COMMENT_CHARS} characters`);
  if (!rec.pairs.some((x) => x.item_id === itemId)) bad("item not in this comparison", 404);
  if (rec.votes.some((v) => v.item_id === itemId && v.evaluator === ME)) bad("you already voted on this item", 409);
  rec.votes.push({ item_id: itemId as string, evaluator: ME, choice: choice as VoteChoice, comment: typeof comment === "string" && comment.trim() ? comment.trim() : null });
  finishIfFull(rec);
  return { comparison_id: rec.c.id, item_id: itemId as string, choice: choice as VoteChoice, status: rec.c.status, progress: progress(rec) } satisfies VoteResponse;
}

