// In-memory A/B routes of the gateway for MATRIX_MOCK=1 (G1, ciclo 11). Nothing here is measured.
import { ApiError } from "./api-error";
import { buildRouteRequest, type RouteRequest } from "./gateway";
import { NO_CONTENT } from "./mock-auth";
import { mockDb } from "./mock-data";
import type { GatewayRoute, GatewayRouteArmResults, GatewayRouteResults } from "./types";

const PREFIX = "/api/v1/gateway/routes";
const fail = (status: number, code: string, message: string): never => {
  throw new ApiError(status, JSON.stringify({ detail: { code, message } }));
};

function withArms(arms: RouteRequest["arms"], before: GatewayRoute["arms"] = []): GatewayRoute["arms"] {
  const total = arms.reduce((n, a) => n + a.weight, 0) || 1;
  return arms.map((a) => ({
    ...a,
    share: Math.round((a.weight / total) * 10_000) / 10_000,
    added_at: before.find((b) => b.name === a.name && b.model === a.model)?.added_at ?? new Date().toISOString(),
  }));
}

const STARTED = "2026-12-23T09:00:00Z";
const routes: GatewayRoute[] = [
  {
    name: "chat",
    model: "route/chat",
    description: "Modelo base contra o fine-tune do suporte",
    arms: withArms(
      [
        { name: "base", model: "ollama/qwen2.5:0.5b", weight: 3 },
        { name: "tuned", model: "matrix/support-copilot-lora@champion", weight: 1 },
      ],
      [
        { name: "base", model: "ollama/qwen2.5:0.5b", weight: 3, share: 0.75, added_at: STARTED },
        { name: "tuned", model: "matrix/support-copilot-lora@champion", weight: 1, share: 0.25, added_at: STARTED },
      ],
    ),
    created_by: "user-admin-01",
    created_at: STARTED,
    updated_at: STARTED,
  },
];

const NO_DATA = {
  requests: 0, successes: 0, cache_hits: 0, errors: 0, errors_not_called: 0, cancelled: 0, error_rate: null,
  latency_p50_ms: null, latency_p95_ms: null, latency_samples: 0, latency_sampled: false, ttft_p50_ms: null,
  ttft_p95_ms: null, ttft_samples: 0, input_tokens: 0, output_tokens: 0, models: [], scores: [], simulated_scores: 0,
  recent_traces: [],
} satisfies Partial<GatewayRouteArmResults>;

/** Numbers only for the two arms of the fixture, and only while they keep their model; any other arm has none yet. */
function fixture(arm: string): Partial<GatewayRouteArmResults> {
  const trace = (i: number) => {
    const t = mockDb().traces[i]?.summary;
    return t ? [{ trace_id: t.trace_id, ts: t.start_time }] : [];
  };
  if (arm === "base")
    return {
      requests: 312, successes: 301, cache_hits: 6, errors: 4, cancelled: 1, error_rate: 0.0131, latency_p50_ms: 412,
      latency_p95_ms: 1180, latency_samples: 301, ttft_p50_ms: 96, ttft_p95_ms: 240, ttft_samples: 120,
      input_tokens: 48210, output_tokens: 20117, models: [{ model: "qwen2.5:0.5b", requests: 312 }],
      scores: [{ name: "faithfulness", judge_model: "qwen2.5:7b", mean: 0.71, samples: 84 }],
      recent_traces: [...trace(0), ...trace(1)],
    };
  return {
    requests: 98, successes: 96, errors: 2, errors_not_called: 1, error_rate: 0.0204, latency_p50_ms: 640,
    latency_p95_ms: 1710, latency_samples: 96, input_tokens: 15002, output_tokens: 7240,
    models: [{ model: "support-copilot-lora:v3", requests: 98 }],
    scores: [
      { name: "faithfulness", judge_model: "qwen2.5:7b", mean: 0.83, samples: 27 },
      { name: "helpfulness", judge_model: null, mean: 0.9, samples: 5 },
    ],
    recent_traces: trace(2),
  };
}

function results(route: GatewayRoute, windowHours: number): GatewayRouteResults {
  const now = Date.now();
  return {
    route: route.name,
    window_hours: windowHours,
    window_start: new Date(now - windowHours * 3_600_000).toISOString(),
    generated_at: new Date(now).toISOString(),
    mixed_traces: route.name === "chat" ? 1 : 0,
    arms: route.arms.map((a) => ({
      arm: a.name,
      model: a.model,
      weight: a.weight,
      share: a.share,
      since: a.added_at,
      ...NO_DATA,
      ...(route.name === "chat" && a.added_at === STARTED ? fixture(a.name) : {}),
    })),
  };
}

/** The same refusals as the server, by the rules the form already uses. */
function checked(name: string, body: unknown): RouteRequest {
  const b = (body ?? {}) as { description?: string | null; arms?: { name: string; model: string; weight: number }[] };
  const built = buildRouteRequest({
    name,
    description: b.description ?? "",
    arms: (b.arms ?? []).map((a) => ({ name: a.name, model: a.model, weight: String(a.weight) })),
  });
  if ("error" in built) return fail(422, "route_invalid", built.error);
  for (const a of built.request.arms)
    if (!/^(local$|ollama\/|matrix\/[^@]+@)/.test(a.model)) fail(400, "model_not_allowed", `'${a.model}' is not a local model`);
  return built.request;
}

const find = (name: string): GatewayRoute =>
  routes.find((r) => r.name === decodeURIComponent(name)) ?? fail(404, "route_not_found", "route not found");

export function gatewayRoutesGet(path: string, params: Record<string, string | number | undefined>): unknown {
  if (path === PREFIX) return { items: [...routes].sort((a, b) => a.name.localeCompare(b.name)), total: routes.length };
  const m = /^\/api\/v1\/gateway\/routes\/([^/]+)(\/results)?$/.exec(path);
  if (!m) return undefined;
  const route = find(m[1]);
  return m[2] ? results(route, Number(params.window_hours ?? 720)) : route;
}

export function gatewayRoutesSend(method: string, path: string, body: unknown): unknown {
  if (method === "POST" && path === PREFIX) {
    const req = checked(String((body as { name?: unknown } | undefined)?.name ?? ""), body);
    if (routes.some((r) => r.name === req.name)) fail(409, "route_conflict", `route '${req.name}' already exists`);
    const now = new Date().toISOString();
    const route: GatewayRoute = {
      name: req.name,
      model: `route/${req.name}`,
      description: req.description,
      arms: withArms(req.arms),
      created_by: "user-admin-01",
      created_at: now,
      updated_at: now,
    };
    routes.push(route);
    return route;
  }
  const m = /^\/api\/v1\/gateway\/routes\/([^/]+)$/.exec(path);
  if (!m) return undefined;
  const route = find(m[1]);
  if (method === "DELETE") {
    routes.splice(routes.indexOf(route), 1);
    return NO_CONTENT;
  }
  if (method !== "PATCH") return undefined;
  const req = checked(route.name, body);
  route.arms = withArms(req.arms, route.arms);
  route.description = req.description;
  route.updated_at = new Date().toISOString();
  return route;
}
