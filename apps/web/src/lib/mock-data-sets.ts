// In-memory mock implementation of L7 Data Sets API (server/src/matrix_server/api/data_sets.py)
// for MATRIX_MOCK=1 and component/route tests. State lives on globalThis so SSR pages and API
// proxy routes share mutations within the same server process.

import { ApiError } from "./api-error";
import { NO_CONTENT } from "./mock-auth";
import type {
  DataSetDetail,
  DataSetDiffFile,
  DataSetDiffModified,
  DataSetDiffResponse,
  DataSetFileEntry,
  DataSetsListResponse,
  DataSetSummary,
  DataSetVersionDetail,
  DataSetVersionsListResponse,
  DataSetVersionSource,
  DataSetVersionSummary,
} from "./types";

type Params = Record<string, string | number | undefined>;

type SeedFile = DataSetFileEntry & { content: string };

type SeedVersion = {
  id: string;
  version: number;
  parent_version: number | null;
  manifest_sha256: string;
  message: string | null;
  source: DataSetVersionSource;
  created_at: string;
  created_by: string | null;
  files: SeedFile[];
};

type SeedDataSet = {
  id: string;
  name: string;
  kind: "files";
  description: string | null;
  created_at: string;
  created_by: string | null;
  referencedByRuns: boolean;
  tags: Record<string, number>;
  versions: SeedVersion[];
};

const STORE_KEY = "__matrixMockDataSetsStore";

function detSha256(seed: string): string {
  // Deterministic 64-hex synthetic digest (matches sha256 shape cleanly for UI & diff checks).
  let h1 = 0x811c9dc5;
  let h2 = 0x9e3779b9;
  for (let i = 0; i < seed.length; i++) {
    const c = seed.charCodeAt(i);
    h1 = Math.imul(h1 ^ c, 0x01000193) >>> 0;
    h2 = Math.imul(h2 ^ (c + i), 0x85ebca6b) >>> 0;
  }
  const parts: string[] = [];
  for (let i = 0; i < 8; i++) {
    h1 = Math.imul(h1 ^ (h2 >>> (i % 7)), 0x27d4eb2d) >>> 0;
    h2 = Math.imul(h2 + 0x9e3779b9, 0x165667b1) >>> 0;
    parts.push(((h1 ^ h2) >>> 0).toString(16).padStart(8, "0"));
  }
  return parts.join("");
}

