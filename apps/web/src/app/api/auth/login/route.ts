// Login with the password: talks to the API, then stores the token in HttpOnly cookies (lib/login-response).
import { callApi, noStore } from "@/lib/auth-calls";
import { readAuthBody, signedIn } from "@/lib/login-response";
import { sameOrigin } from "@/lib/same-origin";

export async function POST(req: Request): Promise<Response> {
  if (!sameOrigin(req)) return noStore({ detail: "cross-origin request refused" }, 403);
  const input = await readAuthBody(req);
  if (input instanceof Response) return input;
  if (typeof input.email !== "string" || typeof input.password !== "string" || !input.email || !input.password) {
    return noStore({ detail: "Enter your email and password." }, 400);
  }
  const sessionOnly = input.session_only === true;
  const remember = input.remember === true && !sessionOnly;

  let res: Response;
  try {
    const body = { email: input.email, password: input.password, ...(remember ? { remember } : {}) };
    res = await callApi(req, "POST", "/api/v1/auth/login", null, body);
  } catch {
    return noStore({ detail: "Could not reach the MATRIX API. Try again shortly." }, 502);
  }
  return signedIn(req, res, input.next, "Invalid email or password.", sessionOnly);
}
