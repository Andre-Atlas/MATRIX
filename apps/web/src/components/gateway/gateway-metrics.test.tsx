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

  it("separates semantic hits from exact ones, and says nothing when the server does not", () => {
    const cache = { ...EMPTY.cache!, hits: 7, requests: 10, hit_rate: 0.7 };
    const { rerender } = render(<GatewayMetrics stats={{ ...EMPTY, total_requests: 10, cache: { ...cache, semantic_hits: 2 } }} />);
    expect(screen.getByText("Exatos").nextElementSibling?.textContent).toBe("5");
    expect(screen.getByText("Semânticos").nextElementSibling?.textContent).toBe("2");
    rerender(<GatewayMetrics stats={{ ...EMPTY, total_requests: 10, cache }} />);
    expect(screen.queryByText("Semânticos")).toBeNull();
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

describe("GatewayMetrics (K0: Z1-M8 and Z1-L16)", () => {
  const busy: GatewayStats = {
    ...EMPTY, total_requests: 10, latency_p50_ms: 100, latency_p99_ms: 300, avg_latency_ms: 120,
    unattributed_errors: 1,
    providers: [prov({ name: "ollama", successes: 9, errors: 2 })],
  };

  it("labels provider outcomes as attempts, not requests", () => {
    const { container } = render(<GatewayMetrics stats={busy} />);
    expect(screen.getByText("Tentativas ok").nextElementSibling!.textContent).toBe("9");
    expect(screen.getByText("Tentativas com erro").nextElementSibling!.textContent).toBe("3");
    expect(screen.getByText(/Tentativas por provedor, sem o cache/)).toBeTruthy();
    expect(container.textContent).not.toMatch(/\bSucesso\b/);
  });

  it("labels fallbacks with min(window, 24h) and shows — when the field is missing", () => {
    const { rerender } = render(<GatewayMetrics stats={{ ...busy, window_hours: 1, fallback_events_24h: 3 }} />);
    expect(screen.getByText("Fallbacks 1h").nextElementSibling!.textContent).toBe("3");
    rerender(<GatewayMetrics stats={{ ...busy, window_hours: 168, fallback_events_24h: 3 }} />);
    expect(screen.getByText("Fallbacks 24h")).toBeTruthy();
    rerender(<GatewayMetrics stats={{ ...busy, fallback_events_24h: undefined }} />);
    expect(screen.getByText("Fallbacks 24h").nextElementSibling!.textContent).toBe("—");
  });

  it("marks simulated cache hits on the cache card", () => {
    const cache = { ...EMPTY.cache!, hits: 4, requests: 10, hit_rate: 0.4, simulated: true, simulated_requests: 1 };
    render(<GatewayMetrics stats={{ ...busy, cache }} />);
    expect(screen.getByTitle("Real + simulado (1 de 4 acertos repetiram resposta simulada)")).toBeTruthy();
  });

  it("does not call the window real when the server sends no simulation fields", () => {
    const { container } = render(<GatewayMetrics stats={{ ...busy, simulated_requests: undefined }} />);
    expect(screen.getByText(/Origem das chamadas/).textContent).toContain("—");
    expect(container.textContent).not.toMatch(/Real \+ simulado/);
  });
});

describe("ProviderMetricsTable", () => {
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
