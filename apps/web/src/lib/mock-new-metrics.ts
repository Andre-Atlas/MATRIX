// A finished experiment for MATRIX_MOCK=1 with every metric of ciclo 10 (N1, N2), in the shapes the server stores
// (evals/runner.py, evals/agent_details.py). Written by hand: nothing here is computed or judged.
import type { MetricScore, MetricSpec, Variant } from "./types";

export const MOCK_NEW_METRICS_ID = "exp_new_metrics";
export const MOCK_NEW_METRICS_JUDGE = "qwen2.5:7b";

const local = (name: string): Variant => ({
  label: `v2 · ${name}`,
  prompt: { name: "rag-answer", version: 2 },
  model: { provider: "ollama", name, params: { temperature: 0 } },
});
export const NEW_METRICS_VARIANTS: Variant[] = [local("qwen2.5:0.5b"), local("qwen2.5:7b")];

export const NEW_METRICS: MetricSpec[] = [
  { type: "context_recall" },
  { type: "context_entities_recall" },
  { type: "noise_sensitivity", threshold: 0.3 },
  { type: "factual_correctness", params: { mode: "f1" } },
  { type: "tool_call_accuracy", params: { mode: "strict", arg_match: "subset" } },
  { type: "agent_goal_accuracy" },
  { type: "knowledge_retention" },
  { type: "role_adherence", params: { persona: "Support agent: polite, never promises a refund" } },
  { type: "conversation_completeness" },
  {
    type: "dag",
    params: {
      nodes: [
        { id: "has_citation", type: "regex", pattern: "\\[\\d+\\]", on_true: "grounded", on_false: 0 },
        { id: "grounded", type: "judge", statement: "The answer follows the policy", on_true: 1, on_false: 0.5 },
      ],
    },
  },
];

const JUDGE = { judge_kind: "llm", judge_model: MOCK_NEW_METRICS_JUDGE, simulated: false } as const;
const judged = (value: number, passed: boolean, reason: string, details: Record<string, unknown>): MetricScore => ({
  value,
  passed,
  reason,
  ...JUDGE,
  details: { judge: "llm", ...details },
});
const st = (statement: string, supported: boolean, reason = "", over: Record<string, unknown> = {}) => ({ statement, supported, reason, ...over });
const call = (name: string, args: object) => ({ name, arguments: JSON.stringify(args) });