function makeSeedDataSets(): SeedDataSet[] {
  const scV1Readme: SeedFile = {
    path: "README.md",
    sha256: detSha256("support-corpus:v1:README.md"),
    size: 1024,
    artifact_id: "art-dsf-sc-v1-readme",
    media_type: "text/markdown",
    content: "# support-corpus (v1)\n\nInitial ingestion of multilingual support transcripts.\n",
  };
  const scV1Train0: SeedFile = {
    path: "train/shard-000.jsonl",
    sha256: detSha256("support-corpus:v1:train/shard-000.jsonl"),
    size: 1_048_576,
    artifact_id: "art-dsf-sc-v1-train0",
    media_type: "application/x-ndjson",
    content: '{"id":"msg-1","locale":"en","prompt":"Reset MFA","response":"Open Settings -> Security."}\n',
  };
  const scV1Eval: SeedFile = {
    path: "eval/golden.jsonl",
    sha256: detSha256("support-corpus:v1:eval/golden.jsonl"),
    size: 131_072,
    artifact_id: "art-dsf-sc-v1-eval",
    media_type: "application/x-ndjson",
    content: '{"id":"gold-1","query":"Cancel renewal","expected":"billing_portal"}\n',
  };
  const scV1Legacy: SeedFile = {
    path: "legacy/deprecated-prompts.jsonl",
    sha256: detSha256("support-corpus:v1:legacy/deprecated-prompts.jsonl"),
    size: 24_576,
    artifact_id: "art-dsf-sc-v1-legacy",
    media_type: "application/x-ndjson",
    content: '{"id":"old-1","prompt":"Legacy routing rule"}\n',
  };

  const scV2Train0: SeedFile = {
    path: "train/shard-000.jsonl",
    sha256: detSha256("support-corpus:v2:train/shard-000.jsonl"),
    size: 1_180_000,
    artifact_id: "art-dsf-sc-v2-train0",
    media_type: "application/x-ndjson",
    content:
      '{"id":"msg-1","locale":"en","prompt":"Reset MFA","response":"Open Settings -> Security -> Reset."}\n',
  };
  const scV2Schema: SeedFile = {
    path: "metadata/schema.json",
    sha256: detSha256("support-corpus:v2:metadata/schema.json"),
    size: 2048,
    artifact_id: "art-dsf-sc-v2-schema",
    media_type: "application/json",
    content: JSON.stringify({ version: 2, fields: ["id", "locale", "prompt", "response"] }, null, 2) + "\n",
  };

  const scV3Readme: SeedFile = {
    path: "README.md",
    sha256: detSha256("support-corpus:v3:README.md"),
    size: 1420,
    artifact_id: "art-dsf-sc-v3-readme",
    media_type: "text/markdown",
    content: "# support-corpus (v3)\n\nCurated production corpus with shard-001 and refreshed golden eval split.\n",
  };
  const scV3Train1: SeedFile = {
    path: "train/shard-001.jsonl",
    sha256: detSha256("support-corpus:v3:train/shard-001.jsonl"),
    size: 960_000,
    artifact_id: "art-dsf-sc-v3-train1",
    media_type: "application/x-ndjson",
    content: '{"id":"msg-201","locale":"pt-BR","prompt":"Emitir segunda via","response":"Acesse Faturas."}\n',
  };
  const scV3Eval: SeedFile = {
    path: "eval/golden.jsonl",
    sha256: detSha256("support-corpus:v3:eval/golden.jsonl"),
    size: 164_000,
    artifact_id: "art-dsf-sc-v3-eval",
    media_type: "application/x-ndjson",
    content: '{"id":"gold-1","query":"Cancel renewal","expected":"billing_portal_v2"}\n',
  };

  const ocrV1Readme: SeedFile = {
    path: "README.md",
    sha256: detSha256("vision-ocr-samples:v1:README.md"),
    size: 640,
    artifact_id: "art-dsf-ocr-v1-readme",
    media_type: "text/markdown",
    content: "# vision-ocr-samples\n\nReceipt crops and bounding-box ground truth.\n",
  };
  const ocrV1Img1: SeedFile = {
    path: "images/receipt-001.png",
    sha256: detSha256("vision-ocr-samples:v1:images/receipt-001.png"),
    size: 412_800,
    artifact_id: "art-dsf-ocr-v1-img1",
    media_type: "image/png",
    content: "MOCK_PNG_RECEIPT_001\n",
  };
  const ocrV1Labels: SeedFile = {
    path: "annotations/labels.json",
    sha256: detSha256("vision-ocr-samples:v1:annotations/labels.json"),
    size: 18_432,
    artifact_id: "art-dsf-ocr-v1-labels",
    media_type: "application/json",
    content: JSON.stringify([{ image: "images/receipt-001.png", total: "42.90" }], null, 2) + "\n",
  };
  const ocrV2Img2: SeedFile = {
    path: "images/receipt-002.png",
    sha256: detSha256("vision-ocr-samples:v2:images/receipt-002.png"),
    size: 528_110,
    artifact_id: "art-dsf-ocr-v2-img2",
    media_type: "image/png",
    content: "MOCK_PNG_RECEIPT_002\n",
  };
  const ocrV2Labels: SeedFile = {
    path: "annotations/labels.json",
    sha256: detSha256("vision-ocr-samples:v2:annotations/labels.json"),
    size: 26_112,
    artifact_id: "art-dsf-ocr-v2-labels",
    media_type: "application/json",
    content: JSON.stringify(
      [
        { image: "images/receipt-001.png", total: "42.90" },
        { image: "images/receipt-002.png", total: "118.50" },
      ],
      null,
      2,
    ) + "\n",
  };

  return [
    {
      id: "dsf-support-corpus",
      name: "support-corpus",
      kind: "files",
      description:
        "Multilingual customer support transcripts, golden QA splits, and tokenizer metadata.",
      created_at: "2026-11-02T10:15:00Z",
      created_by: "andre@matrix.local",
      referencedByRuns: true,
      tags: { prod: 3, baseline: 1 },
      versions: [
        {
          id: "dsfv-support-v1",
          version: 1,
          parent_version: null,
          manifest_sha256: detSha256("support-corpus:manifest:v1"),
          message: "Initial ingestion of 2025 support tickets",
          source: { type: "sdk", ref: "scripts/ingest_support.py@a1b2c3d" },
          created_at: "2026-11-02T10:15:00Z",
          created_by: "andre@matrix.local",
          files: [scV1Readme, scV1Eval, scV1Legacy, scV1Train0],
        },
        {
          id: "dsfv-support-v2",
          version: 2,
          parent_version: 1,
          manifest_sha256: detSha256("support-corpus:manifest:v2"),
          message: "Deduplicate transcripts and add eval schema",
          source: { type: "cli", ref: "matrix data push ./support-corpus" },
          created_at: "2026-11-08T14:30:00Z",
          created_by: "elena@matrix.local",
          files: [scV1Readme, scV1Eval, scV2Schema, scV2Train0],
        },
        {
          id: "dsfv-support-v3",
          version: 3,
          parent_version: 2,
          manifest_sha256: detSha256("support-corpus:manifest:v3"),
          message: "Add shard-001 + refreshed golden eval split",
          source: { type: "sdk", ref: "run:run-dpo-01" },
          created_at: "2026-11-15T09:45:00Z",
          created_by: "andre@matrix.local",
          files: [scV3Readme, scV3Eval, scV2Schema, scV2Train0, scV3Train1],
        },
      ],
    },
    {
      id: "dsf-vision-ocr",
      name: "vision-ocr-samples",
      kind: "files",
      description: "Receipt OCR crops and structured JSON ground-truth annotations.",
      created_at: "2026-11-11T16:20:00Z",
      created_by: "elena@matrix.local",
      referencedByRuns: false,
      tags: { staging: 2 },
      versions: [
        {
          id: "dsfv-ocr-v1",
          version: 1,
          parent_version: null,
          manifest_sha256: detSha256("vision-ocr-samples:manifest:v1"),
          message: "Seed 120 receipt crops",
          source: { type: "cli", ref: "matrix data push ./vision-ocr" },
          created_at: "2026-11-11T16:20:00Z",
          created_by: "elena@matrix.local",
          files: [ocrV1Readme, ocrV1Labels, ocrV1Img1],
        },
        {
          id: "dsfv-ocr-v2",
          version: 2,
          parent_version: 1,
          manifest_sha256: detSha256("vision-ocr-samples:manifest:v2"),
          message: "Add corrected invoice annotations",
          source: { type: "sdk", ref: "notebooks/relabelling.ipynb" },
          created_at: "2026-11-16T11:10:00Z",
          created_by: "elena@matrix.local",
          files: [ocrV1Readme, ocrV2Labels, ocrV1Img1, ocrV2Img2],
        },
      ],
    },
  ];
}

