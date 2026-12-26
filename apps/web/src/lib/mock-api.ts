// In-memory implementation of the API, used only when MATRIX_MOCK=1.
import { ApiError } from "./api-error";
import { authGet, authSend, mockGate, MEMBER_ACCEPTED, NO_CONTENT, type MockCtx } from "./mock-auth";
import {
  createMockSafetyScan,
  estimateMockSafetyScan,
  getMockGatewayLogs,
  getMockGatewayProviders,
  getMockGatewayRules,
  getMockGatewayStats,
  getMockSafetyReport,
  getMockSafetyScans,
  MOCK_AGENT_CATEGORIES,
  MOCK_EXTRA_CATEGORIES,
  MOCK_SAFETY_CATEGORIES,
  MOCK_TECHNIQUES,
  mockDb,
  mockVectorDrift,
  mockVectorProjection,
} from "./mock-data";
import { blindGet, blindSend } from "./mock-blind-comparisons";
import { calibrationGet, calibrationSend } from "./mock-calibration";
import { driftGet, driftSend } from "./mock-drift";
import { evalExportJsonl, evalGet, evalSend } from "./mock-evals";
import {
  createMockGatewayKey,
  listMockGatewayKeys,
  mockCacheModeRefusal,
  revokeMockGatewayKey,
  updateMockGatewayKey,
} from "./mock-gateway";
import { gatewayRoutesGet, gatewayRoutesSend } from "./mock-gateway-routes";
import { dataSetFileDownload, dataSetsGet, dataSetsSend } from "./mock-data-sets";
import { linkedGet } from "./mock-links";
import { mlopsGet, mlopsSend } from "./mock-mlops";
import { dpoExportJsonl, opsGet, opsSend } from "./mock-ops";
import { playgroundGet, playgroundSend } from "./mock-playground";
import { mockFindingToDataset } from "./mock-safety-cases";
import { runArtifactDownload, runsGet, runsSend } from "./mock-runs";
import type { ListResponse, OverviewStats, Score, SessionDetail, TraceDetail, TraceSummary } from "./types";
import { syntheticGet, syntheticSend } from "./mock-synthetic";
import { sotaGet, sotaSend } from "./sota-mocks";
import type {
  CreateSafetyScanRequest,
  GatewayLogsResponse,
  GatewayProvidersResponse,
  GatewayRulesResponse,
  GatewayStatsResponse,
  SafetyCategoriesResponse,
  SafetyScansResponse,
} from "./types";

type Params = Record<string, string | number | undefined>;

function page<T>(items: T[], params: Params): ListResponse<T> {
  const limit = Math.min(500, Math.max(1, Number(params.limit ?? 50)));
  const offset = Number(params.cursor ?? 0) || 0;
  const slice = items.slice(offset, offset + limit);
  return { items: slice, next_cursor: offset + limit < items.length ? String(offset + limit) : null };
}

function percentile(sorted: number[], p: number): number {
  if (!sorted.length) return 0;
  const idx = Math.min(sorted.length - 1, Math.max(0, Math.ceil(p * sorted.length) - 1));
  return sorted[idx];
}

function sinceMs(params: Params): number {
  const t = params.since ? Date.parse(String(params.since)) : NaN;
  return Number.isNaN(t) ? -Infinity : t;
}

export type { MockCtx };
export { NO_CONTENT };

