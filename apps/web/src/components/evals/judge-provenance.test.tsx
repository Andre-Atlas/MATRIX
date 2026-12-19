// @vitest-environment jsdom
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import type { DatasetDetail, ExperimentDetail, ExperimentListItem, MetricScore, OnlineEval } from "@/lib/types";

const apiGetMock = vi.fn();
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof import("@/lib/api")>()),
  apiGet: (...args: unknown[]) => apiGetMock(...args),
}));
vi.mock("next/navigation", () => ({
  notFound: () => {
    throw new Error("notFound");
  },
  useRouter: () => ({ refresh: vi.fn(), replace: vi.fn(), push: vi.fn() }),
  usePathname: () => "/",
}));
vi.mock("@/components/auth/role-context", () => ({ useCan: () => false }));

import ExperimentsPage from "@/app/(app)/experiments/page";
import ExperimentPage from "@/app/(app)/experiments/[experimentId]/page";
import { MetricChip, JudgeBadge, SimulatedScoresMark } from "@/components/evals/ui";
import { MODEL_PROVIDERS } from "@/lib/types";
import { OnlineEvalsSection, OnlineNotEvaluated } from "@/components/annotations/online-evals-section";

afterEach(() => {
  cleanup();
});
beforeEach(() => {
  apiGetMock.mockReset();
});

const LLM = { judge_kind: "llm", judge_model: "qwen2.5:1.5b", simulated: false } as const;
const HEUR = { judge_kind: "heuristic", judge_model: null, simulated: true } as const;

const meta = (extra: object) => ({ cells_total: 2, cells_failed: 0, partial: false, judge: "llm", not_evaluated: 1, ...extra });
const score = (over: Partial<MetricScore>): MetricScore => ({ value: 1, passed: true, reason: "ok", ...LLM, ...over });

function listItem(id: string, over: Partial<ExperimentListItem>): ExperimentListItem {
  return { id, name: id, dataset_id: "ds1", status: "done", created_at: "2026-12-18T10:00:00Z", finished_at: "2026-12-18T10:05:00Z", summary: null, error: null, ...over };
}

describe("experiments list", () => {
  it("names the real judge model, labels heuristic runs as simulated and counts not-evaluated cells", async () => {
    apiGetMock.mockImplementation(async (path: string) => {
      if (path.includes("/datasets")) return { items: [{ id: "ds1", name: "golden" }] };
      return {
        items: [
          listItem("real", { ...LLM, summary: { _meta: meta({ judge_kind: "llm", judge_model: "qwen2.5:1.5b", simulated: false }) } as never }),
          listItem("fake", { ...HEUR, summary: { _meta: meta({ judge: "heuristic", not_evaluated: 0 }) } as never }),
          listItem("queued", { status: "queued", judge_kind: null, judge_model: null, simulated: null, finished_at: null }),
        ],
      };
    });
    render(await ExperimentsPage());
    expect(screen.getByTitle("Judge: real model qwen2.5:1.5b").textContent).toContain("qwen2.5:1.5b");
    expect(screen.getByTitle(/^Simulated · heuristic judge/).textContent).toContain("heuristic judge");
    expect(screen.getAllByLabelText("1 not evaluated")).toHaveLength(1);
    // The queued experiment has no judge yet: no badge on its row.
    const row = screen.getByText("queued", { selector: "a" }).closest("tr")!;
    expect(within(row).queryByTitle(/judge/i)).toBeNull();
  });
});