/** Name and number of a version by its id, as the server resolves a run's `dataset_version_id`. */
export function dataSetVersionName(versionId: string): { name: string; version: number } | null {
  for (const ds of store().items) {
    const v = ds.versions.find((x) => x.id === versionId);
    if (v) return { name: ds.name, version: v.version };
  }
  return null;
}

function store(): { items: SeedDataSet[]; seq: number } {
  const g = globalThis as Record<string, unknown>;
  if (!g[STORE_KEY]) {
    g[STORE_KEY] = { items: makeSeedDataSets(), seq: 100 };
  }
  return g[STORE_KEY] as { items: SeedDataSet[]; seq: number };
}

export function resetMockDataSets(): void {
  const g = globalThis as Record<string, unknown>;
  g[STORE_KEY] = { items: makeSeedDataSets(), seq: 100 };
}

function safeDecode(seg: string): string {
  try {
    return decodeURIComponent(seg);
  } catch {
    return seg;
  }
}

function clampLimit(val: string | number | undefined, def = 50, max = 500): number {
  const n = Number(val ?? def);
  if (!Number.isFinite(n) || n < 1) return def;
  return Math.min(max, Math.floor(n));
}

function versionFileCount(v: SeedVersion): number {
  return v.files.length;
}

function versionTotalBytes(v: SeedVersion): number {
  return v.files.reduce((sum, f) => sum + f.size, 0);
}

