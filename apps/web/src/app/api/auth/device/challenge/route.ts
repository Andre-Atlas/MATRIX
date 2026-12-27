// The one-time text that the Mac app signs after Touch ID. Public: there is no session yet.
import { callApi, noStore } from "@/lib/auth-calls";
import { readAuthBody } from "@/lib/login-response";
import { sameOrigin } from "@/lib/same-origin";
import { DEVICE_KEY_RE } from "@/lib/session-cookie";

export async function POST(req: Request): Promise<Response> {
  if (!sameOrigin(req)) return noStore({ detail: "cross-origin request refused" }, 403);
  const input = await readAuthBody(req);
  if (input instanceof Response) return input;
  if (typeof input.key_id !== "string" || !DEVICE_KEY_RE.test(input.key_id)) return noStore({ detail: "Invalid request." }, 400);
  let res: Response;
  try {
    res = await callApi(req, "POST", `/api/v1/auth/device-keys/${input.key_id}/challenge`, null);
  } catch {
    return noStore({ detail: "Could not reach the MATRIX API. Try again shortly." }, 502);
  }
  if (!res.ok) {
    await res.body?.cancel();
    // 404 is the only answer the app acts on: the key was removed, so it forgets its half.
    return res.status === 404
      ? noStore({ detail: "Touch ID is off for this Mac." }, 404)
      : noStore({ detail: "Sign in failed. Try again shortly." }, 502);
  }
  const { challenge } = (await res.json()) as { challenge?: unknown };
  return typeof challenge === "string" ? noStore({ challenge }) : noStore({ detail: "Sign in failed. Try again shortly." }, 502);
}