describe("experiment detail", () => {
  const faithful = score({ value: 0.5, passed: false, reason: "1/2 statements supported by context; 1 unsupported", details: { statements: [
    { statement: "Compare TTFT first.", supported: true, reason: "" },
    { statement: "The deploy disabled caching.", supported: false, reason: "No context mentions caching." },
  ] } });
  const missed = score({ value: null, passed: null, reason: "not evaluated: judge time budget exceeded", not_evaluated: true, details: { not_evaluated: true, statements: [] } });

  function detail(): ExperimentDetail {
    return {
      experiment: {
        id: "e1", name: "judged", dataset_id: "ds1", baseline_experiment_id: "base", status: "done",
        variants: [{ label: "A", prompt: { template: "{{question}}", type: "text" }, model: { provider: "openai", name: "gpt-4o-mini" } }],
        metrics: [{ type: "faithfulness" }, { type: "latency", params: { max_ms: 5000 } }],
        error: null, summary: { A: {}, _meta: meta({ ...LLM }) } as never, ...LLM,
        created_at: "2026-12-18T10:00:00Z", started_at: "2026-12-18T10:00:01Z", finished_at: "2026-12-18T10:05:00Z",
      },
      results: [
        { item_id: "i1", variant: "A", output: "answer", latency_ms: 10, cost_usd: 0, input_tokens: 1, output_tokens: 1, error: null, scores: { faithfulness: faithful, latency: { value: 1, passed: true, reason: "ok" } } },
        { item_id: "i2", variant: "A", output: "answer 2", latency_ms: 10, cost_usd: 0, input_tokens: 1, output_tokens: 1, error: null, scores: { faithfulness: missed, latency: { value: 1, passed: true, reason: "ok" } } },
      ],
      summary: { A: {}, _meta: meta({ ...LLM }) } as never,
      regressions: [{ item_id: "i2", variant: "A", metric: "faithfulness", baseline: 0.9, current: null, errored: false, not_evaluated: true }],
      regressions_incomparable: [{ item_id: "i1", variant: "A", metric: "faithfulness" }],
    };
  }
  const dataset: DatasetDetail = {
    dataset: { id: "ds1", name: "golden" } as never,
    items: [
      { id: "i1", input: { question: "q1" }, expected_output: null, context: ["c"] },
      { id: "i2", input: { question: "q2" }, expected_output: null, context: ["c"] },
    ] as never,
  };
  const wire = () =>
    apiGetMock.mockImplementation(async (path: string) => {
      if (path.startsWith("/api/v1/experiments/")) return detail();
      if (path.startsWith("/api/v1/datasets/")) return dataset;
      return { items: [listItem("base", { name: "baseline run", ...HEUR })] };
    });

  it("shows the judge model, the not-evaluated count and what is not comparable", async () => {
    wire();
    render(await ExperimentPage({ params: Promise.resolve({ experimentId: "e1" }), searchParams: Promise.resolve({}) }));
    const header = screen.getByRole("heading", { name: "judged" }).closest("header")!;
    expect(within(header).getByTitle("Judge: real model qwen2.5:1.5b")).toBeTruthy();
    expect(within(header).getByLabelText("1 not evaluated")).toBeTruthy();
    expect(within(header).getByText("Not comparable").nextElementSibling!.textContent).toBe("1");
    const note = screen.getByRole("region", { name: "Cells not comparable with the baseline" });
    expect(note.textContent).toMatch(/1 cell is not comparable/);
    expect(within(note).getByTitle(/^Simulated · heuristic judge/)).toBeTruthy(); // baseline
    expect(note.textContent).toMatch(/not .no regression./);
    // The matrix flags the cell itself.
    expect(screen.getAllByText("not comparable").length).toBeGreaterThan(0);
  });

  it("shows — for a summary cell with no mean and nothing not evaluated, never n/a (Z1 do ciclo 5)", async () => {
    apiGetMock.mockImplementation(async (path: string) => {
      if (path.startsWith("/api/v1/experiments/")) {
        const d = detail();
        // A metric no result scored: no mean and no not-evaluated cell.
        d.experiment.metrics = [...d.experiment.metrics, { type: "contains", params: { value: "x" } } as never];
        return d;
      }
      if (path.startsWith("/api/v1/datasets/")) return dataset;
      return { items: [] };
    });
    render(await ExperimentPage({ params: Promise.resolve({ experimentId: "e1" }), searchParams: Promise.resolve({}) }));
    const summary = within(screen.getByRole("region", { name: "Summary" })).getByRole("table");
    expect(within(summary).getAllByText("no mean").length).toBeGreaterThan(0);
    expect(summary.textContent).not.toContain("n/a");
  });

  it("never renders a not-evaluated cell as 0 or as passed", async () => {
    wire();
    render(await ExperimentPage({ params: Promise.resolve({ experimentId: "e1" }), searchParams: Promise.resolve({}) }));
    const summary = screen.getByRole("region", { name: "Summary" });
    // The mean of faithfulness comes from the one scored cell (0.50), not from a 0 for the missed one.
    const table = within(within(summary).getByRole("table"));
    expect(table.getByText("0.50")).toBeTruthy();
    expect(table.getByText(/1 not evaluated/)).toBeTruthy();
    // The regression that has no current value says so.
    expect(screen.getAllByText("faithfulness 0.90 → not evaluated").length).toBeGreaterThan(0);
    expect(screen.queryByText(/→ 0\.00/)).toBeNull();
    expect(screen.queryByText(/→ n\/a/)).toBeNull();
  });

  it("opens the RAG triad panel with the sentence-level decomposition and per-metric judge", async () => {
    wire();
    render(await ExperimentPage({ params: Promise.resolve({ experimentId: "e1" }), searchParams: Promise.resolve({ item: "i1", variant: "A" }) }));
    const panel = screen.getByRole("complementary", { name: "Cell detail" });
    const triad = within(panel).getByRole("region", { name: "RAG triad" });
    expect(within(triad).getByTitle("Judge: real model qwen2.5:1.5b")).toBeTruthy();
    expect(triad.textContent).toContain("1 of 2 supported by the context");
    expect(within(triad).getByText(/Unsupported:/).closest("li")!.textContent).toContain("No context mentions caching.");
    expect(within(triad).getByText(/^Supported:/).closest("li")!.textContent).toContain("Compare TTFT first.");
    expect(within(panel).getByRole("heading", { name: "Other metrics" })).toBeTruthy();
  });

  it("explains a not-evaluated faithfulness cell instead of listing empty statements", async () => {
    wire();
    render(await ExperimentPage({ params: Promise.resolve({ experimentId: "e1" }), searchParams: Promise.resolve({ item: "i2", variant: "A" }) }));
    const triad = within(screen.getByRole("complementary", { name: "Cell detail" })).getByRole("region", { name: "RAG triad" });
    expect(triad.textContent).toContain("The judge could not score this cell");
    expect(triad.textContent).not.toContain("No statements extracted");
    expect(triad.textContent).not.toMatch(/\bpass\b/);
  });
});