function toDataSetSummary(ds: SeedDataSet): DataSetSummary {
  const latest =
    ds.versions.length > 0
      ? ds.versions.reduce((best, cur) => (cur.version > best.version ? cur : best), ds.versions[0])
      : null;
  return {
    id: ds.id,
    name: ds.name,
    kind: ds.kind,
    description: ds.description,
    version_count: ds.versions.length,
    latest_version: latest
      ? {
          version: latest.version,
          file_count: versionFileCount(latest),
          total_bytes: versionTotalBytes(latest),
          created_at: latest.created_at,
        }
      : null,
    created_at: ds.created_at,
    created_by: ds.created_by,
  };
}

function toDataSetDetail(ds: SeedDataSet): DataSetDetail {
  return {
    ...toDataSetSummary(ds),
    tags: { ...ds.tags },
  };
}

function toVersionSummary(ds: SeedDataSet, v: SeedVersion): DataSetVersionSummary {
  const tags = Object.entries(ds.tags)
    .filter(([, ver]) => ver === v.version)
    .map(([t]) => t)
    .sort();
  return {
    id: v.id,
    dataset: ds.name,
    data_set_id: ds.id,
    version: v.version,
    parent_version: v.parent_version,
    manifest_sha256: v.manifest_sha256,
    file_count: versionFileCount(v),
    total_bytes: versionTotalBytes(v),
    message: v.message,
    source: v.source,
    tags,
    created_at: v.created_at,
    created_by: v.created_by,
  };
}

function findDataSet(rawName: string): SeedDataSet {
  const name = safeDecode(rawName);
  const ds = store().items.find((d) => d.name === name);
  if (!ds) throw new ApiError(404, `Data set '${name}' not found`);
  return ds;
}

function findVersion(ds: SeedDataSet, rawVer: string): SeedVersion {
  const decoded = safeDecode(rawVer);
  if (decoded === "latest") {
    if (ds.versions.length === 0) {
      throw new ApiError(404, `Data set '${ds.name}' has no versions`);
    }
    return ds.versions.reduce((best, cur) => (cur.version > best.version ? cur : best), ds.versions[0]);
  }
  const vNum = Number(decoded);
  if (!Number.isInteger(vNum) || vNum < 1) {
    throw new ApiError(422, `Invalid version '${decoded}'`);
  }
  const found = ds.versions.find((v) => v.version === vNum);
  if (!found) throw new ApiError(404, `Version ${vNum} not found on '${ds.name}'`);
  return found;
}

