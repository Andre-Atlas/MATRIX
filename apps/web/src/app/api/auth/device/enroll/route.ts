// Turn Touch ID on: registers the public half of the Mac app's key. From here on the session of this app ends when it closes.
import { noStore } from "@/lib/auth-calls";
import { changeSession } from "@/lib/session-change";
import { setSessionCookies } from "@/lib/session-cookie";

export function POST(req: Request): Promise<Response> {
  return changeSession(
    req,
    "/api/v1/auth/device-keys",
    ({ current_password, name, public_key, signature }) =>
      [current_password, name, public_key, signature].every((v) => typeof v === "string" && v)
        ? { current_password, name, public_key, signature }
        : null,
    (key, session) => {
      const out = noStore(key, 201);
      setSessionCookies(out.headers, session.token, session.projectId, null);
      return out;
    },
  );
}
