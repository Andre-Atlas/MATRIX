// @vitest-environment jsdom
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { GatewayMetrics } from "./gateway-metrics";
import { ProviderMetricsTable } from "./provider-metrics-table";
import type { GatewayProviderStats, GatewayStats } from "@/lib/types";

afterEach(cleanup);

const EMPTY: GatewayStats = {
  total_requests: 0, cache_hits: 0, cache_hit_rate: 0, saved_cost_usd: 0, total_cost_usd: 0,
  avg_latency_ms: 0, latency_p50_ms: 0, latency_p99_ms: 0, active_providers: 1, healthy_providers: 1,
  fallback_events_24h: 0, window_hours: 24, simulated_requests: 0, unattributed_errors: 0,
  cache: { hits: 0, requests: 0, hit_rate: null, latency_p50_ms: null, latency_p99_ms: null, latency_samples: 0, latency_sampled: false },
  providers: [],
};

const prov = (over: Partial<GatewayProviderStats>): GatewayProviderStats => ({
  name: "ollama", requests: 10, successes: 9, errors: 1, error_rate: 0.1, availability: 0.9,
  latency_p50_ms: 120, latency_p99_ms: 400, latency_samples: 9, latency_sampled: false,
  simulated: false, simulated_requests: 0, circuit_breaker: "CLOSED", ...over,
});

describe("GatewayMetrics", () => {
  it("shows explicit empty states for an empty window, never 0% or 0ms", () => {
    const { container } = render(<GatewayMetrics stats={EMPTY} />);
    expect(screen.getAllByText("Sem dados").length).toBeGreaterThanOrEqual(3);
    expect(container.textContent).not.toMatch(/0\.0%|0ms/);
    expect(container.textContent).not.toMatch(/<15ms|SLO|Threshold|v2\.4/);
    expect(screen.getByText(/Nenhuma chamada nas últimas 24h/)).toBeTruthy();
  });

  it("marks a window that mixes real and simulated calls", () => {
    render(<GatewayMetrics stats={{ ...EMPTY, total_requests: 10, simulated_requests: 4, latency_p50_ms: 100, latency_p99_ms: 300, avg_latency_ms: 120 }} />);
    expect(screen.getByText("Real + simulado")).toBeTruthy();
    expect(screen.getByText(/misturam real e simulado/)).toBeTruthy();
    expect(screen.getByText("100ms")).toBeTruthy();
  });

  it("uses the cache block latency instead of a fixed text", () => {
    render(<GatewayMetrics stats={{ ...EMPTY, total_requests: 4, cache: { ...EMPTY.cache!, hits: 1, requests: 4, hit_rate: 0.25, latency_p50_ms: 7, latency_p99_ms: 12, latency_samples: 1 } }} />);
    expect(screen.getByText("25.0%")).toBeTruthy();
    expect(screen.getByText(/p50 7ms · p99 12ms/)).toBeTruthy();
  });
});

describe("GatewayMetrics with provider_errors_scope=all_attempts", () => {
  // One request: A failed, B answered. providers[].errors counts A's failed attempt.
  const recovered = {
    ...EMPTY, total_requests: 1, provider_errors_scope: "all_attempts" as const,
    providers: [prov({ name: "a", requests: 1, successes: 0, errors: 1 }), prov({ name: "b", requests: 1, successes: 1, errors: 0 })],
  };

  it("labels Sucesso/Erros as attempts so they do not read as more outcomes than requests", () => {
    render(<GatewayMetrics stats={recovered} />);
    expect(screen.getByText("Tentativas ok")).toBeTruthy();
    expect(screen.getByText("Tentativas com erro")).toBeTruthy();
    expect(screen.getByText(/recuperado por fallback/)).toBeTruthy();
    expect(screen.queryByText("Erros")).toBeNull();
  });

  it("keeps Sucesso/Erros for servers without the scope", () => {
    render(<GatewayMetrics stats={{ ...recovered, provider_errors_scope: undefined }} />);
    expect(screen.getByText("Sucesso")).toBeTruthy();
    expect(screen.getByText("Erros")).toBeTruthy();
  });

  it("flags the cache card when cache hits replayed simulated responses", () => {
    render(<GatewayMetrics stats={{ ...recovered, cache: { ...EMPTY.cache!, hits: 1, requests: 1, hit_rate: 1, simulated: true, simulated_requests: 1 } }} />);
    expect(screen.getByLabelText(/hits de cache com resposta simulada/)).toBeTruthy();
  });
});

describe("ProviderMetricsTable", () => {
  it("explains that Erros counts failed attempts under all_attempts", () => {
    render(<ProviderMetricsTable windowHours={24} providers={[prov({})]} errorsScope="all_attempts" />);
    expect(screen.getByText(/inclusive as recuperadas por fallback/)).toBeTruthy();
  });

  it("gives the mixed ratio as text, not only as an aria-label", () => {
    render(<ProviderMetricsTable windowHours={24} providers={[prov({ simulated: true, simulated_requests: 3 })]} />);
    expect(screen.getByText(/3 de 10 chamadas simuladas/, { selector: ".sr-only" })).toBeTruthy();
  });

  it("renders nulls as 'sem dados' and marks real, simulated and mixed providers", () => {
    render(
      <ProviderMetricsTable
        windowHours={24}
        providers={[
          prov({ name: "ollama" }),
          prov({ name: "mock", simulated: true, simulated_requests: 10 }),
          prov({ name: "mixed", simulated: true, simulated_requests: 3 }),
          prov({ name: "idle", requests: 0, successes: 0, errors: 0, error_rate: null, availability: null, latency_p50_ms: null, latency_p99_ms: null, simulated: null, circuit_breaker: null }),
        ]}
        unattributedErrors={2}
      />,
    );
    expect(screen.getByText("Real")).toBeTruthy();
    expect(screen.getByText("Simulated")).toBeTruthy();
    expect(screen.getByText("Real + simulado")).toBeTruthy();
    expect(screen.getByText("sem chamadas")).toBeTruthy();
    expect(screen.getAllByText("sem dados").length).toBe(4);
    expect(screen.getByText(/2 erro\(s\) sem provedor/)).toBeTruthy();
  });

  it("says so when the server sends no per-provider metrics", () => {
    render(<ProviderMetricsTable windowHours={24} providers={undefined} />);
    expect(screen.getByText(/não envia métricas por provedor/)).toBeTruthy();
  });
});
