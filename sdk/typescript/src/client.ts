/** `MatrixClient` and `init()`: one API key, one endpoint, the modules and tracing. */

import { BlindComparisonsClient } from "./blind-comparisons.js";
import { DataSetsClient } from "./data-sets.js";
import { DatasetsClient } from "./datasets.js";
import { MatrixError } from "./errors.js";
import { ExperimentsClient } from "./experiments.js";
import { type FetchLike, HttpClient } from "./http.js";
import { ModelsClient } from "./models.js";
import { PromptsClient } from "./prompts.js";
import { SafetyClient } from "./safety.js";
import { TracesClient, type NewScore } from "./traces.js";
import { setupTracing, type Tracing, type TracingOptions } from "./tracing.js";
import type { ScoreOut } from "./types.js";

export const DEFAULT_ENDPOINT = "http://localhost:8000";

export interface ClientOptions {
  /** Project API key; default `MATRIX_API_KEY`. */
  apiKey?: string;
  /** Server URL; default `MATRIX_ENDPOINT`, then `http://localhost:8000`. */
  endpoint?: string;
  /** Per-request timeout in milliseconds (default 10 000). */
  timeoutMs?: number;
  /** Replaces `fetch` (tests, custom agents). */
  fetch?: FetchLike;
}

function env(name: string): string | undefined {
  const value = typeof process !== "undefined" ? process.env[name] : undefined;
  return value ? value : undefined;
}

export class MatrixClient {
  readonly http: HttpClient;
  readonly prompts: PromptsClient;
  readonly datasets: DatasetsClient;
  readonly dataSets: DataSetsClient;
  readonly experiments: ExperimentsClient;
  readonly models: ModelsClient;
  readonly blindComparisons: BlindComparisonsClient;
  readonly safety: SafetyClient;
  readonly traces: TracesClient;
  tracing: Tracing | undefined;

  constructor(options: ClientOptions = {}) {
    const apiKey = options.apiKey ?? env("MATRIX_API_KEY");
    if (!apiKey) throw new MatrixError("MATRIX API key missing: pass apiKey or set MATRIX_API_KEY");
    const endpoint = options.endpoint ?? env("MATRIX_ENDPOINT") ?? DEFAULT_ENDPOINT;
    const httpOptions: ConstructorParameters<typeof HttpClient>[0] = { apiKey, endpoint };
    if (options.timeoutMs !== undefined) httpOptions.timeoutMs = options.timeoutMs;
    if (options.fetch !== undefined) httpOptions.fetch = options.fetch;
    this.http = new HttpClient(httpOptions);
    this.prompts = new PromptsClient(this.http);
    this.datasets = new DatasetsClient(this.http);
    this.dataSets = new DataSetsClient(this.http);
    this.experiments = new ExperimentsClient(this.http);
    this.models = new ModelsClient(this.http);
    this.blindComparisons = new BlindComparisonsClient(this.http);
    this.safety = new SafetyClient(this.http);
    this.traces = new TracesClient(this.http);
  }

  get endpoint(): string {
    return this.http.endpoint;
  }

  /** Posts a score on a trace (or one of its spans). */
  score(score: NewScore): Promise<ScoreOut> {
    return this.traces.score(score);
  }

  /** Exports the spans still queued. */
  async flush(): Promise<void> {
    await this.tracing?.flush();
  }

  /** Flushes and stops tracing; waits for prompt refreshes in flight. */
  async shutdown(): Promise<void> {
    await this.prompts.waitForRefreshes();
    await this.tracing?.shutdown();
  }
}

export interface InitOptions extends ClientOptions, Omit<TracingOptions, "apiKey" | "endpoint"> {
  /** Register the provider globally when none is set yet (default true). */
  setGlobal?: boolean;
}

/** A client with tracing to MATRIX set up (the usual entry point). */
export function init(options: InitOptions = {}): MatrixClient {
  const client = new MatrixClient(options);
  const apiKey = options.apiKey ?? env("MATRIX_API_KEY") ?? "";
  const tracingOptions: TracingOptions & { setGlobal?: boolean } = { apiKey, endpoint: client.endpoint };
  if (options.serviceName !== undefined) tracingOptions.serviceName = options.serviceName;
  if (options.projectName !== undefined) tracingOptions.projectName = options.projectName;
  if (options.batch !== undefined) tracingOptions.batch = options.batch;
  if (options.exporter !== undefined) tracingOptions.exporter = options.exporter;
  if (options.setGlobal !== undefined) tracingOptions.setGlobal = options.setGlobal;
  client.tracing = setupTracing(tracingOptions);
  return client;
}
