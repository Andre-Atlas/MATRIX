import { afterEach, describe, expect, it, vi } from "vitest";
import { TOUCH_FAILED, TOUCH_REMOVED, TouchError, markSignedOut, takeSignedOut, touchEnroll, touchSignIn, touchState } from "./touch-id";

type Message = Record<string, string>;
const KEY = "k".repeat(32);

function app(reply: (m: Message) => unknown) {
  const sent: Message[] = [];
  const postMessage = async (m: Message) => {
    sent.push(m);
    return reply(m);
  };
  vi.stubGlobal("webkit", { messageHandlers: { matrixTouchID: { postMessage } } });
  return sent;
}
function server(answers: Record<string, [number, unknown]>) {
  const sent: [string, Message][] = [];
  vi.stubGlobal("fetch", vi.fn(async (path: string, init: RequestInit) => {
    sent.push([path, JSON.parse(String(init.body))]);
    const [status, body] = answers[path];
    return Response.json(body, { status });
  }));
  return sent;
}
afterEach(() => vi.unstubAllGlobals());

describe("touchState", () => {
  it("is off in a browser, and when the app does not answer", async () => {
    expect(await touchState()).toEqual({ app: false, available: false, keyId: null, device: "" });
    app(() => Promise.reject(new Error("gone")));
    expect((await touchState()).app).toBe(false);
  });
  it("reads what the app says", async () => {
    app(() => ({ available: true, key_id: KEY, device: "Mac do André" }));
    expect(await touchState()).toEqual({ app: true, available: true, keyId: KEY, device: "Mac do André" });
    app(() => ({ available: false, key_id: null }));
    expect(await touchState()).toEqual({ app: true, available: false, keyId: null, device: "Mac" });
  });
});

describe("touchSignIn", () => {
  const ok = { "/api/auth/device/challenge": [200, { challenge: "c1" }], "/api/auth/device/login": [200, { next: "/traces", notice: "hi" }] } as Record<string, [number, unknown]>;

  it("signs the server's challenge and logs in", async () => {
    const asked = app(() => ({ signature: "sig" }));
    const sent = server(ok);
    expect(await touchSignIn(KEY, "/traces")).toEqual({ next: "/traces", notice: "hi" });
    expect(asked).toEqual([{ action: "sign", challenge: "c1" }]);
    expect(sent[1][1]).toEqual({ key_id: KEY, challenge: "c1", signature: "sig", next: "/traces" });
  });

  it("forgets a key the server no longer has, and says what to do", async () => {
    const asked = app(() => ({}));
    server({ "/api/auth/device/challenge": [404, {}] });
    await expect(touchSignIn(KEY, "/")).rejects.toThrow(TOUCH_REMOVED);
    expect(asked).toEqual([{ action: "forget" }]);
  });

  it("keeps the key when the server is only down", async () => {
    const asked = app(() => ({}));
    server({ "/api/auth/device/challenge": [502, { detail: "Could not reach the MATRIX API." }] });
    await expect(touchSignIn(KEY, "/")).rejects.toThrow("Could not reach the MATRIX API.");
    expect(asked).toEqual([]);
  });

  it("tells a closed prompt from a failure", async () => {
    for (const [error, cancelled] of [["cancelled", true], ["failed", false]] as const) {
      app(() => ({ error }));
      const sent = server(ok);
      const e = await touchSignIn(KEY, "/").catch((x: unknown) => x);
      expect(e).toBeInstanceOf(TouchError);
      expect((e as TouchError).cancelled).toBe(cancelled);
      expect(sent.map(([p]) => p)).toEqual(["/api/auth/device/challenge"]);
    }
  });

  it("never follows a next to another site, and explains a refusal", async () => {
    app(() => ({ signature: "sig" }));
    server({ ...ok, "/api/auth/device/login": [200, { next: "https://evil.example" }] });
    expect((await touchSignIn(KEY, "/")).next).toBe("/");
    server({ ...ok, "/api/auth/device/login": [401, { detail: "x" }] });
    await expect(touchSignIn(KEY, "/")).rejects.toThrow(TOUCH_FAILED);
  });
});

describe("touchEnroll", () => {
  it("keeps the key only after the server took it", async () => {
    const made = { public_key: "pub", signature: "sig" };
    let asked = app((m) => (m.action === "create" ? made : {}));
    const sent = server({ "/api/auth/device/enroll": [201, { id: KEY }] });
    await touchEnroll("my password", "Mac");
    expect(asked).toEqual([{ action: "create" }, { action: "keep", key_id: KEY }]);
    expect(sent[0][1]).toEqual({ current_password: "my password", name: "Mac", ...made });
    asked = app((m) => (m.action === "create" ? made : {}));
    server({ "/api/auth/device/enroll": [403, { detail: "The current password is incorrect." }] });
    await expect(touchEnroll("wrong", "Mac")).rejects.toThrow("The current password is incorrect.");
    expect(asked).toEqual([{ action: "create" }]);
  });
});

it("the signed-out mark is read once", () => {
  expect(takeSignedOut()).toBe(false);
  markSignedOut();
  expect(takeSignedOut()).toBe(true);
  expect(takeSignedOut()).toBe(false);
});
