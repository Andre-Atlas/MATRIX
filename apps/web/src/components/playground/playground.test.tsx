// @vitest-environment jsdom
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ModelOption, PlaygroundResult, PlaygroundRun, PlaygroundSource } from "@/lib/playground";
import { ApiError } from "@/lib/api-error";
import { ProxyError } from "@/lib/proxy-client";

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
  unstable_rethrow: () => undefined,
  useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }),
}));
vi.mock("@/components/auth/role-context", () => ({ useCan: () => canWrite }));

import PlaygroundPage from "@/app/(app)/playground/page";
import { OpenInPlayground } from "./open-link";
import { PlaygroundClient } from "./playground-client";

beforeEach(() => {
  canWrite = true;
  apiGetMock.mockReset();
  proxyMock.mockReset();
});
afterEach(cleanup);

const options: ModelOption[] = [
  { key: "matrix/support@champion", model: "matrix/support@champion", label: "matrix/support@champion", group: "registry", hint: "v3 · matrix-support:v3" },
  ...["qwen:7b", "llama:1b", "gemma:2b", "phi:3b"].map((m): ModelOption => ({ key: `local:${m}`, model: m, label: m, group: "local" })),
];
const span: PlaygroundSource = {
  kind: "span",
  traceId: "t1",
  spanId: "s1",
  name: "generate",
  model: "gpt-4o",
  messages: [{ role: "user", content: "How do I rotate a key?" }],
  partial: false,
  temperature: 0.2,
  maxTokens: null,
};
const result = (over: Partial<PlaygroundResult>): PlaygroundResult => ({
  index: 0,
  model: "qwen:7b",
  provider: "ollama",
  label: null,
  status: "ok",
  output: "Use the admin page.",
  prompt_tokens: 21,
  completion_tokens: 6,
  total_tokens: 27,
  usage_estimated: false,
  latency_ms: 1234,
  ttft_ms: 210,
  simulated: false,
  served: null,
  error: null,
  error_status: null,
  ...over,
});
const run = (results: PlaygroundResult[]): PlaygroundRun => ({
  id: "r1",
  source: { kind: "span", trace_id: "t1", span_id: "s1", prompt: null },
  messages: [],
  variables: {},
  params: {},
  results,
  created_by: null,
  created_at: "2026-12-24T14:00:00Z",
});
const metrics = (column: HTMLElement) => Object.fromEntries([...column.querySelectorAll("dt")].map((dt) => [dt.textContent, dt.nextElementSibling!.textContent]));
const check = (name: string | RegExp) => screen.getByRole("checkbox", { name }) as HTMLInputElement;

