// Routes that change how the current session is kept: they need the token to write the cookies again, so they cannot go
// through /api/proxy (which never touches the cookies of a live session).
import { callApi, noStore } from "./auth-calls";
import { busyResponse, readAuthBody } from "./login-response";
import { errorMessage } from "./proxy-client";
import { sameOrigin } from "./same-origin";
import { clearSessionCookies, sessionFromCookieHeader, type Session } from "./session-cookie";

/** Calls `path` of the API as the signed-in user with the fields `pick` takes from the body, and hands a success to `done`. */
export async function changeSession(
  req: Request,
  path: string,
  pick: (body: Record<string, unknown>) => Record<string, unknown> | null,
  done: (data: Record<string, unknown>, session: Session) => Response,
): Promise<Response> {
  if (!sameOrigin(req)) return noStore({ detail: "cross-origin request refused" }, 403);
  const session = sessionFromCookieHeader(req.headers.get("cookie"));
  if (!session) return noStore({ detail: "not signed in" }, 401);
  const input = await readAuthBody(req);
  if (input instanceof Response) return input;
  const body = pick(input);
  if (!body) return noStore({ detail: "Invalid request." }, 400);
  let res: Response;
  try {
    res = await callApi(req, "POST", path, session, body);
  } catch {
    return noStore({ detail: "Could not reach the MATRIX API. Try again shortly." }, 502);
  }
  const busy = await busyResponse(res);
  if (busy) return busy;
  if (res.status === 401) {
    await res.body?.cancel();
    const out = noStore({ detail: "Your session has expired." }, 401);
    clearSessionCookies(out.headers);
    return out;
  }
  if (res.status === 403) {
    await res.body?.cancel();
    return noStore({ detail: "The current password is incorrect." }, 403);
  }
  if (res.status === 422) return noStore({ detail: errorMessage(422, await res.text()) }, 422);
  if (!res.ok) {
    await res.body?.cancel();
    return noStore({ detail: "The change was not saved. Try again shortly." }, 502);
  }
  return done((await res.json()) as Record<string, unknown>, session);
}
