import { describe, expect, it } from "vitest";
import {
  fallbackWindowHours,
  formatLatencyOrNull,
  formatRate,
  formatWindowHours,
  metricsProvenance,
  parseGatewayWindow,
  sumProviderOutcomes,
} from "./gateway";
import type { GatewayStats } from "./types";

describe("gateway window", () => {
  it("accepts only the offered windows and defaults to 24h", () => {
    expect(parseGatewayWindow("168")).toBe(168);
    expect(parseGatewayWindow(["720", "1"])).toBe(720);
    expect(parseGatewayWindow(undefined)).toBe(24);
    expect(parseGatewayWindow("5")).toBe(24);
    expect(parseGatewayWindow("abc")).toBe(24);
  });
  it("labels windows", () => {
    expect(formatWindowHours(1)).toBe("1h");
    expect(formatWindowHours(168)).toBe("7d");
    expect(formatWindowHours(48)).toBe("2d");
    expect(formatWindowHours(5)).toBe("5h");
  });
});

describe("null-safe formatting (no data is never 0)", () => {
  it("returns null for missing rates and latencies", () => {
    expect(formatRate(null)).toBeNull();
    expect(formatRate(Number.NaN)).toBeNull();
    expect(formatRate(0)).toBe("0.0%");
    expect(formatRate(0.98765, 2)).toBe("98.77%");
    expect(formatLatencyOrNull(null)).toBeNull();
    expect(formatLatencyOrNull(1500)).toBe("1.50s");
  });
});

describe("metricsProvenance", () => {
  it("tells none, real, simulated and mixed apart", () => {
    expect(metricsProvenance(0, 0, null)).toBe("none");
    expect(metricsProvenance(5, 0, null)).toBe("none");
    expect(metricsProvenance(10, 0, false)).toBe("real");
    expect(metricsProvenance(10, 10, true)).toBe("simulated");
    expect(metricsProvenance(10, 3, true)).toBe("mixed");
    expect(metricsProvenance(10, 3)).toBe("mixed");
    expect(metricsProvenance(10, undefined, true)).toBe("simulated");
    expect(metricsProvenance(10, undefined, false)).toBe("real");
  });
  it("is unknown, never real, when both simulation fields are missing (Z1-L16)", () => {
    expect(metricsProvenance(10, undefined)).toBe("unknown");
    expect(metricsProvenance(10, null, undefined)).toBe("unknown");
    expect(metricsProvenance(0, undefined)).toBe("none");
  });
});

describe("fallbackWindowHours", () => {
  it("is the window capped at 24h", () => {
    expect(fallbackWindowHours(1)).toBe(1);
    expect(fallbackWindowHours(24)).toBe(24);
    expect(fallbackWindowHours(168)).toBe(24);
  });
});

describe("sumProviderOutcomes", () => {
  it("adds provider outcomes and unattributed errors", () => {
    const stats = {
      total_requests: 9, cache_hit_rate: 0, avg_latency_ms: 0, unattributed_errors: 2,
      providers: [
        { name: "a", requests: 5, successes: 4, errors: 1 },
        { name: "b", requests: 2, successes: 2, errors: 0 },
      ],
    } as unknown as GatewayStats;
    expect(sumProviderOutcomes(stats)).toEqual({ successes: 6, errors: 3 });
  });
  it("is null for servers before M1", () => {
    expect(sumProviderOutcomes({ total_requests: 1, cache_hit_rate: 0, avg_latency_ms: 1 })).toBeNull();
  });
});
