import { WEBHOOK_TEMPLATES, type WebhookForm, type WebhookTemplate } from "@/lib/rule-webhook";
import { field, label } from "@/components/evals/ui";

const TEMPLATE_LABEL: Record<WebhookTemplate, string> = { generic: "Generic JSON", slack: "Slack format", pagerduty: "PagerDuty format" };
const plain = "normal-case tracking-normal";

/** Where the webhook goes and which variable signs it. The secret itself is never asked for. */
export function WebhookFields({ value, onChange }: { value: WebhookForm; onChange: (next: WebhookForm) => void }) {
  const set = (patch: Partial<WebhookForm>) => onChange({ ...value, ...patch });
  return (
    <fieldset className="space-y-2 rounded-sm border border-zinc-800 bg-zinc-950/50 p-2.5">
      <legend className="px-1 text-[11px] text-zinc-300">Webhook</legend>
      <div className="flex flex-wrap items-end gap-2">
        <label className={label}>
          Receiver
          <input value={value.url} onChange={(e) => set({ url: e.target.value })} spellCheck={false} className={`${field} w-80 max-w-full font-mono ${plain}`} />
        </label>
        <label className={label}>
          Secret variable
          <input value={value.secretRef} onChange={(e) => set({ secretRef: e.target.value })} spellCheck={false} autoComplete="off" className={`${field} w-72 max-w-full font-mono ${plain}`} />
        </label>
        <label className={label}>
          Format
          <select value={value.template} onChange={(e) => set({ template: e.target.value as WebhookTemplate })} className={`${field} ${plain}`}>
            {WEBHOOK_TEMPLATES.map((t) => (
              <option key={t} value={t}>
                {TEMPLATE_LABEL[t]}
              </option>
            ))}
          </select>
        </label>
        {value.template === "pagerduty" && (
          <label className={label}>
            Routing key variable
            <input
              value={value.routingKeyRef}
              onChange={(e) => set({ routingKeyRef: e.target.value })}
              placeholder="MATRIX_RULE_ROUTING_KEY_MAIN"
              spellCheck={false}
              autoComplete="off"
              className={`${field} w-72 max-w-full font-mono ${plain}`}
            />
          </label>
        )}
      </div>
      <p className="text-xs text-zinc-400">
        Only a receiver on this machine or its private network, from the list the operator allows. The format changes the body, not the destination. Give the name of the
        variable that holds the secret, never the secret.
      </p>
    </fieldset>
  );
}
