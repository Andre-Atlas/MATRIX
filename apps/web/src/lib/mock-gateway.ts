import type {
  GatewayLogEntry,
  GatewayProviderStats,
  GatewayProviderStatus,
  GatewayRoutingRule,
  GatewaySemanticCacheState,
  GatewayStats,
  GatewayVirtualKey,
  GatewayVirtualKeyCreateResponse,
  GatewayVirtualKeysResponse,
} from "./types";

export const MOCK_GATEWAY_STATS: GatewayStats = {
  total_requests: 148290,
  cache_hits: 56943,
  cache_hit_rate: 0.384, // 38.4%
  saved_cost_usd: 1248.65,
  total_cost_usd: 3412.8,
  latency_p50_ms: 185,
  latency_p99_ms: 920,
  avg_latency_ms: 245,
  active_providers: 5,
  healthy_providers: 3,
  fallback_events_24h: 38,
  throughput_rpm: 620,
  requests_by_status: {
    CACHE_HIT: 56943,
    DIRECT: 88120,
    FALLBACK: 3180,
    ERROR: 47,
  },
  // M1 fields. Every call of the fixture is simulated (MATRIX_MOCK), so the screen shows the marker.
  window_hours: 24,
  window_start: "2026-11-09T14:15:00Z",
  generated_at: "2026-11-10T14:15:00Z",
  simulated_requests: 148290,
  unattributed_errors: 2,
  cache: {
    hits: 56943,
    semantic_hits: 1208,
    requests: 148290,
    hit_rate: 0.384,
    latency_p50_ms: 9,
    latency_p99_ms: 31,
    latency_samples: 5000,
    latency_sampled: true,
  },
  providers: [
    mockProviderStats("OpenAI Platform", 41200, 41180, 20, 210, 890, "CLOSED"),
    mockProviderStats("Anthropic Claude API", 30110, 30095, 15, 320, 1150, "CLOSED"),
    mockProviderStats("Google Vertex AI", 12400, 12398, 2, 175, 780, "CLOSED"),
    mockProviderStats("Groq Cloud (LPU)", 7600, 7592, 8, 85, 420, "HALF_OPEN"),
    mockProviderStats("Self-Hosted vLLM (H100 Cluster)", 37, 0, 0, null, null, "OPEN"),
  ],
};

function mockProviderStats(
  name: string,
  requests: number,
  successes: number,
  errors: number,
  p50: number | null,
  p99: number | null,
  circuit: string,
): GatewayProviderStats {
  const decided = successes + errors;
  return {
    name,
    requests,
    successes,
    errors,
    error_rate: decided ? Math.round((errors / decided) * 10000) / 10000 : null,
    availability: decided ? Math.round((successes / decided) * 10000) / 10000 : null,
    latency_p50_ms: p50,
    latency_p99_ms: p99,
    latency_samples: Math.min(successes, 5000),
    latency_sampled: successes > 5000,
    simulated: requests > 0 ? true : null,
    simulated_requests: requests,
    circuit_breaker: circuit,
  };
}

