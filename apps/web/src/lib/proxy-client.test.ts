import { describe, expect, it } from "vitest";
import { ProxyError, errorCode, errorMessage, explain } from "./proxy-client";

describe("errorMessage", () => {
  it("reads a string detail and a validation list", () => {
    expect(errorMessage(404, JSON.stringify({ detail: "dataset not found" }))).toBe("dataset not found");
    expect(errorMessage(422, JSON.stringify({ detail: [{ loc: ["body", "metrics"], msg: "bad" }] }))).toBe("metrics: bad");
  });

  it("shows the message of an object detail, not raw JSON (calibration quota 429, Z1 do ciclo 5)", () => {
    const body = JSON.stringify({ detail: { code: "calibration_quota_exceeded", message: "2 calibrations already queued or running in this project", limit: 2 } });
    expect(errorMessage(429, body)).toBe("2 calibrations already queued or running in this project");
    expect(errorMessage(429, body)).not.toContain("{");
    expect(errorMessage(429, JSON.stringify({ detail: { code: "job_quota_exceeded" } }))).toBe("429: job_quota_exceeded");
  });

  it("falls back to the status and the raw text for other bodies", () => {
    expect(errorMessage(500, "boom")).toBe("500: boom");
    expect(errorMessage(502, "")).toBe("Request failed (502)");
  });
});

describe("project limit (K2)", () => {
  const body = JSON.stringify({
    detail: { code: "project_limit_reached", message: "you already own 5 projects, the most a user can create (5); delete one or ask an administrator to create it", limit: 5 },
  });

  it("reads the code of an object detail", () => {
    expect(errorCode(body)).toBe("project_limit_reached");
    expect(errorCode(JSON.stringify({ detail: "project creation is disabled" }))).toBeUndefined();
    expect(errorCode("not json")).toBeUndefined();
  });

  it("explains the limit as a limit, not as a missing permission", () => {
    const e = new ProxyError(403, errorMessage(403, body), undefined, errorCode(body));
    expect(explain(e)).toBe(
      "Project limit reached: you already own 5 projects, the most a user can create (5); delete one or ask an administrator to create it.",
    );
    expect(explain(new ProxyError(403, "project creation is disabled"))).toBe("Not allowed: Project creation is disabled.");
  });
});
