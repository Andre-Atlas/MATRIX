// A trace written by MATRIX itself says where it came from: a call through the gateway, or a task in a sandbox.
import { gatewayRequestHref, sandboxTaskHref } from "./entity-links";
import type { Span } from "./types";

export type TraceOrigin = { label: string; value: string; href: string };

const str = (v: unknown) => (typeof v === "string" && v ? v : null);
/** An agent can call the gateway many times: the header lists a few, the rest open from their own span. */
const MAX_REQUESTS = 3;

export function spanOriginLink(span: Pick<Span, "attributes">): TraceOrigin | null {
  const request = str(span.attributes["matrix.gateway.request_id"]);
  if (request) return { label: "Gateway log", value: request, href: gatewayRequestHref(request) };
  const run = str(span.attributes["matrix.sandbox.run_id"]);
  if (!run) return null;
  const task = str(span.attributes["matrix.sandbox.task_key"]);
  return { label: "Sandbox run", value: task ?? run, href: sandboxTaskHref(run, task) };
}

export function traceOriginLinks(spans: Pick<Span, "attributes">[]): TraceOrigin[] {
  const seen = new Map<string, TraceOrigin>();
  for (const span of spans) {
    const origin = spanOriginLink(span);
    if (origin) seen.set(origin.href, origin);
  }
  const all = [...seen.values()];
  const requests = all.filter((o) => o.label === "Gateway log");
  return [...all.filter((o) => o.label !== "Gateway log"), ...requests.slice(0, MAX_REQUESTS)];
}
