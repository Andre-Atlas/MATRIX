import { describe, expect, it } from "vitest";
import {
  armsThatRestart,
  buildRouteRequest,
  draftShares,
  parseWeight,
  routeDraftOf,
  routeModelSuggestions,
  routeScoreKeys,
  type RouteDraft,
} from "./gateway";
import { NO_CONTENT } from "./mock-auth";
import { mockGet, mockSend } from "./mock-api";
import type { GatewayRoute, GatewayRouteResults, GatewayRoutesResponse } from "./types";

const DRAFT: RouteDraft = {
  name: "chat",
  description: " ",
  arms: [
    { name: "base", model: " ollama/a ", weight: "3" },
    { name: "tuned", model: "matrix/m@champion", weight: "0,5" },
  ],
};
const arm = (patch: object) => ({ ...DRAFT, arms: [DRAFT.arms[0], { ...DRAFT.arms[1], ...patch }] });
const error = (d: RouteDraft) => {
  const out = buildRouteRequest(d);
  return "error" in out ? out.error : null;
};

describe("the route form", () => {
  it("builds the request with trimmed names and numeric weights", () => {
    expect(buildRouteRequest(DRAFT)).toEqual({
      request: {
        name: "chat",
        description: null,
        arms: [
          { name: "base", model: "ollama/a", weight: 3 },
          { name: "tuned", model: "matrix/m@champion", weight: 0.5 },
        ],
      },
    });
  });

  it("refuses what the server refuses, saying which arm", () => {
    expect(error({ ...DRAFT, name: "Chat Novo" })).toMatch(/nome da rota/);
    expect(error({ ...DRAFT, arms: [] })).toMatch(/1 a 8/);
    expect(error({ ...DRAFT, arms: Array.from({ length: 9 }, (_, i) => ({ name: `a${i}`, model: "local", weight: "1" })) })).toMatch(/1 a 8/);
    expect(error(arm({ name: "base" }))).toMatch(/Dois braços/);
    expect(error(arm({ model: " " }))).toMatch(/modelo do braço "tuned"/);
    expect(error(arm({ weight: "-1" }))).toMatch(/peso do braço "tuned"/);
    expect(error({ ...DRAFT, arms: DRAFT.arms.map((a) => ({ ...a, weight: "0" })) })).toMatch(/maior que zero/);
    expect(error(arm({ weight: "0" }))).toBeNull();
  });

  it("reads weights with a comma, and only the ones the server takes", () => {
    expect(["1", "0", "0,25", " 2.5 "].map(parseWeight)).toEqual([1, 0, 0.25, 2.5]);
    expect(["", "x", "-1", "0.0001", "1000001", "Infinity"].map(parseWeight)).toEqual([null, null, null, null, null, null]);
  });

  it("shows the share of each arm, or none while a weight is missing", () => {
    expect(draftShares([{ name: "a", model: "", weight: "3" }, { name: "b", model: "", weight: "1" }])).toEqual([0.75, 0.25]);
    expect(draftShares([{ name: "a", model: "", weight: "" }, { name: "b", model: "", weight: "1" }])).toEqual([null, null]);
    expect(draftShares([{ name: "a", model: "", weight: "0" }])).toEqual([null]);
  });

  it("suggests only the local chat models", () => {
    expect(
      routeModelSuggestions([
        { name: "Ollama", provider: "ollama", models: ["qwen2.5:7b", "all-minilm", "qwen2.5:7b"], failure_count: 0 },
        { name: "openai", provider: "openai", models: ["gpt-4o"], failure_count: 0 },
      ]),
    ).toEqual(["ollama/qwen2.5:7b"]);
  });
});

describe("mock API of the routes", () => {
  it("creates, edits, reads and deletes a route; an arm without calls has null and never zero", async () => {
    const { request } = buildRouteRequest({ ...DRAFT, name: "novo" }) as { request: object };
    const route = await mockSend<GatewayRoute>("POST", "/api/v1/gateway/routes", request);
    expect(route.arms.map((a) => a.share)).toEqual([0.8571, 0.1429]);
    await expect(mockSend("POST", "/api/v1/gateway/routes", request)).rejects.toMatchObject({ status: 409 });

    const draft = routeDraftOf(route);
    draft.arms[1].model = "ollama/b";
    expect(armsThatRestart(route, draft)).toEqual(["tuned"]);
    const { name: _name, ...changes } = (buildRouteRequest(draft) as { request: { name: string } }).request;
    const edited = await mockSend<GatewayRoute>("PATCH", "/api/v1/gateway/routes/novo", changes);
    expect(edited.arms.map((a) => a.model)).toEqual(["ollama/a", "ollama/b"]);

    const res = await mockGet<GatewayRouteResults>("/api/v1/gateway/routes/novo/results", { window_hours: 24 });
    expect(res.arms.map((a) => [a.requests, a.error_rate, a.latency_p50_ms])).toEqual([[0, null, null], [0, null, null]]);

    expect(await mockSend("DELETE", "/api/v1/gateway/routes/novo")).toBe(NO_CONTENT);
    const { items } = await mockGet<GatewayRoutesResponse>("/api/v1/gateway/routes");
    expect(items.map((r) => r.name)).toEqual(["chat"]);
  });

  it("keeps the scores of two judges on two lines", () => {
    const score = (name: string, judge_model: string | null) => ({ name, judge_model, mean: 1, samples: 1 });
    const arms = [{ scores: [score("quality", "b"), score("quality", "a")] }, { scores: [score("quality", "a"), score("thumbs", null)] }];
    expect(routeScoreKeys({ arms } as unknown as GatewayRouteResults)).toEqual([
      { name: "quality", judge_model: "a" },
      { name: "quality", judge_model: "b" },
      { name: "thumbs", judge_model: null },
    ]);
  });
});
