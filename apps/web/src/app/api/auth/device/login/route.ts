// Login with Touch ID: the Mac app's signature in place of the password. The cookies end when the app closes.
import { callApi, noStore } from "@/lib/auth-calls";
import { readAuthBody, signedIn } from "@/lib/login-response";
import { sameOrigin } from "@/lib/same-origin";

export async function POST(req: Request): Promise<Response> {
  if (!sameOrigin(req)) return noStore({ detail: "cross-origin request refused" }, 403);
  const input = await readAuthBody(req);
  if (input instanceof Response) return input;
  const { key_id, challenge, signature } = input;
  if (typeof key_id !== "string" || typeof challenge !== "string" || typeof signature !== "string") {
    return noStore({ detail: "Invalid request." }, 400);
  }
  let res: Response;
  try {
    res = await callApi(req, "POST", "/api/v1/auth/device-login", null, { key_id, challenge, signature });
  } catch {
    return noStore({ detail: "Could not reach the MATRIX API. Try again shortly." }, 502);
  }
  return signedIn(req, res, input.next, "Touch ID sign-in was refused.", true);
}
