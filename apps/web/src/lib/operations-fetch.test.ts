import { mkdtemp, mkdir, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import { metricsToken, readBackupStatus, readOperations, workerMetricsUrl } from "./operations-fetch";

const dirs: string[] = [];
async function tmp(): Promise<string> {
  const d = await mkdtemp(path.join(os.tmpdir(), "ops-"));
  dirs.push(d);
  return d;
}

afterEach(async () => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  await Promise.all(dirs.splice(0).map((d) => rm(d, { recursive: true, force: true })));
});

describe("backup status file", () => {
  it("reads the file make backup writes", async () => {
    const d = await tmp();
    await writeFile(path.join(d, "matrix_backup.prom"), "matrix_backup_last_success_timestamp_seconds 1797685200.000\n");
    expect(await readBackupStatus(d)).toEqual({ state: "ok", text: "matrix_backup_last_success_timestamp_seconds 1797685200.000\n" });
  });

  it("tells no backup yet from a folder that is not there", async () => {
    const d = await tmp();
    expect(await readBackupStatus(d)).toEqual({ state: "ok", text: null });
    expect(await readBackupStatus(path.join(d, "missing"))).toEqual({ state: "off", text: null });
  });

  it("refuses an oversized or odd status file", async () => {
    const d = await tmp();
    await writeFile(path.join(d, "matrix_backup.prom"), "x".repeat(70 * 1024));
    expect((await readBackupStatus(d)).state).toBe("unreachable");
    const e = await tmp();
    await mkdir(path.join(e, "matrix_backup.prom"));
    expect((await readBackupStatus(e)).state).toBe("unreachable");
  });
});

describe("metrics sources", () => {
  it("keeps /metrics off without a token of at least 16 characters, and calls nothing", async () => {
    vi.stubEnv("MATRIX_MOCK", "");
    vi.stubEnv("MATRIX_METRICS_TOKEN", "short");
    vi.stubEnv("MATRIX_BACKUP_STATUS_DIR", await tmp());
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ status: "ready", dependencies: { database: "ok" } }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    expect(metricsToken()).toBeNull();
    const input = await readOperations();
    expect(input.api.state).toBe("off");
    expect(input.worker.state).toBe("off");
    expect(input.ready).toEqual({ status: "ready", dependencies: { database: "ok" } });
    expect(fetchMock).toHaveBeenCalledTimes(1); // only /ready
  });

  it("sends the token to the API and the worker only, and maps the answers", async () => {
    vi.stubEnv("MATRIX_MOCK", "");
    vi.stubEnv("MATRIX_API_URL", "http://api.test:8000");
    vi.stubEnv("MATRIX_WORKER_METRICS_URL", "http://worker.test:9464/metrics");
    vi.stubEnv("MATRIX_METRICS_TOKEN", "a-long-enough-test-token");
    vi.stubEnv("MATRIX_BACKUP_STATUS_DIR", await tmp());
    const seen: { url: string; auth: string | null }[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        const auth = new Headers(init?.headers).get("authorization");
        seen.push({ url, auth });
        if (url.endsWith("/ready")) return new Response(JSON.stringify({ status: "unavailable", dependencies: { database: "unavailable" } }), { status: 503 });
        if (url.startsWith("http://api.test")) return new Response("# TYPE matrix_jobs gauge\n", { status: 200 });
        return new Response('{"detail":"invalid or missing metrics token"}', { status: 401 });
      }),
    );
    const input = await readOperations();
    expect(input.ready).toEqual({ status: "unavailable", dependencies: { database: "unavailable" } });
    expect(input.api).toEqual({ state: "ok", text: "# TYPE matrix_jobs gauge\n" });
    expect(input.worker).toEqual({ state: "denied", text: null });
    expect(seen.find((c) => c.url.endsWith("/ready"))?.auth).toBeNull();
    expect(seen.filter((c) => c.auth === "Bearer a-long-enough-test-token").map((c) => c.url).sort()).toEqual([
      "http://api.test:8000/metrics",
      "http://worker.test:9464/metrics",
    ]);
  });

  it("only takes an http(s) worker address", () => {
    vi.stubEnv("MATRIX_WORKER_METRICS_URL", "file:///etc/passwd");
    expect(workerMetricsUrl()).toBeNull();
  });
});
