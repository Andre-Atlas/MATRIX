// @vitest-environment jsdom
// L1 (Ciclo 9, AND-115): the leaderboard tab and the version's evaluation panel against the mock API.
import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { RegisteredModelDetail } from "@/lib/types";

const proxyMock = vi.fn();
vi.mock("@/lib/proxy-client", async (orig) => ({
  ...(await orig<typeof import("@/lib/proxy-client")>()),
  proxy: (...args: unknown[]) => proxyMock(...args),
}));

import { mockGet, mockSend } from "@/lib/mock-api";
import { ProxyError } from "@/lib/proxy-client";
import { LeaderboardTab } from "./leaderboard-tab";
import { VersionEvaluationPanel } from "./version-evaluation-panel";

/** The proxy, served by the in-memory mock API (`/api/proxy/<path>` → `/api/v1/<path>`). */
async function viaMock(method: string, path: string, body?: unknown) {
  const [p, q] = path.split("?");
  const params = Object.fromEntries(new URLSearchParams(q ?? ""));
  try {
    return method === "GET" ? await mockGet(`/api/v1/${p}`, params) : await mockSend(method, `/api/v1/${p}`, body);
  } catch (e) {
    const err = e as { status?: number; message?: string };
    throw new ProxyError(err.status ?? 500, err.message ?? "error");
  }
}

async function loraModel(): Promise<RegisteredModelDetail> {
  return mockGet<RegisteredModelDetail>("/api/v1/mlops/models/model-lora-01");
}

afterEach(() => {
  cleanup();
  proxyMock.mockReset();
});

describe("LeaderboardTab", () => {
  it("compares the base model with @champion per task, shows the fixture badge and '—' for a missing number", async () => {
    proxyMock.mockImplementation(viaMock);
    render(<LeaderboardTab model={await loraModel()} />);
    const table = await screen.findByRole("table", { name: /Benchmark results of support-copilot-lora/ });
    // base first, then v1..v3; the delta compares v3 (@champion) with the base model
    expect(within(table).getByRole("columnheader", { name: /Δ v3 − Base/ })).toBeTruthy();
    const gsm = within(table).getByRole("row", { name: /GSM8K/ });
    expect(gsm.textContent).toContain("0.417");
    expect(gsm.textContent).toContain("0.583");
    expect(gsm.textContent).toContain("+0.166");
    expect(within(gsm).getByText("fixture própria, não comparável")).toBeTruthy();
    const mmlu = within(table).getByRole("row", { name: /MMLU-Pro/ });
    expect(mmlu.textContent).toContain("\u22120.083");
    // the base model never ran BBH: its cell and the delta read "—"
    const bbh = within(table).getByRole("row", { name: /BBH/ });
    const cells = within(bbh).getAllByRole("cell");
    expect(cells[1].textContent).toBe("—"); // base
    expect(cells[cells.length - 1].textContent).toBe("—"); // delta
    // the [demo] run of v3 (gsm8k 0.99) never shows
    expect(table.textContent).not.toContain("0.990");
    // v1 has no real run: every cell reads "—"
    expect(cells[2].textContent).toBe("—");
    expect(screen.getByRole("link", { name: "Lineage of v3" }).getAttribute("href")).toContain(
      encodeURIComponent("model_version:mv-lora-v3"),
    );
  });

  it("switches the pair and shows every metric on request", async () => {
    proxyMock.mockImplementation(viaMock);
    render(<LeaderboardTab model={await loraModel()} />);
    await screen.findByRole("table");
    fireEvent.change(screen.getByLabelText("Baseline"), { target: { value: "v2" } });
    expect(screen.getByRole("columnheader", { name: /Δ v3 − v2/ })).toBeTruthy();
    expect(screen.getByRole("row", { name: /BBH/ }).textContent).toContain("+0.084");
    expect(screen.queryByText("inst_level_strict_acc")).toBeNull();
    fireEvent.click(screen.getByLabelText("Show every metric"));
    expect(screen.getByText("inst_level_strict_acc")).toBeTruthy();
  });

  it("explains an empty board and a failed load", async () => {
    proxyMock.mockImplementation(async (method: string, path: string) =>
      path.startsWith("benchmarks/runs") ? { runs: [] } : viaMock(method, path),
    );
    render(<LeaderboardTab model={await loraModel()} />);
    expect(await screen.findByText("No real benchmark results yet")).toBeTruthy();
    cleanup();
    proxyMock.mockImplementation(async () => {
      throw new ProxyError(503, "busy");
    });
    render(<LeaderboardTab model={await loraModel()} />);
    expect((await screen.findByRole("alert")).textContent).toContain("busy");
  });
});

describe("VersionEvaluationPanel", () => {
  it("shows how the version is served, its latest real result and the judge", async () => {
    proxyMock.mockImplementation(viaMock);
    const model = await loraModel();
    const v3 = model.versions.find((v) => v.version === 3)!;
    render(<VersionEvaluationPanel model={model} version={v3} onClose={() => {}} />);
    expect(screen.getByText("matrix-support-copilot-lora:v3")).toBeTruthy();
    expect(screen.getByText("3f1c9a7be2d0")).toBeTruthy();
    const table = await screen.findByRole("table", { name: /Benchmark of v3/ });
    expect(within(table).getByRole("row", { name: /IFEval/ }).textContent).toContain("0.667");
    expect(table.textContent).not.toContain("0.990");
    await waitFor(() => expect(screen.getByText("qwen2.5:1.5b (local LLM judge)")).toBeTruthy());
    expect(screen.getByRole("link", { name: "Open the experiment" }).getAttribute("href")).toBe("/experiments/exp_real_judge");
  });

  it("queues the evaluation with the chosen tasks and limit", async () => {
    proxyMock.mockImplementation(viaMock);
    const model = await loraModel();
    const v2 = model.versions.find((v) => v.version === 2)!;
    render(<VersionEvaluationPanel model={model} version={v2} onClose={() => {}} />);
    await screen.findByRole("table", { name: /Benchmark of v2/ });
    fireEvent.click(screen.getByLabelText("BBH"));
    fireEvent.change(screen.getByLabelText(/Samples per task/), { target: { value: "500" } });
    expect(screen.getByText(/whole number from 1 to 100/)).toBeTruthy();
    expect((screen.getByRole("button", { name: "Run evaluation" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(/Samples per task/), { target: { value: "8" } });
    fireEvent.click(screen.getByRole("button", { name: "Run evaluation" }));
    expect(await screen.findByText(/Evaluation queued against/)).toBeTruthy();
    const post = proxyMock.mock.calls.find(([m]) => m === "POST")!;
    expect(post[1]).toBe("models/model-lora-01/versions/2/evaluate");
    expect(post[2]).toEqual({ tasks: ["gsm8k", "ifeval", "mmlu_pro"], limit: 8 });
  });

  it("does not offer an evaluation for a version that is not served", async () => {
    proxyMock.mockImplementation(viaMock);
    const model = await loraModel();
    const v1 = model.versions.find((v) => v.version === 1)!;
    render(<VersionEvaluationPanel model={model} version={v1} onClose={() => {}} />);
    expect(screen.getByText(/Not served/)).toBeTruthy();
    expect((screen.getByRole("button", { name: "Run evaluation" }) as HTMLButtonElement).disabled).toBe(true);
    expect(await screen.findByText("No real benchmark result for this version yet.")).toBeTruthy();
    // the server refuses it too (409), and nothing is simulated
    await expect(viaMock("POST", "models/model-lora-01/versions/1/evaluate", {})).rejects.toMatchObject({ status: 409 });
  });
});
