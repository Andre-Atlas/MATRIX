// @vitest-environment node
import { NextRequest } from "next/server";
import { describe, expect, it } from "vitest";
import { proxy } from "./proxy";

const TOKEN = "mxs_session_token_for_tests_0123456789";
const req = (path: string, cookie?: string) =>
  new NextRequest(`http://matrix.local:3000${path}`, { headers: cookie ? { cookie } : {} });

describe("proxy", () => {
  it("redirects pages without a session to /login with a validated next", () => {
    const res = proxy(req("/traces?status=error"));
    expect(res.status).toBe(307);
    const loc = new URL(res.headers.get("location")!);
    expect(loc.pathname).toBe("/login");
    expect(loc.searchParams.get("next")).toBe("/traces?status=error");
  });

  it("omits next for the home page", () => {
    expect(new URL(proxy(req("/")).headers.get("location")!).search).toBe("");
  });

  it("does not let a crafted path turn into an open redirect", () => {
    const loc = new URL(proxy(req("//evil.example/x")).headers.get("location")!);
    expect(loc.origin).toBe("http://matrix.local:3000");
    expect(loc.searchParams.get("next") ?? "/").not.toMatch(/^\/\//);
  });

  it("lets /login, /api/auth/login and /api/auth/expired through without a session", () => {
    for (const p of ["/login", "/api/auth/login", "/api/auth/device/challenge", "/api/auth/device/login", "/api/auth/expired"]) {
      expect(proxy(req(p)).headers.get("location")).toBeNull();
      expect(proxy(req(p)).status).toBe(200);
    }
  });

  it("answers 401 JSON (not a redirect) for API routes without a session", async () => {
    for (const p of ["/api/proxy/traces", "/api/auth/me", "/api/auth/logout", "/api/auth/switch-project", "/api/auth/remember", "/api/auth/device/enroll"]) {
      const res = proxy(req(p));
      expect(res.status).toBe(401);
      expect(res.headers.get("location")).toBeNull();
    }
  });

  it("passes requests with a well-formed session cookie, and rejects a malformed one", () => {
    expect(proxy(req("/traces", `matrix_session=${TOKEN}`)).status).toBe(200);
    expect(proxy(req("/traces", "matrix_session=mx_key_not_session_xxxx")).status).toBe(307);
    expect(proxy(req("/traces", "matrix_project=abc")).status).toBe(307);
  });

  it("does not trust a client-supplied x-matrix-path", () => {
    const r = new NextRequest("http://matrix.local:3000/traces", { headers: { cookie: `matrix_session=${TOKEN}`, "x-matrix-path": "//evil" } });
    const res = proxy(r);
    expect(res.headers.get("x-middleware-request-x-matrix-path")).toBe("/traces");
  });

  it("refuses and clears a duplicated session cookie (one of them was planted)", () => {
    const dup = `matrix_session=${TOKEN}; matrix_session=mxs_planted_token_000000000`;
    const api = proxy(req("/api/proxy/traces", dup));
    expect(api.status).toBe(401);
    expect(api.headers.getSetCookie().some((c) => c.startsWith("matrix_session=;"))).toBe(true);
    const page = proxy(req("/traces", dup));
    expect(page.status).toBe(307);
    expect(page.headers.getSetCookie().some((c) => c.startsWith("matrix_session=;"))).toBe(true);
  });
});
