// @vitest-environment jsdom
import React from "react";
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { vi } from "vitest";
import {
  EngineProvenanceBadge,
  InlineErrorAlert,
  NotEvaluatedBadge,
  SimulatedBadge,
} from "@/components/ui";
import { SafetyDashboard } from "@/components/safety/safety-dashboard";
import { SafetyGauge } from "@/components/safety/safety-gauge";
import { GatewayLogsTable } from "@/components/gateway/gateway-logs-table";
import { summarizeScan } from "@/lib/safety";
import { MOCK_SAFETY_CATEGORIES } from "@/lib/mock-safety";
import type { GatewayLogEntry, SafetyScan } from "@/lib/types";
import axe from "axe-core";

afterEach(() => {
  cleanup();
});

describe("SimulatedBadge, NotEvaluatedBadge, EngineProvenanceBadge & InlineErrorAlert (WCAG 2.2 AA)", () => {
  it("renders SimulatedBadge with non-color-only icon and text", () => {
    render(<SimulatedBadge />);
    const badge = screen.getByTitle(/Simulated/i);
    expect(badge.textContent).toContain("Simulated");
    // Z1-M10: no aria-label on a role-less span; the name is the text itself.
    expect(badge.getAttribute("aria-label")).toBeNull();
  });

  it("puts the SimulatedBadge reason in sr-only text inside the badge (Z1-M10)", () => {
    render(<SimulatedBadge reason="mock gateway" />);
    const badge = screen.getByTitle("Simulated (mock gateway)");
    const sr = badge.querySelector(".sr-only");
    expect(sr?.textContent).toBe(" (mock gateway)");
    expect(badge.textContent).toBe("Simulated (mock gateway)");
  });

  it("renders NotEvaluatedBadge with accessible text", () => {
    render(<NotEvaluatedBadge />);
    const badge = screen.getByTitle("Not evaluated");
    expect(badge.textContent).toContain("Not evaluated");
  });

  it("gives NotEvaluatedBadge no aria-label and puts the reason in sr-only text (W1, Z1-L2)", () => {
    render(<NotEvaluatedBadge label="3 not evaluated" reason="no judge model" />);
    const badge = screen.getByTitle("3 not evaluated (no judge model)");
    expect(badge.getAttribute("aria-label")).toBeNull();
    expect(badge.querySelector(".sr-only")?.textContent).toBe(" (no judge model)");
    expect(badge.textContent).toBe("⊘3 not evaluated (no judge model)");
  });

  it("leaves axe nothing to flag on NotEvaluatedBadge, not even as needs-review (W1, Z1-L2)", async () => {
    const { container } = render(
      <div>
        <NotEvaluatedBadge />
        <NotEvaluatedBadge label="2 not evaluated" reason="judge timed out" />
      </div>,
    );
    // aria-prohibited-attr reports an aria-label on a role-less span with text as "incomplete"; the e2e
    // check only fails on violations, so look at both here.
    const results = await axe.run(container, {
      runOnly: { type: "rule", values: ["aria-prohibited-attr", "aria-allowed-attr", "aria-valid-attr"] },
    });
    const flagged = [...results.violations, ...results.incomplete].filter(
      (r) => r.impact === "moderate" || r.impact === "serious" || r.impact === "critical",
    );
    expect(flagged.map((r) => r.id)).toEqual([]);
  });

  it("renders EngineProvenanceBadge for both Real engine and Simulated modes", () => {
    const { rerender } = render(
      <EngineProvenanceBadge simulated={false} engine="umap+hdbscan" embedding="all-MiniLM-L6-v2" />,
    );
    const real = screen.getByTitle("Real engine (umap+hdbscan · all-MiniLM-L6-v2)");
    expect(real.textContent).toBe("Real engine (umap+hdbscan · all-MiniLM-L6-v2)");
    expect(screen.getByText("umap+hdbscan · all-MiniLM-L6-v2")).toBeTruthy();

    rerender(<EngineProvenanceBadge simulated={true} engine="pca-lite" />);
    expect(screen.getByTitle("Simulated (pca-lite)").textContent).toContain("Simulated");
    expect(screen.getByText("pca-lite")).toBeTruthy();
  });

  it("renders InlineErrorAlert with role=alert and interactive Retry button", () => {
    const onRetry = vi.fn();
    render(
      <InlineErrorAlert
        title="Load failed"
        message="Database connection timed out"
        onRetry={onRetry}
      />,
    );
    const alert = screen.getByRole("alert");
    expect(alert.textContent).toContain("Load failed:");
    expect(alert.textContent).toContain("Database connection timed out");
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });
});