export const MOCK_GATEWAY_PROVIDERS: GatewayProviderStatus[] = [
  {
    id: "prov-openai",
    name: "OpenAI Platform",
    provider: "openai",
    endpoint: "https://api.openai.com/v1",
    model_count: 5,
    models: ["gpt-4o", "gpt-4o-mini", "o1-preview", "o1-mini", "text-embedding-3-large"],
    status: "healthy",
    circuit_state: "closed",
    failure_count: 0,
    failure_threshold: 5,
    latency_p50_ms: 210,
    latency_p99_ms: 890,
    uptime_percentage: 99.98,
    last_checked_at: "2026-11-10T14:15:00Z",
    weight: 100,
  },
  {
    id: "prov-anthropic",
    name: "Anthropic Claude API",
    provider: "anthropic",
    endpoint: "https://api.anthropic.com/v1",
    model_count: 3,
    models: ["claude-3-5-sonnet-20241022", "claude-3-5-haiku-20241022", "claude-3-opus-20240229"],
    status: "healthy",
    circuit_state: "closed",
    failure_count: 1,
    failure_threshold: 5,
    latency_p50_ms: 320,
    latency_p99_ms: 1150,
    uptime_percentage: 99.95,
    last_checked_at: "2026-11-10T14:15:00Z",
    weight: 90,
  },
  {
    id: "prov-vertex",
    name: "Google Vertex AI",
    provider: "google",
    endpoint: "https://us-central1-aiplatform.googleapis.com",
    model_count: 4,
    models: ["gemini-1.5-pro-002", "gemini-1.5-flash-002", "gemini-2.0-flash-exp", "text-embedding-004"],
    status: "healthy",
    circuit_state: "closed",
    failure_count: 0,
    failure_threshold: 5,
    latency_p50_ms: 175,
    latency_p99_ms: 780,
    uptime_percentage: 99.99,
    last_checked_at: "2026-11-10T14:15:00Z",
    weight: 85,
  },
  {
    id: "prov-groq",
    name: "Groq Cloud (LPU)",
    provider: "groq",
    endpoint: "https://api.groq.com/openai/v1",
    model_count: 3,
    models: ["llama-3.3-70b-versatile", "llama-3.1-8b-instant", "mixtral-8x7b-32768"],
    status: "degraded",
    circuit_state: "half_open",
    failure_count: 3,
    failure_threshold: 5,
    latency_p50_ms: 85,
    latency_p99_ms: 420,
    uptime_percentage: 98.42,
    last_checked_at: "2026-11-10T14:14:40Z",
    error_message: "Rate limit spikes (HTTP 429) on region us-west-1. Canary probing active (10% traffic).",
    weight: 40,
  },
  {
    id: "prov-deepseek-vllm",
    name: "Self-Hosted vLLM (H100 Cluster)",
    provider: "vllm",
    endpoint: "http://vllm-cluster.internal:8000/v1",
    model_count: 2,
    models: ["deepseek-v3", "qwen2.5-coder-32b"],
    status: "outage",
    circuit_state: "open",
    failure_count: 8,
    failure_threshold: 5,
    latency_p50_ms: 5400,
    latency_p99_ms: 12500,
    uptime_percentage: 94.1,
    last_checked_at: "2026-11-10T14:15:10Z",
    error_message: "Connection refused: pod vllm-h100-worker-03 evicted. Circuit breaker open.",
    weight: 0,
  },
  // The two providers the playground may call (W1, ciclo 10): the local Ollama and the simulated one.
  {
    id: "prov-ollama",
    name: "Ollama (local)",
    provider: "ollama",
    endpoint: "http://127.0.0.1:11434",
    model_count: 4,
    models: ["qwen2.5:7b", "qwen2.5:0.5b", "llama3.2:1b", "all-minilm"],
    status: "healthy",
    circuit_state: "closed",
    failure_count: 0,
    failure_threshold: 5,
    latency_p50_ms: 640,
    latency_p99_ms: 2900,
    uptime_percentage: 100,
    last_checked_at: "2026-11-10T14:15:00Z",
    weight: 100,
    simulated: false,
  },
  {
    id: "prov-mock",
    name: "Mock provider",
    provider: "mock",
    model_count: 2,
    models: ["mock-gpt-4o", "mock-fast"],
    status: "healthy",
    circuit_state: "closed",
    failure_count: 0,
    failure_threshold: 5,
    latency_p50_ms: 2,
    latency_p99_ms: 5,
    uptime_percentage: 100,
    last_checked_at: "2026-11-10T14:15:00Z",
    weight: 0,
    simulated: true,
  },
];

