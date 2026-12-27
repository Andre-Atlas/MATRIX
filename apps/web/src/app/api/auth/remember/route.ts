// Turn "Keep me signed in" on or off for the session in use, and give its cookies the matching lifetime.
import { noStore } from "@/lib/auth-calls";
import { changeSession } from "@/lib/session-change";
import { lifetimeSeconds, setSessionCookies } from "@/lib/session-cookie";

export function POST(req: Request): Promise<Response> {
  return changeSession(
    req,
    "/api/v1/auth/remember",
    ({ remember, current_password }) =>
      typeof remember !== "boolean" || (remember && (typeof current_password !== "string" || !current_password))
        ? null
        : { remember, ...(remember ? { current_password } : {}) },
    (data, session) => {
      const maxAge = lifetimeSeconds(data.expires_at);
      if (maxAge === null) return noStore({ detail: "The change was not saved. Try again shortly." }, 502);
      const out = noStore({ remember: data.remember, expires_at: data.expires_at });
      setSessionCookies(out.headers, session.token, session.projectId, maxAge);
      return out;
    },
  );
}
