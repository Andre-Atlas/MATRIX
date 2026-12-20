/**
 * File data-sets (contract G3 section 2): versioned manifests of files over the artifact store.
 * Not to be confused with `DatasetsClient` (evaluation items).
 *
 * `uploadVersion` hashes the files, asks the server which contents it does not have yet, uploads
 * only those (as artifacts) and creates the version from the manifest. A manifest identical to the
 * latest version's returns that version with `created: false`.
 */

import { createHash } from "node:crypto";
import { createReadStream, openAsBlob } from "node:fs";
import { readdir, stat } from "node:fs/promises";
import { basename, join, relative, sep as pathSep } from "node:path";

import { MatrixApiError, MatrixError } from "./errors.js";
import { type HttpClient, parseJsonBody, seg } from "./http.js";
import type { ManifestEntryIn } from "./types.js";

const TRANSFER_TIMEOUT_MS = 600_000;
const MISSING_BATCH = 5000;

const MEDIA_TYPES: Record<string, string> = {
  ".csv": "text/csv",
  ".gif": "image/gif",
  ".html": "text/html",
  ".jpeg": "image/jpeg",
  ".jpg": "image/jpeg",
  ".json": "application/json",
  ".jsonl": "application/jsonl",
  ".md": "text/markdown",
  ".parquet": "application/vnd.apache.parquet",
  ".pdf": "application/pdf",
  ".png": "image/png",
  ".tsv": "text/tab-separated-values",
  ".txt": "text/plain",
  ".wav": "audio/wav",
  ".webp": "image/webp",
};

export function guessMediaType(name: string): string {
  const dot = name.lastIndexOf(".");
  return (dot >= 0 && MEDIA_TYPES[name.slice(dot).toLowerCase()]) || "application/octet-stream";
}

/** A file to put in a version: bytes in memory, or a file on disk (`file`, read as a stream). */
export type FileSource =
  | { path: string; data: Uint8Array | ArrayBuffer | Blob | string; mediaType?: string }
  | { path: string; file: string; mediaType?: string };

export interface DataSet {
  id: string;
  name: string;
  kind: string;
  description: string | null;
  version_count: number;
  /** A summary of the highest version; null before the first one. */
  latest_version: { version: number; file_count: number; total_bytes: number; created_at: string | null } | null;
  created_at: string | null;
  created_by: string | null;
  [key: string]: unknown;
}

export interface DataSetVersion {
  id: string;
  dataset: string;
  data_set_id: string;
  version: number;
  parent_version: number | null;
  manifest_sha256: string;
  file_count: number;
  total_bytes: number;
  message: string | null;
  /** Where the version came from: `upload` (the SDK) or another importer, with its reference. */
  source: { type: string; ref: string | null };
  tags: string[];
  created_at: string | null;
  created_by: string | null;
  [key: string]: unknown;
}

export interface DataSetFile {
  path: string;
  sha256: string;
  size: number;
  artifact_id: string | null;
  media_type: string | null;
  [key: string]: unknown;
}

/** A file added or removed between two versions. */
export interface DataSetDiffFile {
  path: string;
  sha256: string;
  size: number;
}

/** A file whose contents changed between two versions. */
export interface DataSetDiffChange {
  path: string;
  from: { sha256: string; size: number };
  to: { sha256: string; size: number };
}

export interface DataSetDiff {
  from_version: number;
  to_version: number;
  added: DataSetDiffFile[];
  removed: DataSetDiffFile[];
  modified: DataSetDiffChange[];
  unchanged_count: number | null;
  counts: Record<string, number> | null;
  next_cursor: string | null;
  [key: string]: unknown;
}

/**
 * Every file under `directory`, named relative to it with `/` separators, in a stable order.
 *
 * A symbolic link to a file is uploaded with the target's bytes under the link's own path (as the
 * Python SDK does). A link to a directory, or a broken link, raises `MatrixError` instead of being
 * left out without notice (X1-03): pass the target directory itself, or remove the link.
 */
export async function filesFromDirectory(directory: string): Promise<FileSource[]> {
  const out: FileSource[] = [];
  const walk = async (dir: string): Promise<void> => {
    const entries = await readdir(dir, { withFileTypes: true });
    entries.sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
    for (const entry of entries) {
      const full = join(dir, entry.name);
      const name = relative(directory, full).split(pathSep).join("/");
      if (entry.isDirectory()) await walk(full);
      else if (entry.isFile()) out.push({ path: name, file: full });
      else if (entry.isSymbolicLink()) {
        const target = await stat(full).catch(() => null);
        if (target?.isFile()) out.push({ path: name, file: full });
        else if (target?.isDirectory()) {
          throw new MatrixError(`${name} is a symbolic link to a directory, which is not followed; upload its target instead`);
        } else {
          throw new MatrixError(`${name} is a broken symbolic link or does not point to a regular file`);
        }
      }
    }
  };
  await walk(directory);
  if (out.length === 0) throw new MatrixError(`nothing to upload: ${directory} has no files`);
  return out;
}

