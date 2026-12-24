import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { MatrixClient, MatrixError } from "../../src/index.js";
import { fakeFetch, json } from "../helpers.js";

const client = (f: ReturnType<typeof fakeFetch>) => new MatrixClient({ apiKey: "k", endpoint: "http://m.test", fetch: f });

describe("datasets", () => {
  it("creates a dataset and adds items with the server's field names", async () => {
    const f = fakeFetch((req) => json({ id: req.url.pathname.endsWith("items") ? "i1" : "d1", ...(req.body as object) }, 201));
    const c = client(f);
    const ds = await c.datasets.create("qa", "questions");
    await c.datasets.addItems(ds.id, [{ input: { question: "2+2?" }, expected_output: "4", context: ["math"] }]);
    assert.deepEqual(f.calls[0]?.body, { name: "qa", description: "questions" });
    assert.equal(f.calls[1]?.url.pathname, "/api/v1/datasets/d1/items");
    assert.deepEqual(f.calls[1]?.body, { input: { question: "2+2?" }, expected_output: "4", context: ["math"] });
  });

  it("sends the conversation and the expected tool calls of an item", async () => {
    const f = fakeFetch((req) => json({ id: "i1", ...(req.body as object) }, 201));
    const item = {
      input: { question: "And tomorrow?" },
      conversation: [{ role: "user" as const, content: "Weather in Recife?" }],
      expected_tool_calls: [{ name: "weather", arguments: { city: "Recife" } }],
    };
    const stored = await client(f).datasets.addItem("d1", item);
    assert.deepEqual(f.calls[0]?.body, item);
    assert.deepEqual(stored.expected_tool_calls, item.expected_tool_calls);
  });

  it("iterates every item across pages", async () => {
    const pages: Record<string, unknown> = {
      "": { items: [{ id: "a" }, { id: "b" }], next_cursor: "c1" },
      c1: { items: [{ id: "c" }], next_cursor: null },
    };
    const f = fakeFetch((req) => json(pages[req.url.searchParams.get("cursor") ?? ""]));
    const ids: string[] = [];
    for await (const item of client(f).datasets.iterItems("d1", 2)) ids.push(item.id);
    assert.deepEqual(ids, ["a", "b", "c"]);
    assert.equal(f.calls[0]?.url.searchParams.get("limit"), "2");
  });
});

describe("experiments", () => {
  const spec = {
    name: "exp",
    datasetId: "d1",
    variants: [{ label: "a", prompt: { template: "{{question}}", type: "text" as const }, model: { provider: "fake", name: "m" } }],
    metrics: [{ type: "equals" }],
  };

  it("creates with snake_case fields and the baseline when given", async () => {
    const f = fakeFetch(() => json({ id: "e1", status: "queued" }, 201));
    const res = await client(f).experiments.create({ ...spec, baselineExperimentId: "e0" });
    assert.deepEqual(res, { id: "e1", status: "queued" });
    assert.deepEqual(f.calls[0]?.body, {
      name: "exp",
      dataset_id: "d1",
      variants: spec.variants,
      metrics: spec.metrics,
      baseline_experiment_id: "e0",
    });
  });

  it("rejudges with the current judge: an empty body by default, name and baseline only when given", async () => {
    const f = fakeFetch(() => json({ id: "e3", status: "queued", rejudged_from_experiment_id: "e1" }, 201));
    const c = client(f).experiments;
    const res = await c.rejudge("e1");
    assert.deepEqual(res, { id: "e3", status: "queued", rejudged_from_experiment_id: "e1" });
    await c.rejudge("e1", { name: "7b", baselineExperimentId: null });
    assert.equal(f.calls[0]?.method, "POST");
    assert.equal(f.calls[0]?.url.pathname, "/api/v1/experiments/e1/rejudge");
    assert.deepEqual(f.calls[0]?.body, {});
    assert.deepEqual(f.calls[1]?.body, { name: "7b", baseline_experiment_id: null });
  });

  it("types why a cell was not compared with its baseline", async () => {
    const f = fakeFetch(() =>
      json({
        experiment: { id: "e2", status: "done", rejudged_from_experiment_id: "e1" },
        results: [],
        regressions: [],
        regressions_incomparable: [{ item_id: "i1", variant: "a", metric: "faithfulness", reason: "judge_model" }],
      }),
    );
    const detail = await client(f).experiments.get("e2");
    assert.equal(detail.experiment.rejudged_from_experiment_id, "e1");
    assert.equal(detail.regressions_incomparable[0]?.reason, "judge_model");
  });

  it("waits until the experiment finishes, and gives up after the timeout", async () => {
    const statuses = ["queued", "running", "done"];
    const f = fakeFetch(() => json({ experiment: { id: "e1", status: statuses.shift() ?? "done" }, results: [] }));
    const detail = await client(f).experiments.waitFor("e1", { intervalMs: 1 });
    assert.equal(detail.experiment.status, "done");
    assert.equal(f.calls.length, 3);
    const stuck = fakeFetch(() => json({ experiment: { id: "e2", status: "running" }, results: [] }));
    await assert.rejects(client(stuck).experiments.waitFor("e2", { intervalMs: 5, timeoutMs: 20 }), MatrixError);
  });
});

describe("traces and scores", () => {
  it("posts a score with source sdk and optional fields only when set", async () => {
    const f = fakeFetch((req) => json({ id: "s1", created_at: "x", simulated: false, ...(req.body as object) }, 201));
    await client(f).score({ traceId: "t".repeat(32), name: "helpful", value: 1, comment: "ok" });
    assert.deepEqual(f.calls[0]?.body, { trace_id: "t".repeat(32), name: "helpful", value: 1, source: "sdk", comment: "ok" });
  });

  it("lists with filters and waits for a trace through 404s", async () => {
    let n = 0;
    const f = fakeFetch((req) =>
      req.url.pathname === "/api/v1/traces"
        ? json({ items: [], next_cursor: null })
        : ++n < 3
          ? json({ detail: "trace not found" }, 404)
          : json({ trace: { trace_id: "t1" }, spans: [] }),
    );
    const c = client(f);
    await c.traces.list({ session_id: "s-1", limit: 10 });
    assert.equal(f.calls[0]?.url.search, "?session_id=s-1&limit=10");
    const detail = await c.traces.waitFor("t1", { intervalMs: 1 });
    assert.equal(detail?.trace.trace_id, "t1");
    const never = fakeFetch(() => json({ detail: "trace not found" }, 404));
    assert.equal(await client(never).traces.waitFor("t2", { intervalMs: 5, timeoutMs: 15 }), undefined);
  });
});