export const MOCK_GATEWAY_ROUTING_RULES: GatewayRoutingRule[] = [
  {
    id: "rule-code-agent",
    name: "Production Code & Agent Reasoning",
    description: "Prioritizes Claude 3.5 Sonnet for code synthesis with fallback to GPT-4o.",
    match_pattern: "code-agent-*",
    primary_provider: "anthropic",
    primary_model: "claude-3-5-sonnet-20241022",
    normalized_cache_enabled: true,
    cache_similarity_threshold: 0.94,
    rate_limit_rpm: 1200,
    retry_count: 2,
    timeout_ms: 6000,
    is_active: true,
    fallback_chain: [
      {
        provider: "openai",
        model: "gpt-4o",
        priority: 1,
        max_retries: 2,
        timeout_ms: 4500,
      },
      {
        provider: "google",
        model: "gemini-1.5-pro-002",
        priority: 2,
        max_retries: 1,
        timeout_ms: 5000,
      },
    ],
  },
  {
    id: "rule-fast-interactive",
    name: "Ultra-Low Latency Conversational",
    description: "Routes real-time chat through Groq LPU, falling back to GPT-4o-mini and Gemini Flash.",
    match_pattern: "fast-chat-*",
    primary_provider: "groq",
    primary_model: "llama-3.3-70b-versatile",
    normalized_cache_enabled: true,
    cache_similarity_threshold: 0.88,
    rate_limit_rpm: 3000,
    retry_count: 1,
    timeout_ms: 2500,
    is_active: true,
    fallback_chain: [
      {
        provider: "openai",
        model: "gpt-4o-mini",
        priority: 1,
        max_retries: 2,
        timeout_ms: 2500,
      },
      {
        provider: "google",
        model: "gemini-1.5-flash-002",
        priority: 2,
        max_retries: 2,
        timeout_ms: 2500,
      },
    ],
  },
  {
    id: "rule-oss-heavy",
    name: "Private Cluster Batch & DeepSeek",
    description: "Routes private data to internal vLLM cluster. Fallback diverted while cluster is recovering.",
    match_pattern: "internal-heavy-*",
    primary_provider: "vllm",
    primary_model: "deepseek-v3",
    normalized_cache_enabled: false,
    cache_similarity_threshold: 0.9,
    rate_limit_rpm: 800,
    retry_count: 2,
    timeout_ms: 8000,
    is_active: true,
    fallback_chain: [
      {
        provider: "anthropic",
        model: "claude-3-5-sonnet-20241022",
        priority: 1,
        max_retries: 2,
        timeout_ms: 6000,
      },
    ],
  },
  {
    id: "rule-embeddings",
    name: "High-Throughput Vector Embeddings",
    description: "High-precision embeddings with exact and approximate vector cache hits.",
    match_pattern: "embeddings-*",
    primary_provider: "openai",
    primary_model: "text-embedding-3-large",
    normalized_cache_enabled: true,
    cache_similarity_threshold: 0.98,
    rate_limit_rpm: 5000,
    retry_count: 3,
    timeout_ms: 2000,
    is_active: true,
    fallback_chain: [
      {
        provider: "google",
        model: "text-embedding-004",
        priority: 1,
        max_retries: 2,
        timeout_ms: 2000,
      },
    ],
  },
];

