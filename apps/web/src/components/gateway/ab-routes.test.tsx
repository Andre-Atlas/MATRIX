// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { RoleProvider } from "@/components/auth/role-context";
import type { GatewayRoute, GatewayRouteArmResults, GatewayRouteResults, Role } from "@/lib/types";
import { AbRoutesPanel } from "./ab-routes-panel";

const ROUTE: GatewayRoute = {
  name: "chat",
  model: "route/chat",
  description: null,
  arms: [
    { name: "a", model: "ollama/one", weight: 3, share: 0.75, added_at: "2026-12-24T00:00:00Z" },
    { name: "b", model: "ollama/two", weight: 1, share: 0.25, added_at: "2026-12-24T00:00:00Z" },
  ],
  created_by: null,
  created_at: "2026-12-24T00:00:00Z",
  updated_at: "2026-12-24T00:00:00Z",
};

const EMPTY: GatewayRouteArmResults = {
  arm: "b", model: "ollama/two", weight: 1, share: 0.25, since: "2026-12-24T00:00:00Z", requests: 0, successes: 0,
  cache_hits: 0, errors: 0, errors_not_called: 0, cancelled: 0, error_rate: null, latency_p50_ms: null,
  latency_p95_ms: null, latency_samples: 0, latency_sampled: false, ttft_p50_ms: null, ttft_p95_ms: null,
  ttft_samples: 0, input_tokens: 0, output_tokens: 0, models: [], scores: [], simulated_scores: 0, recent_traces: [],
};
const RESULTS: GatewayRouteResults = {
  route: "chat",
  window_hours: 24,
  window_start: "2026-12-23T00:00:00Z",
  generated_at: "2026-12-24T00:00:00Z",
  mixed_traces: 2,
  arms: [
    {
      ...EMPTY, arm: "a", model: "ollama/one", requests: 12, successes: 10, errors: 1, cache_hits: 1, error_rate: 0.0909,
      latency_p50_ms: 420, latency_p95_ms: 1500, latency_samples: 10, input_tokens: 1000, output_tokens: 50,
      models: [{ model: "one", requests: 12 }],
      scores: [{ name: "quality", judge_model: "qwen2.5:7b", mean: 0.75, samples: 1 }],
      recent_traces: [{ trace_id: "abcdef0123456789", ts: "2026-12-24T10:00:00Z" }],
    },
    EMPTY,
  ],
};

const json = (body: unknown, status = 200) => new Response(body === null ? null : JSON.stringify(body), { status });
const fetchMock = vi.fn();
let routes: GatewayRoute[];
let answer: (method: string, url: string, body: unknown) => Response | undefined;

