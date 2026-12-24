import { describe, expect, it } from "vitest";
import { buildRuleRequest, emptyRuleForm } from "./annotation-form";
import { buildWebhook, deliveryError, emptyWebhookForm } from "./rule-webhook";

const form = (over = {}) => ({ ...emptyWebhookForm(), ...over });

describe("webhook of a rule", () => {
  it("starts with a receiver on this machine", () => {
    expect(buildWebhook(form())).toEqual({
      webhook: { url: "http://host.docker.internal:9099/matrix", secret_ref: "MATRIX_RULE_SECRET_DEFAULT", template: "generic" },
    });
  });

  it.each([
    [{ url: "not a url" }, /http address/],
    [{ url: "ftp://localhost/x" }, /http address/],
    [{ url: "http://user:pw@localhost:9099/" }, /cannot have a user/],
    [{ url: "http://localhost:9099/?token=1" }, /cannot have a user, a query/],
    [{ template: "pagerduty" as const }, /Routing key variable/],
  ])("refuses %o", (over, message) => {
    const out = buildWebhook(form(over));
    expect("error" in out && out.error).toMatch(message);
  });

  it("refuses a pasted secret without repeating it", () => {
    const secret = "9f86d081884c7d659a2feaa0c55ad015";
    for (const out of [buildWebhook(form({ secretRef: secret })), buildWebhook(form({ template: "pagerduty", routingKeyRef: secret }))]) {
      expect("error" in out && out.error).toMatch(/never the/);
      expect(JSON.stringify(out)).not.toContain(secret);
    }
  });

  it("goes in the rule only with the webhook action, and the routing key only with pagerduty", () => {
    const rule = { ...emptyRuleForm(), name: "r", kind: "error" as const };
    expect(buildRuleRequest(rule).body).not.toHaveProperty("webhook");
    expect(buildRuleRequest({ ...rule, actions: ["webhook"], webhook: form({ routingKeyRef: "MATRIX_RULE_ROUTING_KEY_A" }) }).body!.webhook).not.toHaveProperty("routing_key_ref");
    expect(buildRuleRequest({ ...rule, actions: ["webhook"], webhook: form({ template: "pagerduty", routingKeyRef: "MATRIX_RULE_ROUTING_KEY_A" }) }).body!.webhook).toMatchObject({
      template: "pagerduty",
      routing_key_ref: "MATRIX_RULE_ROUTING_KEY_A",
    });
    expect(buildRuleRequest({ ...rule, actions: ["webhook"], webhook: form({ secretRef: "" }) }).error).toMatch(/MATRIX_RULE_SECRET_/);
  });

  it("puts delivery errors in words", () => {
    expect(deliveryError(null)).toBeNull();
    expect(deliveryError("http:500")).toBe("The receiver answered HTTP 500");
    expect(deliveryError("egress:connection_error")).toMatch(/could not be reached.*connection_error/);
    expect(deliveryError("queue_full")).toMatch(/200 deliveries/);
    expect(deliveryError("other")).toBe("other");
  });
});
