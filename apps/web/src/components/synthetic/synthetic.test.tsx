// @vitest-environment jsdom
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { ApiError } from "@/lib/api-error";
import { resetMockSynthetic, syntheticGet } from "@/lib/mock-synthetic";
import { ProxyError } from "@/lib/proxy-client";
import type { SyntheticJob } from "@/lib/synthetic";

const apiGetMock = vi.fn();
const proxyMock = vi.fn();
const push = vi.fn();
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

import SyntheticJobPage from "@/app/(app)/datasets/synthetic/[jobId]/page";
import { CreateSyntheticForm } from "./create-form";

beforeEach(() => {
  canWrite = true;
  apiGetMock.mockReset();
  proxyMock.mockReset();
  push.mockReset();
  resetMockSynthetic();
});
afterEach(cleanup);

const dryRun = (over: object = {}) => ({
  dry_run: true,
  estimate: { chunks: 4, attempts_max: 20, calls_expected: 21, calls_max: 41, seconds_expected: 52.5, seconds_max: 102.5, assumed_requests_per_second: 0.4, chunks_truncated: false },
  params: { num_samples: 10, evolutions: ["simple"], seed: 77, chunk_chars: 1500, max_chunks: 100 },
  generator: { provider: "ollama", name: "qwen2.5:7b" },
  simulated: false,
  ...over,
});
const paste = (text: string) => fireEvent.change(screen.getByLabelText("Text"), { target: { value: text } });
const estimate = () => fireEvent.click(screen.getByRole("button", { name: "Estimate calls" }));

describe("create form", () => {
  it("shows the calls and the time first, then starts with the seed that was estimated", async () => {
    proxyMock.mockResolvedValueOnce(dryRun()).mockResolvedValueOnce({ id: "s1" });
    render(<CreateSyntheticForm datasets={[]} />);
    expect(screen.queryByRole("button", { name: "Start generation" })).toBeNull();
    paste("A policy.");
    estimate();
    const box = await screen.findByRole("region", { name: "Estimate" });
    expect(proxyMock.mock.calls[0][2]).toMatchObject({ dry_run: true, source: { type: "texts", texts: ["A policy."] } });
    expect(box.textContent).toMatch(/Model calls expected21/);
    expect(box.textContent).toMatch(/Time expected53 s/);
    fireEvent.click(within(box).getByRole("button", { name: "Start generation" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/datasets/synthetic/s1"));
    expect(proxyMock.mock.calls[1][2]).toMatchObject({ seed: 77 });
    expect(proxyMock.mock.calls[1][2]).not.toHaveProperty("dry_run");
  });

  it("a change in the form takes the start button away until a new estimate", async () => {
    proxyMock.mockResolvedValue(dryRun());
    render(<CreateSyntheticForm datasets={[]} />);
    paste("A policy.");
    estimate();
    await screen.findByRole("button", { name: "Start generation" });
    fireEvent.change(screen.getByLabelText("Pairs"), { target: { value: "50" } });
    expect(screen.queryByRole("button", { name: "Start generation" })).toBeNull();
  });

  it("simulated generator: labeled, and no time is made up", async () => {
    proxyMock.mockResolvedValue(dryRun({ simulated: true, generator: { provider: "fake", name: null } }));
    render(<CreateSyntheticForm datasets={[]} />);
    paste("A policy.");
    estimate();
    const box = await screen.findByRole("region", { name: "Estimate" });
    expect(within(box).getByText("Simulated")).toBeTruthy();
    expect(box.textContent).toMatch(/Time expected—/);
  });

  it("says what is missing without calling the API, and shows the API's refusal", async () => {
    render(<CreateSyntheticForm datasets={[]} />);
    estimate();
    expect(screen.getByRole("alert").textContent).toMatch(/Paste the text/);
    expect(proxyMock).not.toHaveBeenCalled();
    proxyMock.mockRejectedValue(new ProxyError(422, "generator not usable: model not approved"));
    paste("A policy.");
    estimate();
    await waitFor(() => expect(screen.getByRole("alert").textContent).toMatch(/not approved/));
  });

  it("is hidden from a viewer", () => {
    canWrite = false;
    render(<CreateSyntheticForm datasets={[]} />);
    expect(screen.queryByRole("form")).toBeNull();
  });
});

describe("job page", () => {
  const open = async (id: string) => {
    apiGetMock.mockImplementation(async (path: string) => (path.startsWith("/api/v1/synthetic") ? syntheticGet(path) : { items: [{ id: "ds_rag_golden", name: "rag-golden" }] }));
    render(await SyntheticJobPage({ params: Promise.resolve({ jobId: id }) }));
  };

  it("finished: kept, discards of the critique by reason, and the dataset", async () => {
    await open("syn_refunds");
    expect(screen.getByRole("region", { name: "Progress" }).textContent).toContain("10 / 10");
    const reasons = screen.getByRole("region", { name: "Discarded by reason" });
    expect(within(reasons).getByText(/does not support the answer/).closest("li")!.textContent).toMatch(/2$/);
    expect(screen.getByText("Who approves a refund above the limit?")).toBeTruthy();
    expect(screen.getByRole("link", { name: /Open dataset rag-golden/ }).getAttribute("href")).toBe("/datasets/ds_rag_golden");
  });

  it("running: numbers the server has not counted read —, never 0", async () => {
    await open("syn_running");
    const progress = screen.getByRole("region", { name: "Progress" });
    expect(progress.textContent).toContain("— / 10");
    expect(progress.textContent).toMatch(/Discarded—/);
    expect(progress.textContent).toContain("only when the job ends");
  });

  it("failed: the reason; unknown: not found", async () => {
    await open("syn_failed");
    expect(screen.getByRole("alert").textContent).toContain("connection refused");
    apiGetMock.mockRejectedValue(new ApiError(404, "{}"));
    await expect(SyntheticJobPage({ params: Promise.resolve({ jobId: "nope" }) })).rejects.toThrow("notFound");
  });

  it("a job stopped by the time limit says so", async () => {
    const job = syntheticGet("/api/v1/synthetic/jobs/syn_refunds") as SyntheticJob;
    job.summary = { ...job.summary!, stopped: "deadline", kept: 4 };
    await open("syn_refunds");
    expect(document.body.textContent).toContain("kept 4 of the 10 pairs");
  });
});