async function toBlob(source: FileSource): Promise<Blob> {
  if ("file" in source) return openAsBlob(source.file);
  const { data } = source;
  if (data instanceof Blob) return data;
  if (typeof data === "string") return new Blob([new TextEncoder().encode(data)]);
  return new Blob([data instanceof Uint8Array ? new Uint8Array(data) : data]);
}

async function sha256Of(source: FileSource, blob: Blob): Promise<string> {
  const hash = createHash("sha256");
  if ("file" in source) {
    for await (const chunk of createReadStream(source.file)) hash.update(chunk as Buffer);
  } else {
    for await (const chunk of blob.stream()) hash.update(chunk);
  }
  return hash.digest("hex");
}

export class DataSetsClient {
  readonly #http: HttpClient;

  constructor(http: HttpClient) {
    this.#http = http;
  }

  async create(name: string, description?: string): Promise<DataSet> {
    const json: Record<string, unknown> = { name };
    if (description !== undefined) json.description = description;
    return this.#http.request<DataSet>("POST", "/api/v1/data-sets", { json });
  }

  async get(name: string): Promise<DataSet & { tags: Record<string, number> }> {
    return this.#http.request("GET", `/api/v1/data-sets/${seg(name)}`);
  }

  async list(options: { limit?: number; cursor?: string } = {}): Promise<{ items: DataSet[]; next_cursor: string | null }> {
    return this.#http.request("GET", "/api/v1/data-sets", { query: { ...options } });
  }

  async delete(name: string, options: { force?: boolean } = {}): Promise<void> {
    await this.#http.request("DELETE", `/api/v1/data-sets/${seg(name)}`, { query: { force: options.force ?? false } });
  }

  /** Newest first; `cursor` is the last version number of the previous page. */
  async listVersions(
    name: string,
    options: { limit?: number; cursor?: number } = {},
  ): Promise<{ items: DataSetVersion[]; next_cursor: number | null }> {
    return this.#http.request("GET", `/api/v1/data-sets/${seg(name)}/versions`, { query: { ...options } });
  }

