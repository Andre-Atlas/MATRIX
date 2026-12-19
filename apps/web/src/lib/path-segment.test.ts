import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { isDotParam, isDotSegment } from "./path-segment";

describe("isDotSegment", () => {
  it("flags only . and ..", () => {
    expect(isDotSegment(".")).toBe(true);
    expect(isDotSegment("..")).toBe(true);
    expect(isDotSegment("...")).toBe(false);
    expect(isDotSegment("support-corpus")).toBe(false);
  });
});

describe("isDotParam", () => {
  it("decodes the raw route parameter first", () => {
    expect(isDotParam("%2E")).toBe(true);
    expect(isDotParam("%2e%2E")).toBe(true);
    expect(isDotParam("..")).toBe(true);
    expect(isDotParam("exp-1")).toBe(false);
    expect(isDotParam("%E0%A4%A")).toBe(false); // malformed: kept raw, not a dot
  });
});

describe("dynamic pages answer 404 for `.`/`..` before calling the API (Z1 do ciclo 5)", () => {
  const appDir = path.resolve(__dirname, "..", "app");
  const pages: { file: string; param: string }[] = [];
  const walk = (dir: string) => {
    for (const name of readdirSync(dir)) {
      const full = path.join(dir, name);
      if (statSync(full).isDirectory()) walk(full);
      else if (name === "page.tsx") {
        const m = /\[([A-Za-z]+)\]$/.exec(path.basename(dir)); // `[param]`, not catch-all `[...param]`
        if (m) pages.push({ file: full, param: m[1] });
      }
    }
  };
  walk(appDir);

  it("finds the dynamic pages", () => expect(pages.length).toBeGreaterThan(5));
  for (const { file, param } of pages) {
    const src = readFileSync(file, "utf8");
    // Only pages that put the raw parameter in an API path need the guard.
    if (!new RegExp(`/api/v1/[^\`]*\\$\\{encodeURIComponent\\(${param}\\)\\}`).test(src)) continue;
    it(`${path.relative(appDir, file)} guards ${param}`, () => {
      expect(src).toMatch(new RegExp(`isDotParam\\(${param}\\)\\) notFound\\(\\)`));
    });
  }
});
