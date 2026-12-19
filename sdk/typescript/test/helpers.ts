import type { FetchLike } from "../src/index.js";

export interface Recorded {
  method: string;
  url: URL;
  headers: Headers;
  body: unknown;
  raw: Uint8Array | undefined;
}

export type Handler = (req: Recorded) => Response | Promise<Response>;

/** A `fetch` that records each request and answers from `handler`. */
export function fakeFetch(handler: Handler): FetchLike & { calls: Recorded[] } {
  const calls: Recorded[] = [];
  const fn = (async (input: string | URL | Request, init?: RequestInit) => {
    const request = new Request(input, init);
    const buf = request.body ? new Uint8Array(await request.arrayBuffer()) : undefined;
    let body: unknown = buf;
    if (buf && (request.headers.get("content-type") ?? "").startsWith("application/json")) {
      body = JSON.parse(new TextDecoder().decode(buf));
    }
    const rec: Recorded = { method: request.method, url: new URL(request.url), headers: request.headers, body, raw: buf };
    calls.push(rec);
    return handler(rec);
  }) as FetchLike & { calls: Recorded[] };
  fn.calls = calls;
  return fn;
}

export function json(data: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json", ...headers } });
}

export const prompt = (over: Record<string, unknown> = {}) => ({
  name: "greet",
  version: 1,
  type: "text",
  template: "Hello {{ name }}, {{missing}}",
  variables: ["name", "missing"],
  config: { temperature: 0 },
  labels: ["production"],
  created_at: "2026-12-19T00:00:00Z",
  ...over,
});
