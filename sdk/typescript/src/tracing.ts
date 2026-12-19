/**
 * Tracing: OpenTelemetry spans with OpenInference attributes, exported to MATRIX over OTLP/HTTP
 * (`POST {endpoint}/v1/traces`, JSON).
 *
 * `setupTracing()` builds a tracer provider with the MATRIX exporter and a processor that copies
 * `session.id` / `user.id` from `withSession()` onto every span. Applications that already own a
 * provider add `matrixSpanProcessors()` to it instead.
 */

import {
  context,
  createContextKey,
  trace,
  SpanStatusCode,
  type AttributeValue,
  type Attributes,
  type Context,
  type Span,
  type Tracer,
} from "@opentelemetry/api";
import { AsyncLocalStorageContextManager } from "@opentelemetry/context-async-hooks";
import { OTLPTraceExporter } from "@opentelemetry/exporter-trace-otlp-http";
import { resourceFromAttributes } from "@opentelemetry/resources";
import {
  BatchSpanProcessor,
  SimpleSpanProcessor,
  TracerProvider,
  type ReadableSpan,
  type Span as SdkSpan,
  type SpanExporter,
  type SpanProcessor,
} from "@opentelemetry/sdk-trace";

export const SPAN_KIND = "openinference.span.kind";
export type OpenInferenceKind = "LLM" | "TOOL" | "RETRIEVER" | "AGENT" | "CHAIN" | "EMBEDDING" | "RERANKER" | "GUARDRAIL" | "EVALUATOR";

const SESSION_KEY = createContextKey("matrix.session");
const TRACER_NAME = "@matrix/sdk";

interface SessionData {
  "session.id": string;
  "user.id"?: string;
}

/** Copies `session.id` / `user.id` from the active `withSession()` onto every started span. */
export class SessionSpanProcessor implements SpanProcessor {
  onStart(span: SdkSpan, parentContext: Context): void {
    const data = parentContext.getValue(SESSION_KEY) as SessionData | undefined;
    if (data) span.setAttributes(data as unknown as Attributes);
  }
  onEnd(_span: ReadableSpan): void {}
  async forceFlush(): Promise<void> {}
  async shutdown(): Promise<void> {}
}

/** Runs `fn` with `session.id` (and `user.id`) set on every span started inside it. */
export function withSession<T>(sessionId: string, fn: () => T): T;
export function withSession<T>(sessionId: string, userId: string | undefined, fn: () => T): T;
export function withSession<T>(sessionId: string, a: string | undefined | (() => T), b?: () => T): T {
  const fn = (typeof a === "function" ? a : b) as () => T;
  const userId = typeof a === "string" ? a : undefined;
  const data: SessionData = { "session.id": sessionId };
  if (userId !== undefined) data["user.id"] = userId;
  return context.with(context.active().setValue(SESSION_KEY, data), fn);
}

export interface TracingOptions {
  apiKey: string;
  endpoint: string;
  /** `service.name` of the resource (default `app`). */
  serviceName?: string;
  projectName?: string;
  /** Batch spans (default) or export each one as it ends. */
  batch?: boolean;
  /** Replaces the OTLP exporter (tests). */
  exporter?: SpanExporter;
}

/** The MATRIX processors: session propagation, then the OTLP exporter. */
export function matrixSpanProcessors(options: TracingOptions): SpanProcessor[] {
  const exporter =
    options.exporter ??
    new OTLPTraceExporter({
      url: `${options.endpoint.replace(/\/+$/, "")}/v1/traces`,
      headers: { Authorization: `Bearer ${options.apiKey}` },
    });
  return [
    new SessionSpanProcessor(),
    options.batch === false ? new SimpleSpanProcessor({ exporter }) : new BatchSpanProcessor({ exporter }),
  ];
}

let defaultProvider: TracerProvider | undefined;
let contextManagerSet = false;

function ensureContextManager(): void {
  if (contextManagerSet) return;
  // false when the application registered its own context manager first: keep it.
  context.setGlobalContextManager(new AsyncLocalStorageContextManager().enable());
  contextManagerSet = true;
}

