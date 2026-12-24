import { afterEach, describe, expect, it } from "vitest";
import { mockFetch } from "./mock-api";
import { MOCK_DOWN_MODEL, resetMockPlayground } from "./mock-playground";
import {
  buildCaseRequest,
  buildRunRequest,
  canReplay,
  defaultSelection,
  gatewayOptions,
  registryOption,
  sourceFromPrompt,
  sourceFromSpan,
  spanMessages,
  tokenText,
  type ModelOption,
  type PlaygroundResult,
  type PlaygroundRun,
  type PlaygroundSource,
} from "./playground";
import type { GatewayProviderStatus, PromptVersion, Span } from "./types";

const span = (over: Partial<Span> = {}): Span =>
  ({
    trace_id: "t1",
    span_id: "s1",
    name: "generate",
    kind: "LLM",
    model: "qwen2.5:7b",
    input: null,
    input_messages: [{ role: "system", content: "Be brief." }, { role: "user", content: "Hi" }],
    invocation_parameters: { temperature: 0.2, max_tokens: 64 },
    ...over,
  }) as Span;

const local: ModelOption = { key: "local:a", model: "a", label: "a", group: "local" };
const sim: ModelOption = { key: "mock:m", model: "m", provider: "mock", label: "m", group: "simulated" };
const champion = registryOption({ model_name: "support", alias: "champion", version: 3, model: "matrix-support:v3" });

describe("span as a source", () => {
  it("reads the messages as the server does: input_messages, a JSON input, or the text", () => {
    expect(spanMessages(span()).map((m) => m.role)).toEqual(["system", "user"]);
    expect(spanMessages(span({ input_messages: [], input: '{"messages":[{"role":"user","content":"q"},{"role":"x"}]}' }))).toEqual([{ role: "user", content: "q" }]);
    expect(spanMessages(span({ input_messages: [], input: "plain" }))).toEqual([{ role: "user", content: "plain" }]);
    expect(spanMessages(span({ input_messages: [], input: null }))).toEqual([]);
  });

  it("only offers spans with something to replay", () => {
    expect(canReplay(span())).toBe(true);
    expect(canReplay(span({ input_messages: [], input: "x" }))).toBe(true);
    expect(canReplay(span({ input_messages: [], input: "x", kind: "TOOL" }))).toBe(false);
    expect(canReplay(span({ input_messages: [] }))).toBe(false);
  });

  it("keeps the span's parameters and says when something is not replayed", () => {
    expect(sourceFromSpan(span())).toMatchObject({ temperature: 0.2, maxTokens: 64, partial: false });
    const withTools = sourceFromSpan(span({ input_messages: [{ role: "assistant", content: "", tool_calls: [{ name: "f", arguments: "{}" }] }], invocation_parameters: {} }));
    expect(withTools).toMatchObject({ temperature: null, maxTokens: null, partial: true });
  });
});

describe("model options", () => {
  it("offers local chat models and simulated providers, never a paid provider or an embedding model", () => {
    const providers = [
      { name: "openai", models: ["gpt-4o"], simulated: false },
      { name: "ollama", models: ["qwen2.5:7b", "all-minilm", "nomic-embed-text"], simulated: false },
      { name: "mock", models: ["mock-fast"], simulated: true },
    ] as unknown as GatewayProviderStatus[];
    expect(gatewayOptions(providers).map((o) => [o.group, o.model, o.provider])).toEqual([["local", "qwen2.5:7b", undefined], ["simulated", "mock-fast", "mock"]]);
  });

  it("starts with the champion and a local model, or the span's own model when it runs here", () => {
    expect(defaultSelection([champion, local, sim])).toEqual([champion.key, local.key]);
    expect(defaultSelection([sim])).toEqual([sim.key]);
    expect(defaultSelection([champion, local], "a")).toEqual([local.key, champion.key]);
    expect(defaultSelection([])).toEqual([]);
  });
});