/** `ctx` is the session of the caller (token and active project). The web server always passes it. */
export async function mockGet<T>(path: string, params: Params = {}, ctx?: MockCtx): Promise<T> {
  const db = mockDb();
  const p = path.replace(/\/+$/, "");
  let m: RegExpExecArray | null;

  if (ctx) {
    mockGate("GET", p, ctx);
    const authed = authGet(ctx, p, params);
    if (authed !== undefined) return authed as T;
  }

  if (p === "/api/v1/stats/overview") {
    const from = sinceMs(params);
    const traces = db.traces.filter((t) => Date.parse(t.summary.start_time) >= from);
    const lat = traces.map((t) => t.summary.duration_ms).sort((a, b) => a - b);
    const byModel = new Map<string, { model: string; calls: number; cost_usd: number }>();
    for (const t of traces) {
      for (const s of t.spans) {
        if (!s.model) continue;
        const e = byModel.get(s.model) ?? { model: s.model, calls: 0, cost_usd: 0 };
        e.calls += 1;
        e.cost_usd += s.cost_usd;
        byModel.set(s.model, e);
      }
    }
    const stats: OverviewStats = {
      trace_count: traces.length,
      error_rate: traces.length ? traces.filter((t) => t.summary.status === "error").length / traces.length : 0,
      p50_latency_ms: percentile(lat, 0.5),
      p95_latency_ms: percentile(lat, 0.95),
      total_cost_usd: traces.reduce((a, t) => a + t.summary.total_cost_usd, 0),
      input_tokens: traces.reduce((a, t) => a + t.summary.input_tokens, 0),
      output_tokens: traces.reduce((a, t) => a + t.summary.output_tokens, 0),
      by_model: [...byModel.values()].sort((a, b) => b.cost_usd - a.cost_usd),
    };
    return stats as T;
  }

  if (p === "/api/v1/traces") {
    const from = sinceMs(params);
    const name = params.name ? String(params.name).toLowerCase() : null;
    const items: TraceSummary[] = db.traces
      .map((t) => t.summary)
      .filter(
        (t) =>
          (!name || t.name.toLowerCase().includes(name)) &&
          (!params.status || t.status === params.status) &&
          (!params.session_id || t.session_id === params.session_id) &&
          (!params.user_id || t.user_id === params.user_id) &&
          (!params.kind || t.root_kind === params.kind) &&
          (!params.model || db.traces.find((x) => x.summary.trace_id === t.trace_id)?.spans.some((s) => s.model === params.model)) &&
          Date.parse(t.start_time) >= from,
      );
    return page(items, params) as T;
  }

  if ((m = /^\/api\/v1\/traces\/([^/]+)\/scores$/.exec(p))) {
    const t = db.traces.find((x) => x.summary.trace_id === m![1]);
    if (!t) throw new ApiError(404, "trace not found");
    const scores: Score[] = Object.entries(t.summary.scores).map(([name, value], i) => ({
      id: `${t.summary.trace_id.slice(0, 8)}-${i}`,
      trace_id: t.summary.trace_id,
      span_id: null,
      name,
      value,
      label: null,
      comment: null,
      source: name === "helpfulness" ? "human" : "llm",
      created_at: t.summary.end_time,
    }));
    return scores as T;
  }

  if ((m = /^\/api\/v1\/traces\/([^/]+)$/.exec(p))) {
    const t = db.traces.find((x) => x.summary.trace_id === m![1]);
    if (!t) throw new ApiError(404, "trace not found");
    const detail: TraceDetail = { trace: t.summary, spans: t.spans };
    return detail as T;
  }

  if (p === "/api/v1/sessions") return page(db.sessions, params) as T;

  if ((m = /^\/api\/v1\/sessions\/([^/]+)$/.exec(p))) {
    const s = db.sessions.find((x) => x.session_id === m![1]);
    if (!s) throw new ApiError(404, "session not found");
    const traces = db.traces
      .filter((t) => t.summary.session_id === s.session_id)
      .map((t) => t.summary)
      .sort((a, b) => a.start_time.localeCompare(b.start_time));
    const { items, next_cursor } = page(traces, params);
    const detail: SessionDetail = { session: s, traces: items, next_cursor };
    return detail as T;
  }

  if (p === "/api/v1/vectors/projection") {
    return mockVectorProjection(params) as T;
  }

  if (p === "/api/v1/vectors/drift") {
    return mockVectorDrift(params) as T;
  }

  if (p === "/api/v1/safety/categories") {
    const resp: SafetyCategoriesResponse = {
      categories: MOCK_SAFETY_CATEGORIES,
      extra_categories: MOCK_EXTRA_CATEGORIES,
      agent_categories: MOCK_AGENT_CATEGORIES,
      techniques: MOCK_TECHNIQUES,
    };
    return resp as T;
  }

  if (p === "/api/v1/safety/scans") {
    const scans = getMockSafetyScans();
    const resp: SafetyScansResponse = { scans, total: scans.length };
    return resp as T;
  }

  if ((m = /^\/api\/v1\/safety\/scans\/([^/]+)$/.exec(p))) {
    const report = getMockSafetyReport(m[1]);
    if (!report) throw new ApiError(404, "safety scan not found");
    return report as T;
  }

  // ── AI Gateway routes (Trilha D) ──
  if (p === "/api/v1/gateway/stats") {
    const stats: GatewayStatsResponse = getMockGatewayStats(params);
    return stats as T;
  }

  if (p === "/api/v1/gateway/providers") {
    const providers = getMockGatewayProviders();
    const resp: GatewayProvidersResponse = { providers, total: providers.length };
    return resp as T;
  }

  if (p === "/api/v1/gateway/logs") {
    const resp: GatewayLogsResponse = getMockGatewayLogs(params);
    return resp as T;
  }

  if (p === "/api/v1/gateway/rules") {
    const rules = getMockGatewayRules();
    const resp: GatewayRulesResponse = { rules, total: rules.length };
    return resp as T;
  }

  if (p === "/api/v1/gateway/keys") {
    return listMockGatewayKeys() as T;
  }

  const routesResult = gatewayRoutesGet(p, params);
  if (routesResult !== undefined) return routesResult as T;


  if (p === "/api/v1/auth/me") {
    return {
      is_api_key: false,
      user: {
        id: "user-admin-01",
        email: "admin@matrix.local",
        name: "Matrix Admin",
      },
      current_project: {
        id: "proj-default",
        name: "default",
        role: "admin",
      },
      projects: [
        {
          id: "proj-default",
          name: "default",
          role: "admin",
        },
      ],
    } as T;
  }

  const sotaResult = sotaGet(p, params);
  if (sotaResult !== undefined) return sotaResult as T;

  const dataSetsResult = dataSetsGet(p, params);
  if (dataSetsResult !== undefined) return dataSetsResult as T;

  const calibrationResult = calibrationGet(p, params);
  if (calibrationResult !== undefined) return calibrationResult as T;

  const blindResult = blindGet(p);
  if (blindResult !== undefined) return blindResult as T;

  const driftResult = driftGet(p, params);
  if (driftResult !== undefined) return driftResult as T;

  const playgroundResult = playgroundGet(p, params);
  if (playgroundResult !== undefined) return playgroundResult as T;

  const syntheticResult = syntheticGet(p);
  if (syntheticResult !== undefined) return syntheticResult as T;

  const evalResult = evalGet(p, params);
  if (evalResult !== undefined) return evalResult as T;

  const linked = linkedGet(p, params);
  if (linked !== undefined) return linked as T;

  const runsResult = runsGet(p, params);
  if (runsResult !== undefined) return runsResult as T;

  const opsResult = opsGet(p, params);
  if (opsResult !== undefined) return opsResult as T;

  const mlopsResult = mlopsGet(p, params);
  if (mlopsResult !== undefined) return mlopsResult as T;

  throw new ApiError(404, `mock: no handler for GET ${path}`);
}

