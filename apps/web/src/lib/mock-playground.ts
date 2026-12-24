// In-memory playground runs for MATRIX_MOCK=1 (W1, ciclo 10). Mirrors server/src/matrix_server/api/playground.py
// closely enough for the UI: local models only, one result per model, a model that fails does not stop the others.
import { ApiError } from "./api-error";
import { mockDb } from "./mock-data";
import { evalSend } from "./mock-evals";
import { MAX_MODELS, spanMessages, type PlaygroundResult, type PlaygroundRun, type RunRequest } from "./playground";
import type { DatasetItem } from "./types";

const BASE = "/api/v1/playground/runs";
/** Listed as a local model in the mock gateway, and always down: shows how one failure looks beside the others. */
export const MOCK_DOWN_MODEL = "llama3.2:1b";

type Store = { runs: PlaygroundRun[]; seq: number };

function store(): Store {
  const g = globalThis as unknown as { __matrixPlaygroundStore?: Store };
  g.__matrixPlaygroundStore ??= { runs: [], seq: 0 };
  return g.__matrixPlaygroundStore;
}

export function resetMockPlayground() {
  (globalThis as unknown as { __matrixPlaygroundStore?: Store }).__matrixPlaygroundStore = undefined;
}

function bad(detail: unknown, status = 422): never {
  throw new ApiError(status, JSON.stringify({ detail }));
}

const words = (s: string) => s.split(/\s+/).filter(Boolean).length;

function answer(spec: RunRequest["models"][number], index: number, prompt: string): PlaygroundResult {
  const simulated = spec.provider !== undefined;
  const served = /^matrix\/([^@]+)@(.+)$/.exec(spec.model);
  const base: PlaygroundResult = {
    index,
    model: spec.model,
    provider: spec.provider ?? "ollama",
    label: null,
    status: "ok",
    output: "",
    prompt_tokens: Math.ceil(words(prompt) * 1.3) + 8,
    completion_tokens: 0,
    total_tokens: 0,
    usage_estimated: simulated,
    latency_ms: 900 + index * 740,
    ttft_ms: simulated ? null : 140 + index * 65,
    simulated,
    served: served ? { ref: spec.model, model_name: served[1], version: 3, model: `matrix-${served[1]}:v3` } : null,
    error: null,
    error_status: null,
  };
  if (spec.model === MOCK_DOWN_MODEL) {
    return { ...base, status: "error", prompt_tokens: 0, latency_ms: 12, ttft_ms: null, error: `model '${spec.model}' not found, try pulling it first`, error_status: 502 };
  }
  const last = prompt.trim().split("\n").at(-1) ?? "";
  const output = [
    `Rotate the key from the admin page, then update the clients. The old key keeps working for 24 hours.`,
    `1. Create a new key.\n2. Deploy it.\n3. Revoke the old one after 24 hours.\n\nThis answers: ${last.slice(0, 80)}`,
    `You can rotate a key at any time. Requests with the old key are accepted for one day.`,
    `Use the admin API to rotate the key.`,
  ][index % 4];
  const completion = Math.ceil(words(output) * 1.3);
  return { ...base, output, completion_tokens: completion, total_tokens: (base.prompt_tokens ?? 0) + completion };
}

export function playgroundGet(p: string, params: Record<string, string | number | undefined> = {}): unknown {
  if (p === BASE) {
    const runs = store().runs.filter((r) => (!params.trace_id || r.source.trace_id === params.trace_id) && (!params.span_id || r.source.span_id === params.span_id));
    return { runs, total: runs.length };
  }
  const m = /^\/api\/v1\/playground\/runs\/([^/]+)$/.exec(p);
  if (!m) return undefined;
  return store().runs.find((r) => r.id === m[1]) ?? bad("playground run not found", 404);
}

export function playgroundSend(method: string, p: string, body: unknown): unknown {
  if (method !== "POST") return undefined;
  const s = store();
  if (p === BASE) {
    const b = (body ?? {}) as Partial<RunRequest>;
    if (!b.span && !b.prompt && !b.messages) bad("give a source: span, prompt or messages");
    if (!Array.isArray(b.models) || b.models.length < 1 || b.models.length > MAX_MODELS) bad(`models: 1 to ${MAX_MODELS}`);
    for (const [i, m] of b.models!.entries()) {
      if (!m.provider && /^(gpt-|claude-|o\d)/.test(m.model)) bad({ code: "model_not_local", message: `models[${i}]: '${m.model}' is not a local model. The playground calls only local models.` });
    }
    let messages: { role: string; content: string }[] = b.messages ?? [];
    if (b.span && !b.messages) {
      const span = mockDb().traces.find((t) => t.summary.trace_id === b.span!.trace_id)?.spans.find((x) => x.span_id === b.span!.span_id);
      if (!span) bad("span not found", 404);
      messages = spanMessages(span!).map(({ role, content }) => ({ role, content }));
    }
    if (b.prompt) messages = [{ role: "user", content: `${b.prompt.name} v${b.prompt.version}\n${Object.values(b.variables ?? {}).join("\n")}` }];
    s.seq += 1;
    const text = messages.map((m) => m.content).join("\n");
    const run: PlaygroundRun = {
      id: `pg_${s.seq}`,
      source: {
        kind: b.prompt ? "prompt" : b.messages ? "messages" : "span",
        trace_id: b.span?.trace_id ?? null,
        span_id: b.span?.span_id ?? null,
        prompt: b.prompt ? { name: b.prompt.name, version: b.prompt.version } : null,
      },
      messages,
      variables: b.variables ?? {},
      params: { temperature: b.temperature ?? 0.7, max_tokens: b.max_tokens ?? null, timeout_seconds: Math.min(120, b.timeout_seconds ?? 120) },
      results: b.models!.map((m, i) => answer(m, i, text)),
      created_by: "user:mock",
      created_at: new Date().toISOString(),
    };
    s.runs.unshift(run);
    return run;
  }
  const m = /^\/api\/v1\/playground\/runs\/([^/]+)\/cases$/.exec(p);
  if (!m) return undefined;
  const run = s.runs.find((r) => r.id === m[1]) ?? bad("playground run not found", 404);
  const b = (body ?? {}) as { dataset_id?: string; result_index?: number; expected_output?: string };
  if (!b.dataset_id) bad("dataset_id is required");
  const result = b.result_index === undefined ? null : run.results[b.result_index];
  if (result && result.status !== "ok") bad("that model has no answer to save");
  const item = evalSend("POST", `/api/v1/datasets/${b.dataset_id}/items`, {
    input: { ...run.variables, messages: run.messages },
    expected_output: result ? result.output : (b.expected_output ?? null),
    metadata: { source: "playground", playground_run_id: run.id, ...(result ? { model: result.model, simulated: result.simulated } : {}) },
  }) as DatasetItem;
  return Object.assign(item, { source_trace_id: run.source.trace_id, source_span_id: run.source.span_id });
}