describe("MetricChip and JudgeBadge", () => {
  it("reads 'not evaluated' with a text label, not 0.00 or n/a", () => {
    render(<MetricChip name="faithfulness" score={score({ value: null, passed: null, not_evaluated: true })} />);
    expect(screen.getByText("not evaluated")).toBeTruthy();
    expect(screen.queryByText("0.00")).toBeNull();
  });
  it("renders nothing without provenance", () => {
    const { container } = render(<JudgeBadge provenance={null} />);
    expect(container.innerHTML).toBe("");
  });
  it("says so when the model name was not recorded", () => {
    render(<JudgeBadge provenance={{ kind: "llm", model: null, simulated: false }} />);
    expect(screen.getByTitle("Judge: real model (name not recorded)")).toBeTruthy();
  });
});

describe("online evals", () => {
  const ev = (over: Partial<OnlineEval>): OnlineEval => ({
    id: "oe1", name: "Faithfulness sample", metric: "faithfulness", params: {}, sampling_rate: 0.1, filter: {},
    model: { provider: "openai", name: "qwen2.5:1.5b" }, enabled: true, created_at: "2026-12-18T10:00:00Z", ...over,
  });
  it("shows scored, not-evaluated count and rate, and who judged", () => {
    render(
      <OnlineEvalsSection
        evals={[
          ev({ stats: { scored: 38, scored_simulated: 0, not_evaluated: 4, not_evaluated_rate: 4 / 42 } }),
          ev({ id: "oe2", name: "Offline", stats: { scored: 5, scored_simulated: 5, not_evaluated: 0, not_evaluated_rate: 0 } }),
          ev({ id: "oe3", name: "Fresh", stats: { scored: 0, scored_simulated: 0, not_evaluated: 0, not_evaluated_rate: null } }),
          ev({ id: "oe4", name: "Old server" }),
        ]}
      />,
    );
    const rows = screen.getAllByRole("row");
    const byName = (n: string) => rows.find((r) => r.textContent!.includes(n))!;
    const first = byName("Faithfulness sample");
    expect(within(first).getByLabelText("4 not evaluated")).toBeTruthy();
    expect(first.textContent).toContain("9.5% of attempts");
    expect(within(first).getByTitle("Judge: real model qwen2.5:1.5b")).toBeTruthy();
    expect(within(byName("Offline")).getByTitle("5 simulated (scored by the heuristic judge, not a model)")).toBeTruthy();
    expect(byName("Fresh").textContent).toContain("no spans scored yet");
    expect(byName("Old server").textContent).not.toContain("not evaluated");
  });
});