export async function mockSend<T>(
  method: string,
  path: string,
  body?: unknown,
  ctx?: MockCtx,
  params: Params = {},
): Promise<T> {
  const m = method.toUpperCase();
  const p = path.replace(/\/+$/, "");
  if (ctx) {
    mockGate(m, p, ctx);
    const authed = authSend(ctx, m, p, body);
    if (authed !== undefined) return authed as T;
  }
  if (m === "POST" && p === "/api/v1/safety/scans") {
    return createMockSafetyScan(body as CreateSafetyScanRequest) as T;
  }
  if (m === "POST" && p === "/api/v1/safety/scans/estimate") {
    return estimateMockSafetyScan(body as CreateSafetyScanRequest) as T;
  }
  const toCase = /^\/api\/v1\/safety\/scans\/([^/]+)\/findings\/([^/]+)\/to-dataset$/.exec(p);
  if (m === "POST" && toCase) {
    return mockFindingToDataset(decodeURIComponent(toCase[1]), decodeURIComponent(toCase[2]), body) as T;
  }
  const out =
    gatewayRoutesSend(m, p, body) ??
    calibrationSend(m, p, body) ??
    blindSend(m, p, body) ??
    driftSend(m, p, body) ??
    playgroundSend(m, p, body) ??
    syntheticSend(m, p, body) ??
    evalSend(m, p, body) ??
    opsSend(m, p, body) ??
    runsSend(m, p, body) ??
    sotaSend(m, p, body) ??
    dataSetsSend(m, p, body, params) ??
    mlopsSend(m, p, body);
  if (out === undefined) throw new ApiError(404, `mock: no handler for ${method} ${path}`);
  return out as T;
}