export const MOCK_GATEWAY_LOGS: GatewayLogEntry[] = [
  {
    id: "gw-log-101",
    timestamp: "2026-11-10T14:15:42Z",
    request_id: "req-gw-a9b1c2d3",
    route_name: "Production Code & Agent Reasoning",
    requested_model: "claude-3-5-sonnet-20241022",
    served_model: "claude-3-5-sonnet-20241022",
    provider: "anthropic",
    status: "CACHE_HIT",
    cache_hit: true,
    fallback_triggered: false,
    status_code: 200,
    latency_ms: 12,
    prompt_tokens: 1840,
    completion_tokens: 620,
    total_tokens: 2460,
    cost_usd: 0.0,
    saved_cost_usd: 0.0148,
    cache_score: 0.978,
    cache_kind: "semantic",
    client_ip: "10.0.4.12",
  },
  {
    id: "gw-log-102",
    timestamp: "2026-11-10T14:15:39Z",
    request_id: "req-gw-f4e3d2c1",
    route_name: "Ultra-Low Latency Conversational",
    requested_model: "llama-3.3-70b-versatile",
    served_model: "gpt-4o-mini",
    provider: "openai",
    status: "FALLBACK",
    cache_hit: false,
    fallback_triggered: true,
    fallback_chain_traversed: ["groq (HTTP 429) -> openai (HTTP 200)"],
    status_code: 200,
    latency_ms: 380,
    prompt_tokens: 640,
    completion_tokens: 180,
    total_tokens: 820,
    cost_usd: 0.00021,
    saved_cost_usd: 0.0,
    client_ip: "10.0.2.88",
  },
  {
    id: "gw-log-103",
    timestamp: "2026-11-10T14:15:31Z",
    request_id: "req-gw-11223344",
    route_name: "Production Code & Agent Reasoning",
    requested_model: "claude-3-5-sonnet-20241022",
    served_model: "claude-3-5-sonnet-20241022",
    provider: "anthropic",
    status: "DIRECT",
    cache_hit: false,
    fallback_triggered: false,
    status_code: 200,
    latency_ms: 412,
    prompt_tokens: 3120,
    completion_tokens: 840,
    total_tokens: 3960,
    cost_usd: 0.02196,
    saved_cost_usd: 0.0,
    client_ip: "10.0.4.15",
  },
  {
    id: "gw-log-104",
    timestamp: "2026-11-10T14:15:25Z",
    request_id: "req-gw-99887766",
    route_name: "High-Throughput Vector Embeddings",
    requested_model: "text-embedding-3-large",
    served_model: "text-embedding-3-large",
    provider: "openai",
    status: "CACHE_HIT",
    cache_hit: true,
    fallback_triggered: false,
    status_code: 200,
    latency_ms: 8,
    prompt_tokens: 512,
    completion_tokens: 0,
    total_tokens: 512,
    cost_usd: 0.0,
    saved_cost_usd: 0.00007,
    cache_score: null,
    cache_kind: "exact",
    client_ip: "10.0.1.200",
  },
  {
    id: "gw-log-105",
    timestamp: "2026-11-10T14:15:18Z",
    request_id: "req-gw-77665544",
    route_name: "Private Cluster Batch & DeepSeek",
    requested_model: "deepseek-v3",
    served_model: "claude-3-5-sonnet-20241022",
    provider: "anthropic",
    status: "FALLBACK",
    cache_hit: false,
    fallback_triggered: true,
    fallback_chain_traversed: ["vllm (Circuit OPEN) -> anthropic (HTTP 200)"],
    status_code: 200,
    latency_ms: 710,
    prompt_tokens: 4200,
    completion_tokens: 1450,
    total_tokens: 5650,
    cost_usd: 0.03435,
    saved_cost_usd: 0.0,
    client_ip: "10.0.8.44",
  },
  {
    id: "gw-log-106",
    timestamp: "2026-11-10T14:15:10Z",
    request_id: "req-gw-55443322",
    route_name: "Ultra-Low Latency Conversational",
    requested_model: "llama-3.3-70b-versatile",
    served_model: "llama-3.3-70b-versatile",
    provider: "groq",
    status: "DIRECT",
    cache_hit: false,
    fallback_triggered: false,
    status_code: 200,
    latency_ms: 95,
    prompt_tokens: 420,
    completion_tokens: 150,
    total_tokens: 570,
    cost_usd: 0.00034,
    saved_cost_usd: 0.0,
    client_ip: "10.0.2.14",
  },
  {
    id: "gw-log-107",
    timestamp: "2026-11-10T14:14:55Z",
    request_id: "req-gw-33221100",
    route_name: "Ultra-Low Latency Conversational",
    requested_model: "llama-3.3-70b-versatile",
    served_model: "gemini-1.5-flash-002",
    provider: "google",
    status: "FALLBACK",
    cache_hit: false,
    fallback_triggered: true,
    fallback_chain_traversed: ["groq (HTTP 429) -> openai (Timeout) -> google (HTTP 200)"],
    status_code: 200,
    latency_ms: 540,
    prompt_tokens: 890,
    completion_tokens: 320,
    total_tokens: 1210,
    cost_usd: 0.00015,
    saved_cost_usd: 0.0,
    client_ip: "10.0.2.55",
  },
  {
    id: "gw-log-108",
    timestamp: "2026-11-10T14:14:48Z",
    request_id: "req-gw-22110099",
    route_name: "Production Code & Agent Reasoning",
    requested_model: "claude-3-5-sonnet-20241022",
    served_model: "claude-3-5-sonnet-20241022",
    provider: "anthropic",
    status: "CACHE_HIT",
    cache_hit: true,
    fallback_triggered: false,
    status_code: 200,
    latency_ms: 14,
    prompt_tokens: 2150,
    completion_tokens: 480,
    total_tokens: 2630,
    cost_usd: 0.0,
    saved_cost_usd: 0.01365,
    cache_score: 0.965,
    cache_kind: "semantic",
    client_ip: "10.0.4.19",
  },
  {
    id: "gw-log-109",
    timestamp: "2026-11-10T14:14:30Z",
    request_id: "req-gw-11009988",
    route_name: "High-Throughput Vector Embeddings",
    requested_model: "text-embedding-3-large",
    served_model: "text-embedding-3-large",
    provider: "openai",
    status: "DIRECT",
    cache_hit: false,
    fallback_triggered: false,
    status_code: 200,
    latency_ms: 92,
    prompt_tokens: 1024,
    completion_tokens: 0,
    total_tokens: 1024,
    cost_usd: 0.00013,
    saved_cost_usd: 0.0,
    client_ip: "10.0.1.200",
  },
  {
    id: "gw-log-110",
    timestamp: "2026-11-10T14:14:12Z",
    request_id: "req-gw-00998877",
    route_name: "Private Cluster Batch & DeepSeek",
    requested_model: "deepseek-v3",
    served_model: "deepseek-v3",
    provider: "vllm",
    status: "ERROR",
    cache_hit: false,
    fallback_triggered: false,
    status_code: 503,
    latency_ms: 3200,
    prompt_tokens: 1200,
    completion_tokens: 0,
    total_tokens: 1200,
    cost_usd: 0.0,
    saved_cost_usd: 0.0,
    error_message: "HTTP 503 Service Unavailable: upstream connection refused",
    client_ip: "10.0.8.44",
  },
];

