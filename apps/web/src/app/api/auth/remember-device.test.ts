// @vitest-environment node
// ADR-025, the web side: which cookies each way in leaves, and that the token never reaches the page.
import { generateKeyPairSync, sign } from "node:crypto";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DEMO_EMAIL, DEMO_PASSWORD, resetMockAuth } from "@/lib/mock-auth";
import { POST as challenge } from "./device/challenge/route";
import { POST as enroll } from "./device/enroll/route";
import { POST as deviceLogin } from "./device/login/route";
import { POST as login } from "./login/route";
import { POST as remember } from "./remember/route";
import { DELETE as proxyDelete, GET as proxyGet, POST as proxyPost } from "../proxy/[...path]/route";

const ORIGIN = "http://localhost:3000";
const DAY = 86_400;

function call(route: (r: Request) => Promise<Response>, body: unknown, cookie = "", headers: Record<string, string> = {}) {
  return route(
    new Request(`${ORIGIN}/api/auth/x`, {
      method: "POST",
      headers: { host: "localhost:3000", origin: ORIGIN, "content-type": "application/json", ...(cookie ? { cookie } : {}), ...headers },
      body: JSON.stringify(body),
    }),
  );
}
const sessionCookie = (res: Response) => res.headers.getSetCookie().find((c) => c.startsWith("matrix_session="))!;
const pair = (res: Response) => sessionCookie(res).split(";")[0];
const maxAge = (res: Response) => Number(/Max-Age=(\d+)/.exec(sessionCookie(res))?.[1] ?? NaN);
const viaProxy = (route: typeof proxyGet, method: string, path: string, cookie: string) =>
  route(new Request(`${ORIGIN}/api/proxy/${path}`, { method, headers: { host: "localhost:3000", origin: ORIGIN, cookie } }), {
    params: Promise.resolve({ path: path.split("/") }),
  });
const credentials = { email: DEMO_EMAIL, password: DEMO_PASSWORD };

function macKey() {
  const { privateKey, publicKey } = generateKeyPairSync("ec", { namedCurve: "P-256" });
  const { x, y } = publicKey.export({ format: "jwk" });
  const pub = Buffer.concat([Buffer.from([4]), Buffer.from(x!, "base64url"), Buffer.from(y!, "base64url")]).toString("base64");
  return { pub, sign: (text: string) => sign("sha256", Buffer.from(text), privateKey).toString("base64") };
}
async function enrolled(cookie: string) {
  const key = macKey();
  const res = await call(enroll, { current_password: DEMO_PASSWORD, name: "Mac", public_key: key.pub, signature: key.sign(`matrix-touch-id-register-v1\n${key.pub}`) }, cookie);
  return { key, res, id: ((await res.clone().json()) as { id: string }).id };
}

beforeEach(() => {
  vi.stubEnv("MATRIX_MOCK", "1");
  vi.stubEnv("MATRIX_WEB_ORIGIN", ORIGIN);
  resetMockAuth();
});
afterEach(() => vi.unstubAllEnvs());

