import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { MatrixClient } from "../../src/index.js";
import { fakeFetch, json } from "../helpers.js";

const client = (f: ReturnType<typeof fakeFetch>) => new MatrixClient({ apiKey: "k", endpoint: "http://m.test", fetch: f });

const pair = {
  comparison_id: "bc1", item_id: "i1", position: 0, input: { q: "?" }, context: [], expected_output: null,
  x: "one", y: "two", progress: { items: 2, items_complete: 0, votes: 0, my_votes: 0 },
};

describe("blind comparisons", () => {
  it("creates with the server's field names, leaving out what was not given", async () => {
    const f = fakeFetch(() => json({ id: "bc1", status: "open" }, 201));
    await client(f).blindComparisons.create({ experimentA: "e1", experimentB: "e2", variantB: "big", sample: 3, seed: 9 });
    assert.equal(f.calls[0]?.url.pathname, "/api/v1/blind-comparisons");
    assert.deepEqual(f.calls[0]?.body, { experiment_a: "e1", experiment_b: "e2", variant_b: "big", sample: 3, seed: 9 });
  });

  it("hands out pairs, records votes and returns null when nothing is left", async () => {
    const replies = [json(pair), json({ status: "open" }, 201), new Response(null, { status: 204 })];
    const f = fakeFetch(() => replies.shift() as Response);
    const c = client(f);
    const p = await c.blindComparisons.next("bc1");
    assert.equal(p?.x, "one");
    assert.ok(!("x_is" in (p as object)));
    await c.blindComparisons.vote("bc1", "i1", "tie", "same");
    assert.deepEqual(f.calls[1]?.body, { item_id: "i1", choice: "tie", comment: "same" });
    assert.equal(f.calls[1]?.url.pathname, "/api/v1/blind-comparisons/bc1/votes");
    assert.equal(await c.blindComparisons.next("bc1"), null);
  });

  it("asks for reveal only when told to", async () => {
    const f = fakeFetch(() => json({ id: "bc1", status: "open", results: null }));
    const c = client(f);
    await c.blindComparisons.get("bc1");
    await c.blindComparisons.get("bc1", { reveal: true });
    assert.equal(f.calls[0]?.url.searchParams.get("reveal"), null);
    assert.equal(f.calls[1]?.url.searchParams.get("reveal"), "1");
  });
});
