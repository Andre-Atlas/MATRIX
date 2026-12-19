// @vitest-environment jsdom
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { CalibrationAgreement, Dataset, JudgeCalibration } from "@/lib/types";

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
  usePathname: () => "/judge",
}));
vi.mock("@/components/auth/role-context", () => ({ useCan: () => true }));

import JudgeCalibrationPage from "@/app/(app)/judge/page";
import CalibrationPage from "@/app/(app)/judge/[calibrationId]/page";
import { AgreementCells, ComparisonJudgeLink, DraftSetBadge } from "./calibration";
import { CalibrationForm } from "./calibration-form";
import { JudgeBadge } from "./ui";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
beforeEach(() => apiGetMock.mockReset());

const agreement = (over: Partial<CalibrationAgreement>): CalibrationAgreement => ({
  labeled: 8,
  pairs: 8,
  not_evaluated: 0,
  not_evaluated_rate: 0,
  errors: 0,
  not_applicable: 0,
  spearman: 0.8,
  weighted_kappa: 0.7,
  mae: 0.1,
  mean_ms_per_case: 900,
  simulated: false,
  ...over,
});

const cal = (over: Partial<JudgeCalibration>): JudgeCalibration => ({
  id: "c1",
  name: "c1",
  status: "done",
  error: null,
  set: { dataset_id: "d1", commit_id: "v1abcdef00", tree_hash: "h", draft: true, case_count: 24 },
  metrics: ["faithfulness", "g_eval"],
  judge_requested: null,
  judge_kind: "llm",
  judge_model: "qwen2.5:1.5b",
  prompt_hash: "p",
  simulated: false,
  summary: null,
  created_by: null,
  created_at: "2026-12-19T01:00:00Z",
  started_at: null,
  finished_at: null,
  ...over,
});

function table(children: React.ReactNode) {
  return (
    <table>
      <tbody>
        <tr>{children}</tr>
      </tbody>
    </table>
  );
}

describe("AgreementCells", () => {
  it("shows — (and 'no data' to screen readers) for every missing value, never 0", () => {
    render(table(<AgreementCells a={null} td="" />));
    const cells = screen.getAllByRole("cell");
    expect(cells).toHaveLength(6);
    for (const c of cells) expect(c.textContent).toBe("—no data");
  });

  it("shows — for the null statistics of a summary with too few pairs", () => {
    render(table(<AgreementCells a={agreement({ pairs: 2, spearman: null, weighted_kappa: null, mae: null, not_evaluated_rate: null, mean_ms_per_case: null })} td="" />));
    const texts = screen.getAllByRole("cell").map((c) => c.textContent);
    expect(texts).toEqual(["—no data", "—no data", "—no data", "2/8", "—no data", "—no data"]);
    expect(screen.queryByText("0.00")).toBeNull();
  });
});

describe("badges", () => {
  it("DraftSetBadge carries its reason as text, with no aria-label", () => {
    render(<DraftSetBadge />);
    const text = screen.getByText("Draft set: labels not reviewed by a person yet");
    expect(text.className).toContain("sr-only");
    expect(text.parentElement!.getAttribute("aria-label")).toBeNull();
  });

  it("JudgeBadge says when the server did not report real or simulated", () => {
    render(<JudgeBadge provenance={{ kind: "llm", model: "qwen2.5:1.5b", simulated: null }} />);
    expect(screen.getByText("Judge: model qwen2.5:1.5b; real or simulated not reported by the server")).toBeTruthy();
    expect(screen.queryByText(/real model/)).toBeNull();
  });

  it("the comparison link keeps the badge's text, so real and simulated read differently", () => {
    render(
      <>
        <ComparisonJudgeLink calibration={{ id: "a", name: "run A" }} judge={{ kind: "llm", model: "qwen2.5:1.5b", simulated: false }} />
        <ComparisonJudgeLink calibration={{ id: "b", name: "run B" }} judge={{ kind: "heuristic", model: null, simulated: true }} />
      </>,
    );
    const [real, fake] = screen.getAllByRole("link");
    expect(real.getAttribute("aria-label")).toBeNull();
    expect(real.textContent).toContain("Judge: real model qwen2.5:1.5b");
    expect(real.textContent).toContain("open calibration run A");
    expect(fake.textContent).toContain("Simulated · heuristic judge");
    expect(fake.textContent).toContain("lexical scores for tests and demos");
    expect(fake.textContent).not.toContain("real model");
  });
});

