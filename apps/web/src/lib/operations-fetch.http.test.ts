// @vitest-environment node
// W2 (Ciclo 8, AND-132): the sources of the operations screen against real HTTP servers on loopback, with a token
// set: redirects, slow answers and oversized bodies. The deadline is the real AbortSignal, only shorter.
import { mkdtemp, rm } from "node:fs/promises";
import http from "node:http";
import type { AddressInfo } from "node:net";
import os from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MAX_BODY_BYTES, OPS_TIMEOUT_MS, readOperations } from "./operations-fetch";

const TOKEN = "a-long-enough-test-token";
const METRICS = "# TYPE matrix_jobs gauge\n";
const servers: http.Server[] = [];
let dir: string;

async function serve(handler: http.RequestListener): Promise<string> {
  const server = http.createServer(handler);
  servers.push(server);
  await new Promise<void>((done) => server.listen(0, "127.0.0.1", done));
  return `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
}

/** An API whose /ready answers and whose /metrics is `metrics`; the worker answers normally unless given. */
async function stack(metrics: http.RequestListener, worker: http.RequestListener = (_req, res) => void res.end(METRICS)) {
  const api = await serve((req, res) => {
    if (req.url === "/ready") return void res.end(JSON.stringify({ status: "ready", dependencies: { database: "ok" } }));
    metrics(req, res);
  });
  vi.stubEnv("MATRIX_API_URL", api);
  vi.stubEnv("MATRIX_WORKER_METRICS_URL", `${await serve(worker)}/metrics`);
}

/** Replaces the 3 s deadline by `ms`, after checking that the code asked for OPS_TIMEOUT_MS. */
function shortDeadline(ms: number) {
  const real = AbortSignal.timeout.bind(AbortSignal);
  return vi.spyOn(AbortSignal, "timeout").mockImplementation((asked) => {
    expect(asked).toBe(OPS_TIMEOUT_MS);
    return real(ms);
  });
}

beforeEach(async () => {
  dir = await mkdtemp(path.join(os.tmpdir(), "ops-http-"));
  vi.stubEnv("MATRIX_MOCK", "");
  vi.stubEnv("MATRIX_METRICS_TOKEN", TOKEN);
  vi.stubEnv("MATRIX_BACKUP_STATUS_DIR", dir);
});

afterEach(async () => {
  vi.restoreAllMocks();
  vi.unstubAllEnvs();
  for (const s of servers.splice(0)) {
    s.closeAllConnections();
    await new Promise((done) => s.close(done));
  }
  await rm(dir, { recursive: true, force: true });
});

describe("metrics over HTTP", () => {
  it("reads both sources with the token", async () => {
    const seen: (string | undefined)[] = [];
    const answer: http.RequestListener = (req, res) => {
      seen.push(req.headers.authorization);
      res.end(METRICS);
    };
    await stack(answer, answer);
    const input = await readOperations();
    expect(input.api).toEqual({ state: "ok", text: METRICS });
    expect(input.worker).toEqual({ state: "ok", text: METRICS });
    expect(seen).toEqual([`Bearer ${TOKEN}`, `Bearer ${TOKEN}`]);
  });

  it.each([301, 302, 303, 307, 308])("does not follow a %i, so the token goes nowhere else", async (status) => {
    let followed = 0;
    const elsewhere = await serve((_req, res) => {
      followed += 1;
      res.end(METRICS);
    });
    await stack((_req, res) => void res.writeHead(status, { location: `${elsewhere}/metrics` }).end());
    const input = await readOperations();
    expect(input.api).toEqual({ state: "unreachable", text: null });
    expect(input.worker.state).toBe("ok");
    expect(followed).toBe(0);
  });

  it("gives up on a source that never answers and keeps the others", async () => {
    const deadline = shortDeadline(300);
    await stack(() => undefined);
    const input = await readOperations();
    expect(input.api).toEqual({ state: "unreachable", text: null });
    expect(input.worker).toEqual({ state: "ok", text: METRICS });
    expect(input.ready?.status).toBe("ready");
    expect(deadline).toHaveBeenCalledTimes(3); // /ready and both /metrics
  });

  it("gives up on a body that stops halfway", async () => {
    shortDeadline(300);
    await stack((_req, res) => void res.write(METRICS));
    expect((await readOperations()).api).toEqual({ state: "unreachable", text: null });
  });

  it("gives up on a /ready that never answers", async () => {
    shortDeadline(300);
    vi.stubEnv("MATRIX_API_URL", await serve((req, res) => void (req.url === "/ready" || res.end(METRICS))));
    vi.stubEnv("MATRIX_WORKER_METRICS_URL", `${await serve((_req, res) => void res.end(METRICS))}/metrics`);
    const input = await readOperations();
    expect(input.ready).toBeNull();
    expect(input.api.state).toBe("ok");
  });

  it("stops reading at the size limit instead of taking the whole body", async () => {
    const chunk = Buffer.alloc(256 * 1024, "#");
    const total = 64 * 1024 * 1024;
    let sent = 0;
    let hungUp: (finished: boolean) => void = () => undefined;
    const finished = new Promise<boolean>((done) => (hungUp = done));
    await stack((_req, res) => {
      res.on("close", () => hungUp(res.writableFinished));
      const push = () => {
        while (sent < total && !res.destroyed) {
          sent += chunk.length;
          if (!res.write(chunk)) return void res.once("drain", push);
        }
        res.end();
      };
      push();
    });
    expect((await readOperations()).api).toEqual({ state: "unreachable", text: null });
    expect(await finished).toBe(false); // the client hung up before the end
    expect(sent).toBeLessThan(total);
  });

  it("takes a body of exactly the limit, multi-byte characters split between parts included", async () => {
    const body = "é".repeat(MAX_BODY_BYTES / 2);
    const bytes = Buffer.from(body);
    await stack((_req, res) => {
      res.write(bytes.subarray(0, 1001)); // cuts an "é" in half
      setTimeout(() => res.end(bytes.subarray(1001)), 20);
    });
    const { api } = await readOperations();
    expect(api.state).toBe("ok");
    expect(api.text === body).toBe(true);
  });
});