describe("keep me signed in", () => {
  it("30 days as before, a year when asked, and nothing on disk when the app wants its session to end with it", async () => {
    expect(maxAge(await call(login, credentials))).toBeGreaterThan(29 * DAY);
    expect(maxAge(await call(login, credentials))).toBeLessThanOrEqual(30 * DAY);
    expect(maxAge(await call(login, { ...credentials, remember: true }))).toBeGreaterThan(364 * DAY);
    expect(maxAge(await call(login, { ...credentials, remember: "yes" }))).toBeLessThanOrEqual(30 * DAY);
    const ends = await call(login, { ...credentials, remember: true, session_only: true });
    expect(ends.status).toBe(200);
    expect(sessionCookie(ends)).not.toMatch(/Max-Age|Expires/);
    expect(sessionCookie(ends)).toMatch(/HttpOnly/);
  });

  it("is turned on with the password and off without it, on the cookie too", async () => {
    const cookie = pair(await call(login, credentials));
    expect((await call(remember, { remember: true }, cookie)).status).toBe(400);
    const wrong = await call(remember, { remember: true, current_password: "nope" }, cookie);
    expect(wrong.status).toBe(403);
    expect(wrong.headers.getSetCookie()).toHaveLength(0);
    const on = await call(remember, { remember: true, current_password: DEMO_PASSWORD }, cookie);
    expect(on.status).toBe(200);
    expect(maxAge(on)).toBeGreaterThan(364 * DAY);
    expect(pair(on)).toBe(cookie); // the same session, kept for longer
    expect(await on.text()).not.toContain("mxs_");
    expect(maxAge(await call(remember, { remember: false }, cookie))).toBeLessThanOrEqual(30 * DAY);
  });

  it("refuses another site, no session and a dead session", async () => {
    const cookie = pair(await call(login, credentials));
    expect((await call(remember, { remember: false }, cookie, { origin: "http://evil.example" })).status).toBe(403);
    expect((await call(remember, { remember: false })).status).toBe(401);
    const dead = await call(remember, { remember: false }, "matrix_session=mxs_not_a_session_00000000");
    expect(dead.status).toBe(401);
    expect(sessionCookie(dead)).toMatch(/Max-Age=0/);
  });
});

describe("Touch ID", () => {
  it("goes from registering to a session with no lifetime, and the token stays out of the answers", async () => {
    const { key, res, id } = await enrolled(pair(await call(login, credentials)));
    expect(res.status).toBe(201);
    expect(sessionCookie(res)).not.toMatch(/Max-Age/); // the session in use now ends with the app too
    const { challenge: text } = (await (await call(challenge, { key_id: id })).json()) as { challenge: string };
    const signature = key.sign(`matrix-touch-id-login-v1\n${id}\n${text}`);
    const back = await call(deviceLogin, { key_id: id, challenge: text, signature, next: "//evil.example" });
    expect(back.status).toBe(200);
    expect(sessionCookie(back)).toMatch(/^matrix_session=mxs_/);
    expect(sessionCookie(back)).not.toMatch(/Max-Age/);
    const body = await back.text();
    expect(body).not.toContain("mxs_");
    expect(JSON.parse(body).next).not.toContain("evil");
    const replay = await call(deviceLogin, { key_id: id, challenge: text, signature });
    expect(replay.status).toBe(401);
    expect(replay.headers.getSetCookie()).toHaveLength(0);
    expect((await viaProxy(proxyGet, "GET", "auth/me", pair(back))).status).toBe(200);
  });

  it("needs the password to register, and a removed key answers 404 to the app", async () => {
    const cookie = pair(await call(login, credentials));
    const key = macKey();
    const body = { name: "Mac", public_key: key.pub, signature: key.sign(`matrix-touch-id-register-v1\n${key.pub}`) };
    expect((await call(enroll, { ...body, current_password: "nope" }, cookie)).status).toBe(403);
    expect((await call(enroll, body, cookie)).status).toBe(400);
    expect((await call(enroll, { ...body, current_password: DEMO_PASSWORD })).status).toBe(401);
    const { id } = await enrolled(cookie);
    expect((await viaProxy(proxyDelete, "DELETE", `auth/device-keys/${id}`, cookie)).status).toBe(204);
    expect((await call(challenge, { key_id: id })).status).toBe(404);
    expect((await viaProxy(proxyGet, "GET", "auth/me", cookie)).status).toBe(200);
  });

  it("refuses another site and odd ids, and cannot log in through the proxy", async () => {
    expect((await call(challenge, { key_id: "k" }, "", { origin: "http://evil.example" })).status).toBe(403);
    expect((await call(deviceLogin, {}, "", { origin: "http://evil.example" })).status).toBe(403);
    for (const key_id of ["../sessions", "", "a".repeat(33), 5]) expect((await call(challenge, { key_id })).status).toBe(400);
    expect((await call(deviceLogin, { key_id: "k" })).status).toBe(400);
    expect((await viaProxy(proxyPost, "POST", "auth/device-login", pair(await call(login, credentials)))).status).toBe(404);
  });
});
