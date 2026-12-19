import { describe, expect, it } from "vitest";
import { isDotSegment } from "./path-segment";

describe("isDotSegment", () => {
  it("flags only . and ..", () => {
    expect(isDotSegment(".")).toBe(true);
    expect(isDotSegment("..")).toBe(true);
    expect(isDotSegment("...")).toBe(false);
    expect(isDotSegment("support-corpus")).toBe(false);
  });
});