describe("review fixes (E3 findings)", () => {
  const detailFor = (cellScore: MetricScore): ExperimentDetail => ({
    experiment: {
      id: "e2", name: "h", dataset_id: "ds1", baseline_experiment_id: null, status: "done",
      variants: [{ label: "A", prompt: { template: "{{question}}", type: "text" }, model: { provider: "openai", name: "gpt-4o-mini" } }],
      metrics: [{ type: "faithfulness" }], error: null, summary: { A: {}, _meta: meta({ ...HEUR }) } as never, ...HEUR,
      created_at: "2026-12-18T10:00:00Z", started_at: "2026-12-18T10:00:01Z", finished_at: "2026-12-18T10:05:00Z",
    },
    results: [{ item_id: "i1", variant: "A", output: "a", latency_ms: 1, cost_usd: 0, input_tokens: 1, output_tokens: 1, error: null, scores: { faithfulness: cellScore } }],
    summary: { A: {}, _meta: meta({ ...HEUR }) } as never,
    regressions: [],
  });
  const ds: DatasetDetail = { dataset: { id: "ds1", name: "golden" } as never, items: [{ id: "i1", input: { question: "q" }, expected_output: null, context: ["c"] }] as never };
  const wireDetail = (d: ExperimentDetail) =>
    apiGetMock.mockImplementation(async (path: string) => (path.startsWith("/api/v1/experiments/") ? d : ds));
  const stmts = { statements: [{ statement: "Compare TTFT first.", supported: true, reason: "" }] };

  it("E3-spec-4: the sentence breakdown is shown for a real judge only, not for the heuristic one", async () => {
    wireDetail(detailFor({ value: 1, passed: true, reason: "ok", ...HEUR, details: stmts }));
    render(await ExperimentPage({ params: Promise.resolve({ experimentId: "e2" }), searchParams: Promise.resolve({ item: "i1", variant: "A" }) }));
    expect(screen.queryByText(/Sentence by sentence/)).toBeNull();
    cleanup();
    wireDetail(detailFor({ value: 1, passed: true, reason: "ok", ...LLM, details: stmts }));
    render(await ExperimentPage({ params: Promise.resolve({ experimentId: "e2" }), searchParams: Promise.resolve({ item: "i1", variant: "A" }) }));
    expect(screen.getByText(/Sentence by sentence/)).toBeTruthy();
  });

  it("E3-a11y-1: a pass or fail chip says its verdict and judge in text, not only by colour or title", () => {
    const { container } = render(
      <>
        <MetricChip name="faithfulness" score={score({ value: 0.4, passed: false })} />
        <MetricChip name="relevancy" score={score({ value: 0.9, passed: true, ...HEUR })} />
      </>,
    );
    const hidden = [...container.querySelectorAll(".sr-only")].map((e) => e.textContent);
    expect(hidden.some((t) => /fail/.test(t!) && /qwen2\.5:1\.5b/.test(t!))).toBe(true);
    expect(hidden.some((t) => /pass/.test(t!) && /simulated/i.test(t!))).toBe(true);
  });

  it("E3-a11y-2: a missing stat is announced as 'no data', not a bare dash", () => {
    const { container } = render(<OnlineNotEvaluated stats={undefined} />);
    expect(container.querySelector(".sr-only")!.textContent).toBe("no data");
    expect(container.querySelector(".text-zinc-600")).toBeNull();
  });

  it("Z1 do ciclo 5: the not-evaluated alert's message is real text, not only a title", () => {
    const alert = { id: "a1", rule_id: null, online_eval_id: "oe1", trace_id: null, message: "42% of spans not evaluated in the last hour", created_at: "2026-12-19T01:00:00Z" };
    render(<OnlineNotEvaluated stats={{ scored: 10, scored_simulated: 0, not_evaluated: 7, not_evaluated_rate: 0.42 }} alert={alert} />);
    const link = screen.getByRole("link", { name: /Alert: too many not evaluated/ });
    const sr = link.querySelector(".sr-only")!;
    expect(sr.textContent).toContain("42% of spans not evaluated in the last hour");
  });

  it("E3-design-1 and E3-react-2: an online eval without a model does not call 'server default' a model name", () => {
    render(
      <OnlineEvalsSection
        evals={[{ id: "oe9", name: "NoModel", metric: "faithfulness", params: {}, sampling_rate: 0.1, filter: {}, model: null, enabled: true, created_at: "2026-12-18T10:00:00Z", stats: { scored: 3, scored_simulated: 0, not_evaluated: 0, not_evaluated_rate: 0 } }]}
      />,
    );
    const row = screen.getAllByRole("row").find((r) => r.textContent!.includes("NoModel"))!;
    expect(within(row).getByTitle("Judge: real model (name not recorded)")).toBeTruthy();
    expect(within(row).queryByTitle(/server default/)).toBeNull();
    expect(row.textContent).not.toContain("Model judge · server default");
  });

  it("E3-spec-2: the local ollama judge can be picked", () => {
    expect(MODEL_PROVIDERS).toContain("ollama");
  });

  it("E3-spec-3: simulated trace scores carry a Simulated marker", () => {
    const { container, rerender } = render(<SimulatedScoresMark names={["faithfulness"]} />);
    expect(screen.getByTitle(/Simulated.*faithfulness/)).toBeTruthy();
    rerender(<SimulatedScoresMark names={undefined} />);
    expect(container.innerHTML).toBe("");
  });
});

