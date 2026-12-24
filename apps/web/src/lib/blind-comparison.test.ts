import { afterEach, describe, expect, it } from "vitest";
import {
  choiceForKey,
  completeShare,
  formatPValue,
  inputText,
  opponentsOf,
  sideOptions,
  verdict,
  type BlindComparison,
  type BlindComparisonDetail,
  type BlindPair,
  type VoteResponse,
} from "./blind-comparison";
import { mockFetch, NO_CONTENT } from "./mock-api";
import { blindGet, blindSend, resetMockBlindComparisons, summarizeVotes } from "./mock-blind-comparisons";
import type { ExperimentListItem } from "./types";

const exp = (over: Partial<ExperimentListItem>): ExperimentListItem => ({
  id: "e1",
  name: "Exp 1",
  dataset_id: "d1",
  status: "done",
  created_at: "2026-12-20T00:00:00Z",
  finished_at: "2026-12-20T00:01:00Z",
  summary: { v1: {}, v2: {}, _meta: { cells_total: 2 } } as unknown as ExperimentListItem["summary"],
  error: null,
  ...over,
});

describe("sides of a comparison", () => {
  it("offers the variants of finished experiments only, without the summary's _meta", () => {
    const options = sideOptions([exp({}), exp({ id: "e2", status: "running" }), exp({ id: "e3", summary: null })]);
    expect(options.map((o) => [o.experimentId, o.variant])).toEqual([["e1", "v1"], ["e1", "v2"]]);
  });

  it("compares with another variant on the same dataset, the same experiment included", () => {
    const options = sideOptions([exp({}), exp({ id: "e2", dataset_id: "d2" }), exp({ id: "e3" })]);
    expect(opponentsOf(options[0], options).map((o) => `${o.experimentId}/${o.variant}`)).toEqual(["e1/v2", "e3/v1", "e3/v2"]);
    expect(opponentsOf(undefined, options)).toEqual([]);
  });
});

describe("arrow keys", () => {
  const key = (k: string, over = {}) => ({ key: k, repeat: false, altKey: false, ctrlKey: false, metaKey: false, shiftKey: false, ...over });
  it("← votes X, → votes Y, ↓ votes a tie, and nothing else votes", () => {
    expect(["ArrowLeft", "ArrowRight", "ArrowDown", "ArrowUp", "Enter", "x"].map((k) => choiceForKey(key(k)))).toEqual(["x", "y", "tie", null, null, null]);
  });
  it("ignores a held key and browser shortcuts such as Alt+←", () => {
    expect(choiceForKey(key("ArrowLeft", { repeat: true }))).toBeNull();
    for (const mod of ["altKey", "ctrlKey", "metaKey", "shiftKey"]) expect(choiceForKey(key("ArrowLeft", { [mod]: true }))).toBeNull();
  });
});

describe("texts", () => {
  it("input: the only text field as it is, more fields as lines, nothing as a dash", () => {
    expect(inputText({ question: "Why?" })).toBe("Why?");
    expect(inputText({ question: "Why?", n: 2 })).toBe("question: Why?\nn: 2");
    expect(inputText({})).toBe("—");
    expect(inputText(null)).toBe("—");
  });

  it("verdict: the sign test decides, the interval alone is a lean, ties say so", () => {
    const text = (w: Parameters<typeof summarizeVotes>[0]) => verdict(summarizeVotes(w));
    expect(text(Array(10).fill("a"))).toMatchObject({ winner: "a" });
    expect(text([...Array(12).fill("b"), "a"])).toMatchObject({ winner: "b" });
    expect(text(["a", "a", "a", "a"])).toEqual({ winner: null, text: expect.stringContaining("lean to A") });
    expect(text(["a", "b", "a"])).toEqual({ winner: null, text: expect.stringContaining("includes 50%") });
    expect(text(["tie", "tie"]).text).toContain("Every vote was a tie");
    expect(text([]).text).toBe("No votes.");
  });

  it("p-value and progress", () => {
    expect([formatPValue(null), formatPValue(0.0004), formatPValue(0.21875)]).toEqual([null, "< 0.001", "0.219"]);
    expect(completeShare({ items: 0, items_complete: 0, votes: 0, my_votes: 0 })).toBe(0);
    expect(completeShare({ items: 4, items_complete: 1, votes: 1, my_votes: 1 })).toBe(0.25);
  });
});

describe("mock comparisons", () => {
  afterEach(() => resetMockBlindComparisons());
  const get = <T,>(p: string) => blindGet(`/api/v1/blind-comparisons${p}`) as T;

  it("statistics match known values (Wilson, exact sign test)", () => {
    const s = summarizeVotes(["a", "a", "a", "a", "a", "a", "a", "a", "b", "b", "tie"]); // 8 of 10
    expect(s).toMatchObject({ wins_a: 8, wins_b: 2, ties: 1, votes: 11, decisive_votes: 10, win_rate_a: 0.8 });
    expect(s.ci95!.low).toBeCloseTo(0.4902, 3);
    expect(s.ci95!.high).toBeCloseTo(0.9433, 3);
    expect(s.p_value).toBeCloseTo(0.109375, 6);
  });

  it("votes to the end: no side before it is done, the result after", () => {
    const { items } = get<{ items: BlindComparison[] }>("");
    const open = items.find((c) => c.status === "open")!;
    expect(get<BlindComparisonDetail>(`/${open.id}`)).toMatchObject({ results: null, revealed: false });
    let guard = 0;
    for (;;) {
      const pair = blindGet(`/api/v1/blind-comparisons/${open.id}/next`);
      if (pair === NO_CONTENT || guard++ > 50) break;
      const { item_id, ...rest } = pair as BlindPair;
      expect(Object.keys(rest).sort()).toEqual(["comparison_id", "context", "expected_output", "input", "position", "progress", "x", "y"]);
      const out = blindSend("POST", `/api/v1/blind-comparisons/${open.id}/votes`, { item_id, choice: "x" }) as VoteResponse;
      expect(Object.keys(out).sort()).toEqual(["choice", "comparison_id", "item_id", "progress", "status"]);
    }
    const done = get<BlindComparisonDetail>(`/${open.id}`);
    expect(done.status).toBe("done");
    expect(done.results!.by_item).toHaveLength(open.pair_count);
    expect(done.results!.votes).toBe(open.pair_count);
  });

  it("answers 204 over HTTP when no pair is left, and 409 to a second vote", async () => {
    const res = await mockFetch("GET", "/api/v1/blind-comparisons/bc_done/next", {}, null);
    expect(res.status).toBe(204);
    const pair = get<BlindPair>("/bc_open/next");
    const body = JSON.stringify({ item_id: pair.item_id, choice: "tie" });
    expect((await mockFetch("POST", "/api/v1/blind-comparisons/bc_open/votes", {}, body)).status).toBe(201);
    expect((await mockFetch("POST", "/api/v1/blind-comparisons/bc_open/votes", {}, body)).status).toBe(409);
  });
});
