import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { HttpClient, MatrixApiError, MatrixClient, MatrixError, seg } from "../../src/index.js";
import { fakeFetch, json } from "../helpers.js";

describe("http", () => {
  it("keeps ids inside one path segment and refuses dot segments", () => {
    assert.equal(seg("a/b?c#d %"), "a%2Fb%3Fc%23d%20%25");
    assert.equal(seg(7), "7");
    assert.throws(() => seg(".."), MatrixError);
    assert.throws(() => seg("."), MatrixError);
  });

  it("sends the bearer key, JSON and the query; strips trailing slashes", async () => {
    const f = fakeFetch(() => json({ ok: true }));
    const http = new HttpClient({ apiKey: "mx_k", endpoint: "http://m.test///", fetch: f });
    const res = await http.request("POST", "/api/v1/x", { json: { a: 1 }, query: { limit: 5, cursor: undefined, flag: false } });
    assert.deepEqual(res, { ok: true });
    const [call] = f.calls;
    assert.equal(call?.url.toString(), "http://m.test/api/v1/x?limit=5&flag=false");
    assert.equal(call?.headers.get("authorization"), "Bearer mx_k");
    assert.equal(call?.headers.get("content-type"), "application/json");
    assert.deepEqual(call?.body, { a: 1 });
  });

  it("raises MatrixApiError with the status and the server's detail", async () => {
    const f = fakeFetch(() => json({ detail: "prompt not found" }, 404));
    const http = new HttpClient({ apiKey: "k", endpoint: "http://m.test", fetch: f });
    await assert.rejects(http.request("GET", "/api/v1/prompts/x"), (err: unknown) => {
      assert.ok(err instanceof MatrixApiError);
      assert.equal(err.status, 404);
      assert.equal(err.detail, "prompt not found");
      assert.match(err.message, /GET \/api\/v1\/prompts\/x: HTTP 404 prompt not found/);
      return true;
    });
  });

  it("raises MatrixError, not SyntaxError, on a 2xx body that is not JSON (X1-02)", async () => {
    const f = fakeFetch(() => new Response("<html>proxy login</html>", { status: 200, headers: { "content-type": "text/html" } }));
    const http = new HttpClient({ apiKey: "k", endpoint: "http://m.test", fetch: f });
    await assert.rejects(http.request("GET", "/api/v1/prompts"), (err: unknown) => {
      assert.ok(err instanceof MatrixError, `expected MatrixError, got ${String(err)}`);
      assert.ok(!(err instanceof MatrixApiError));
      assert.match(err.message, /GET \/api\/v1\/prompts: HTTP 200 response is not JSON: <html>proxy login<\/html>/);
      assert.ok(err.cause instanceof SyntaxError);
      return true;
    });
  });

  it("accepts listed statuses and empty bodies", async () => {
    const f = fakeFetch(() => new Response(null, { status: 204 }));
    const http = new HttpClient({ apiKey: "k", endpoint: "http://m.test", fetch: f });
    assert.equal(await http.request("DELETE", "/x"), undefined);
    const conflict = fakeFetch(() => json({ detail: "exists" }, 409));
    const http2 = new HttpClient({ apiKey: "k", endpoint: "http://m.test", fetch: conflict });
    assert.deepEqual(await http2.request("POST", "/x", { accept: [409] }), { detail: "exists" });
  });

  it("wraps network failures and timeouts in MatrixError", async () => {
    const http = new HttpClient({
      apiKey: "k",
      endpoint: "http://m.test",
      timeoutMs: 20,
      // AbortSignal.timeout's timer does not keep the process alive: this one does, until the abort.
      fetch: (_input, init) =>
        new Promise((_resolve, reject) => {
          const keepAlive = setTimeout(() => {}, 5_000);
          init?.signal?.addEventListener("abort", () => {
            clearTimeout(keepAlive);
            reject(init.signal?.reason);
          });
        }),
    });
    await assert.rejects(http.request("GET", "/slow"), (err: unknown) => err instanceof MatrixError && /GET \/slow/.test(err.message));
  });

  it("reads the key and endpoint from the environment, and needs a key", () => {
    const saved = { key: process.env.MATRIX_API_KEY, endpoint: process.env.MATRIX_ENDPOINT };
    try {
      delete process.env.MATRIX_API_KEY;
      assert.throws(() => new MatrixClient({ endpoint: "http://m.test" }), /API key missing/);
      process.env.MATRIX_API_KEY = "env_key";
      process.env.MATRIX_ENDPOINT = "http://env.test/";
      const client = new MatrixClient();
      assert.equal(client.endpoint, "http://env.test");
      assert.equal(client.http.authHeader.Authorization, "Bearer env_key");
    } finally {
      if (saved.key === undefined) delete process.env.MATRIX_API_KEY;
      else process.env.MATRIX_API_KEY = saved.key;
      if (saved.endpoint === undefined) delete process.env.MATRIX_ENDPOINT;
      else process.env.MATRIX_ENDPOINT = saved.endpoint;
    }
  });
});
