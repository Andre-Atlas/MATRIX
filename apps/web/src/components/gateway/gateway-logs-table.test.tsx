// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { GatewayLogEntry } from "@/lib/types";
import { GatewayLogsTable } from "./gateway-logs-table";

afterEach(cleanup);

// The shape of GET /api/v1/gateway/logs (RequestLogItem in server/src/matrix_server/api/gateway.py): no client_ip and
// no error_message.
const failed: GatewayLogEntry = {
  id: "log-1",
  request_id: "req-1",
  timestamp: "2026-12-25T05:00:00Z",
  project_id: "p1",
  model: "qwen2.5:7b",
  provider: "ollama",
  status: "ERROR",
  status_code: 502,
  latency_ms: 12,
  prompt_tokens: 3,
  completion_tokens: 0,
  total_tokens: 3,
  cost_usd: 0,
  saved_cost_usd: 0,
  cache_hit: false,
  fallback_triggered: false,
  error_sanitized: "ollama: HTTP 500: model runner has stopped",
};

describe("GatewayLogsTable, with the API's shape", () => {
  it("shows the error the API sends, and no client address it never sent", () => {
    render(<GatewayLogsTable logs={[failed]} />);
    fireEvent.click(screen.getAllByText("ERROR").at(-1)!);
    expect(screen.getByText(/model runner has stopped/)).toBeTruthy();
    expect(screen.getByText(/HTTP 502/)).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/Client IP|127\.0\.0\.1/);
  });

  it("keeps the address when there is one", () => {
    render(<GatewayLogsTable logs={[{ ...failed, client_ip: "10.0.4.12" }]} />);
    fireEvent.click(screen.getAllByText("ERROR").at(-1)!);
    expect(screen.getByText("Client IP: 10.0.4.12")).toBeTruthy();
  });
});