/** What the module-level helpers use: the default provider from `setupTracing`, else the global one. */
function defaultTracer(): Tracer {
  return (defaultProvider ?? trace.getTracerProvider()).getTracer(TRACER_NAME);
}

function serialize(value: unknown): [string, string] {
  if (typeof value === "string") return [value, "text/plain"];
  return [JSON.stringify(value), "application/json"];
}

export interface Message {
  role: string;
  content?: string | null;
}

export interface Document {
  content?: string | null;
  id?: string | number | null;
  score?: number | null;
}

/** The span given to a helper's callback, with OpenInference setters. */
export class SpanHandle {
  readonly span: Span;

  constructor(span: Span) {
    this.span = span;
  }

  private set(attrs: Record<string, AttributeValue | null | undefined>): this {
    for (const [key, value] of Object.entries(attrs)) {
      if (value !== undefined && value !== null) this.span.setAttribute(key, value);
    }
    return this;
  }

  setAttribute(key: string, value: AttributeValue | null | undefined): this {
    return this.set({ [key]: value });
  }

  setInput(value: unknown): this {
    const [text, mime] = serialize(value);
    return this.set({ "input.value": text, "input.mime_type": mime });
  }

  setOutput(value: unknown): this {
    const [text, mime] = serialize(value);
    return this.set({ "output.value": text, "output.mime_type": mime });
  }

  setMessages(input?: Message[], output?: Message[]): this {
    const attrs: Record<string, AttributeValue | null | undefined> = {};
    for (const [prefix, messages] of [["llm.input_messages", input], ["llm.output_messages", output]] as const) {
      (messages ?? []).forEach((msg, i) => {
        attrs[`${prefix}.${i}.message.role`] = msg.role;
        attrs[`${prefix}.${i}.message.content`] = msg.content;
      });
    }
    return this.set(attrs);
  }

  setTokens(prompt: number, completion: number, reasoning?: number): this {
    return this.set({
      "llm.token_count.prompt": prompt,
      "llm.token_count.completion": completion,
      "llm.token_count.total": prompt + completion,
      "llm.token_count.completion_details.reasoning": reasoning,
    });
  }

  setDocuments(documents: Document[]): this {
    const attrs: Record<string, AttributeValue | null | undefined> = {};
    documents.forEach((doc, i) => {
      const base = `retrieval.documents.${i}.document`;
      attrs[`${base}.content`] = doc.content;
      attrs[`${base}.id`] = doc.id === undefined || doc.id === null ? doc.id : String(doc.id);
      attrs[`${base}.score`] = doc.score;
    });
    return this.set(attrs);
  }

  markFirstToken(): this {
    this.span.addEvent("first_token");
    return this;
  }

  get traceId(): string {
    return this.span.spanContext().traceId;
  }

  get spanId(): string {
    return this.span.spanContext().spanId;
  }
}

function errorMessage(err: unknown): string {
  if (err instanceof Error) return `${err.name}: ${err.message}`;
  return String(err);
}

function runSpan<T>(
  tracer: Tracer,
  name: string,
  kind: OpenInferenceKind,
  attributes: Record<string, AttributeValue | null | undefined>,
  fn: (span: SpanHandle) => T,
): T {
  const initial: Attributes = { [SPAN_KIND]: kind };
  for (const [key, value] of Object.entries(attributes)) {
    if (value !== undefined && value !== null) initial[key] = value;
  }
  return tracer.startActiveSpan(name, { attributes: initial }, (span) => {
    const fail = (err: unknown) => {
      span.recordException(err instanceof Error ? err : String(err));
      span.setStatus({ code: SpanStatusCode.ERROR, message: errorMessage(err) });
      span.end();
    };
    let result: T;
    try {
      result = fn(new SpanHandle(span));
    } catch (err) {
      fail(err);
      throw err;
    }
    if (result instanceof Promise) {
      return result.then(
        (value) => {
          span.end();
          return value;
        },
        (err: unknown) => {
          fail(err);
          throw err;
        },
      ) as T;
    }
    span.end();
    return result;
  });
}

