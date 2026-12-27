// What the two sign-in routes (password and Touch ID) do with the API's answer: store the token in HttpOnly cookies and
// tell the browser where to go. The response never contains the token, and failures say nothing about the backend.
import { noStore, retryAfterSeconds } from "./auth-calls";
import { chooseProject } from "./project-choice";
import {
  TOKEN_RE,
  lastProjectFor,
  lifetimeSeconds,
  parseCookies,
  projectCookieName,
  safeNext,
  setLastProject,
  setSessionCookies,
} from "./session-cookie";
import type { Membership } from "./types";

export const MAX_AUTH_BODY = 8 * 1024;

/** The JSON object of a sign-in request, or the response that refuses it. */
export async function readAuthBody(req: Request): Promise<Record<string, unknown> | Response> {
  const declared = Number(req.headers.get("content-length") ?? 0);
  if (declared > MAX_AUTH_BODY) return noStore({ detail: "request body too large" }, 413);
  try {
    const text = await req.text();
    if (text.length > MAX_AUTH_BODY) return noStore({ detail: "request body too large" }, 413);
    const body: unknown = JSON.parse(text);
    if (body && typeof body === "object" && !Array.isArray(body)) return body as Record<string, unknown>;
  } catch {
    /* not JSON */
  }
  return noStore({ detail: "Invalid request." }, 400);
}

/** 429 and 503 with their Retry-After and nothing else; null for any other status. */
export async function busyResponse(res: Response): Promise<Response | null> {
  if (res.status !== 429 && res.status !== 503) return null;
  const retry = retryAfterSeconds(res) ?? (res.status === 429 ? 60 : 5);
  await res.body?.cancel();
  return noStore({ detail: res.status === 429 ? "Too many attempts." : "The server is busy.", retry_after: retry }, res.status);
}

/**
 * `sessionOnly`: the cookies have no lifetime of their own, so they are never written to disk and end when the app closes.
 * The Mac app with Touch ID on asks for it: opening the app again must ask for the finger.
 */
export async function signedIn(req: Request, res: Response, next: unknown, refused: string, sessionOnly: boolean): Promise<Response> {
  if (res.status === 401 || res.status === 400 || res.status === 422) {
    await res.body?.cancel();
    return noStore({ detail: refused }, 401);
  }
  const busy = await busyResponse(res);
  if (busy) return busy;
  if (!res.ok) {
    await res.body?.cancel();
    return noStore({ detail: "Sign in failed. Try again shortly." }, 502);
  }

  let data: { token?: unknown; expires_at?: unknown; user?: unknown; memberships?: unknown };
  try {
    data = await res.json();
  } catch {
    return noStore({ detail: "Sign in failed. Try again shortly." }, 502);
  }
  const maxAge = lifetimeSeconds(data.expires_at);
  if (typeof data.token !== "string" || !TOKEN_RE.test(data.token) || maxAge === null || !Array.isArray(data.memberships)) {
    return noStore({ detail: "Sign in failed. Try again shortly." }, 502);
  }
  const memberships = data.memberships as Membership[];
  const cookie = req.headers.get("cookie");
  const userId = (data.user as { id?: unknown } | null | undefined)?.id;
  const choice = chooseProject(memberships, lastProjectFor(cookie, userId), parseCookies(cookie)[projectCookieName()] ?? null);

  const out = noStore({
    ok: true,
    next: choice.next ?? safeNext(next),
    user: data.user,
    memberships,
    project_id: choice.projectId,
    ...(choice.notice ? { notice: choice.notice } : {}),
  });
  setSessionCookies(out.headers, data.token, choice.projectId, sessionOnly ? null : maxAge);
  if (choice.projectId) setLastProject(out.headers, userId, choice.projectId);
  return out;
}