export function getMockGatewayStats(params?: Record<string, string | number | undefined>): GatewayStats {
  const w = Number(params?.window_hours);
  // The fixture does not change with the window; only the echoed window does (as the server would).
  return Number.isInteger(w) && w >= 1 && w <= 720 ? { ...MOCK_GATEWAY_STATS, window_hours: w } : MOCK_GATEWAY_STATS;
}

export function getMockGatewayProviders(): GatewayProviderStatus[] {
  return MOCK_GATEWAY_PROVIDERS;
}

export function getMockGatewayRules(): GatewayRoutingRule[] {
  return MOCK_GATEWAY_ROUTING_RULES;
}

export function getMockGatewayLogs(params?: Record<string, string | number | undefined>): {
  logs: GatewayLogEntry[];
  total: number;
  next_cursor: string | null;
} {
  let logs = [...MOCK_GATEWAY_LOGS];

  if (params?.request_id) logs = logs.filter((l) => (l.request_id ?? l.id) === params.request_id);

  if (params?.status && params.status !== "all") {
    logs = logs.filter((l) => l.status === params.status);
  }

  if (params?.provider && params.provider !== "all") {
    logs = logs.filter((l) => l.provider === params.provider);
  }

  if (params?.search) {
    const q = String(params.search).toLowerCase().trim();
    logs = logs.filter(
      (l) =>
        (l.route_name ?? "").toLowerCase().includes(q) ||
        (l.requested_model ?? l.model ?? "").toLowerCase().includes(q) ||
        (l.served_model ?? l.model ?? "").toLowerCase().includes(q) ||
        (l.request_id ?? l.id).toLowerCase().includes(q) ||
        (l.provider ?? "").toLowerCase().includes(q),
    );
  }

  const limit = Math.min(100, Math.max(1, Number(params?.limit ?? 50)));
  const offset = Number(params?.cursor ?? 0) || 0;
  const slice = logs.slice(offset, offset + limit);

  return {
    logs: slice,
    total: logs.length,
    next_cursor: offset + limit < logs.length ? String(offset + limit) : null,
  };
}

