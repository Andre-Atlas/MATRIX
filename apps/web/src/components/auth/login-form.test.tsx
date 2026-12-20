import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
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
