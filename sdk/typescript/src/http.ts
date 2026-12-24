/** The HTTP layer: native `fetch`, bearer key, timeout, JSON in and out, safe path segments. */

import { MatrixApiError, MatrixError } from "./errors.js";

export type FetchLike = (input: string | URL | Request, init?: RequestInit) => Promise<Response>;

export type QueryValue = string | number | boolean | null | undefined;

export interface RequestOptions {
  query?: Record<string, QueryValue>;
  json?: unknown;
  body?: RequestInit["body"];
  headers?: Record<string, string>;
  /** Overrides the client's timeout for this call (milliseconds; 0 means none). */
  timeoutMs?: number;
  /** Statuses treated as success besides 2xx (e.g. 409 for "already exists"). */
  accept?: number[];
}

/**
 * One URL path segment: `/`, `?`, `#`, `%` and spaces in ids or names stay inside it.
 * `.` and `..` are refused, since a URL parser resolves them into another endpoint.
 */
export function seg(value: string | number): string {
  const text = String(value);
  if (text === "." || text === "..") {
    throw new MatrixError(`invalid path segment: ${JSON.stringify(text)}`);
  }
  return encodeURIComponent(text);
}

export function withQuery(path: string, query?: Record<string, QueryValue>): string {
  if (!query) return path;
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null) params.append(key, String(value));
  }
  const qs = params.toString();
  return qs ? `${path}?${qs}` : path;
}

async function readDetail(resp: Response): Promise<unknown> {
  const text = await resp.text().catch(() => "");
  if (!text) return "";
  try {
    const data: unknown = JSON.parse(text);
    if (data && typeof data === "object" && "detail" in data) return (data as { detail: unknown }).detail;
    return data;
  } catch {
    return text.slice(0, 300);
  }
}

/**
 * The body of a successful response, parsed as JSON (`undefined` when empty). A body that is not
 * JSON (a proxy's HTML page, a truncated reply) raises `MatrixError`, not a bare `SyntaxError` (X1-02).
 */
export function parseJsonBody<T = unknown>(method: string, path: string, status: number, text: string): T {
  if (!text) return undefined as T;
  try {
    return JSON.parse(text) as T;
  } catch (err) {
    const start = text.slice(0, 200).replace(/\s+/g, " ").trim();
    throw new MatrixError(`${method} ${path}: HTTP ${status} response is not JSON: ${start}`, { cause: err });
  }
}

export class HttpClient {
  readonly endpoint: string;
  readonly timeoutMs: number;
  readonly fetch: FetchLike;
  readonly #apiKey: string;

  constructor(options: { apiKey: string; endpoint: string; timeoutMs?: number; fetch?: FetchLike }) {
    if (!options.apiKey) throw new MatrixError("MATRIX API key missing");
    this.#apiKey = options.apiKey;
    this.endpoint = options.endpoint.replace(/\/+$/, "");
    this.timeoutMs = options.timeoutMs ?? 10_000;
    this.fetch = options.fetch ?? ((input, init) => globalThis.fetch(input, init));
  }

  get authHeader(): Record<string, string> {
    return { Authorization: `Bearer ${this.#apiKey}` };
  }

  url(path: string): string {
    return `${this.endpoint}${path}`;
  }

  /** The raw response (any status). The caller reads or cancels the body. */
  async raw(method: string, path: string, init: RequestInit & { timeoutMs?: number } = {}): Promise<Response> {
    const timeoutMs = init.timeoutMs ?? this.timeoutMs;
    const headers = new Headers(init.headers);
    for (const [key, value] of Object.entries(this.authHeader)) headers.set(key, value);
    const { timeoutMs: _ignored, ...rest } = init;
    try {
      return await this.fetch(this.url(path), {
        ...rest,
        method,
        headers,
        signal: init.signal ?? (timeoutMs > 0 ? AbortSignal.timeout(timeoutMs) : null),
      });
    } catch (err) {
      throw new MatrixError(`${method} ${path}: ${(err as Error).message ?? String(err)}`, { cause: err });
    }
  }

  async request<T = unknown>(method: string, path: string, options: RequestOptions = {}): Promise<T> {
    const headers: Record<string, string> = { Accept: "application/json", ...options.headers };
    let body = options.body;
    if (options.json !== undefined) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(options.json);
    }
    const full = withQuery(path, options.query);
    const init: RequestInit & { timeoutMs?: number } = { headers };
    if (body !== undefined && body !== null) init.body = body;
    if (options.timeoutMs !== undefined) init.timeoutMs = options.timeoutMs;
    const resp = await this.raw(method, full, init);
    if (!resp.ok && !(options.accept ?? []).includes(resp.status)) {
      throw new MatrixApiError(method, path, resp.status, await readDetail(resp));
    }
    return parseJsonBody<T>(method, path, resp.status, await resp.text());
  }
}
