// Types and pure helpers for the side-by-side playground (W1, ciclo 10; AND-126).
// API: server/src/matrix_server/api/playground.py (P1, AND-122).
import type { GatewayProviderStatus, Message, PromptTemplate, PromptType, PromptVersion, Span } from "./types";
import { PROMPT_ROLES } from "./types";

export const MAX_MODELS = 4;
export const MAX_TOKENS_CAP = 8192;
export const DEFAULT_TEMPERATURE = 0.7;
/**
 * The run answers only when every model has finished, one at a time, and the web server gives up on an answer that
 * takes 300 s to start (the default of Node's fetch). The time is split between the models so the whole fits.
 */
export const RUN_BUDGET_SECONDS = 280;

export type PlaygroundMessage = { role: "system" | "user" | "assistant" | "tool"; content: string };

export type PlaygroundResult = {
  index: number;
  model: string;
  provider: string | null;
  label: string | null;
  status: "ok" | "error" | "timeout" | (string & {});
  output: string;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  total_tokens: number | null;
  usage_estimated: boolean;
  latency_ms: number | null;
  ttft_ms: number | null;
  simulated: boolean;
  /** Which registry version answered, for `matrix/<model>@<alias>`. */
  served: { ref: string; model_name?: string; version?: number; model?: string } | null;
  error: string | null;
  error_status: number | null;
};

export type PlaygroundRun = {
  id: string;
  source: { kind: string; trace_id: string | null; span_id: string | null; prompt: { name: string; version: number } | null };
  messages: { role: string; content: string }[];
  variables: Record<string, unknown>;
  params: { temperature?: number; max_tokens?: number | null; timeout_seconds?: number };
  results: PlaygroundResult[];
  created_by: string | null;
  created_at: string;
};

export type ModelOption = {
  /** Unique in the list. */
  key: string;
  model: string;
  /** Only sent for a simulated provider; the gateway finds the local server by the model name. */
  provider?: string;
  label: string;
  group: "registry" | "local" | "simulated";
  hint?: string;
};

export type RunRequest = {
  span?: { trace_id: string; span_id: string };
  prompt?: { name: string; version: number };
  variables?: Record<string, string>;
  messages?: PlaygroundMessage[];
  models: { model: string; provider?: string }[];
  temperature?: number;
  max_tokens?: number;
  timeout_seconds: number;
};

/** What the playground was opened with. */
export type PlaygroundSource =
  | { kind: "blank" }
  | {
      kind: "span";
      traceId: string;
      spanId: string;
      name: string;
      model: string | null;
      messages: PlaygroundMessage[];
      /** Tool calls and roles the API does not take were in the span and are not replayed. */
      partial: boolean;
      temperature: number | null;
      maxTokens: number | null;
    }
  | {
      kind: "prompt";
      name: string;
      version: number;
      type: PromptType;
      template: PromptTemplate;
      temperature: number | null;
      maxTokens: number | null;
    };

const isRole = (r: string): r is PlaygroundMessage["role"] => (PROMPT_ROLES as readonly string[]).includes(r);

/**
 * The messages a span sent to its model, as the server reads them: `input_messages`, else `input` as a JSON
 * `{"messages": [...]}` or as one user message. Empty when the span has none.
 */
export function spanMessages(span: Pick<Span, "input_messages" | "input">): Message[] {
  if (span.input_messages.length > 0) return span.input_messages;
  if (!span.input) return [];
  try {
    const parsed = JSON.parse(span.input) as { messages?: unknown } | null;
    if (parsed && Array.isArray(parsed.messages)) {
      const out = parsed.messages.filter(
        (m): m is Message => typeof m === "object" && m !== null && typeof (m as Message).role === "string" && typeof (m as Message).content === "string",
      );
      if (out.length > 0) return out;
    }
  } catch {
    // not JSON: the text itself is the message
  }
  return [{ role: "user", content: span.input }];
}

/** A model call, or any span that kept its input messages, can be replayed. */
export function canReplay(span: Pick<Span, "kind" | "input_messages" | "input">): boolean {
  return span.input_messages.length > 0 || (span.kind === "LLM" && Boolean(span.input));
}

export const spanPlaygroundHref = (traceId: string, spanId: string) => `/playground?${new URLSearchParams({ trace: traceId, span: spanId })}`;
/** The same request on the models of an A/B route, side by side. */
export const modelsPlaygroundHref = (models: string[]) => `/playground?${new URLSearchParams([...new Set(models)].map((m) => ["model", m]))}`;
export const promptPlaygroundHref = (name: string, version: number) =>
  `/playground?${new URLSearchParams({ prompt: name, version: String(version) })}`;

