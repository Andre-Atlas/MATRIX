// Touch ID in the MATRIX app for the Mac (ADR-025). The app holds a key that only signs after Touch ID, and offers five
// actions to the page; nothing here exists in a normal browser. The app writes the texts it signs, so a page cannot
// have it sign something else.
type Reply = { available?: unknown; key_id?: unknown; device?: unknown; public_key?: unknown; signature?: unknown; error?: unknown };
type Handler = { postMessage(message: Record<string, string>): Promise<Reply> };

/** `none` = not in the app (or an app from before Touch ID). `keyId` = Touch ID is on in this app. */
export type TouchState = { app: boolean; available: boolean; keyId: string | null; device: string };
export const NO_TOUCH: TouchState = { app: false, available: false, keyId: null, device: "" };

/** `cancelled` when the person closed the prompt: nothing to explain. */
export class TouchError extends Error {
  constructor(public readonly cancelled: boolean, message: string) {
    super(message);
    this.name = "TouchError";
  }
}

export const TOUCH_FAILED =
  "Touch ID did not work. Sign in with your password. If the fingerprints of this Mac changed, turn Touch ID off and on again in Settings.";
export const TOUCH_REMOVED =
  "Touch ID is off for this Mac: the key was removed or the password changed. Sign in with your password and turn it on again in Settings.";

function handler(): Handler | null {
  if (typeof window === "undefined") return null;
  const w = window as unknown as { webkit?: { messageHandlers?: { matrixTouchID?: Handler } } };
  return w.webkit?.messageHandlers?.matrixTouchID ?? null;
}

async function ask(action: string, fields: Record<string, string> = {}): Promise<Reply> {
  const app = handler();
  if (!app) throw new TouchError(false, "Touch ID works in the MATRIX app for the Mac.");
  const reply = await app.postMessage({ action, ...fields }).catch(() => ({ error: "failed" }) as Reply);
  if (reply?.error) throw new TouchError(reply.error === "cancelled", TOUCH_FAILED);
  return reply ?? {};
}

const text = (v: unknown): string => {
  if (typeof v !== "string" || !v) throw new TouchError(false, TOUCH_FAILED);
  return v;
};

export async function touchState(): Promise<TouchState> {
  if (!handler()) return NO_TOUCH;
  try {
    const r = await ask("status");
    return {
      app: true,
      available: r.available === true,
      keyId: typeof r.key_id === "string" && r.key_id ? r.key_id : null,
      device: typeof r.device === "string" && r.device ? r.device : "Mac",
    };
  } catch {
    return NO_TOUCH;
  }
}

async function post(path: string, body: unknown): Promise<{ status: number; body: Record<string, unknown> }> {
  const res = await fetch(path, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body), cache: "no-store" });
  return { status: res.status, body: (await res.json().catch(() => ({}))) as Record<string, unknown> };
}

const detail = (r: { body: Record<string, unknown> }, fallback: string) => (typeof r.body.detail === "string" ? r.body.detail : fallback);

/** Challenge, finger, session. Returns where to go; the cookies are already set. */
export async function touchSignIn(keyId: string, next: string): Promise<{ next: string; notice: string | null }> {
  const challenge = await post("/api/auth/device/challenge", { key_id: keyId });
  if (challenge.status === 404) {
    await ask("forget").catch(() => undefined);
    throw new TouchError(false, TOUCH_REMOVED);
  }
  if (challenge.status !== 200) throw new TouchError(false, detail(challenge, "Sign in failed. Try again shortly."));
  const text_ = text(challenge.body.challenge);
  const { signature } = await ask("sign", { challenge: text_ });
  const res = await post("/api/auth/device/login", { key_id: keyId, challenge: text_, signature: text(signature), next });
  if (res.status !== 200) throw new TouchError(false, res.status === 401 ? TOUCH_FAILED : detail(res, "Sign in failed. Try again shortly."));
  const to = res.body.next;
  return {
    next: typeof to === "string" && to.startsWith("/") ? to : "/",
    notice: typeof res.body.notice === "string" && res.body.notice ? res.body.notice : null,
  };
}

/** Makes a key, proves it with the finger and registers it. The app only keeps it once the server has taken it. */
export async function touchEnroll(password: string, device: string): Promise<void> {
  const made = await ask("create");
  const res = await post("/api/auth/device/enroll", {
    current_password: password,
    name: device,
    public_key: text(made.public_key),
    signature: text(made.signature),
  });
  if (res.status !== 201) throw new TouchError(false, detail(res, "Touch ID was not turned on. Try again shortly."));
  await ask("keep", { key_id: text(res.body.id) });
}

export const touchForget = () => ask("forget").then(() => undefined);

// The person has just signed out: the sign-in page must not ask for the finger again by itself.
const SIGNED_OUT_KEY = "matrix.signed-out";

export function markSignedOut(): void {
  try {
    window.sessionStorage.setItem(SIGNED_OUT_KEY, "1");
  } catch {
    /* blocked storage */
  }
}

export function takeSignedOut(): boolean {
  try {
    const was = window.sessionStorage.getItem(SIGNED_OUT_KEY) === "1";
    window.sessionStorage.removeItem(SIGNED_OUT_KEY);
    return was;
  } catch {
    return false;
  }
}