const MOCK_VIRTUAL_KEYS: GatewayVirtualKey[] = [
  {
    id: "vk-demo-1",
    name: "playground-local",
    prefix: "1a2b3c4d",
    display: "mxv_1a2b3c4d_…",
    status: "active",
    created_at: "2026-12-16T18:00:00Z",
    created_by: "user-admin-01",
    last_used_at: null,
    revoked_at: null,
    expires_at: null,
    limits: { rpm: 60, tpm: 20000, budget_usd: 0, budget_tokens: 1000000 },
    usage: { spent_usd: 0, spent_tokens: 1240, requests: 3 },
    allowed_models: ["local", "qwen2.5:0.5b"],
    cache_mode: "exact",
  },
  {
    // Set while the operator had the semantic cache on: with it off, the key works as `exact`.
    id: "vk-demo-2",
    name: "faq-bot",
    prefix: "5e6f7a8b",
    display: "mxv_5e6f7a8b_…",
    status: "active",
    created_at: "2026-12-20T14:00:00Z",
    created_by: "user-admin-01",
    last_used_at: null,
    revoked_at: null,
    expires_at: null,
    limits: { rpm: null, tpm: null, budget_usd: null, budget_tokens: null },
    usage: { spent_usd: 0, spent_tokens: 0, requests: 0 },
    allowed_models: null,
    cache_mode: "semantic",
  },
];

/** Off, like the default of the server. */
const MOCK_SEMANTIC_CACHE: GatewaySemanticCacheState = {
  enabled: false,
  threshold: 0.95,
  reason:
    "cache_mode 'semantic' is switched off on this server: with the local all-minilm no similarity threshold avoided every wrong hit on the Portuguese test pairs (docs/semantic-cache.md). An operator who accepts that can set MATRIX_GATEWAY_SEMANTIC_ENABLED=true.",
};

export function listMockGatewayKeys(): GatewayVirtualKeysResponse {
  return { items: [...MOCK_VIRTUAL_KEYS], total: MOCK_VIRTUAL_KEYS.length, semantic_cache: MOCK_SEMANTIC_CACHE };
}

/** The reason a request with this `cache_mode` is refused, as the server words it. */
export function mockCacheModeRefusal(body: Record<string, unknown>): string | null {
  return body.cache_mode === "semantic" && !MOCK_SEMANTIC_CACHE.enabled ? MOCK_SEMANTIC_CACHE.reason : null;
}

const cacheModeOf = (raw: unknown): GatewayVirtualKey["cache_mode"] =>
  raw === "off" || raw === "semantic" ? raw : "exact";

export function updateMockGatewayKey(keyId: string, body: Record<string, unknown>): GatewayVirtualKey | null {
  const at = MOCK_VIRTUAL_KEYS.findIndex((k) => k.id === keyId);
  if (at < 0) return null;
  MOCK_VIRTUAL_KEYS[at] = { ...MOCK_VIRTUAL_KEYS[at], cache_mode: cacheModeOf(body.cache_mode) };
  return MOCK_VIRTUAL_KEYS[at];
}

export function createMockGatewayKey(body: Record<string, unknown>): GatewayVirtualKeyCreateResponse {
  const suffix = Math.random().toString(16).slice(2, 10).padEnd(8, "0");
  const secret = `mxv_${suffix}_mocksecret0123456789abcdef`;
  const key: GatewayVirtualKey = {
    id: `vk-${Date.now()}`,
    name: String(body.name ?? "key"),
    prefix: suffix,
    display: `mxv_${suffix}_…`,
    status: "active",
    created_at: new Date().toISOString(),
    created_by: "user-admin-01",
    last_used_at: null,
    revoked_at: null,
    expires_at: typeof body.expires_at === "string" ? body.expires_at : null,
    limits: {
      rpm: typeof body.rpm_limit === "number" ? body.rpm_limit : null,
      tpm: typeof body.tpm_limit === "number" ? body.tpm_limit : null,
      budget_usd: typeof body.budget_usd === "number" ? body.budget_usd : null,
      budget_tokens: typeof body.budget_tokens === "number" ? body.budget_tokens : null,
    },
    usage: { spent_usd: 0, spent_tokens: 0, requests: 0 },
    allowed_models: Array.isArray(body.allowed_models)
      ? body.allowed_models.map((m) => String(m))
      : null,
    cache_mode: cacheModeOf(body.cache_mode),
  };
  MOCK_VIRTUAL_KEYS.unshift(key);
  return { key, secret };
}

export function revokeMockGatewayKey(keyId: string): boolean {
  const found = MOCK_VIRTUAL_KEYS.find((k) => k.id === keyId);
  if (!found) return false;
  found.status = "revoked";
  found.revoked_at = new Date().toISOString();
  return true;
}
