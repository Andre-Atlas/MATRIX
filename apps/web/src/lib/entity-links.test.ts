import { describe, expect, it } from "vitest";
import { lineageNodeHref } from "./entity-links";
import { MOCK_AGENT_TRACE_ID } from "./mock-data";
import { defaultSelection, modelsPlaygroundHref, type ModelOption } from "./playground";
import { isWindow, windowStart } from "./time-window";
import { traceOriginLinks } from "./trace-origins";

const node = (node_type: string, entity_id: string, metadata: Record<string, unknown> = { status: "done" }) => ({ node_type, entity_id, metadata });

describe("lineage nodes open their own screen", () => {
  it.each([
    [node("run", "r1"), "/runs/r1"],
    [node("sweep", "s1"), "/sweeps/s1"],
    [node("experiment", "e1"), "/experiments/e1"],
    [node("model_version", "mv1", { model_id: "m1" }), "/models?version=mv1"],
    [node("dataset", "d1", { description: null }), "/datasets/d1"],
    [node("dataset_commit", "c1", { dataset_id: "d1" }), "/datasets/d1"],
    [node("data_set_version", "v1", { data_set: "support corpus", version: 3 }), "/data-sets/support%20corpus?version=3"],
    [node("benchmark", "b1"), "/benchmarks"],
    [node("safety_scan", "x1"), "/safety"],
  ])("%o", (n, href) => {
    expect(lineageNodeHref(n)).toBe(href);
  });

  it("gives no link to a record the server did not find, or that has no screen", () => {
    expect(lineageNodeHref(node("dataset", "s3://bucket/x", {}))).toBeNull();
    expect(lineageNodeHref(node("run", "deleted", {}))).toBeNull();
    expect(lineageNodeHref(node("data_set_version", "v1", { data_set: null, version: 1 }))).toBeNull();
    expect(lineageNodeHref(node("artifact", "a1"))).toBeNull();
  });
});

describe("a trace names what wrote it", () => {
  const span = (attributes: Record<string, unknown>) => ({ attributes });

  it("links the gateway log and the sandbox task, each once", () => {
    const got = traceOriginLinks([
      span({ "matrix.sandbox.run_id": "sb-1", "matrix.sandbox.task_key": "a/b" }),
      span({ "matrix.gateway.request_id": "gw-1" }),
      span({ "matrix.gateway.request_id": "gw-1" }),
      span({}),
    ]);
    expect(got.map((o) => o.href)).toEqual(["/sandboxes?run=sb-1&task=a%2Fb", "/gateway?request=gw-1"]);
  });

  it("keeps the header short for an agent with many calls, and is empty for an app's own trace", () => {
    expect(traceOriginLinks(Array.from({ length: 9 }, (_, i) => span({ "matrix.gateway.request_id": `gw-${i}` })))).toHaveLength(3);
    expect(traceOriginLinks([span({ "gen_ai.system": MOCK_AGENT_TRACE_ID })])).toEqual([]);
  });
});

describe("the playground opens on the models a link asks for", () => {
  const options: ModelOption[] = [
    { key: "matrix/m@champion", model: "matrix/m@champion", label: "m", group: "registry" },
    { key: "local:qwen:7b", model: "qwen:7b", label: "qwen:7b", group: "local" },
  ];

  it("each arm of a route once, the listed option when there is one", () => {
    expect(modelsPlaygroundHref(["qwen:7b", "matrix/m@champion", "qwen:7b"])).toBe("/playground?model=qwen%3A7b&model=matrix%2Fm%40champion");
    expect(defaultSelection(options, null, ["matrix/m@champion", "llama:8b"])).toEqual(["matrix/m@champion", "local:llama:8b"]);
    expect(defaultSelection(options, null)).toEqual(["matrix/m@champion", "local:qwen:7b"]);
  });
});

describe("time window", () => {
  it("only known windows count", () => {
    expect(isWindow("24h")).toBe(true);
    expect(isWindow("toString")).toBe(false);
    expect(isWindow(undefined)).toBe(false);
    expect(windowStart("1h", Date.parse("2026-12-25T10:00:00Z"))).toBe("2026-12-25T09:00:00.000Z");
  });
});
