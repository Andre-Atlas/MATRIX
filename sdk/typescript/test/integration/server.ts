/**
 * A real MATRIX server for the integration tests: the API (`uvicorn`) and a worker, from the
 * server's own virtualenv, on loopback, with SQLite, the in-memory span store and a local
 * artifact directory. The server is found at `$MATRIX_SERVER_DIR` or `../../server`.
 */

import { type ChildProcess, spawn } from "node:child_process";
import { existsSync, mkdtempSync, openSync, readFileSync, rmSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

export const ADMIN_TOKEN = "sdk-ts-admin-token";

export interface LiveServer {
  endpoint: string;
  newProjectKey(name?: string): Promise<string>;
  log(): string;
  stop(): Promise<void>;
}

async function freePort(): Promise<number> {
  return new Promise((ok, fail) => {
    const srv = createServer();
    srv.once("error", fail);
    srv.listen(0, "127.0.0.1", () => {
      const { port } = srv.address() as { port: number };
      srv.close(() => ok(port));
    });
  });
}

async function stopProcess(proc: ChildProcess): Promise<void> {
  if (proc.exitCode !== null || proc.signalCode !== null) return;
  const exited = new Promise<void>((ok) => proc.once("exit", () => ok()));
  proc.kill("SIGTERM");
  const timer = setTimeout(() => proc.kill("SIGKILL"), 15_000);
  await exited;
  clearTimeout(timer);
}

export async function startServer(): Promise<LiveServer> {
  const serverDir = resolve(process.env.MATRIX_SERVER_DIR ?? join(process.cwd(), "..", "..", "server"));
  const bin = join(serverDir, ".venv", "bin");
  if (!existsSync(join(bin, "python"))) {
    throw new Error(`matrix-server virtualenv not found in ${serverDir} (run \`uv sync --frozen\` there)`);
  }
  const tmp = mkdtempSync(join(tmpdir(), "matrix-sdk-ts-"));
  const port = await freePort();
  const env: NodeJS.ProcessEnv = {};
  for (const [key, value] of Object.entries(process.env)) {
    if (!key.startsWith("MATRIX_") && !key.toUpperCase().includes("PROXY")) env[key] = value;
  }
  Object.assign(env, {
    MATRIX_DATABASE_URL: `sqlite:///${join(tmp, "live.db")}`,
    MATRIX_SPAN_STORE: "memory",
    MATRIX_ARTIFACT_LOCAL_DIR: join(tmp, "artifacts"),
    MATRIX_ADMIN_TOKEN: ADMIN_TOKEN,
  });
  const logPath = join(tmp, "server.log");
  const logFd = openSync(logPath, "a");
  const opts = { cwd: serverDir, env, stdio: ["ignore", logFd, logFd] as ["ignore", number, number] };
  const api = spawn(
    join(bin, "python"),
    ["-m", "uvicorn", "matrix_server.app:create_app", "--factory", "--host", "127.0.0.1", "--port", String(port), "--log-level", "warning"],
    opts,
  );
  const endpoint = `http://127.0.0.1:${port}`;
  const log = () => (existsSync(logPath) ? readFileSync(logPath, "utf8") : "");
  const deadline = Date.now() + 60_000;
  for (;;) {
    if (api.exitCode !== null) throw new Error(`server exited early:\n${log()}`);
    try {
      if ((await fetch(`${endpoint}/health`, { signal: AbortSignal.timeout(1_000) })).status === 200) break;
    } catch {
      /* not up yet */
    }
    if (Date.now() > deadline) {
      await stopProcess(api);
      throw new Error(`server did not start:\n${log()}`);
    }
    await new Promise((r) => setTimeout(r, 200));
  }
  // The worker runs experiments; started after the API created the schema.
  const worker = spawn(join(bin, "matrix-worker"), [], opts);
  return {
    endpoint,
    log,
    async newProjectKey(name?: string): Promise<string> {
      const resp = await fetch(`${endpoint}/api/v1/admin/projects`, {
        method: "POST",
        headers: { Authorization: `Bearer ${ADMIN_TOKEN}`, "Content-Type": "application/json" },
        body: JSON.stringify({ name: name ?? `sdk-ts-${Math.random().toString(16).slice(2, 10)}` }),
      });
      if (resp.status !== 201) throw new Error(`could not create a project: ${resp.status} ${await resp.text()}`);
      return ((await resp.json()) as { api_key: string }).api_key;
    },
    async stop(): Promise<void> {
      await Promise.all([stopProcess(worker), stopProcess(api)]);
      rmSync(tmp, { recursive: true, force: true });
    },
  };
}
