import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { mkdtemp, mkdir, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, it } from "node:test";

import { MatrixClient, MatrixError, filesFromDirectory, guessMediaType } from "../../src/index.js";
import { fakeFetch, json, type Recorded } from "../helpers.js";

const sha = (text: string) => createHash("sha256").update(text).digest("hex");
const client = (f: ReturnType<typeof fakeFetch>) => new MatrixClient({ apiKey: "mx_k", endpoint: "http://m.test", fetch: f });

describe("data-sets upload", () => {
  it("uploads only the contents the server lacks, once per digest, then creates the version", async () => {
    const dir = await mkdtemp(join(tmpdir(), "mx-ds-"));
    try {
      await mkdir(join(dir, "train"));
      await writeFile(join(dir, "train", "a.txt"), "alpha");
      await writeFile(join(dir, "readme.md"), "# r");
      const files = await filesFromDirectory(dir);
      assert.deepEqual(files.map((f) => f.path), ["readme.md", "train/a.txt"]);
      const f = fakeFetch((req: Recorded) => {
        const p = req.url.pathname;
        if (p === "/api/v1/data-sets") return json({ detail: "data-set already exists" }, 409);
        if (p === "/api/v1/data-sets/_files/missing") return json({ missing: [sha("alpha")] });
        if (p === "/api/v1/artifacts") return json({ id: "a1" }, 201);
        return json({ version: 2, file_count: 3 }, 201);
      });
      const version = await client(f).dataSets.uploadVersion(
        "corpus",
        [...files, { path: "copy.txt", data: "alpha" }],
        { message: "second", parentVersion: 1 },
      );
      assert.equal(version.created, true);
      assert.deepEqual(f.calls.map((c) => `${c.method} ${c.url.pathname}`), [
        "POST /api/v1/data-sets",
        "POST /api/v1/data-sets/_files/missing",
        "POST /api/v1/artifacts",
        "POST /api/v1/data-sets/corpus/versions",
      ]);
      assert.deepEqual((f.calls[1]?.body as { sha256: string[] }).sha256, [sha("# r"), sha("alpha")].sort());
      const upload = f.calls[2];
      assert.equal(upload?.headers.get("x-sha256"), sha("alpha"));
      assert.equal(upload?.headers.get("x-owner-kind"), "data_set");
      assert.equal(new TextDecoder().decode(upload?.raw), "alpha");
      assert.deepEqual(f.calls[3]?.body, {
        files: [
          { path: "readme.md", sha256: sha("# r"), size: 3, media_type: "text/markdown" },
          { path: "train/a.txt", sha256: sha("alpha"), size: 5, media_type: "text/plain" },
          { path: "copy.txt", sha256: sha("alpha"), size: 5, media_type: "text/plain" },
        ],
        message: "second",
        parent_version: 1,
      });
    } finally {
      await rm(dir, { recursive: true, force: true });
    }
  });

  it("reports an unchanged manifest as created: false and refuses duplicate paths", async () => {
    const f = fakeFetch((req) =>
      req.url.pathname.endsWith("/missing") ? json({ missing: [] }) : req.url.pathname.endsWith("/versions") ? json({ version: 1 }, 200) : json({}, 201),
    );
    const v = await client(f).dataSets.uploadVersion("c", [{ path: "x", data: new Uint8Array([1]) }], { create: false });
    assert.equal(v.created, false);
    assert.equal(f.calls.length, 2);
    await assert.rejects(
      client(f).dataSets.uploadVersion("c", [{ path: "x", data: "1" }, { path: "x", data: "2" }]),
      MatrixError,
    );
  });

  it("guesses common media types", () => {
    assert.equal(guessMediaType("a/B.JSONL"), "application/jsonl");
    assert.equal(guessMediaType("blob"), "application/octet-stream");
  });
});

describe("data-sets download", () => {
  it("checks the sha256 and follows a redirect without the MATRIX key", async () => {
    const body = "payload";
    const f = fakeFetch((req) => {
      if (req.url.host === "m.test") {
        return new Response(null, { status: 307, headers: { location: "https://store.test/obj?sig=1", "x-content-sha256": sha(body) } });
      }
      return new Response(body, { status: 200 });
    });
    const bytes = await client(f).dataSets.download("corpus", "latest", "dir/a b.txt");
    assert.equal(new TextDecoder().decode(bytes), body);
    assert.equal(f.calls[0]?.url.pathname, "/api/v1/data-sets/corpus/versions/latest/files/dir/a%20b.txt");
    assert.equal(f.calls[0]?.headers.get("authorization"), "Bearer mx_k");
    assert.equal(f.calls[1]?.url.host, "store.test");
    assert.equal(f.calls[1]?.headers.get("authorization"), null);
  });

  it("fails on a digest mismatch", async () => {
    const f = fakeFetch(() => new Response("tampered", { status: 200, headers: { "x-content-sha256": sha("original") } }));
    await assert.rejects(client(f).dataSets.download("c", 1, "a"), /sha256 mismatch/);
  });
});