  /** One version (a number, `latest` or a tag) with one page of its files. */
  async getVersion(
    name: string,
    version: number | string = "latest",
    options: { limit?: number; cursor?: string; prefix?: string } = {},
  ): Promise<{ version: DataSetVersion; files: { items: DataSetFile[]; next_cursor: string | null } }> {
    return this.#http.request("GET", `/api/v1/data-sets/${seg(name)}/versions/${seg(version)}`, {
      query: { limit: 200, ...options },
    });
  }

  /** Every file of a version, following the cursor. */
  async *listFiles(name: string, version: number | string = "latest", prefix?: string): AsyncGenerator<DataSetFile> {
    let cursor: string | undefined;
    do {
      const page = await this.getVersion(name, version, {
        limit: 1000,
        ...(cursor ? { cursor } : {}),
        ...(prefix ? { prefix } : {}),
      });
      yield* page.files.items;
      cursor = page.files.next_cursor ?? undefined;
    } while (cursor);
  }

  async diff(
    name: string,
    a: number | string,
    b: number | string,
    options: { limit?: number; cursor?: string; kind?: "added" | "removed" | "modified" } = {},
  ): Promise<DataSetDiff> {
    return this.#http.request("GET", `/api/v1/data-sets/${seg(name)}/versions/${seg(a)}/diff/${seg(b)}`, {
      query: { ...options },
    });
  }

  async setTag(name: string, tag: string, version: number): Promise<Record<string, unknown>> {
    return this.#http.request("PUT", `/api/v1/data-sets/${seg(name)}/tags/${seg(tag)}`, { json: { version } });
  }

  async deleteTag(name: string, tag: string): Promise<void> {
    await this.#http.request("DELETE", `/api/v1/data-sets/${seg(name)}/tags/${seg(tag)}`);
  }

  /** Creates a version from `files` (see the module comment). Returns it with `created`. */
  async uploadVersion(
    name: string,
    files: FileSource[],
    options: { message?: string; parentVersion?: number; create?: boolean } = {},
  ): Promise<DataSetVersion & { created: boolean }> {
    if (files.length === 0) throw new MatrixError("nothing to upload: no files given");
    const seen = new Set<string>();
    for (const f of files) {
      if (seen.has(f.path)) throw new MatrixError(`duplicate path in upload: ${f.path}`);
      seen.add(f.path);
    }
    if (options.create !== false) {
      await this.#http.request("POST", "/api/v1/data-sets", { json: { name }, accept: [409] });
    }
    const entries: ManifestEntryIn[] = [];
    const blobs = new Map<string, { blob: Blob; filename: string; mediaType: string }>();
    for (const source of files) {
      const blob = await toBlob(source);
      const sha = await sha256Of(source, blob);
      const mediaType = source.mediaType ?? guessMediaType(source.path);
      entries.push({ path: source.path, sha256: sha, size: blob.size, media_type: mediaType });
      if (!blobs.has(sha)) blobs.set(sha, { blob, filename: basename(source.path), mediaType });
    }
    const shas = [...blobs.keys()].sort();
    const missing: string[] = [];
    for (let i = 0; i < shas.length; i += MISSING_BATCH) {
      const res = await this.#http.request<{ missing: string[] }>("POST", "/api/v1/data-sets/_files/missing", {
        json: { sha256: shas.slice(i, i + MISSING_BATCH) },
      });
      missing.push(...res.missing);
    }
    for (const sha of missing) {
      const entry = blobs.get(sha);
      if (!entry) throw new MatrixError(`server asked for an unknown digest ${sha}`);
      await this.#http.request("POST", "/api/v1/artifacts", {
        body: entry.blob,
        timeoutMs: TRANSFER_TIMEOUT_MS,
        headers: {
          "Content-Type": entry.mediaType,
          "X-Filename": encodeURIComponent(entry.filename), // the server unquotes it
          "X-Sha256": sha,
          "X-Owner-Kind": "data_set",
        },
      });
    }
    const json: Record<string, unknown> = { files: entries };
    if (options.message !== undefined) json.message = options.message;
    if (options.parentVersion !== undefined) json.parent_version = options.parentVersion;
    const path = `/api/v1/data-sets/${seg(name)}/versions`;
    const resp = await this.#http.raw("POST", path, {
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(json),
      timeoutMs: TRANSFER_TIMEOUT_MS,
    });
    if (resp.status !== 200 && resp.status !== 201) {
      const text = await resp.text();
      let detail: unknown = text.slice(0, 300);
      try {
        detail = (JSON.parse(text) as { detail?: unknown }).detail ?? detail;
      } catch {
        /* not JSON */
      }
      throw new MatrixApiError("POST", path, resp.status, detail);
    }
    const version = parseJsonBody<DataSetVersion | undefined>("POST", path, resp.status, await resp.text());
    if (!version || typeof version !== "object") {
      throw new MatrixError(`POST ${path}: HTTP ${resp.status} response has no version`);
    }
    return { ...version, created: resp.status === 201 };
  }

  /**
   * One file of a version, checked against its sha256. A redirect to the storage host is followed
   * without the MATRIX credential.
   *
   * The digest comes from the `x-content-sha256` header, which the MATRIX server always sends. A
   * response without it raises `MatrixError` (X1-04), since nothing could be checked; pass
   * `{ allowUnverified: true }` to accept such a file as it came.
   */
  async download(
    name: string,
    version: number | string,
    path: string,
    options: { allowUnverified?: boolean } = {},
  ): Promise<Uint8Array> {
    const url = `/api/v1/data-sets/${seg(name)}/versions/${seg(version)}/files/${path.split("/").map(seg).join("/")}`;
    let resp = await this.#http.raw("GET", url, { redirect: "manual", timeoutMs: TRANSFER_TIMEOUT_MS });
    let expected = resp.headers.get("x-content-sha256");
    if ([301, 302, 303, 307, 308].includes(resp.status)) {
      const location = resp.headers.get("location");
      await resp.body?.cancel();
      if (!location) throw new MatrixError(`could not download ${path}: redirect without a location`);
      resp = await this.#http.fetch(new URL(location, this.#http.endpoint), {
        redirect: "manual",
        signal: AbortSignal.timeout(TRANSFER_TIMEOUT_MS),
      });
      if (resp.status >= 300 && resp.status < 400) {
        await resp.body?.cancel();
        throw new MatrixError(`could not download ${path}: the storage host redirected again`);
      }
      expected = expected ?? resp.headers.get("x-content-sha256");
    }
    if (resp.status !== 200) {
      throw new MatrixApiError("GET", url, resp.status, (await resp.text()).slice(0, 300));
    }
    const bytes = new Uint8Array(await resp.arrayBuffer());
    const got = createHash("sha256").update(bytes).digest("hex");
    if (!expected) {
      if (options.allowUnverified) return bytes;
      throw new MatrixError(
        `could not verify ${path}: the response has no x-content-sha256 header (pass allowUnverified to accept it)`,
      );
    }
    if (got !== expected.toLowerCase()) {
      throw new MatrixError(`sha256 mismatch for ${path}: expected ${expected}, got ${got}`);
    }
    return bytes;
  }
}