function numberIn(source: unknown, key: string): number | null {
  const v = source && typeof source === "object" ? (source as Record<string, unknown>)[key] : null;
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

export function sourceFromSpan(span: Span): PlaygroundSource {
  const all = spanMessages(span);
  const messages = all.filter((m) => isRole(m.role)).map((m) => ({ role: m.role as PlaygroundMessage["role"], content: m.content ?? "" }));
  return {
    kind: "span",
    traceId: span.trace_id,
    spanId: span.span_id,
    name: span.name,
    model: span.model,
    messages: messages.length > 0 ? messages : [{ role: "user", content: "" }],
    partial: messages.length < all.length || all.some((m) => (m.tool_calls?.length ?? 0) > 0),
    temperature: numberIn(span.invocation_parameters, "temperature"),
    maxTokens: numberIn(span.invocation_parameters, "max_tokens"),
  };
}

export function sourceFromPrompt(v: PromptVersion): PlaygroundSource {
  return {
    kind: "prompt",
    name: v.name,
    version: v.version,
    type: v.type,
    template: v.template,
    temperature: numberIn(v.config, "temperature"),
    maxTokens: numberIn(v.config, "max_tokens"),
  };
}

/** The chat models of the local server and the simulated providers. Paid providers are never offered: the API refuses them. */
export function gatewayOptions(providers: GatewayProviderStatus[]): ModelOption[] {
  const out: ModelOption[] = [];
  for (const p of providers) {
    const provider = p.provider ?? p.name;
    if (provider !== "ollama" && p.simulated !== true) continue;
    for (const model of p.models ?? []) {
      if (/embed|minilm/i.test(model)) continue; // embedding models do not chat
      out.push(
        provider === "ollama"
          ? { key: `local:${model}`, model, label: model, group: "local" }
          : { key: `${provider}:${model}`, model, provider, label: model, group: "simulated", hint: provider },
      );
    }
  }
  return out;
}

/** The registry version an alias points to, once it is served by the local Ollama. */
export function registryOption(target: { model_name: string; alias: string; version: number; model: string }): ModelOption {
  const ref = `matrix/${target.model_name}@${target.alias}`;
  return { key: ref, model: ref, label: ref, group: "registry", hint: `v${target.version} · ${target.model}` };
}

/** First picks: the champion when there is one and a local model, at most two. The span's own model wins if it runs here. */
export function defaultSelection(options: ModelOption[], spanModel?: string | null, asked: string[] = []): string[] {
  if (asked.length > 0) return asked.map((m) => options.find((o) => o.model === m)?.key ?? `local:${m}`).slice(0, MAX_MODELS);
  const own = spanModel ? options.find((o) => o.model === spanModel) : undefined;
  const champion = options.find((o) => o.group === "registry" && o.model.endsWith("@champion"));
  const local = options.find((o) => o.group === "local");
  const keys = [own, champion, local, ...(local ? [] : options)].filter((o): o is ModelOption => Boolean(o)).map((o) => o.key);
  return [...new Set(keys)].slice(0, 2);
}

export type RunForm = {
  messages: PlaygroundMessage[];
  variables: Record<string, string>;
  models: ModelOption[];
  temperature: string;
  maxTokens: string;
};

/** The request for a run, or the reason it cannot be sent. A span sent as it came keeps `source.kind` "span". */
export function buildRunRequest(source: PlaygroundSource, form: RunForm): { body: RunRequest; error: null } | { body: null; error: string } {
  const fail = (error: string) => ({ body: null, error });
  if (form.models.length === 0) return fail("Pick at least one model.");
  if (form.models.length > MAX_MODELS) return fail(`Pick at most ${MAX_MODELS} models.`);
  const temperature = form.temperature.trim() === "" ? undefined : Number(form.temperature);
  if (temperature !== undefined && !(temperature >= 0 && temperature <= 2)) return fail("Temperature goes from 0 to 2.");
  const maxTokens = form.maxTokens.trim() === "" ? undefined : Number(form.maxTokens);
  if (maxTokens !== undefined && !(Number.isInteger(maxTokens) && maxTokens >= 1 && maxTokens <= MAX_TOKENS_CAP))
    return fail(`Max tokens goes from 1 to ${MAX_TOKENS_CAP}.`);
  const body: RunRequest = {
    models: form.models.map((m) => (m.provider ? { model: m.model, provider: m.provider } : { model: m.model })),
    ...(temperature === undefined ? {} : { temperature }),
    ...(maxTokens === undefined ? {} : { max_tokens: maxTokens }),
    timeout_seconds: Math.floor(RUN_BUDGET_SECONDS / form.models.length),
  };
  if (source.kind === "prompt") {
    return { body: { ...body, prompt: { name: source.name, version: source.version }, variables: form.variables }, error: null };
  }
  if (!form.messages.some((m) => m.content.trim())) return fail("Write at least one message.");
  if (source.kind === "blank") return { body: { ...body, messages: form.messages }, error: null };
  const span = { trace_id: source.traceId, span_id: source.spanId };
  const edited = source.partial || JSON.stringify(form.messages) !== JSON.stringify(source.messages);
  return { body: edited ? { ...body, span, messages: form.messages } : { ...body, span }, error: null };
}

/** Token count of one result: a dash when the model gave no answer or no count, "≈" when the gateway estimated it. */
export function tokenText(r: PlaygroundResult, key: "prompt_tokens" | "completion_tokens"): string {
  const v = r[key];
  if (typeof v !== "number" || !Number.isFinite(v) || (r.status !== "ok" && v === 0)) return "—";
  return `${r.usage_estimated ? "≈ " : ""}${v.toLocaleString("en-US")}`;
}

export type CaseRequest = { dataset_id: string; result_index?: number; expected_output?: string };

/** Saving a run as a case: a model's answer as it came goes by its index; an edited or typed one goes as text. */
export function buildCaseRequest(datasetId: string, run: PlaygroundRun, pick: number | null, expected: string): CaseRequest {
  const result = pick === null ? undefined : run.results.find((r) => r.index === pick);
  if (result && result.status === "ok" && expected === result.output) return { dataset_id: datasetId, result_index: result.index };
  return expected.trim() ? { dataset_id: datasetId, expected_output: expected } : { dataset_id: datasetId };
}