describe("playground", () => {
  it("runs the span on the picked models and shows output, tokens, latency and first token of each", async () => {
    proxyMock.mockResolvedValue(
      run([
        result({ model: "matrix/support@champion", served: { ref: "matrix/support@champion", version: 3, model: "matrix-support:v3" } }),
        result({ index: 1, model: "qwen:7b", status: "error", output: "", prompt_tokens: 0, completion_tokens: 0, latency_ms: 12, ttft_ms: null, error: "model not found" }),
      ]),
    );
    render(<PlaygroundClient source={span} options={options} />);
    expect(check(/@champion/).checked).toBe(true);
    expect(check("qwen:7b").checked).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Run" }));
    const champion = await screen.findByRole("region", { name: "Answer of matrix/support@champion" });
    expect(proxyMock).toHaveBeenCalledWith("POST", "playground/runs", {
      span: { trace_id: "t1", span_id: "s1" },
      models: [{ model: "matrix/support@champion" }, { model: "qwen:7b" }],
      temperature: 0.2,
      timeout_seconds: 140,
    });
    expect(within(champion).getByText("Use the admin page.")).toBeTruthy();
    expect(within(champion).getByText("v3 · matrix-support:v3")).toBeTruthy();
    expect(metrics(champion)).toEqual({ Latency: "1.23 s", "First token": "210 ms", "Tokens in": "21", "Tokens out": "6" });
    const failed = screen.getByRole("region", { name: "Answer of qwen:7b" });
    expect(metrics(failed)).toEqual({ Latency: "12 ms", "First token": "—", "Tokens in": "—", "Tokens out": "—" });
    expect(within(failed).getByText("model not found")).toBeTruthy();
    expect(within(failed).queryByRole("button")).toBeNull();
    expect(screen.getByRole("status").textContent).toBe("1 of 2 models answered.");
  });

  it("shows who it waits for and takes no second run meanwhile", async () => {
    let finish!: (r: PlaygroundRun) => void;
    proxyMock.mockReturnValue(new Promise((r) => (finish = r)));
    render(<PlaygroundClient source={span} options={options} />);
    fireEvent.click(screen.getByRole("button", { name: "Run" }));
    expect(await screen.findAllByText("Waiting for the answer…")).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: "Running…" }));
    expect(proxyMock).toHaveBeenCalledTimes(1);
    finish(run([result({})]));
    await screen.findByRole("region", { name: "Answer of qwen:7b" });
    expect(screen.queryByText("Waiting for the answer…")).toBeNull();
  });

  it("stops at four models and lets a typed one in below that", () => {
    render(<PlaygroundClient source={span} options={options} />);
    fireEvent.click(check("llama:1b"));
    fireEvent.change(screen.getByLabelText("Other local model"), { target: { value: "mistral:7b" } });
    fireEvent.keyDown(screen.getByLabelText("Other local model"), { key: "Enter" });
    expect(check("mistral:7b").checked).toBe(true);
    expect(check("gemma:2b").disabled).toBe(true);
    expect(screen.getByText("Models · 4 of 4")).toBeTruthy();
    fireEvent.click(check("llama:1b"));
    expect(check("gemma:2b").disabled).toBe(false);
  });

  it("edited messages go with the run", async () => {
    proxyMock.mockResolvedValue(run([result({})]));
    render(<PlaygroundClient source={span} options={options} />);
    fireEvent.change(screen.getByLabelText("Message 1"), { target: { value: "And an expired one?" } });
    fireEvent.click(screen.getByRole("button", { name: "Run" }));
    await waitFor(() => expect(proxyMock).toHaveBeenCalled());
    expect(proxyMock.mock.calls[0][2]).toMatchObject({ span: { span_id: "s1" }, messages: [{ role: "user", content: "And an expired one?" }] });
  });

  it("a prompt version: variables, what the models receive, and the version in the request", async () => {
    proxyMock.mockResolvedValue(run([result({})]));
    const prompt: PlaygroundSource = { kind: "prompt", name: "rag", version: 2, type: "chat", template: [{ role: "user", content: "Q: {{ question }}" }], temperature: null, maxTokens: 256 };
    render(<PlaygroundClient source={prompt} options={options} />);
    fireEvent.change(screen.getByLabelText("question"), { target: { value: "Why?" } });
    expect(screen.getByText("Q: Why?")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Run" }));
    await waitFor(() => expect(proxyMock).toHaveBeenCalled());
    expect(proxyMock.mock.calls[0][2]).toMatchObject({ prompt: { name: "rag", version: 2 }, variables: { question: "Why?" }, max_tokens: 256, temperature: 0.7 });
  });

  it("shows the server's refusal", async () => {
    proxyMock.mockRejectedValue(new ProxyError(422, "models[0]: 'gpt-4o' is not a local model.", undefined, "model_not_local"));
    render(<PlaygroundClient source={span} options={options} />);
    fireEvent.click(screen.getByRole("button", { name: "Run" }));
    expect((await screen.findByRole("alert")).textContent).toContain("is not a local model");
  });

  it("saves an answer as a case of a dataset", async () => {
    proxyMock.mockImplementation(async (method: string, path: string) => {
      if (path === "playground/runs") return run([result({})]);
      if (path === "datasets") return { items: [{ id: "d1", name: "golden", item_count: 3 }] };
      return { id: "item" };
    });
    render(<PlaygroundClient source={span} options={options} />);
    fireEvent.click(screen.getByRole("button", { name: "Run" }));
    fireEvent.click(await screen.findByRole("button", { name: "Save as case with the answer of qwen:7b" }));
    expect((screen.getByLabelText(/^Expected answer/) as HTMLTextAreaElement).value).toBe("Use the admin page.");
    await screen.findByRole("option", { name: "golden (3)" });
    fireEvent.click(screen.getByRole("button", { name: "Save case" }));
    await screen.findByText("Saved to golden.");
    expect(proxyMock).toHaveBeenLastCalledWith("POST", "playground/runs/r1/cases", { dataset_id: "d1", result_index: 0 });
    expect(screen.getByRole("link", { name: "View dataset" }).getAttribute("href")).toBe("/datasets/d1");
  });

  it("a viewer cannot run, and gets no link from the inspector", () => {
    canWrite = false;
    render(<PlaygroundClient source={span} options={options} />);
    expect(screen.getByText(/needs the member role/)).toBeTruthy();
    const s = { trace_id: "t", span_id: "s", kind: "LLM" as const, input: "x", input_messages: [] };
    const { container, rerender } = render(<OpenInPlayground span={s} />);
    expect(container.innerHTML).toBe("");
    canWrite = true;
    rerender(<OpenInPlayground span={{ ...s }} />);
    expect(within(container).getByRole("link").getAttribute("href")).toBe("/playground?trace=t&span=s");
  });
});

