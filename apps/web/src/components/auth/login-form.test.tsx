import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { markSignedOut } from "@/lib/touch-id";
import { LoginForm, WRONG_ORIGIN_TEXT } from "./login-form";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function submitWith(status: number, body: unknown) {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body), { status })));
  render(<LoginForm next="/" />);
  fireEvent.change(screen.getByLabelText(/email/i), { target: { value: "me@example.com" } });
  fireEvent.change(screen.getByLabelText(/password/i), { target: { value: "secret-password" } });
  fireEvent.submit(screen.getByRole("form", { name: "Sign in" }));
}

describe("LoginForm (Z1 do Ciclo 7)", () => {
  it("says which address to open when the origin is not MATRIX_WEB_ORIGIN (127.0.0.1 vs localhost)", async () => {
    submitWith(403, { detail: "cross-origin request refused" });
    await waitFor(() => expect(screen.getByText(WRONG_ORIGIN_TEXT)).toBeTruthy());
    expect(screen.queryByText("cross-origin request refused")).toBeNull();
  });

  it("keeps the server's own text for any other 403", async () => {
    submitWith(403, { detail: "Account disabled." });
    await waitFor(() => expect(screen.getByText("Account disabled.")).toBeTruthy());
  });
});

describe("LoginForm, not typing the password every time (ADR-025)", () => {
  const sent = () => (fetch as unknown as ReturnType<typeof vi.fn>).mock.calls.map(([path, init]) => [path, JSON.parse(String((init as RequestInit).body))]);
  function app(sign: () => unknown = () => ({ error: "cancelled" })) {
    const postMessage = vi.fn(async (m: { action: string }) => (m.action === "status" ? { available: true, key_id: "k1", device: "Mac" } : sign()));
    vi.stubGlobal("webkit", { messageHandlers: { matrixTouchID: { postMessage } } });
    return postMessage;
  }

  it("asks to be kept signed in only when ticked", async () => {
    submitWith(401, {});
    await screen.findByText("Invalid email or password.");
    expect(sent()[0][1]).toMatchObject({ remember: false });
    fireEvent.click(screen.getByRole("checkbox", { name: /Keep me signed in/ }));
    fireEvent.change(screen.getByLabelText(/password/i), { target: { value: "secret-password" } });
    fireEvent.submit(screen.getByRole("form", { name: "Sign in" }));
    await waitFor(() => expect(sent()).toHaveLength(2));
    expect(sent()[1][1]).toMatchObject({ remember: true });
  });

  it("asks for the finger by itself, and the password still works after a cancel", async () => {
    const postMessage = app();
    submitWith(200, { challenge: "c1" });
    const again = await screen.findByRole("button", { name: "Sign in with Touch ID" });
    await waitFor(() => expect(postMessage).toHaveBeenCalledWith({ action: "sign", challenge: "c1" }));
    await waitFor(() => expect((again as HTMLButtonElement).disabled).toBe(false));
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByRole("checkbox")).toBeNull();
    fireEvent.change(screen.getByLabelText(/password/i), { target: { value: "secret-password" } });
    fireEvent.submit(screen.getByRole("form", { name: "Sign in" }));
    await waitFor(() => expect(sent().at(-1)![0]).toBe("/api/auth/login"));
    expect(sent().at(-1)![1]).toMatchObject({ session_only: true });
  });

  it("does not ask right after signing out", async () => {
    const postMessage = app();
    markSignedOut();
    vi.stubGlobal("fetch", vi.fn());
    render(<LoginForm next="/" />);
    await screen.findByRole("button", { name: "Sign in with Touch ID" });
    expect(postMessage).toHaveBeenCalledTimes(1);
    expect(fetch).not.toHaveBeenCalled();
  });
});