describe("judge calibration pages", () => {
  // An LLM judge with the lexical embedder: faithfulness simulated, G-Eval real. And a heuristic run.
  const lexical = cal({
    id: "c-lex",
    name: "qwen lexical",
    simulated: true,
    summary: { faithfulness: agreement({ simulated: true, spearman: 0.9 }), g_eval: agreement({ simulated: false, spearman: 0.4 }) },
  });
  const heur = cal({
    id: "c-heur",
    name: "heuristic",
    judge_kind: "heuristic",
    judge_model: null,
    simulated: true,
    summary: { faithfulness: agreement({ simulated: true }), g_eval: agreement({ simulated: true }) },
  });

  it("labels each comparison row by its metric's own provenance", async () => {
    apiGetMock.mockImplementation(async (path: string) =>
      path === "/api/v1/datasets" ? { items: [{ id: "d1", name: "judge-calibration-starter" } as Dataset], next_cursor: null } : { items: [lexical, heur] },
    );
    render(await JudgeCalibrationPage());
    const region = screen.getByRole("region", { name: "Agreement by judge model" });
    const links = within(region).getAllByRole("link");
    expect(links).toHaveLength(4); // 2 calibrations × 2 metrics, never merged
    // No aria-label on the links: it would hide the badge's real/simulated text from screen readers.
    for (const l of links) expect(l.getAttribute("aria-label")).toBeNull();
    const rowOf = (metric: RegExp, name: string) =>
      within(region)
        .getAllByRole("row")
        .find((r) => metric.test(r.querySelector("th")!.textContent!) && r.textContent!.includes(`open calibration ${name}`))!;
    expect(rowOf(/Faithfulness/, "qwen lexical").textContent).toContain("Simulated · lexical embedder");
    expect(rowOf(/G-Eval/, "qwen lexical").textContent).toContain("Judge: real model qwen2.5:1.5b");
    expect(rowOf(/G-Eval/, "heuristic").textContent).toContain("Simulated · heuristic judge");
  });

  it("shows a per-metric judge column on the detail page", async () => {
    apiGetMock.mockResolvedValue(lexical);
    render(await CalibrationPage({ params: Promise.resolve({ calibrationId: "c-lex" }), searchParams: Promise.resolve({}) }));
    const region = screen.getByRole("region", { name: "Agreement per metric" });
    const row = (name: string) => within(region).getByRole("rowheader", { name }).closest("tr")!;
    expect(row("Faithfulness").textContent).toContain("Simulated · lexical embedder");
    expect(row("G-Eval").textContent).toContain("Judge: real model qwen2.5:1.5b");
  });

  it("answers 404 for a dot segment without calling the API", async () => {
    await expect(CalibrationPage({ params: Promise.resolve({ calibrationId: "%2E%2E" }), searchParams: Promise.resolve({}) })).rejects.toThrow("notFound");
    expect(apiGetMock).not.toHaveBeenCalled();
  });
});

describe("CalibrationForm", () => {
  const datasets = [{ id: "d1", name: "judge-calibration-starter" } as Dataset];

  function stubFetch(status: number, body: unknown) {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } }));
    vi.stubGlobal("fetch", fetchMock);
    return fetchMock;
  }

  it("sends the model name only with the local model", async () => {
    const fetchMock = stubFetch(201, { id: "c9", status: "queued" });
    render(<CalibrationForm datasets={datasets} starterId="d1" />);
    const judge = screen.getByRole("combobox", { name: /^Judge/ });
    fireEvent.change(judge, { target: { value: "ollama" } });
    fireEvent.change(screen.getByRole("textbox", { name: /^Model/ }), { target: { value: "qwen2.5:7b" } });
    fireEvent.change(judge, { target: { value: "fake" } });
    fireEvent.click(screen.getByRole("button", { name: "Calibrate" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    const body = JSON.parse((fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1].body as string);
    expect(body).toEqual({ dataset_id: "d1", judge: { provider: "fake" } });
  });

  it("names the starter set a draft only when the server says so", async () => {
    stubFetch(201, { dataset_id: "d1", commit_id: "c1", case_count: 24, draft: false, created: true });
    const { unmount } = render(<CalibrationForm datasets={datasets} starterId="d1" />);
    fireEvent.click(screen.getByRole("button", { name: "Create starter set" }));
    expect(await screen.findByText("Starter set created (24 cases).")).toBeTruthy();
    unmount();
    stubFetch(200, { dataset_id: "d1", commit_id: "c1", case_count: 24, draft: true, created: false });
    render(<CalibrationForm datasets={datasets} starterId="d1" />);
    fireEvent.click(screen.getByRole("button", { name: "Create starter set" }));
    expect(await screen.findByText("The draft starter set already exists.")).toBeTruthy();
  });

  it("shows the quota message of a 429, not raw JSON", async () => {
    stubFetch(429, { detail: { code: "calibration_quota_exceeded", message: "2 calibrations already queued or running", limit: 2 } });
    render(<CalibrationForm datasets={datasets} starterId="d1" />);
    fireEvent.click(screen.getByRole("button", { name: "Calibrate" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe("2 calibrations already queued or running");
  });
});