export function dataSetsGet(path: string, params: Params = {}): unknown {
  const p = path.replace(/\/+$/, "");

  if (p === "/api/v1/data-sets") {
    const limit = clampLimit(params.limit, 50, 200);
    const offset = Math.max(0, Number(params.cursor ?? 0) || 0);
    const sorted = [...store().items].sort((a, b) => a.name.localeCompare(b.name));
    const slice = sorted.slice(offset, offset + limit).map(toDataSetSummary);
    const res: DataSetsListResponse = {
      items: slice,
      next_cursor: offset + limit < sorted.length ? String(offset + limit) : null,
    };
    return res;
  }

  let m: RegExpExecArray | null;

  if ((m = /^\/api\/v1\/data-sets\/([^/]+)$/.exec(p))) {
    const ds = findDataSet(m[1]);
    return toDataSetDetail(ds);
  }

  if ((m = /^\/api\/v1\/data-sets\/([^/]+)\/versions$/.exec(p))) {
    const ds = findDataSet(m[1]);
    const limit = clampLimit(params.limit, 50, 200);
    const ordered = [...ds.versions].sort((a, b) => b.version - a.version);
    const cursorVal = params.cursor !== undefined ? Number(params.cursor) : null;
    const filtered =
      cursorVal !== null && Number.isFinite(cursorVal)
        ? ordered.filter((v) => v.version < cursorVal)
        : ordered;
    const slice = filtered.slice(0, limit);
    const nextCursor = filtered.length > limit && slice.length > 0 ? slice[slice.length - 1].version : null;
    const res: DataSetVersionsListResponse = {
      items: slice.map((v) => toVersionSummary(ds, v)),
      next_cursor: nextCursor,
    };
    return res;
  }

  if ((m = /^\/api\/v1\/data-sets\/([^/]+)\/versions\/([^/]+)$/.exec(p))) {
    const ds = findDataSet(m[1]);
    const ver = findVersion(ds, m[2]);
    const limit = clampLimit(params.limit, 50, 500);
    const offset = Math.max(0, Number(params.cursor ?? 0) || 0);
    const prefix = typeof params.prefix === "string" ? params.prefix.trim() : "";
    const matching = [...ver.files]
      .sort((a, b) => a.path.localeCompare(b.path))
      .filter((f) => (prefix ? f.path.startsWith(prefix) : true));
    const slice = matching.slice(offset, offset + limit).map(({ content: _c, ...entry }) => entry);
    const res: DataSetVersionDetail = {
      version: toVersionSummary(ds, ver),
      files: {
        items: slice,
        next_cursor: offset + limit < matching.length ? String(offset + limit) : null,
      },
    };
    return res;
  }

  if ((m = /^\/api\/v1\/data-sets\/([^/]+)\/versions\/([^/]+)\/diff\/([^/]+)$/.exec(p))) {
    const ds = findDataSet(m[1]);
    const verA = findVersion(ds, m[2]);
    const verB = findVersion(ds, m[3]);

    const mapA = new Map(verA.files.map((f) => [f.path, f]));
    const mapB = new Map(verB.files.map((f) => [f.path, f]));

    const allAdded: DataSetDiffFile[] = [];
    const allRemoved: DataSetDiffFile[] = [];
    const allModified: DataSetDiffModified[] = [];
    let unchangedCount = 0;

    for (const [fPath, fileB] of [...mapB.entries()].sort((a, b) => a[0].localeCompare(b[0]))) {
      const fileA = mapA.get(fPath);
      if (!fileA) {
        allAdded.push({ path: fPath, sha256: fileB.sha256, size: fileB.size });
      } else if (fileA.sha256 !== fileB.sha256) {
        allModified.push({
          path: fPath,
          from: { sha256: fileA.sha256, size: fileA.size },
          to: { sha256: fileB.sha256, size: fileB.size },
        });
      } else {
        unchangedCount += 1;
      }
    }
    for (const [fPath, fileA] of [...mapA.entries()].sort((a, b) => a[0].localeCompare(b[0]))) {
      if (!mapB.has(fPath)) {
        allRemoved.push({ path: fPath, sha256: fileA.sha256, size: fileA.size });
      }
    }

    const kind = typeof params.kind === "string" ? params.kind : undefined;
    if (kind && kind !== "added" && kind !== "removed" && kind !== "modified") {
      throw new ApiError(422, `Invalid diff kind '${kind}'`);
    }

    type DiffTagged =
      | { k: "added"; item: DataSetDiffFile }
      | { k: "removed"; item: DataSetDiffFile }
      | { k: "modified"; item: DataSetDiffModified };

    const flat: DiffTagged[] = [
      ...(kind && kind !== "added" ? [] : allAdded.map((item) => ({ k: "added" as const, item }))),
      ...(kind && kind !== "removed" ? [] : allRemoved.map((item) => ({ k: "removed" as const, item }))),
      ...(kind && kind !== "modified" ? [] : allModified.map((item) => ({ k: "modified" as const, item }))),
    ];

    const limit = clampLimit(params.limit, 100, 500);
    const offset = Math.max(0, Number(params.cursor ?? 0) || 0);
    const slice = flat.slice(offset, offset + limit);
    const withCounts = String(params.with_counts ?? "true").toLowerCase() !== "false";

    const res: DataSetDiffResponse = {
      from_version: verA.version,
      to_version: verB.version,
      added: slice.filter((x) => x.k === "added").map((x) => x.item as DataSetDiffFile),
      removed: slice.filter((x) => x.k === "removed").map((x) => x.item as DataSetDiffFile),
      modified: slice.filter((x) => x.k === "modified").map((x) => x.item as DataSetDiffModified),
      // Like the server: `with_counts=false` (pages after the first) skips the whole-diff counts.
      unchanged_count: withCounts ? unchangedCount : null,
      counts: withCounts
        ? {
            added: allAdded.length,
            removed: allRemoved.length,
            modified: allModified.length,
          }
        : null,
      next_cursor: offset + limit < flat.length ? String(offset + limit) : null,
    };
    return res;
  }

  return undefined;
}