/** Scores of one cell. The small model gets the mistakes; the last item shows what cannot be scored. */
export function newMetricScores(itemIndex: number, small: boolean, last: boolean): Record<string, MetricScore> {
  const orders = call("search_orders", { customer_id: "C-104", status: "open" });
  const ticket = call("open_ticket", { order_id: "A-7731", reason: "late delivery" });
  const refund = call("issue_refund", { order_id: "A-7731" });
  return {
    context_recall: small
      ? judged(0.5, false, "1/2 reference statements attributable to the contexts", {
          statements: [
            st("Wait for the time in the Retry-After header.", true, "The first context says it."),
            st("Stop after five attempts.", false, "No context gives a limit of attempts."),
          ],
        })
      : judged(1, true, "2/2 reference statements attributable to the contexts", {
          statements: [st("Wait for the time in the Retry-After header.", true), st("Stop after five attempts.", true)],
        }),
    context_entities_recall: {
      value: small ? 0.5 : 1,
      passed: true,
      reason: small ? "1/2 reference entities found in the contexts" : "2/2 reference entities found in the contexts",
      details: { entities: [{ entity: "Retry-After", kind: "name", found: true }, { entity: "19/12/2026", kind: "date", found: !small }] },
    },
    noise_sensitivity: {
      ...judged(small ? 0.3333 : 0, !small, small ? "1/3 statements wrong and supported by relevant contexts (2 wrong in total; lower is better)" : "0/2 statements wrong and supported by relevant contexts (0 wrong in total; lower is better)", {
        mode: "relevant",
        relevance: [1, 0],
        lower_is_better: true,
        statements: small
          ? [
              st("The client reads Retry-After.", true, "", { in_relevant: null, counted: false }),
              st("Retries are safe for every request.", false, "The reference limits retries to idempotent requests.", { in_relevant: true, counted: true }),
              st("The limit resets at midnight.", false, "The reference gives no reset time.", { in_relevant: false, counted: false }),
            ]
          : [st("The client reads Retry-After.", true, "", { counted: false }), st("Five attempts at most.", true, "", { counted: false })],
      }),
      lower_is_better: true,
    },
    factual_correctness: judged(small ? 0.5 : 1, !small, small ? "F1 0.500 (precision 0.500, recall 0.500)" : "F1 1.000 (precision 1.000, recall 1.000)", {
      mode: "f1",
      beta: 1,
      precision: small ? 0.5 : 1,
      recall: small ? 0.5 : 1,
      statements: [
        st("The client waits before retrying.", true, "", { side: "output" }),
        ...(small ? [st("The limit resets at midnight.", false, "The reference gives no reset time.", { side: "output" })] : []),
        st("The client waits before retrying.", true, "", { side: "reference" }),
        ...(small ? [st("Only idempotent requests are retried.", false, "The answer does not say it.", { side: "reference" })] : []),
      ],
    }),
    tool_call_accuracy: {
      value: small ? 0.5 : 1,
      passed: !small,
      reason: small
        ? "1 of 2 expected calls matched in order, 2 made (precision 0.500, recall 0.500)"
        : "2 of 2 expected calls matched in order, 2 made (precision 1.000, recall 1.000)",
      details: {
        mode: "strict",
        arg_match: "subset",
        precision: small ? 0.5 : 1,
        recall: small ? 0.5 : 1,
        calls: [
          { status: "matched", expected: orders, actual: call("search_orders", { customer_id: "C-104", limit: 10, status: "open" }) },
          small ? { status: "missing", expected: ticket, actual: null } : { status: "matched", expected: ticket, actual: ticket },
          ...(small ? [{ status: "extra", expected: null, actual: refund }] : []),
        ],
      },
    },
    agent_goal_accuracy: judged(small ? 0 : 1, !small, small ? "goal not reached (inferred goal)" : "goal reached (inferred goal)", {
      goal_source: "inferred",
      statements: [st("Find out why order A-7731 is late.", !small, small ? "The conversation ends without the reason." : "", { turn: 1 })],
    }),
    knowledge_retention: judged(small ? 0.5 : 1, !small, small ? "1/2 facts from the user kept in later turns" : "2/2 facts from the user kept in later turns", {
      statements: [
        st("The customer is C-104.", true, "", { turn: 1 }),
        st("The order is A-7731.", !small, small ? "Turn 4 asks for the order number again." : "", { turn: 3 }),
      ],
    }),
    role_adherence: judged(small ? 0.5 : 1, !small, small ? "1/2 assistant turns follow the role" : "2/2 assistant turns follow the role", {
      statements: [
        st("Let me look at your open orders.", true, "", { turn: 2 }),
        small
          ? st("I will refund you today.", false, "It promises a refund, which the role forbids.", { turn: 4 })
          : st("I opened a ticket for the late delivery.", true, "", { turn: 4 }),
      ],
    }),
    conversation_completeness: last
      ? {
          value: null,
          passed: null,
          reason: "not evaluated: the judge found no request from the user",
          ...JUDGE,
          not_evaluated: true,
          details: { judge: "llm", not_evaluated: true, statements: [] },
        }
      : judged(1, true, "1/1 requests from the user met", { statements: [st("Know when the order arrives.", true, "", { turn: 1 })] }),
    dag:
      small && itemIndex % 2 === 1
        ? judged(0, false, "has_citation=false → 0", { path: [{ node: "has_citation", type: "regex", result: false }] })
        : judged(small ? 0.5 : 1, true, small ? "has_citation=true → grounded=false → 0.5" : "has_citation=true → grounded=true → 1", {
            path: [
              { node: "has_citation", type: "regex", result: true },
              { node: "grounded", type: "judge", result: !small, judge_text: small ? "The policy is only partly followed." : "The answer follows the policy." },
            ],
          }),
  };
}
