// @vitest-environment jsdom
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { BlindComparisonDetail, BlindPair, BlindResults } from "@/lib/blind-comparison";
import { ProxyError } from "@/lib/proxy-client";
import type { ExperimentListItem } from "@/lib/types";

const push = vi.fn();
const apiGetMock = vi.fn();
const proxyMock = vi.fn();
let canWrite = true;
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof import("@/lib/api")>()),
  apiGet: (...args: unknown[]) => apiGetMock(...args),
}));
vi.mock("@/lib/proxy-client", async (orig) => ({
  ...(await orig<typeof import("@/lib/proxy-client")>()),
  proxy: (...args: unknown[]) => proxyMock(...args),
}));
vi.mock("next/navigation", () => ({
  notFound: () => {
    throw new Error("notFound");
  },
  useRouter: () => ({ push, refresh: vi.fn() }),
}));
vi.mock("@/components/auth/role-context", () => ({ useCan: () => canWrite }));

import BlindComparisonPage from "@/app/(app)/blind-comparisons/[comparisonId]/page";
import BlindVotePage from "@/app/(app)/blind-comparisons/[comparisonId]/vote/page";
import { CreateBlindComparisonForm } from "./create-form";
import { BlindVoting, SETTLE_MS } from "./voting";

// Names a voter must never see: with them on screen, an answer's style could be matched to a side.
const SECRETS = ["Secret baseline", "Secret candidate", "qwen-secret-a", "llama-secret-b", "exp-a", "exp-b", "Secret comparison"];

const pair = (n: number, over: Partial<BlindPair> = {}): BlindPair => ({
  comparison_id: "bc1",
  item_id: `item-${n}`,
  position: n - 1,
  input: { question: `Question ${n}?` },
  context: [`Context ${n}`],
  expected_output: null,
  x: `first answer ${n}`,
  y: `second answer ${n}`,
  progress: { items: 2, items_complete: n - 1, votes: n - 1, my_votes: n - 1 },
  ...over,
});

const detail = (over: Partial<BlindComparisonDetail> = {}): BlindComparisonDetail => ({
  id: "bc1",
  name: "Secret comparison",
  status: "open",
  dataset_id: "d1",
  experiment_a: "exp-a",
  variant_a: "qwen-secret-a",
  experiment_b: "exp-b",
  variant_b: "llama-secret-b",
  votes_per_item: 1,
  pair_count: 2,
  skipped: 0,
  created_by: "u1",
  created_at: "2026-12-24T08:00:00Z",
  completed_at: null,
  progress: { items: 2, items_complete: 0, votes: 0, my_votes: 0 },
  revealed: false,
  results: null,
  ...over,
});

