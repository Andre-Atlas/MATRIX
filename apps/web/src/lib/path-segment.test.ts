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