export function dataSetsSend(
  method: string,
  path: string,
  body: unknown,
  params: Params = {},
): unknown {
  const m = method.toUpperCase();
  const p = path.replace(/\/+$/, "");

  if (m === "POST" && p === "/api/v1/data-sets") {
    const payload = (body ?? {}) as { name?: unknown; kind?: unknown; description?: unknown };
    const name = typeof payload.name === "string" ? payload.name.trim() : "";
    if (!name || !/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(name)) {
      throw new ApiError(
        422,
        "Data set name must start with an alphanumeric character and use only [A-Za-z0-9._-]",
      );
    }
    const kind = payload.kind ?? "files";
    if (kind !== "files") {
      throw new ApiError(422, "Only kind='files' is supported");
    }
    const st = store();
    if (st.items.some((d) => d.name === name)) {
      throw new ApiError(409, `Data set '${name}' already exists`);
    }
    st.seq += 1;
    const created: SeedDataSet = {
      id: `dsf-${st.seq}`,
      name,
      kind: "files",
      description:
        typeof payload.description === "string" && payload.description.trim()
          ? payload.description.trim()
          : null,
      created_at: new Date().toISOString(),
      created_by: "admin@matrix.local",
      referencedByRuns: false,
      tags: {},
      versions: [],
    };
    st.items.push(created);
    return toDataSetSummary(created);
  }

  let match: RegExpExecArray | null;

  if (m === "DELETE" && (match = /^\/api\/v1\/data-sets\/([^/]+)$/.exec(p))) {
    const name = safeDecode(match[1]);
    const st = store();
    const idx = st.items.findIndex((d) => d.name === name);
    if (idx === -1) throw new ApiError(404, `Data set '${name}' not found`);
    const ds = st.items[idx];
    const force = params.force === "true" || params.force === "1";
    if (ds.referencedByRuns && !force) {
      throw new ApiError(
        409,
        `Data set '${ds.name}' has versions referenced by training runs. Pass ?force=true to delete anyway.`,
      );
    }
    st.items.splice(idx, 1);
    return NO_CONTENT;
  }

  if ((match = /^\/api\/v1\/data-sets\/([^/]+)\/tags\/([^/]+)$/.exec(p))) {
    const ds = findDataSet(match[1]);
    const tag = safeDecode(match[2]).trim();
    if (!tag || tag.toLowerCase() === "latest") {
      throw new ApiError(422, "Tag name 'latest' is reserved and cannot be modified");
    }
    if (m === "PUT") {
      const payload = (body ?? {}) as { version?: unknown };
      const verNum = Number(payload.version);
      if (!Number.isInteger(verNum) || verNum < 1) {
        throw new ApiError(422, "Tag target 'version' must be a positive integer");
      }
      if (!ds.versions.some((v) => v.version === verNum)) {
        throw new ApiError(404, `Version ${verNum} not found on '${ds.name}'`);
      }
      ds.tags[tag] = verNum;
      return { tag, version: verNum, tags: { ...ds.tags } };
    }
    if (m === "DELETE") {
      if (!(tag in ds.tags)) {
        throw new ApiError(404, `Tag '${tag}' not found on '${ds.name}'`);
      }
      delete ds.tags[tag];
      return NO_CONTENT;
    }
  }

  return undefined;
}

export function dataSetFileDownload(path: string, params: Params = {}): Response | undefined {
  const m = /^\/api\/v1\/data-sets\/([^/]+)\/versions\/([^/]+)\/files\/(.+)$/.exec(path);
  if (!m) return undefined;

  const ds = findDataSet(m[1]);
  const ver = findVersion(ds, m[2]);
  const requestedPath = m[3].split("/").map(safeDecode).join("/");
  const file = ver.files.find((f) => f.path === requestedPath);
  if (!file) {
    throw new ApiError(404, `File '${requestedPath}' not found in ${ds.name} v${ver.version}`);
  }

  const inline = params.inline === "true" || params.inline === "1";
  const baseName = (file.path.split("/").pop() || "file").replace(/[^\w.-]/g, "_");
  return new Response(file.content, {
    status: 200,
    headers: {
      "content-type": file.media_type ?? "application/octet-stream",
      "content-disposition": `${inline ? "inline" : "attachment"}; filename="${baseName}"`,
      "x-content-sha256": file.sha256,
      "x-content-type-options": "nosniff",
    },
  });
}
