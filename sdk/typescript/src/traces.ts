/** Reading traces back, and posting scores on them. */

import { type HttpClient, seg } from "./http.js";
import type { paths } from "./generated/openapi.js";
import type { ScoreOut, TraceDetail, TracePage } from "./types.js";

export type TraceListQuery = NonNullable<paths["/api/v1/traces"]["get"]["parameters"]["query"]>;

export interface NewScore {
  traceId: string;
  name: string;
  value: number;
  spanId?: string;
  comment?: string;
  label?: string;
  /** Default `sdk`. */
  source?: ScoreOut["source"];
}

export class TracesClient {
  readonly #http: HttpClient;

  constructor(http: HttpClient) {
    this.#http = http;
  }

  async list(query: TraceListQuery = {}): Promise<TracePage> {
    return this.#http.request<TracePage>("GET", "/api/v1/traces", { query: { ...query } });
  }

  async get(traceId: string): Promise<TraceDetail> {
    return this.#http.request<TraceDetail>("GET", `/api/v1/traces/${seg(traceId)}`);
  }

  /**
   * Waits until the trace is readable (ingestion is asynchronous on some span stores).
   * Returns undefined when it did not show up in time.
   */
  async waitFor(traceId: string, options: { timeoutMs?: number; intervalMs?: number } = {}): Promise<TraceDetail | undefined> {
    const deadline = Date.now() + (options.timeoutMs ?? 10_000);
    const interval = options.intervalMs ?? 250;
    for (;;) {
      try {
        return await this.get(traceId);
      } catch (err) {
        if ((err as { status?: number }).status !== 404) throw err;
      }
      if (Date.now() + interval > deadline) return undefined;
      await new Promise((resolve) => setTimeout(resolve, interval));
    }
  }

  async scores(traceId: string): Promise<ScoreOut[]> {
    return this.#http.request<ScoreOut[]>("GET", `/api/v1/traces/${seg(traceId)}/scores`);
  }

  async score(score: NewScore): Promise<ScoreOut> {
    const json: Record<string, unknown> = {
      trace_id: score.traceId,
      name: score.name,
      value: score.value,
      source: score.source ?? "sdk",
    };
    if (score.spanId !== undefined) json.span_id = score.spanId;
    if (score.comment !== undefined) json.comment = score.comment;
    if (score.label !== undefined) json.label = score.label;
    return this.#http.request<ScoreOut>("POST", "/api/v1/scores", { json });
  }
}