let now = 1_000_000;
beforeEach(() => {
  canWrite = true;
  push.mockReset();
  apiGetMock.mockReset();
  proxyMock.mockReset();
  now = 1_000_000;
  vi.spyOn(Date, "now").mockImplementation(() => now);
  window.scrollTo = vi.fn() as unknown as typeof window.scrollTo;
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

/** Wait for a pair, then flush the effects: the key listener is attached in one. */
async function shown(text: string) {
  await screen.findByText(text);
  await act(async () => {});
}
const settle = () => (now += SETTLE_MS + 1);
const votes = () => proxyMock.mock.calls.filter((c) => c[0] === "POST");

/** `/next` serves `pairs` in order and then 204 (null); a vote is accepted and moves on. */
function serve(pairs: BlindPair[]) {
  let i = 0;
  proxyMock.mockImplementation(async (method: string, _path: string, body?: { item_id: string; choice: string }) => {
    if (method === "GET") return pairs[i] ?? null;
    i += 1;
    return { comparison_id: "bc1", item_id: body!.item_id, choice: body!.choice, status: i >= pairs.length ? "done" : "open", progress: { items: pairs.length, items_complete: i, votes: i, my_votes: i } };
  });
}

describe("voting screen", () => {
  it("never shows which side an answer came from: no variant, experiment, model or comparison name", async () => {
    apiGetMock.mockResolvedValue(detail());
    serve([pair(1)]);
    const page = await BlindVotePage({ params: Promise.resolve({ comparisonId: "bc1" }) });
    // The server hands only the id to the client component, so the names are not in the page payload either.
    const voting = React.Children.toArray(page.props.children).find((c) => React.isValidElement(c) && c.type === BlindVoting);
    expect((voting as React.ReactElement).props).toEqual({ comparisonId: "bc1" });
    const { container } = render(page);
    await shown("first answer 1");
    for (const secret of SECRETS) {
      expect(container.innerHTML).not.toContain(secret);
    }
    expect([...container.querySelectorAll("a")].map((a) => a.getAttribute("href")).filter((h) => h?.includes("experiments"))).toEqual([]);
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual(["Input · pair 1", "X", "Y"]);
  });

  it("keeps the side out even if the API sent it by mistake", async () => {
    serve([{ ...pair(1), x_side: "a", variant_x: "qwen-secret-a" } as BlindPair]);
    const { container } = render(<BlindVoting comparisonId="bc1" />);
    await shown("first answer 1");
    expect(container.innerHTML).not.toContain("qwen-secret-a");
    expect(container.innerHTML).not.toContain("x_side");
  });

  it.each([
    ["ArrowLeft", "x"],
    ["ArrowRight", "y"],
    ["ArrowDown", "tie"],
  ])("%s votes %s and brings the next pair", async (key, choice) => {
    serve([pair(1), pair(2)]);
    render(<BlindVoting comparisonId="bc1" />);
    await shown("first answer 1");
    settle();
    const notPrevented = fireEvent.keyDown(document.body, { key });
    expect(notPrevented).toBe(false); // ↓ must not scroll
    await screen.findByText("first answer 2");
    expect(votes()).toEqual([["POST", "blind-comparisons/bc1/votes", { item_id: "item-1", choice }]]);
    expect(screen.getByRole("status").textContent).toBe("Vote saved. Pair 2 is ready.");
    expect(screen.getByRole("progressbar").getAttribute("aria-valuetext")).toBe("1 of 2 pairs");
  });

  it("ignores a press right after a new pair, a held key and a second press while the vote is sent", async () => {
    serve([pair(1), pair(2)]);
    render(<BlindVoting comparisonId="bc1" />);
    await shown("first answer 1");
    fireEvent.keyDown(document.body, { key: "ArrowLeft" }); // too soon
    settle();
    fireEvent.keyDown(document.body, { key: "ArrowLeft", repeat: true });
    expect(votes()).toHaveLength(0);
    fireEvent.keyDown(document.body, { key: "ArrowLeft" });
    fireEvent.keyDown(document.body, { key: "ArrowLeft" });
    await screen.findByText("first answer 2");
    fireEvent.keyDown(document.body, { key: "ArrowLeft" }); // the double tap lands on the new pair
    await act(async () => {});
    expect(votes()).toHaveLength(1);
  });

  it("arrows move the caret, not the vote, while a comment is typed; the comment goes with the vote", async () => {
    serve([pair(1), pair(2)]);
    render(<BlindVoting comparisonId="bc1" />);
    await shown("first answer 1");
    settle();
    const comment = screen.getByLabelText(/^Comment/) as HTMLInputElement;
    fireEvent.change(comment, { target: { value: "  clearer  " } });
    fireEvent.keyDown(comment, { key: "ArrowLeft" });
    expect(votes()).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Y is better" }));
    await screen.findByText("first answer 2");
    expect(votes()[0][2]).toEqual({ item_id: "item-1", choice: "y", comment: "clearer" });
    expect((screen.getByLabelText(/^Comment/) as HTMLInputElement).value).toBe("");
  });

  it("leaves the arrows of controls outside the voting area alone", async () => {
    serve([pair(1)]);
    render(
      <>
        <button type="button">Project menu</button>
        <BlindVoting comparisonId="bc1" />
      </>,
    );
    await shown("first answer 1");
    settle();
    fireEvent.keyDown(screen.getByRole("button", { name: "Project menu" }), { key: "ArrowDown" });
    expect(votes()).toHaveLength(0);
  });

  it("after the last vote it links to the result", async () => {
    serve([pair(1)]);
    render(<BlindVoting comparisonId="bc1" />);
    await shown("first answer 1");
    settle();
    fireEvent.keyDown(document.body, { key: "ArrowDown" });
    await screen.findByRole("heading", { name: "Every pair has its votes" });
    expect(screen.getByRole("link", { name: "See the result" }).getAttribute("href")).toBe("/blind-comparisons/bc1");
    expect(screen.queryByText("first answer 1")).toBeNull();
  });

  it("nothing left for this voter while others still vote", async () => {
    proxyMock.mockResolvedValue(null);
    render(<BlindVoting comparisonId="bc1" />);
    await screen.findByRole("heading", { name: "No pairs left for you" });
    expect(screen.getByRole("link", { name: "See the progress" })).toBeTruthy();
  });

  it("a failed vote keeps the pair and says so; a 409 moves on", async () => {
    proxyMock
      .mockResolvedValueOnce(pair(1))
      .mockRejectedValueOnce(new ProxyError(502, "MATRIX API unreachable"))
      .mockRejectedValueOnce(new ProxyError(409, "you already voted on this item"))
      .mockResolvedValueOnce(pair(2));
    render(<BlindVoting comparisonId="bc1" />);
    await shown("first answer 1");
    settle();
    fireEvent.keyDown(document.body, { key: "ArrowLeft" });
    expect((await screen.findByRole("alert")).textContent).toContain("The vote was not saved. MATRIX API unreachable.");
    expect(screen.getByText("first answer 1")).toBeTruthy();
    fireEvent.keyDown(document.body, { key: "ArrowLeft" });
    await screen.findByText("first answer 2");
    expect(screen.getByRole("alert").textContent).toContain("not counted: you already voted on this item");
  });

  it("missing fields read as a dash, and a viewer cannot vote", async () => {
    serve([pair(1, { input: {}, context: [], expected_output: null })]);
    const { unmount } = render(<BlindVoting comparisonId="bc1" />);
    await shown("first answer 1");
    expect(within(screen.getByRole("region", { name: "Item" })).getAllByText("—")).toHaveLength(3);
    unmount();
    canWrite = false;
    proxyMock.mockClear();
    render(<BlindVoting comparisonId="bc1" />);
    expect(screen.getByText(/needs the member role/)).toBeTruthy();
    expect(proxyMock).not.toHaveBeenCalled();
  });
});

describe("comparison page", () => {
  const results: BlindResults = {
    wins_a: 1,
    wins_b: 8,
    ties: 1,
    votes: 10,
    decisive_votes: 9,
    win_rate_a: 1 / 9,
    ci95: { low: 0.0199, high: 0.435 },
    p_value: 0.039,
    by_item: [
      { item_id: "i1", position: 0, x_is: "b", votes: { a: 0, b: 1, tie: 0 }, winner: "b", comments: [{ winner: "b", comment: "cites the source" }] },
      { item_id: "i2", position: 1, x_is: "a", votes: { a: 0, b: 0, tie: 0 }, winner: null, comments: [] },
    ],
  };
  const show = async (c: BlindComparisonDetail) => {
    apiGetMock.mockImplementation(async (p: string) =>
      p === "/api/v1/experiments" ? { items: [{ id: "exp-a", name: "Secret baseline" }, { id: "exp-b", name: "Secret candidate" }] } : c,
    );
    render(await BlindComparisonPage({ params: Promise.resolve({ comparisonId: "bc1" }) }));
  };

  it("open: progress only, and no link to the experiments' outputs", async () => {
    await show(detail({ progress: { items: 2, items_complete: 1, votes: 1, my_votes: 1 } }));
    expect(screen.getByRole("link", { name: "Keep voting" }).getAttribute("href")).toBe("/blind-comparisons/bc1/vote");
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryByText(/interval/i)).toBeNull();
    expect(screen.getAllByRole("link").filter((a) => a.getAttribute("href")?.startsWith("/experiments"))).toEqual([]);
  });

  it("done: verdict, win rate with its 95% interval, p-value and each item with its side", async () => {
    await show(detail({ status: "done", revealed: true, completed_at: "2026-12-24T09:00:00Z", results }));
    expect(screen.getByText(/B was preferred/)).toBeTruthy();
    expect(screen.getByRole("img", { name: "A won 11% of the decisive votes, 95% interval 2% to 44%" })).toBeTruthy();
    expect(screen.getByText("2%–44%")).toBeTruthy();
    expect(screen.getByText("0.039")).toBeTruthy();
    const rows = within(screen.getByRole("table")).getAllByRole("row").slice(1);
    expect(within(rows[0]).getAllByRole("cell").map((c) => c.textContent)).toEqual(["1", "i1", "B", "B", "0 / 0 / 1", "A·B", "For B: cites the source"]);
    expect(within(rows[1]).getAllByRole("cell")[3].textContent).toBe("—");
    expect(screen.getByRole("link", { name: "Output of A for i1" }).getAttribute("href")).toBe("/experiments/exp-a?item=i1&variant=qwen-secret-a");
    expect(screen.queryByRole("link", { name: /vot/i })).toBeNull();
  });

  it("done with only ties: the missing numbers are dashes", async () => {
    await show(detail({ status: "done", results: { ...results, wins_a: 0, wins_b: 0, ties: 2, votes: 2, decisive_votes: 0, win_rate_a: null, ci95: null, p_value: null, by_item: [] } }));
    expect(screen.getByText(/Every vote was a tie/)).toBeTruthy();
    expect(within(screen.getByRole("region", { name: "Result" })).getAllByText("—")).toHaveLength(3);
    expect(screen.queryByRole("img")).toBeNull();
  });
});

describe("create form", () => {
  const exp = (id: string, dataset: string, variants: string[], status = "done") =>
    ({ id, name: `Run ${id}`, dataset_id: dataset, status, summary: Object.fromEntries(variants.map((v) => [v, {}])), created_at: "", finished_at: null, error: null }) as unknown as ExperimentListItem;
  const experiments = [exp("e1", "d1", ["v1", "v2"]), exp("e2", "d1", ["v3"]), exp("e3", "d2", ["v4"]), exp("e4", "d1", ["v5"], "running")];

  it("limits side B to the dataset of side A, sends both variants and opens the voting screen", async () => {
    proxyMock.mockResolvedValue({ id: "bc9" });
    render(<CreateBlindComparisonForm experiments={experiments} initialA="e1" />);
    const b = screen.getByRole("combobox", { name: "Side B" });
    expect(within(b).getAllByRole("option").map((o) => o.textContent)).toEqual(["Choose a variant…", "v2", "v3"]);
    fireEvent.change(b, { target: { value: JSON.stringify(["e2", "v3"]) } });
    fireEvent.change(screen.getByLabelText(/^Pairs/), { target: { value: "20" } });
    fireEvent.click(screen.getByRole("button", { name: "Start voting" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/blind-comparisons/bc9/vote"));
    expect(proxyMock).toHaveBeenCalledWith("POST", "blind-comparisons", {
      experiment_a: "e1",
      variant_a: "v1",
      experiment_b: "e2",
      variant_b: "v3",
      votes_per_item: 1,
      sample: 20,
    });
  });

  it("asks for both sides and shows the server's reason", async () => {
    render(<CreateBlindComparisonForm experiments={experiments} />);
    expect((screen.getByRole("combobox", { name: "Side B" }) as HTMLSelectElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Start voting" }));
    expect(screen.getByRole("alert").textContent).toBe("Pick both sides.");
    fireEvent.change(screen.getByRole("combobox", { name: "Side A" }), { target: { value: JSON.stringify(["e1", "v1"]) } });
    fireEvent.change(screen.getByRole("combobox", { name: "Side B" }), { target: { value: JSON.stringify(["e1", "v2"]) } });
    proxyMock.mockRejectedValue(new ProxyError(422, "no item has an output from both variants (errored or empty cells are left out)"));
    fireEvent.click(screen.getByRole("button", { name: "Start voting" }));
    await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("No item has an output from both variants"));
    expect(push).not.toHaveBeenCalled();
  });
});