beforeEach(() => {
  routes = [ROUTE];
  answer = () => undefined;
  fetchMock.mockReset();
  fetchMock.mockImplementation(async (url: string, init: { method: string; body?: string }) => {
    const own = answer(init.method, url, init.body ? JSON.parse(init.body) : undefined);
    if (own) return own;
    return url.includes("/results") ? json(RESULTS) : json({ items: routes, total: routes.length });
  });
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const panel = (role: Role = "admin") =>
  render(
    <RoleProvider role={role}>
      <AbRoutesPanel modelSuggestions={["ollama/one", "ollama/two"]} windowHours={24} />
    </RoleProvider>,
  );
const sent = (method: string) => fetchMock.mock.calls.filter(([, init]) => init.method === method);

describe("AbRoutesPanel", () => {
  it("compares the arms with the number of samples, a dash where there is no data and links to the traces", async () => {
    panel("viewer");
    const table = await screen.findByRole("table", { name: /Results per arm of route chat/ });
    const row = (name: string) => within(within(table).getByRole("rowheader", { name }).closest("tr")!).getAllByRole("cell").map((c) => c.textContent);
    expect(row("Latency p50")).toEqual(["420ms 10 samples", "—"]);
    expect(row("Error rate")).toEqual(["9.1% 11 samples1 error", "—"]);
    expect(row("Tokens (in / out)")).toEqual(["1,000 / 50", "—"]);
    expect(row("Score: quality judge qwen2.5:7b")).toEqual(["0.75 1 sample", "—"]);
    expect(row("Traces recentes")).toEqual(["abcdef01", "—"]);
    expect(within(table).getByRole("link", { name: /of arm a/ }).getAttribute("href")).toBe("/traces/abcdef0123456789");
    expect(screen.getByText(/2 traces went through more than one arm/)).toBeTruthy();
    expect(String(fetchMock.mock.calls.at(-1)![0])).toContain("window_hours=24");
  });

  it("lets only an admin create, edit or delete", async () => {
    panel("member");
    await screen.findByText("route/chat");
    for (const name of [/Nova rota/, /Editar/, /Apagar/]) expect(screen.queryByRole("button", { name })).toBeNull();
  });

  it("creates a route and shows the share of each arm while it is typed", async () => {
    routes = [];
    const created: GatewayRoute = { ...ROUTE, name: "novo", model: "route/novo" };
    answer = (method) => (method === "POST" ? json(created, 201) : undefined);
    panel();
    await screen.findByText("No A/B route yet");
    fireEvent.click(screen.getByRole("button", { name: "New route" }));
    fireEvent.change(screen.getByRole("textbox", { name: /Route name/ }), { target: { value: "novo" } });
    fireEvent.click(screen.getByRole("button", { name: "Create route" }));
    expect(screen.getByRole("alert").textContent).toMatch(/model of arm "a"/);
    expect(sent("POST")).toHaveLength(0);

    fireEvent.change(screen.getByRole("combobox", { name: "Model of arm 1" }), { target: { value: "ollama/one" } });
    fireEvent.change(screen.getByRole("combobox", { name: "Model of arm 2" }), { target: { value: "ollama/two" } });
    fireEvent.change(screen.getByRole("textbox", { name: "Weight of arm 1" }), { target: { value: "3" } });
    expect(screen.getByText("75%")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Create route" }));
    expect(await screen.findByText("Route novo created.")).toBeTruthy();
    expect(JSON.parse(sent("POST")[0][1].body)).toEqual({
      name: "novo",
      description: null,
      arms: [{ name: "a", model: "ollama/one", weight: 3 }, { name: "b", model: "ollama/two", weight: 1 }],
    });
  });

  it("warns that a new model restarts the count, and keeps the form open when the server refuses", async () => {
    answer = (method) =>
      method === "PATCH" ? json({ detail: { code: "model_not_allowed", message: "model 'gpt-4o' is not local" } }, 400) : undefined;
    panel();
    fireEvent.click(await screen.findByRole("button", { name: "Edit route chat" }));
    fireEvent.change(screen.getByRole("combobox", { name: "Model of arm 2" }), { target: { value: "gpt-4o" } });
    expect(screen.getByText(/Arm b changes model/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Save route" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/is not local/);
    expect(JSON.parse(sent("PATCH")[0][1].body)).not.toHaveProperty("name");
    expect(screen.getByRole("button", { name: "Save route" })).toBeTruthy();
  });

  it("asks before deleting", async () => {
    answer = (method) => (method === "DELETE" ? json(null, 204) : undefined);
    panel();
    fireEvent.click(await screen.findByRole("button", { name: "Delete route chat" }));
    expect(sent("DELETE")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Delete chat" }));
    await waitFor(() => expect(sent("DELETE")).toHaveLength(1));
    expect(await screen.findByText("No A/B route yet")).toBeTruthy();
    expect(screen.getByText("Route chat deleted.")).toBeTruthy();
  });

  it("shows a failed load with a way to try again", async () => {
    answer = () => json({ detail: "boom" }, 500);
    panel();
    expect((await screen.findByRole("alert")).textContent).toContain("Boom");
    answer = () => undefined;
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("route/chat")).toBeTruthy();
  });
});