describe("run request", () => {
  const source = sourceFromSpan(span()) as Extract<PlaygroundSource, { kind: "span" }>;
  const form = { messages: source.messages, variables: {}, models: [local], temperature: "0.2", maxTokens: "" };

  it("a span as it came goes by reference; an edited one sends its messages and stays linked", () => {
    expect(buildRunRequest(source, form).body).toEqual({ span: { trace_id: "t1", span_id: "s1" }, models: [{ model: "a" }], temperature: 0.2, timeout_seconds: 280 });
    const messages = [{ role: "user" as const, content: "Edited" }];
    expect(buildRunRequest(source, { ...form, messages }).body).toMatchObject({ span: { trace_id: "t1", span_id: "s1" }, messages });
  });

  it("a prompt goes by version with its variables", () => {
    const prompt = sourceFromPrompt({ name: "rag/answer", version: 2, type: "text", template: "{{ q }}", config: { temperature: 0 } } as unknown as PromptVersion);
    expect(prompt).toMatchObject({ temperature: 0, maxTokens: null });
    const { body } = buildRunRequest(prompt, { ...form, variables: { q: "Why?" }, models: [local, sim], maxTokens: "128" });
    expect(body).toEqual({
      prompt: { name: "rag/answer", version: 2 },
      variables: { q: "Why?" },
      models: [{ model: "a" }, { model: "m", provider: "mock" }],
      temperature: 0.2,
      max_tokens: 128,
      timeout_seconds: 140,
    });
  });

  it("splits the time so four models still fit in one request of the web server", () => {
    const four = [local, sim, champion, { ...local, key: "b", model: "b" }];
    expect(buildRunRequest(source, { ...form, models: four }).body!.timeout_seconds * 4).toBeLessThan(300);
  });

  it.each([
    [{ models: [] }, "at least one model"],
    [{ temperature: "3" }, "Temperature"],
    [{ maxTokens: "0" }, "Max tokens"],
    [{ maxTokens: "1.5" }, "Max tokens"],
    [{ messages: [{ role: "user" as const, content: "  " }] }, "at least one message"],
  ])("refuses %j before calling", (over, text) => {
    const out = buildRunRequest(source, { ...form, ...over });
    expect(out.body).toBeNull();
    expect(out.error).toContain(text);
  });
});

describe("results", () => {
  const result = (over: Partial<PlaygroundResult>): PlaygroundResult =>
    ({ index: 0, model: "a", status: "ok", output: "Hi", prompt_tokens: 1200, completion_tokens: 0, usage_estimated: false, ...over }) as PlaygroundResult;

  it("tokens: a dash when there is no answer or no count, a mark when estimated", () => {
    expect(tokenText(result({}), "prompt_tokens")).toBe("1,200");
    expect(tokenText(result({}), "completion_tokens")).toBe("0");
    expect(tokenText(result({ usage_estimated: true }), "prompt_tokens")).toBe("≈ 1,200");
    expect(tokenText(result({ status: "error", prompt_tokens: 0 }), "prompt_tokens")).toBe("—");
    expect(tokenText(result({ prompt_tokens: null }), "prompt_tokens")).toBe("—");
  });

  it("a case keeps the model's answer by index, and an edited one as text", () => {
    const run = { id: "r", results: [result({}), result({ index: 1, status: "error", output: "" })] } as PlaygroundRun;
    expect(buildCaseRequest("d", run, 0, "Hi")).toEqual({ dataset_id: "d", result_index: 0 });
    expect(buildCaseRequest("d", run, 0, "Hello")).toEqual({ dataset_id: "d", expected_output: "Hello" });
    expect(buildCaseRequest("d", run, 0, " ")).toEqual({ dataset_id: "d" });
    expect(buildCaseRequest("d", run, 1, "")).toEqual({ dataset_id: "d" });
  });
});

describe("mock API", () => {
  afterEach(() => resetMockPlayground());
  const post = (path: string, body: unknown) => mockFetch("POST", `/api/v1/playground/runs${path}`, {}, JSON.stringify(body));

  it("one model down does not stop the others; a paid model is refused", async () => {
    const messages = [{ role: "user", content: "Hi" }];
    const res = await post("", { messages, models: [{ model: "qwen2.5:7b" }, { model: MOCK_DOWN_MODEL }], timeout_seconds: 60 });
    expect(res.status).toBe(201);
    expect(((await res.json()) as PlaygroundRun).results.map((r) => r.status)).toEqual(["ok", "error"]);
    expect((await post("", { messages, models: [{ model: "gpt-4o" }] })).status).toBe(422);
  });

  it("resolves an alias to the served version, 409 when it is not served", async () => {
    const ok = await mockFetch("GET", "/api/v1/serving/resolve", { ref: "support-copilot-lora@champion" }, null);
    expect(await ok.json()).toMatchObject({ version: 3, model: "matrix-support-copilot-lora:v3" });
    expect((await mockFetch("GET", "/api/v1/serving/resolve", { ref: "churn-risk-xgboost@champion" }, null)).status).toBe(409);
  });
});
