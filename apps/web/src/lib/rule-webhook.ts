// The webhook action of the rules (U1 of ciclo 10, AND-124; docs/rule-webhooks.md): form checks and the words for
// each delivery. The server decides which receivers are allowed (MATRIX_RULE_WEBHOOK_ENDPOINTS, local only).

export const WEBHOOK_TEMPLATES = ["generic", "slack", "pagerduty"] as const;
export type WebhookTemplate = (typeof WEBHOOK_TEMPLATES)[number];

/** Names of environment variables of the worker, never the secrets themselves. */
export type RuleWebhook = { url: string; secret_ref: string; template: WebhookTemplate; routing_key_ref?: string };

export type DeliveryStatus = "queued" | "delivered" | "failed" | "skipped";
export const DELIVERY_STATUSES: DeliveryStatus[] = ["queued", "delivered", "failed", "skipped"];
export type DeliveryAttempt = { attempt: number; at: string; status_code: number | null; error: string | null };
export type RuleDelivery = {
  id: string;
  rule_id: string;
  /** Null on a drift rule, which fires on a report and not on a trace (D2, ciclo 11). */
  trace_id: string | null;
  drift_report_id?: string | null;
  reason: string;
  status: DeliveryStatus;
  attempts: number;
  attempt_log: DeliveryAttempt[];
  last_status_code: number | null;
  last_error: string | null;
  created_at: string;
  last_attempt_at: string | null;
  delivered_at: string | null;
};
export const MAX_ATTEMPTS = 5;

export type WebhookForm = { url: string; secretRef: string; template: WebhookTemplate; routingKeyRef: string };
/** The receiver of docs/rule-webhooks.md: port 9099 of this Mac, seen from the worker's container. */
export const emptyWebhookForm = (): WebhookForm => ({
  url: "http://host.docker.internal:9099/matrix",
  secretRef: "MATRIX_RULE_SECRET_DEFAULT",
  template: "generic",
  routingKeyRef: "",
});

const SECRET_NAME = /^MATRIX_RULE_SECRET_[A-Z0-9_]{1,64}$/;
const ROUTING_KEY_NAME = /^MATRIX_RULE_ROUTING_KEY_[A-Z0-9_]{1,64}$/;

/** The webhook of the request, or what to fix. A value that may be a pasted secret is never repeated. */
export function buildWebhook(f: WebhookForm): { webhook: RuleWebhook } | { error: string } {
  const url = f.url.trim();
  let parsed: URL | null = null;
  try {
    parsed = new URL(url);
  } catch {
    // handled below
  }
  if (!parsed || !["http:", "https:"].includes(parsed.protocol)) return { error: "Receiver must be an http address on this machine or its private network." };
  if (parsed.username || parsed.password || url.includes("?") || url.includes("#"))
    return { error: "Receiver cannot have a user, a query or a fragment in the address." };
  if (!SECRET_NAME.test(f.secretRef.trim()))
    return { error: "Secret variable must be a name that starts with MATRIX_RULE_SECRET_, never the secret itself." };
  if (f.template !== "pagerduty") return { webhook: { url, secret_ref: f.secretRef.trim(), template: f.template } };
  if (!ROUTING_KEY_NAME.test(f.routingKeyRef.trim()))
    return { error: "Routing key variable must be a name that starts with MATRIX_RULE_ROUTING_KEY_, never the key itself." };
  return { webhook: { url, secret_ref: f.secretRef.trim(), template: f.template, routing_key_ref: f.routingKeyRef.trim() } };
}

const ERRORS: Record<string, string> = {
  secret_unset: "The secret variable is missing or too short in the worker",
  queue_full: "Not sent: the project already had 200 deliveries waiting",
};

/** A delivery error in words; a code the web does not know is shown as the server wrote it. */
export function deliveryError(code: string | null): string | null {
  if (!code) return null;
  if (ERRORS[code]) return ERRORS[code];
  if (code.startsWith("http:")) return `The receiver answered HTTP ${code.slice(5)}`;
  if (code.startsWith("egress:")) return `The receiver could not be reached or is not allowed (${code.slice(7)})`;
  return code;
}
