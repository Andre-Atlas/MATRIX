// W1 (Ciclo 7): reads the sources of the operations screen on the Next server. The metrics token
// (MATRIX_METRICS_TOKEN, the same value the api and the worker use) never leaves this module: no client
// component, header or error text carries it. The last backup comes from the status file of `make backup`. Under MATRIX_MOCK=1 the fixtures of `mock-operations.ts` stand in.
import { readFile, stat } from "node:fs/promises";
import path from "node:path";
import { mockOperationsInput } from "./mock-operations";
import type { OpsInput, Readiness, SourceState } from "./operations";
import { apiBase } from "./upstream";

/** Each source gets this long; the screen shows what answered in time. */
export const OPS_TIMEOUT_MS = 3000;
/** A `/metrics` body larger than this is dropped, and the reading stops there (the platform's is a few dozen KB). */
export const MAX_BODY_BYTES = 2_000_000;
const MIN_TOKEN_CHARS = 16; // as the servers: a shorter token keeps /metrics off there too

export function metricsToken(): string | null {
  const t = (process.env.MATRIX_METRICS_TOKEN ?? "").trim();
  return t.length >= MIN_TOKEN_CHARS ? t : null;
}

/** The worker's `/metrics`: MATRIX_WORKER_METRICS_URL (compose: http://worker:9464/metrics), http(s) only. */
export function workerMetricsUrl(): string | null {
  const raw = (process.env.MATRIX_WORKER_METRICS_URL ?? "http://localhost:9464/metrics").trim();
  try {
    const u = new URL(raw);
    return u.protocol === "http:" || u.protocol === "https:" ? u.toString() : null;
  } catch {
    return null;
  }
}

/** The body as text, read in parts; null (and the connection closed) as soon as it passes `max` bytes. */
async function readCapped(res: Response, max: number): Promise<string | null> {
  if (!res.body) return "";
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let size = 0;
  let text = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return text + decoder.decode();
    size += value.byteLength;
    if (size > max) {
      await reader.cancel().catch(() => undefined);
      return null;
    }
    text += decoder.decode(value, { stream: true });
  }
}

async function scrape(url: string | null, token: string | null): Promise<{ state: SourceState; text: string | null }> {
  if (!token || !url) return { state: "off", text: null };
  try {
    const res = await fetch(url, {
      headers: { authorization: `Bearer ${token}`, accept: "text/plain" },
      cache: "no-store",
      redirect: "manual",
      signal: AbortSignal.timeout(OPS_TIMEOUT_MS),
    });
    if (res.status === 404) return { state: "off", text: null };
    if (res.status === 401 || res.status === 403) return { state: "denied", text: null };
    if (!res.ok) return { state: "unreachable", text: null };
    const text = await readCapped(res, MAX_BODY_BYTES);
    return text === null ? { state: "unreachable", text: null } : { state: "ok", text };
  } catch {
    return { state: "unreachable", text: null };
  }
}

/** The file `make backup` writes (scripts/backup.py, STATUS_FILE) and the backup-status exporter serves. */
const BACKUP_STATUS_FILE = "matrix_backup.prom";
const MAX_STATUS_BYTES = 64 * 1024;

/** MATRIX_BACKUP_STATUS_DIR (compose: the read-only mount of deploy/observability/textfile); outside compose the
 * repository's own folder, seen from apps/web. */
export function backupStatusDir(): string {
  const raw = (process.env.MATRIX_BACKUP_STATUS_DIR ?? "").trim();
  return raw || path.resolve(process.cwd(), "../../deploy/observability/textfile");
}

// The folder is only known at run time. Without `turbopackIgnore` the build would trace the whole project (src/, e2e/,
// configs) into .next/standalone and the web image; nothing here needs to be bundled.
export async function readBackupStatus(dir = backupStatusDir()): Promise<OpsInput["backup"]> {
  try {
    if (!(await stat(/*turbopackIgnore: true*/ dir)).isDirectory()) return { state: "off", text: null };
  } catch {
    return { state: "off", text: null };
  }
  try {
    const file = path.join(dir, BACKUP_STATUS_FILE);
    const info = await stat(/*turbopackIgnore: true*/ file);
    if (!info.isFile() || info.size > MAX_STATUS_BYTES) return { state: "unreachable", text: null };
    return { state: "ok", text: await readFile(/*turbopackIgnore: true*/ file, "utf8") };
  } catch (err) {
    // No file yet: no backup has finished since the folder exists.
    if ((err as NodeJS.ErrnoException)?.code === "ENOENT") return { state: "ok", text: null };
    return { state: "unreachable", text: null };
  }
}

async function readiness(): Promise<Readiness> {
  try {
    const res = await fetch(`${apiBase()}/ready`, { cache: "no-store", redirect: "manual", signal: AbortSignal.timeout(OPS_TIMEOUT_MS) });
    if (res.status !== 200 && res.status !== 503) return null;
    const body = (await res.json()) as { status?: unknown; dependencies?: unknown };
    const status = body.status === "ready" ? "ready" : body.status === "unavailable" ? "unavailable" : null;
    if (!status) return null;
    const dependencies: Record<string, string> = {};
    if (body.dependencies && typeof body.dependencies === "object") {
      for (const [k, v] of Object.entries(body.dependencies as Record<string, unknown>).slice(0, 20)) {
        if (typeof v === "string") dependencies[k.slice(0, 40)] = v.slice(0, 40);
      }
    }
    return { status, dependencies };
  } catch {
    return null;
  }
}

export async function readOperations(): Promise<OpsInput> {
  if (process.env.MATRIX_MOCK === "1") return mockOperationsInput(new Date());
  const token = metricsToken();
  const [ready, api, worker, backup] = await Promise.all([
    readiness(),
    scrape(`${apiBase()}/metrics`, token),
    scrape(workerMetricsUrl(), token),
    readBackupStatus(),
  ]);
  return { readAt: new Date().toISOString(), ready, api, worker, backup };
}