describe("provenance per variant × metric on the experiment page (K0: Z1-M9, Z1-L16)", () => {
  const real = score({ value: 0.6, passed: false });
  const lexical = score({ value: 0.95, passed: true });
  function detail(): ExperimentDetail {
    // B's cell looks real, but the server's summary says its mean is simulated: the LLM judged with the
    // lexical embedder (answer_relevancy needs the embedder, ADR-018 §3).
    const summary = {
      A: { answer_relevancy: { mean: 0.6, pass_rate: 0, ...LLM } },
      B: { answer_relevancy: { mean: 0.95, pass_rate: 1, ...LLM, simulated: true } },
      _meta: meta({ ...LLM, not_evaluated: 0 }),
    } as never;
    return {
      experiment: {
        id: "e2", name: "mixed", dataset_id: "ds1", baseline_experiment_id: null, status: "done",
        variants: [
          { label: "A", prompt: { template: "{{question}}", type: "text" }, model: { provider: "openai", name: "gpt-4o-mini" } },
          { label: "B", prompt: { template: "{{question}}", type: "text" }, model: { provider: "openai", name: "gpt-4o" } },
        ],
        metrics: [{ type: "answer_relevancy" }],
        error: null, summary, ...LLM,
        created_at: "2026-12-18T10:00:00Z", started_at: "2026-12-18T10:00:01Z", finished_at: "2026-12-18T10:05:00Z",
      },
      results: [
        { item_id: "i1", variant: "A", output: "a", latency_ms: 10, cost_usd: 0, input_tokens: 1, output_tokens: 1, error: null, scores: { answer_relevancy: real } },
        { item_id: "i1", variant: "B", output: "b", latency_ms: 10, cost_usd: 0, input_tokens: 1, output_tokens: 1, error: null, scores: { answer_relevancy: lexical } },
      ],
      summary,
      regressions: [],
    };
  }

  it("shows a badge per combination and does not rank a simulated mean against a real one", async () => {
    apiGetMock.mockImplementation(async (path: string) => {
      if (path.startsWith("/api/v1/experiments/")) return detail();
      return { dataset: { id: "ds1", name: "golden" }, items: [{ id: "i1", input: { question: "q1" }, expected_output: null, context: [] }] };
    });
    render(await ExperimentPage({ params: Promise.resolve({ experimentId: "e2" }), searchParams: Promise.resolve({}) }));
    const summary = screen.getByRole("region", { name: "Summary" });
    const table = within(summary).getByRole("table");
    expect(within(table).getByText("judge differs per variant")).toBeTruthy();
    expect(within(table).getByText("real and simulated means: not ranked")).toBeTruthy();
    expect(table.textContent).not.toContain("(best)");
    const rows = within(table).getAllByRole("row");
    const rowB = rows.find((r) => r.textContent!.includes("gpt-4o") && !r.textContent!.includes("gpt-4o-mini"))!;
    const badge = within(rowB).getByTitle(/^Simulated · lexical embedder/);
    expect(badge.textContent).toContain("model qwen2.5:1.5b judged with the lexical embedder (simulated)");
    expect(badge.textContent).not.toContain("heuristic judge");
    const rowA = rows.find((r) => r.textContent!.includes("gpt-4o-mini"))!;
    expect(within(rowA).getByTitle("Judge: real model qwen2.5:1.5b")).toBeTruthy();
    // The chart names the unranked column too.
    expect(within(summary).getByText(/not ranked \(real and simulated\): answer_relevancy/)).toBeTruthy();
  });

  it("JudgeBadge says an LLM judged with the lexical embedder, not the heuristic judge", () => {
    render(<JudgeBadge provenance={{ kind: "llm", model: "qwen2.5:1.5b", simulated: true }} />);
    const badge = screen.getByTitle(/^Simulated · lexical embedder/);
    expect(badge.querySelector(".sr-only")!.textContent).toContain("model qwen2.5:1.5b judged with the lexical embedder (simulated)");
    expect(badge.textContent).not.toMatch(/heuristic/);
  });

  it("puts the real judge's full name in text, not only in a label (Z1-M10)", () => {
    render(<JudgeBadge provenance={{ kind: "llm", model: "qwen2.5:1.5b", simulated: false }} />);
    const badge = screen.getByTitle("Judge: real model qwen2.5:1.5b");
    expect(badge.getAttribute("aria-label")).toBeNull();
    expect(badge.querySelector(".sr-only")!.textContent).toBe("Judge: real model qwen2.5:1.5b");
  });
});

describe("judgeTextTitle (Z1 do ciclo 5)", () => {
  it("marks the judge's justification as model output and skips it when absent", async () => {
    const { judgeTextTitle } = await import("./ui");
    expect(judgeTextTitle({ value: 0.8, passed: true, reason: "score 4/5", details: { judge_text: "fluent" } })).toBe(
      " · judge's text (model output): fluent",
    );
    expect(judgeTextTitle({ value: 0.8, passed: true, reason: "score 4/5" })).toBe("");
  });
});
