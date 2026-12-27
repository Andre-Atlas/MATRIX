"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { explain, proxy } from "@/lib/proxy-client";
import { NO_TOUCH, TouchError, touchEnroll, touchForget, touchState, type TouchState } from "@/lib/touch-id";
import type { AuthSession, DeviceKey } from "@/lib/types";
import { ConfirmButton } from "./confirm-button";
import { ErrorNote, OkNote, formatWhen, ghostBtn, inputCls, labelCls, primaryBtn } from "./ui";

async function setRemember(remember: boolean, password?: string): Promise<void> {
  const res = await fetch("/api/auth/remember", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ remember, ...(password ? { current_password: password } : {}) }),
    cache: "no-store",
  });
  if (res.ok) return;
  const body = (await res.json().catch(() => ({}))) as { detail?: string };
  throw new Error(body.detail ?? "The change was not saved. Try again shortly.");
}

/** Asks for the password before something that makes signing in easier. */
function PasswordStep({ label, action, onSubmit, onCancel }: { label: string; action: string; onSubmit: (password: string) => Promise<void>; onCancel: () => void }) {
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <form
      aria-label={label}
      className="mt-2 flex flex-wrap items-end gap-2"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        await onSubmit(password);
        setBusy(false);
        setPassword("");
      }}
    >
      <label className={labelCls}>
        Current password
        <input type="password" autoComplete="current-password" required autoFocus value={password} onChange={(e) => setPassword(e.target.value)} className={inputCls} />
      </label>
      <button type="submit" disabled={busy || !password} className={primaryBtn}>
        {busy ? "Waiting…" : action}
      </button>
      <button type="button" onClick={onCancel} className={ghostBtn}>
        Cancel
      </button>
    </form>
  );
}

function Option({ title, on, children, action }: { title: string; on: boolean; children: React.ReactNode; action?: React.ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4">
      <div className="min-w-0">
        <h3 className="text-zinc-200">
          {title}{" "}
          <span className={`ml-1 rounded-sm border px-1.5 text-[11px] ${on ? "border-emerald-800/60 bg-emerald-950/40 text-emerald-300" : "border-zinc-700 text-zinc-400"}`}>
            {on ? "on" : "off"}
          </span>
        </h3>
        <p className="mt-0.5 text-zinc-500">{children}</p>
      </div>
      <div className="shrink-0">{action}</div>
    </div>
  );
}

export function SignInOptions({ session, keys }: { session: AuthSession | null; keys: DeviceKey[] }) {
  const router = useRouter();
  const [touch, setTouch] = useState<TouchState>(NO_TOUCH);
  const [asking, setAsking] = useState<"remember" | "touch" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  useEffect(() => {
    void touchState().then(setTouch);
  }, []);

  // The app may hold a key that was removed elsewhere; only a key the server knows signs in.
  const touchOn = touch.keyId !== null && keys.some((k) => k.id === touch.keyId);
  const remember = session?.remember === true;

  async function run(work: () => Promise<void>, text: string) {
    setError(null);
    setDone(null);
    try {
      await work();
      setDone(text);
      setAsking(null);
    } catch (e) {
      if (!(e instanceof TouchError && e.cancelled)) setError(explain(e));
    }
    setTouch(await touchState());
    router.refresh();
  }

  async function removeKey(id: string) {
    await proxy("DELETE", `auth/device-keys/${encodeURIComponent(id)}`);
    if (id !== touch.keyId) return;
    await touchForget();
    // Back to a session that outlives the app, as before Touch ID.
    await setRemember(false);
  }

  const toggle = (label: string, onClick: () => void) => (
    <button type="button" onClick={onClick} className={ghostBtn}>
      {label}
    </button>
  );

  return (
    <div className="max-w-2xl space-y-4 rounded-md border border-zinc-800 p-3">
      <div>
        <Option
          title="Keep me signed in"
          on={remember && !touchOn}
          action={
            touchOn
              ? null
              : remember
                ? toggle("Turn off", () => run(() => setRemember(false), "This device goes back to the normal limits."))
                : asking !== "remember" && toggle("Turn on", () => setAsking("remember"))
          }
        >
          {touchOn
            ? "Touch ID is on in this app, so each time it opens it asks for your finger instead."
            : remember
              ? `This device stays signed in until ${formatWhen(session?.expires_at)} (UTC), or until 90 days without use.`
              : "Now you are signed out after 7 days without use, and after 30 days at most. On: 90 days without use, one year at most."}
        </Option>
        {asking === "remember" && !remember && (
          <PasswordStep
            label="Keep me signed in"
            action="Turn on"
            onSubmit={(p) => run(() => setRemember(true, p), "This device stays signed in.")}
            onCancel={() => setAsking(null)}
          />
        )}
      </div>
      <div className="border-t border-zinc-800 pt-3">
        <Option
          title="Touch ID"
          on={touchOn}
          action={
            touchOn
              ? toggle("Turn off", () => run(() => removeKey(touch.keyId!), "Touch ID is off in this app."))
              : touch.available && asking !== "touch" && toggle("Turn on", () => setAsking("touch"))
          }
        >
          {touchOn
            ? "The app asks for your finger each time it opens. If it fails, use your password."
            : touch.available
              ? "The app will ask for your finger each time it opens, in place of the password."
              : touch.app
                ? "This Mac has no fingerprint ready to use. Add one in System Settings, Touch ID & Password."
                : "Works in the MATRIX app for the Mac: open this page there to turn it on."}
        </Option>
        {asking === "touch" && !touchOn && (
          <PasswordStep
            label="Turn on Touch ID"
            action="Turn on"
            onSubmit={(p) => run(() => touchEnroll(p, touch.device), "Touch ID is on in this app.")}
            onCancel={() => setAsking(null)}
          />
        )}
        {keys.length > 0 && (
          <ul aria-label="Macs with Touch ID" className="mt-2 divide-y divide-zinc-800/70 rounded-sm border border-zinc-800">
            {keys.map((k) => (
              <li key={k.id} className="flex items-center justify-between gap-3 px-2 py-1.5 text-xs">
                <span className="min-w-0 truncate text-zinc-300">
                  {k.name}
                  {k.id === touch.keyId && <span className="ml-2 text-emerald-300">this app</span>}
                </span>
                <span className="flex items-center gap-3 text-zinc-500">
                  Last used {formatWhen(k.last_used_at)}
                  {k.id !== touch.keyId && (
                    <ConfirmButton label="Remove" ariaLabel={`Remove Touch ID of ${k.name}`} onConfirm={() => run(() => removeKey(k.id), `Touch ID is off on ${k.name}.`)} />
                  )}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
      {error && <ErrorNote>{error}</ErrorNote>}
      {done && <OkNote>{done}</OkNote>}
    </div>
  );
}
