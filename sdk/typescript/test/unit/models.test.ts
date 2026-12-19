import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { MatrixApiError, MatrixClient } from "../../src/index.js";
import { fakeFetch, json } from "../helpers.js";

const client = (f: ReturnType<typeof fakeFetch>) => new MatrixClient({ apiKey: "k", endpoint: "http://m.test", fetch: f });

const handle = {
  status: "queued",
  mode: "real",
  model_id: "m1",
  version: 2,
  served: { provider: "ollama", model: "matrix-ft:v2", digest: "d".repeat(64), version: 2 },
  job_id: "j1",
  benchmark_run_id: "b1",
  experiment_id: "e1",
  experiment_job_id: "j2",
};

describe("models.evaluate (A1)", () => {
  it("posts the options with the server's field names to the version's evaluate route", async () => {
    const f = fakeFetch(() => json(handle, 202));
    const res = await client(f).models.evaluate("m 1", 2, { datasetId: "d1", tasks: ["gsm8k"], limit: 5 });
    assert.deepEqual(res, handle);
    assert.equal(f.calls[0]?.method, "POST");
    assert.equal(f.calls[0]?.url.pathname, "/api/v1/models/m%201/versions/2/evaluate");
    assert.deepEqual(f.calls[0]?.body, { dataset_id: "d1", tasks: ["gsm8k"], limit: 5 });
    await client(f).models.evaluate("m1", 2, { demo: true });
    assert.deepEqual(f.calls[1]?.body, { demo: true });
  });

  it("reads the benchmark run and the experiment and says when both finished", async () => {
    const f = fakeFetch((req) =>
      req.url.pathname.startsWith("/api/v1/benchmarks/")
        ? json({ id: "b1", status: "completed", simulated: false })
        : json({ experiment: { id: "e1", status: "done" }, results: [] }),
    );
    const res = await client(f).models.evaluation(handle);
    assert.deepEqual(f.calls.map((c) => c.url.pathname), ["/api/v1/benchmarks/runs/b1", "/api/v1/experiments/e1"]);
    assert.equal(res.benchmark?.simulated, false);
    assert.equal(res.done, true);
    const onlyBench = await client(fakeFetch(() => json({ id: "b1", status: "running" }))).models.evaluation({
      ...handle,
      experiment_id: null,
    });
    assert.equal(onlyBench.experiment, null);
    assert.equal(onlyBench.done, false);
  });

  it("surfaces the 409 of a version that is not served", async () => {
    const f = fakeFetch(() => json({ detail: "version 1 of 'm' is not served" }, 409));
    await assert.rejects(client(f).models.evaluate("m1", 1), (err: unknown) => {
      assert.ok(err instanceof MatrixApiError);
      assert.equal(err.status, 409);
      return true;
    });
  });
});
