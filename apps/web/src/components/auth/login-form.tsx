"use client";

import { useEffect, useRef, useState } from "react";
import { retryText } from "@/lib/validation";
import { saveNotice } from "@/lib/login-notice";
import { NO_TOUCH, TouchError, takeSignedOut, touchSignIn, touchState, type TouchState } from "@/lib/touch-id";

/** The web only accepts sign-in from the origin in MATRIX_WEB_ORIGIN (Z1 do Ciclo 7: 127.0.0.1 vs localhost). */
export const WRONG_ORIGIN_TEXT =
  "This address is not the one MATRIX is configured for. Open MATRIX at the address in MATRIX_WEB_ORIGIN (locally, http://localhost:3000).";

type Failure = { text: string; wait: number | null };

export function LoginForm({ next }: { next: string }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<Failure | null>(null);
  const [remember, setRemember] = useState(false);
  const [touch, setTouch] = useState<TouchState>(NO_TOUCH);
  const asked = useRef(false);
  const touchOn = touch.keyId !== null;

  async function withTouchId(keyId: string) {
    setBusy(true);
    setFailure(null);
    try {
      const { next: to, notice } = await touchSignIn(keyId, next);
      if (notice) saveNotice(notice);
      window.location.assign(to);
      return;
    } catch (e) {
      if (!(e instanceof TouchError)) setFailure({ text: "Could not reach the MATRIX web server.", wait: null });
      else if (!e.cancelled) setFailure({ text: e.message, wait: null });
      setTouch(await touchState());
    }
    setBusy(false);
  }

  // In the Mac app with Touch ID on, ask for the finger as soon as the page opens, unless the person has just signed out.
  useEffect(() => {
    if (asked.current) return;
    asked.current = true;
    const signedOut = takeSignedOut();
    void touchState().then((state) => {
      setTouch(state);
      if (state.keyId && state.available && !signedOut) void withTouchId(state.keyId);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setFailure(null);
    try {
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ email, password, next, ...(touchOn ? { session_only: true } : { remember }) }),
        cache: "no-store",
      });
      const body = (await res.json().catch(() => ({}))) as { next?: string; detail?: string; retry_after?: number; notice?: unknown };
      if (res.ok) {
        // e.g. "You were added to project X": shown once on the first page after the redirect.
        if (typeof body.notice === "string" && body.notice) saveNotice(body.notice);
        // Full navigation: the new cookies apply and every server component re-renders signed in.
        window.location.assign(typeof body.next === "string" && body.next.startsWith("/") ? body.next : "/");
        return;
      }
      const wait = typeof body.retry_after === "number" ? body.retry_after : null;
      const text =
        res.status === 401
          ? "Invalid email or password."
          : res.status === 429
            ? "Too many attempts."
            : res.status === 503
              ? "The server is busy."
              : res.status === 403 && body.detail === "cross-origin request refused"
                ? WRONG_ORIGIN_TEXT
                : (body.detail ?? "Sign in failed. Try again shortly.");
      setFailure({ text, wait });
      setPassword("");
    } catch {
      setFailure({ text: "Could not reach the MATRIX web server.", wait: null });
    } finally {
      setBusy(false);
    }
  }

  const field =
    "h-8 w-full rounded-sm border border-zinc-700 bg-zinc-900 px-2 text-zinc-100 placeholder:text-zinc-600 hover:border-zinc-600";
  return (
    <form onSubmit={submit} aria-label="Sign in" className="space-y-3" aria-busy={busy}>
      <label className="flex flex-col gap-1 text-[11px] uppercase tracking-wider text-zinc-500">
        Email
        <input
          name="email"
          type="email"
          autoComplete="username"
          required
          autoFocus
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          placeholder="you@example.com"
          className={field}
        />
      </label>
      <label className="flex flex-col gap-1 text-[11px] uppercase tracking-wider text-zinc-500">
        Password
        <input
          name="password"
          type="password"
          autoComplete="current-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          className={field}
        />
      </label>
      {touchOn ? (
        <p className="text-xs text-zinc-500">Touch ID is on: this app asks for it each time it opens.</p>
      ) : (
        <label className="flex items-start gap-2 text-xs text-zinc-300">
          <input type="checkbox" name="remember" checked={remember} onChange={(e) => setRemember(e.target.checked)} className="mt-0.5 accent-emerald-500" />
          <span>
            Keep me signed in
            <span className="block text-zinc-500">For up to a year. Only on a computer that is yours.</span>
          </span>
        </label>
      )}
      {failure && (
        <p role="alert" className="rounded-sm border border-red-900/60 bg-red-950/30 px-2.5 py-1.5 text-xs text-red-300">
          {failure.text}
          {failure.wait !== null && <> Try again in {retryText(failure.wait)}.</>}
        </p>
      )}
      <button
        type="submit"
        disabled={busy}
        className="h-8 w-full rounded-sm border border-emerald-700/70 bg-emerald-900/40 text-emerald-200 hover:bg-emerald-900/70 disabled:cursor-wait disabled:opacity-60"
      >
        {busy ? "Signing in…" : "Sign in"}
      </button>
      {touch.keyId && touch.available && (
        <button
          type="button"
          disabled={busy}
          onClick={() => touch.keyId && withTouchId(touch.keyId)}
          className="h-8 w-full rounded-sm border border-zinc-700 bg-zinc-800 text-zinc-100 hover:bg-zinc-700 disabled:cursor-wait disabled:opacity-60"
        >
          Sign in with Touch ID
        </button>
      )}
    </form>
  );
}
