import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { AuthSession, DeviceKey } from "@/lib/types";
import { SignInOptions } from "./sign-in-options";

const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

const KEY: DeviceKey = { id: "k1", name: "Mac do André", created_at: "2026-12-27T00:00:00Z", last_used_at: null };
const session = (remember = false): AuthSession => ({
  id: "s", created_at: "2026-12-27T00:00:00Z", last_seen_at: null, expires_at: "2027-12-27T00:00:00Z", user_agent: null, ip: null, current: true, remember, touch_id: false,
});

let calls: [string, string, unknown][];
let held: string | null;
function app(available = true, keyId: string | null = null) {
  held = keyId;
  const postMessage = async (m: Record<string, string>) => {
    if (m.action === "keep") held = m.key_id;
    if (m.action === "forget") held = null;
    return { status: { available, key_id: held, device: "Mac do André" }, create: { public_key: "pub", signature: "sig" } }[m.action] ?? {};
  };
  vi.stubGlobal("webkit", { messageHandlers: { matrixTouchID: { postMessage } } });
}
function server(status = 200, body: unknown = {}) {
  calls = [];
  vi.stubGlobal("fetch", vi.fn(async (path: string, init: RequestInit) => {
    calls.push([String(init.method), path, init.body ? JSON.parse(String(init.body)) : null]);
    return init.method === "DELETE" ? new Response(null, { status: 204 }) : Response.json(body, { status });
  }));
}
const password = (value: string) => fireEvent.change(screen.getByLabelText("Current password"), { target: { value } });

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("SignInOptions", () => {
  it("in a browser: offers to stay signed in, and says where Touch ID works", async () => {
    server();
    render(<SignInOptions session={session()} keys={[]} />);
    expect(screen.getByText(/open this page there/)).toBeTruthy();
    expect(screen.getAllByRole("button")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Turn on" }));
    password("my password");
    fireEvent.submit(screen.getByRole("form", { name: "Keep me signed in" }));
    await screen.findByText("This device stays signed in.");
    expect(calls).toEqual([["POST", "/api/auth/remember", { remember: true, current_password: "my password" }]]);
  });

  it("turns off without the password", async () => {
    server();
    render(<SignInOptions session={session(true)} keys={[]} />);
    fireEvent.click(screen.getByRole("button", { name: "Turn off" }));
    await screen.findByText(/normal limits/);
    expect(calls).toEqual([["POST", "/api/auth/remember", { remember: false }]]);
  });

  it("shows a wrong password and stays off", async () => {
    server(403, { detail: "The current password is incorrect." });
    render(<SignInOptions session={session()} keys={[]} />);
    fireEvent.click(screen.getByRole("button", { name: "Turn on" }));
    password("wrong");
    fireEvent.submit(screen.getByRole("form", { name: "Keep me signed in" }));
    expect((await screen.findByRole("alert")).textContent).toContain("incorrect");
    expect(screen.getByRole("form", { name: "Keep me signed in" })).toBeTruthy();
  });

  it("in the app: turns Touch ID on, then off, and drops the other option meanwhile", async () => {
    app();
    server(201, { id: "k1" });
    const view = render(<SignInOptions session={session()} keys={[]} />);
    await waitFor(() => expect(screen.getAllByRole("button", { name: "Turn on" })).toHaveLength(2));
    fireEvent.click(screen.getAllByRole("button", { name: "Turn on" })[1]);
    password("my password");
    fireEvent.submit(screen.getByRole("form", { name: "Turn on Touch ID" }));
    await screen.findByText("Touch ID is on in this app.");
    expect(held).toBe("k1");
    view.rerender(<SignInOptions session={session()} keys={[KEY]} />);
    expect(screen.queryByRole("button", { name: "Turn on" })).toBeNull();
    server();
    fireEvent.click(screen.getByRole("button", { name: "Turn off" }));
    await screen.findByText("Touch ID is off in this app.");
    expect(held).toBeNull();
    expect(calls.map(([m, p]) => `${m} ${p}`)).toEqual(["DELETE /api/proxy/auth/device-keys/k1", "POST /api/auth/remember"]);
  });

  it("a Mac without a fingerprint gets a reason, not a button; another Mac's key can be removed", async () => {
    app(false);
    server();
    render(<SignInOptions session={session()} keys={[KEY]} />);
    await screen.findByText(/no fingerprint ready/);
    fireEvent.click(screen.getByRole("button", { name: "Remove Touch ID of Mac do André" }));
    fireEvent.click(screen.getByRole("button", { name: "Yes" }));
    await screen.findByText("Touch ID is off on Mac do André.");
    expect(calls).toEqual([["DELETE", "/api/proxy/auth/device-keys/k1", null]]);
  });
});