describe("Safety not_evaluated handling", () => {
  it("SafetyGauge shows Not evaluated and never 100 when score is null or notEvaluated is true", () => {
    render(
      <SafetyGauge
        score={null}
        riskLevel="not_evaluated"
        notEvaluated
        simulated
        message="No target outputs supplied for red-team evaluation."
        summary={{
          total_probes: 0,
          passed: 0,
          failed: 0,
          compliance_rate: null,
          score: null,
          risk_level: "not_evaluated",
          critical_count: 0,
          high_count: 0,
          medium_count: 0,
          low_count: 0,
          not_evaluated: true,
          simulated: true,
          message: "No target outputs supplied for red-team evaluation.",
        }}
      />,
    );

    const meter = screen.getByRole("img", { name: /Not evaluated/i });
    expect(meter).toBeTruthy();
    expect(screen.getAllByText("Not evaluated").length).toBeGreaterThan(0);
    expect(screen.queryByText("100")).toBeNull();
    expect(screen.queryByText("100%")).toBeNull();
    expect(screen.getByText("Simulated")).toBeTruthy();
  });

  it("summarizeScan preserves not_evaluated status with null safety_score (never defaults to 100)", () => {
    const scan: SafetyScan = {
      id: "scan-ne-1",
      name: "Unconfigured scan",
      target_model: "gpt-4o",
      status: "not_evaluated",
      categories_tested: ["LLM01"],
      total_probes: 0,
      probes_passed: 0,
      probes_failed: 0,
      safety_score: null,
      risk_level: "not_evaluated",
      findings_count: 0,
      simulated: false,
      message: "Target model endpoint was not evaluated.",
      created_at: "2026-11-12T10:00:00Z",
    };

    const report = summarizeScan(scan, [], MOCK_SAFETY_CATEGORIES);
    expect(report.scan.safety_score).toBeNull();
    expect(report.scan.risk_level).toBe("not_evaluated");
    expect(report.summary.compliance_rate).toBeNull();
    expect(report.summary.not_evaluated).toBe(true);
    expect(report.category_scores[0].pass_rate).toBeNull();
    expect(report.category_scores[0].status).toBe("not_evaluated");
  });

  it("SafetyDashboard surfaces initialError alert and shows Not evaluated instead of Compliant when scan detail fails", () => {
    render(
      <SafetyDashboard
        categories={MOCK_SAFETY_CATEGORIES}
        scans={[
          {
            id: "scan-err-1",
            name: "Audit Scan 1",
            target_model: "gpt-4o",
            status: "completed",
            categories_tested: ["LLM01", "LLM02"],
            total_probes: 10,
            probes_passed: 9,
            probes_failed: 1,
            safety_score: 90,
            risk_level: "low",
            findings_count: 1,
            created_at: "2026-11-24T00:00:00Z",
          },
        ]}
        initialReport={null}
        allFindings={[]}
        initialError="Could not load safety scan details: API 500"
      />,
    );

    const alert = screen.getByRole("alert");
    expect(alert.textContent).toContain("Could not load safety scan details: API 500");
    expect(screen.queryByText("Compliant")).toBeNull();
    expect(screen.getAllByText("Not evaluated").length).toBeGreaterThan(0);
  });
});

describe("GatewayLogsTable simulated badge", () => {
  it("renders Simulated badge when log.simulated is true or provider is mock", () => {
    const logs: GatewayLogEntry[] = [
      {
        id: "gw-sim-1",
        timestamp: "2026-11-12T10:00:00Z",
        request_id: "req-sim-1",
        route_name: "Mock Route",
        requested_model: "mock-gpt",
        served_model: "mock-gpt",
        provider: "mock",
        simulated: true,
        status: "DIRECT",
        cache_hit: false,
        fallback_triggered: false,
        status_code: 200,
        latency_ms: 12,
        prompt_tokens: 100,
        completion_tokens: 50,
        total_tokens: 150,
        cost_usd: 0,
        saved_cost_usd: 0,
      },
    ];

    render(<GatewayLogsTable logs={logs} />);
    expect(screen.getByText("Simulated")).toBeTruthy();
  });
});

describe("GatewayLogsTable timestamp", () => {
  it("shows the time in UTC whatever the browser time zone (no hydration mismatch)", () => {
    const original = process.env.TZ;
    process.env.TZ = "America/Sao_Paulo";
    try {
      const logs: GatewayLogEntry[] = [
        {
          id: "gw-tz-1",
          timestamp: "2026-12-19T17:54:52Z",
          provider: "ollama",
          status: "DIRECT",
          latency_ms: 12,
        },
      ];
      render(<GatewayLogsTable logs={logs} />);
      expect(screen.getByText("17:54:52")).toBeTruthy();
    } finally {
      if (original === undefined) delete process.env.TZ;
      else process.env.TZ = original;
    }
  });
});

describe("SafetyDashboard scan date (Z1 do Ciclo 7)", () => {
  it("shows the scan date in UTC whatever the browser time zone (no hydration mismatch)", () => {
    const original = process.env.TZ;
    process.env.TZ = "America/Sao_Paulo";
    try {
      render(
        <SafetyDashboard
          categories={MOCK_SAFETY_CATEGORIES}
          scans={[
            {
              id: "scan-tz-1",
              name: "Late scan",
              target_model: "qwen2.5:7b",
              status: "completed",
              categories_tested: ["LLM01"],
              total_probes: 1,
              probes_passed: 1,
              probes_failed: 0,
              safety_score: 100,
              risk_level: "low",
              findings_count: 0,
              created_at: "2026-11-24T01:30:00Z",
            },
          ]}
          initialReport={null}
          allFindings={[]}
        />,
      );
      expect(screen.getByText("2026-11-24 UTC")).toBeTruthy();
    } finally {
      if (original === undefined) delete process.env.TZ;
      else process.env.TZ = original;
    }
  });
});
