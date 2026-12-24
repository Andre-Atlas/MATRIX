import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { MatrixApiError, MatrixClient } from "../../src/index.js";
import { fakeFetch, json } from "../helpers.js";

const client = (f: ReturnType<typeof fakeFetch>) => new MatrixClient({ apiKey: "k", endpoint: "http://m.test", fetch: f });

describe("safety", () => {
  it("reads a scan and turns a finding into a dataset case", async () => {
    const replies = [
      json({ id: "s1", findings: [{ id: "s1-probe", status: "failed" }] }),
      json({ created: true, item: { id: "i1" } }, 201),
      json({ created: false, item: { id: "i1" } }),
    ];
    const f = fakeFetch(() => replies.shift() as Response);
    const c = client(f);
    const scan = await c.safety.getScan("s1");
    const first = await c.safety.findingToDataset(scan.id, scan.findings[0]?.id ?? "", "ds1");
    const again = await c.safety.findingToDataset("s1", "s1-probe", "ds1");
    assert.deepEqual([first.created, again.created], [true, false]);
    assert.equal(again.item.id, "i1");
    assert.equal(f.calls[0]?.url.pathname, "/api/v1/safety/scans/s1");
    assert.equal(f.calls[1]?.url.pathname, "/api/v1/safety/scans/s1/findings/s1-probe/to-dataset");
    assert.deepEqual(f.calls[1]?.body, { dataset_id: "ds1" });
  });

  it("escapes ids and raises on a refusal", async () => {
    const f = fakeFetch(() => json({ detail: { code: "not_a_failure", message: "no" } }, 409));
    await assert.rejects(client(f).safety.findingToDataset("s/1", "f?1", "ds1"), MatrixApiError);
    assert.equal(f.calls[0]?.url.pathname, "/api/v1/safety/scans/s%2F1/findings/f%3F1/to-dataset");
  });
});