describe("playground page", () => {
  const api = (over: Record<string, unknown> = {}) =>
    apiGetMock.mockImplementation(async (path: string, params?: { ref?: string }) => {
      if (path in over) {
        if (over[path] instanceof Error) throw over[path];
        return over[path];
      }
      if (path === "/api/v1/gateway/providers") return { providers: [{ name: "ollama", models: ["qwen:7b"] }, { name: "openai", models: ["gpt-4o"] }] };
      if (path === "/api/v1/mlops/models") return { items: [{ name: "support", aliases: { challenger: 2, champion: 3 } }] };
      if (path === "/api/v1/serving/resolve") {
        if (params?.ref === "support@champion") return { model_name: "support", version: 3, model: "matrix-support:v3" };
        throw new ApiError(409, '{"detail":"not served"}');
      }
      throw new ApiError(404, "{}");
    });
  const open = async (sp: Record<string, string>) => render(await PlaygroundPage({ searchParams: Promise.resolve(sp) }));

  it("offers the served champion and the local models, not an unserved alias or a paid model", async () => {
    api();
    await open({});
    expect(screen.getAllByRole("checkbox").map((c) => c.closest("label")!.textContent)).toEqual(["matrix/support@championv3 · matrix-support:v3", "qwen:7b"]);
  });

  it("without the registry or the gateway it still opens, and says so", async () => {
    api({ "/api/v1/mlops/models": new ApiError(500, "{}"), "/api/v1/gateway/providers": new ApiError(500, "{}") });
    await open({});
    expect(screen.getByRole("note").textContent).toMatch(/Could not/);
    expect(screen.getByLabelText("Other local model")).toBeTruthy();
  });

  it("an unknown span or prompt version is a 404", async () => {
    api({ "/api/v1/traces/t1": { trace: {}, spans: [] }, "/api/v1/prompts/rag/versions": { items: [{ version: 1 }] } });
    await expect(open({ trace: "t1", span: "nope" })).rejects.toThrow("notFound");
    await expect(open({ prompt: "rag", version: "9" })).rejects.toThrow("notFound");
    await expect(open({ prompt: "gone" })).rejects.toThrow("notFound");
  });
});
