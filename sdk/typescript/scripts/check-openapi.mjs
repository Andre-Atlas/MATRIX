// Regenerates the SDK's OpenAPI contract from the server and the TypeScript types from it, and
// fails when either differs from what is committed (X1, ciclo 7). With `--write` it updates them.
//
//   npm run openapi:check            # CI
//   npm run openapi:check -- --write # after changing a route the SDK uses
//
// Needs `uv` and the server's dependencies (`uv sync --frozen` in server/).

import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

const root = resolve(import.meta.dirname, "..");
const serverDir = resolve(process.env.MATRIX_SERVER_DIR ?? join(root, "..", "..", "server"));
const write = process.argv.includes("--write");
const tmp = mkdtempSync(join(tmpdir(), "matrix-openapi-"));

const targets = [
  { committed: join(root, "openapi.json"), fresh: join(tmp, "openapi.json") },
  { committed: join(root, "src", "generated", "openapi.ts"), fresh: join(tmp, "openapi.ts") },
];

try {
  execFileSync(
    "uv",
    ["run", "--project", serverDir, "--frozen", "python", join(root, "scripts", "export_openapi.py"), targets[0].fresh],
    { cwd: serverDir, stdio: "inherit" },
  );
  execFileSync(
    join(root, "node_modules", ".bin", "openapi-typescript"),
    [targets[0].fresh, "-o", targets[1].fresh],
    { cwd: root, stdio: "inherit" },
  );
  const stale = [];
  for (const { committed, fresh } of targets) {
    const next = readFileSync(fresh, "utf8");
    let current = "";
    try {
      current = readFileSync(committed, "utf8");
    } catch {
      /* missing: stale */
    }
    if (current !== next) {
      stale.push(committed);
      if (write) writeFileSync(committed, next);
    }
  }
  if (stale.length && !write) {
    console.error(
      `The SDK's OpenAPI contract is out of date with the server:\n  ${stale.join("\n  ")}\n` +
        "Run `npm run openapi:check -- --write` in sdk/typescript, review the diff and adapt the SDK.",
    );
    process.exitCode = 1;
  } else {
    console.log(stale.length ? `updated:\n  ${stale.join("\n  ")}` : "OpenAPI contract and generated types match the server");
  }
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