/** The OpenInference span helpers, bound to one tracer. */
export interface SpanHelpers {
  withSpan<T>(name: string, kind: OpenInferenceKind, attributes: Record<string, AttributeValue | null | undefined>, fn: (span: SpanHandle) => T): T;
  traceLlm<T>(name: string, model: string, fn: (span: SpanHandle) => T, provider?: string): T;
  traceTool<T>(name: string, fn: (span: SpanHandle) => T): T;
  traceRetriever<T>(name: string, fn: (span: SpanHandle) => T): T;
  traceAgent<T>(name: string, fn: (span: SpanHandle) => T): T;
  traceChain<T>(name: string, fn: (span: SpanHandle) => T): T;
}

function helpersFor(tracer: () => Tracer): SpanHelpers {
  return {
    withSpan: (name, kind, attributes, fn) => runSpan(tracer(), name, kind, attributes, fn),
    traceLlm: (name, model, fn, provider) => runSpan(tracer(), name, "LLM", { "llm.model_name": model, "llm.provider": provider }, fn),
    traceTool: (name, fn) => runSpan(tracer(), name, "TOOL", { "tool.name": name }, fn),
    traceRetriever: (name, fn) => runSpan(tracer(), name, "RETRIEVER", {}, fn),
    traceAgent: (name, fn) => runSpan(tracer(), name, "AGENT", {}, fn),
    traceChain: (name, fn) => runSpan(tracer(), name, "CHAIN", {}, fn),
  };
}

const moduleHelpers = helpersFor(defaultTracer);

/**
 * Runs `fn` inside a new span of the given OpenInference kind. The span ends when `fn` returns
 * or its promise settles; an error is recorded once, with an ERROR status, and rethrown.
 * The module-level helpers use the default tracing (see `setupTracing`); `Tracing` has the same
 * helpers bound to its own provider.
 */
export const withSpan = moduleHelpers.withSpan;
export const traceLlm = moduleHelpers.traceLlm;
export const traceTool = moduleHelpers.traceTool;
export const traceRetriever = moduleHelpers.traceRetriever;
export const traceAgent = moduleHelpers.traceAgent;
export const traceChain = moduleHelpers.traceChain;

export interface Tracing extends SpanHelpers {
  provider: TracerProvider;
  /** Whether this provider became the global OpenTelemetry one. */
  global: boolean;
  /** Whether the module-level helpers use it. */
  isDefault: boolean;
  flush(): Promise<void>;
  shutdown(): Promise<void>;
}

/**
 * A provider exporting to MATRIX. With `setGlobal` (default) it becomes the default for the
 * module-level helpers and, when no global provider is set yet, the global one, so other
 * OpenTelemetry instrumentations export to MATRIX too. With `setGlobal: false` it is used only
 * through the returned object's helpers (several clients in one process).
 */
export function setupTracing(options: TracingOptions & { setGlobal?: boolean }): Tracing {
  ensureContextManager();
  const attrs: Attributes = { "service.name": options.serviceName ?? "app" };
  if (options.projectName) attrs["matrix.project_name"] = options.projectName;
  const provider = new TracerProvider({
    resource: resourceFromAttributes(attrs),
    spanProcessors: matrixSpanProcessors(options),
  });
  const isDefault = options.setGlobal !== false;
  const global = isDefault ? trace.setGlobalTracerProvider(provider) : false;
  if (isDefault) defaultProvider = provider;
  const tracer = provider.getTracer(TRACER_NAME);
  return {
    ...helpersFor(() => tracer),
    provider,
    global,
    isDefault,
    flush: () => provider.forceFlush(),
    shutdown: async () => {
      await provider.shutdown();
      if (defaultProvider === provider) defaultProvider = undefined;
    },
  };
}

/** The active trace id (32 hex characters), or undefined outside a span. */
export function currentTraceId(): string | undefined {
  const ctx = trace.getSpan(context.active())?.spanContext();
  return ctx && trace.isSpanContextValid(ctx) ? ctx.traceId : undefined;
}