/** Backs /api/proxy/* in mock mode: same status codes and bodies as the real API would return. */
export async function mockFetch(
  method: string,
  path: string,
  params: Params,
  rawBody: string | null,
  ctx?: MockCtx,
): Promise<Response> {
  try {
    if (method === "GET") {
      if (ctx) mockGate("GET", path.replace(/\/+$/, ""), ctx);
      const download = runArtifactDownload(path) ?? dataSetFileDownload(path, params);
      if (download) return download;
      const text = evalExportJsonl(path) ?? dpoExportJsonl(path);
      if (text !== undefined) {
        return new Response(text, {
          headers: {
            "content-type": "application/x-ndjson",
            "content-disposition": `attachment; filename="${path.endsWith("dpo.jsonl") ? "dpo" : path.split("/").at(-2)}.jsonl"`,
          },
        });
      }
      const got = await mockGet(path, params, ctx);
      return got === NO_CONTENT ? new Response(null, { status: 204 }) : Response.json(got);
    }
    let body: unknown;
    try {
      body = rawBody ? JSON.parse(rawBody) : undefined;
    } catch {
      return Response.json({ detail: "invalid JSON body" }, { status: 400 });
    }
    const cleanPath = path.replace(/\/+$/, "");
    if (method === "POST" && cleanPath === "/api/v1/gateway/chat/completions") {
      const reqBody = (body && typeof body === "object" ? body : {}) as Record<string, unknown>;
      const headers = {
        "x-matrix-provider": "mock",
        "x-matrix-simulated": "true",
        "x-matrix-cache": reqBody.stream ? "BYPASS" : "MISS",
      };
      if (reqBody.stream) {
        const sse = [
          'data: {"id":"chatcmpl-mock","object":"chat.completion.chunk","choices":[{"index":0,"delta":{"content":"Mock gateway "}}]}\n\n',
          'data: {"id":"chatcmpl-mock","object":"chat.completion.chunk","choices":[{"index":0,"delta":{"content":"streaming response."}}]}\n\n',
          'data: {"id":"chatcmpl-mock","object":"chat.completion.chunk","choices":[],"usage":{"prompt_tokens":8,"completion_tokens":4,"total_tokens":12},"x_matrix":{"simulated":true,"provider":"mock","cache":"BYPASS","usage_estimated":false}}\n\n',
          "data: [DONE]\n\n",
        ].join("");
        return new Response(sse, {
          status: 200,
          headers: { ...headers, "content-type": "text/event-stream", "cache-control": "no-cache" },
        });
      }
      return Response.json(
        {
          id: "chatcmpl-mock",
          object: "chat.completion",
          choices: [{ index: 0, message: { role: "assistant", content: "Mock gateway response." } }],
          usage: { prompt_tokens: 8, completion_tokens: 4, total_tokens: 12 },
          x_matrix: { simulated: true, provider: "mock", cache: "MISS" },
        },
        { status: 200, headers },
      );
    }
    if (method === "POST" && cleanPath === "/api/v1/gateway/keys") {
      if (ctx) mockGate("POST", cleanPath, ctx);
      const wanted = (body && typeof body === "object" ? body : {}) as Record<string, unknown>;
      const refused = mockCacheModeRefusal(wanted);
      if (refused) return Response.json({ detail: refused }, { status: 422 });
      return Response.json(createMockGatewayKey(wanted), { status: 201 });
    }
    if (method === "PATCH" && /^\/api\/v1\/gateway\/keys\/[^/]+$/.test(cleanPath)) {
      if (ctx) mockGate("PATCH", cleanPath, ctx);
      const wanted = (body && typeof body === "object" ? body : {}) as Record<string, unknown>;
      const refused = mockCacheModeRefusal(wanted);
      if (refused) return Response.json({ detail: refused }, { status: 422 });
      const key = updateMockGatewayKey(cleanPath.split("/").pop() ?? "", wanted);
      return key ? Response.json({ key }) : Response.json({ detail: "key not found" }, { status: 404 });
    }
    if (method === "DELETE" && /^\/api\/v1\/gateway\/keys\/[^/]+$/.test(cleanPath)) {
      if (ctx) mockGate("DELETE", cleanPath, ctx);
      const id = cleanPath.split("/").pop() ?? "";
      if (!revokeMockGatewayKey(id)) return Response.json({ detail: "not found" }, { status: 404 });
      return new Response(null, { status: 204 });
    }
    const out = await mockSend(method, path, body, ctx, params);
    if (out === NO_CONTENT) return new Response(null, { status: 204 });
    const login = path.replace(/\/+$/, "") === "/api/v1/auth/login";
    if (out === MEMBER_ACCEPTED) return Response.json(out, { status: 202 });
    return Response.json(out, { status: method === "POST" && !login ? 201 : 200 });
  } catch (e) {
    if (e instanceof ApiError) {
      const isJson = e.body.startsWith("{");
      const headers: Record<string, string> = { "content-type": "application/json" };
      if (e.retryAfter !== undefined) headers["retry-after"] = String(e.retryAfter);
      if (e.status === 401) headers["www-authenticate"] = "Bearer";
      return new Response(isJson ? e.body : JSON.stringify({ detail: e.body }), { status: e.status, headers });
    }
    throw e;
  }
}
