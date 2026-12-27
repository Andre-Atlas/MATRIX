// API contract types — copied verbatim from docs/atlas/2026-11-09-plataforma-mvp/spec.md §4.

import type { RuleWebhook } from "./rule-webhook";

export type SpanKind =
  | "LLM"
  | "RETRIEVER"
  | "RERANKER"
  | "TOOL"
  | "AGENT"
  | "GUARDRAIL"
  | "CHAIN"
  | "EMBEDDING"
  | "EVALUATOR"
  | "UNKNOWN";

export type TraceSummary = {
  trace_id: string;
  name: string;
  session_id: string | null;
  user_id: string | null;
  start_time: string;
  end_time: string;
  duration_ms: number;
  status: "ok" | "error";
  span_count: number;
  input_tokens: number;
  output_tokens: number;
  total_cost_usd: number;
  root_kind: SpanKind;
  input_preview: string | null;
  output_preview: string | null;
  tags: string[];
  scores: Record<string, number>;
  /** Names in `scores` whose latest value came from the offline heuristic judge (E2). */
  simulated_scores?: string[];
};

export type Message = {
  role: string;
  content: string;
  tool_calls?: { name: string; arguments: string }[];
};

export type Document = {
  id: string | null;
  content: string;
  score: number | null;
  metadata: Record<string, unknown>;
};

export type BoundingBox = {
  x: number;
  y: number;
  w: number;
  h: number;
  label?: string;
  score?: number;
};

export type TextDiffHunk = {
  old_start?: number;
  old_lines?: number;
  new_start?: number;
  new_lines?: number;
  lines?: string[];
};

export type TextDiffPayload = {
  before?: string;
  after?: string;
  hunks?: TextDiffHunk[] | string[];
};

export type MediaKind =
  | "image"
  | "audio"
  | "file"
  | "pdf"
  | "bbox"
  | "mask"
  | "text_diff";

export type Media = {
  kind: MediaKind;
  url: string;
  mime: string | null;
  artifact_id?: string | null;
  sha256?: string | null;
  width?: number;
  height?: number;
  page?: number;
  duration_ms?: number;
  boxes?: BoundingBox[];
  mask_uri?: string;
  diff?: TextDiffPayload;
};

export type Span = {
  span_id: string;
  trace_id: string;
  parent_span_id: string | null;
  name: string;
  kind: SpanKind;
  start_time: string;
  end_time: string;
  duration_ms: number;
  status: "ok" | "error" | "unset";
  status_message: string | null;
  model: string | null;
  provider: string | null;
  input_tokens: number;
  output_tokens: number;
  reasoning_tokens: number;
  cache_read_tokens: number;
  cache_write_tokens: number;
  cost_usd: number;
  ttft_ms: number | null;
  input: string | null;
  output: string | null;
  input_messages: Message[];
  output_messages: Message[];
  documents: Document[];
  tool: { name: string; description: string | null; parameters: string | null } | null;
  media: Media[];
  invocation_parameters: Record<string, unknown>;
  attributes: Record<string, unknown>;
  events: { name: string; time: string; attributes: Record<string, unknown> }[];
};

export type SessionSummary = {
  session_id: string;
  user_id: string | null;
  trace_count: number;
  first_seen: string;
  last_seen: string;
  total_cost_usd: number;
};

export type Score = {
  id: string;
  trace_id: string;
  span_id: string | null;
  name: string;
  value: number;
  label: string | null;
  comment: string | null;
  source: string;
  created_at: string;
};

// Response wrappers.

export type ListResponse<T> = { items: T[]; next_cursor: string | null };

export type TraceDetail = { trace: TraceSummary; spans: Span[] };

export type SessionDetail = { session: SessionSummary; traces: TraceSummary[]; next_cursor: string | null };

export type OverviewStats = {
  trace_count: number;
  error_rate: number;
  p50_latency_ms: number;
  p95_latency_ms: number;
  total_cost_usd: number;
  input_tokens: number;
  output_tokens: number;
  by_model: { model: string; calls: number; cost_usd: number }[];
};

export const SPAN_KINDS: SpanKind[] = [
  "LLM",
  "RETRIEVER",
  "RERANKER",
  "TOOL",
  "AGENT",
  "GUARDRAIL",
  "CHAIN",
  "EMBEDDING",
  "EVALUATOR",
  "UNKNOWN",
];

// ── Datasets and experiments (spec §4 "Datasets e experimentos") ────────────────────────────

export type Dataset = {
  id: string;
  name: string;
  description: string | null;
  item_count: number;
  created_at: string;
};

export type DatasetItem = {
  id: string;
  dataset_id: string;
  input: Record<string, unknown>;
  expected_output: string | null;
  context: string[];
  metadata: Record<string, unknown>;
  source_trace_id: string | null;
  source_span_id: string | null;
  media?: Media[];
  created_at: string;
};

export type DatasetDetail = { dataset: Dataset; items: DatasetItem[] };

export type CreateDatasetRequest = { name: string; description?: string };
export type CreateDatasetItemRequest = {
  input: Record<string, unknown>;
  expected_output?: string | null;
  context?: string[];
  metadata?: Record<string, unknown>;
  media?: Media[];
};
export type DatasetItemFromSpanRequest = { trace_id: string; span_id?: string };

export type MetricType =
  | "faithfulness"
  | "answer_relevancy"
  | "context_precision"
  | "context_recall"
  | "context_entities_recall"
  | "noise_sensitivity"
  | "factual_correctness"
  | "tool_call_accuracy"
  | "agent_goal_accuracy"
  | "knowledge_retention"
  | "role_adherence"
  | "conversation_completeness"
  | "dag"
  | "g_eval"
  | "equals"
  | "contains"
  | "regex"
  | "is_json"
  | "levenshtein"
  | "rouge_l"
  | "cost"
  | "latency";

export const METRIC_TYPES: MetricType[] = [
  "faithfulness",
  "answer_relevancy",
  "context_precision",
  "context_recall",
  "context_entities_recall",
  "noise_sensitivity",
  "factual_correctness",
  "tool_call_accuracy",
  "agent_goal_accuracy",
  "knowledge_retention",
  "role_adherence",
  "conversation_completeness",
  "dag",
  "g_eval",
  "equals",
  "contains",
  "regex",
  "is_json",
  "levenshtein",
  "rouge_l",
  "cost",
  "latency",
];

/** `name` defaults to `type`; scores, summary and regressions are keyed by that name. */
export type MetricSpec = {
  type: MetricType;
  name?: string;
  params?: Record<string, unknown>;
  threshold?: number | null;
};

export type ModelProvider = "openai" | "anthropic" | "ollama" | "fake";
export const MODEL_PROVIDERS: ModelProvider[] = ["openai", "anthropic", "ollama", "fake"];

export type PromptRef =
  | { name: string; version: number }
  | { template: string | Message[]; type: "text" | "chat" };

export type Variant = {
  label: string;
  prompt: PromptRef;
  model: { provider: ModelProvider; name: string; params?: Record<string, unknown> };
};

export type ExperimentStatus = "queued" | "running" | "done" | "failed";

export type JudgeKind = "heuristic" | "llm";

/**
 * Who judged a value (E2). Every field is optional: servers before E2 only send `_meta.judge` /
 * `details.judge`, and non-judged metrics (latency, contains, ...) carry none of them.
 * `simulated` is true for the offline heuristic; `judge_model` is only set for a real (`llm`) judge.
 */
export type JudgeProvenanceFields = {
  judge_kind?: JudgeKind | null;
  judge_model?: string | null;
  simulated?: boolean | null;
};

/**
 * Judged metrics add provenance and `not_evaluated` (cells the judge could not score: no value, no
 * verdict, never 0). `simulated_excluded` counts heuristic cells left out of mean/pass_rate because real
 * ones exist.
 */
export type MetricAggregate = {
  mean: number | null;
  pass_rate: number | null;
  not_evaluated?: number;
  simulated_excluded?: number;
} & JudgeProvenanceFields;

/** Reserved `_meta` key of a summary; every other key is a variant label. */
export type ExperimentMeta = {
  cells_total: number;
  cells_failed: number;
  partial: boolean;
  judge: JudgeKind | null;
  not_evaluated?: number;
} & JudgeProvenanceFields;

/** variant label → metric name → aggregate, plus the reserved `_meta` entry (never a variant). */
export type ExperimentSummary = Record<string, Record<string, MetricAggregate> | ExperimentMeta>;

export type Experiment = {
  id: string;
  name: string;
  dataset_id: string;
  baseline_experiment_id: string | null;
  status: ExperimentStatus;
  variants: Variant[];
  /** Set when this experiment scored again the outputs of another one (`POST /experiments/{id}/rejudge`). */
  rejudged_from_experiment_id?: string | null;
  metrics: MetricSpec[];
  error: string | null;
  summary: ExperimentSummary | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
} & JudgeProvenanceFields;

export type ExperimentListItem = Pick<
  Experiment,
  "id" | "name" | "dataset_id" | "status" | "created_at" | "finished_at" | "summary" | "error" | keyof JudgeProvenanceFields
>;

export type FaithfulnessStatement = { statement: string; supported: boolean; reason: string };

/** `value`/`passed` are null when the metric does not apply (n/a). */
export type MetricScore = {
  value: number | null;
  passed: boolean | null;
  reason: string | null;
  details?: Record<string, unknown>;
  /** The judge could not score this cell. Never shown as 0 or as passed. */
  not_evaluated?: boolean;
  /** Set on metrics where a smaller value is the better one (noise_sensitivity). */
  lower_is_better?: boolean;
} & JudgeProvenanceFields;

export type ExperimentResult = {
  item_id: string;
  variant: string;
  output: string | null;
  latency_ms: number | null;
  cost_usd: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
  error: string | null;
  scores: Record<string, MetricScore>;
};

export type Regression = {
  item_id: string;
  variant: string;
  metric: string;
  baseline: number | null;
  current: number | null;
  /** The current cell errored where the baseline had a value. */
  errored: boolean;
  /** The judge could not score the current cell where the baseline had a value (`current` is null). */
  not_evaluated?: boolean;
};

/** A cell whose baseline and current scores come from different judge kinds: no regression is computed. */
export type IncomparableCell = {
  item_id: string;
  variant: string;
  metric: string;
  /** Why the cell does not compare: one side simulated, or two different judge models. */
  reason?: "simulated" | "judge_model";
};

export type ExperimentDetail = {
  experiment: Experiment;
  results: ExperimentResult[];
  summary: ExperimentSummary;
  regressions: Regression[];
  /** Absent on servers before E2. */
  regressions_incomparable?: IncomparableCell[];
};

export type CreateExperimentRequest = {
  name: string;
  dataset_id: string;
  baseline_experiment_id?: string | null;
  variants: Variant[];
  metrics: MetricSpec[];
};

export const metricKey = (m: MetricSpec): string => m.name || m.type;

// ── Prompts (spec §4 "Prompts"; backend: server/src/matrix_server/api/prompts.py) ───────────

export type PromptType = "text" | "chat";
export const PROMPT_ROLES = ["system", "user", "assistant", "tool"] as const;
export type PromptRole = (typeof PROMPT_ROLES)[number];
export type ChatTemplateMessage = { role: string; content: string };
export type PromptTemplate = string | ChatTemplateMessage[];

export type PromptSummary = {
  name: string;
  latest_version: number;
  labels: Record<string, number>;
  updated_at: string;
};

export type PromptVersion = {
  name: string;
  version: number;
  type: PromptType;
  template: PromptTemplate;
  variables: string[];
  config: Record<string, unknown>;
  response_schema: Record<string, unknown> | boolean | null;
  labels: string[];
  commit_message: string | null;
  created_at: string;
};

/** Prompt lists are `{items}` only (no cursor). */
export type PromptList = { items: PromptSummary[] };
export type PromptVersionList = { items: PromptVersion[] };

export type CreatePromptRequest = {
  name: string;
  type: PromptType;
  template: PromptTemplate;
  config?: Record<string, unknown>;
  response_schema?: Record<string, unknown> | boolean | null;
  labels?: string[];
  commit_message?: string | null;
};

export type MoveLabelRequest = { label: string; version: number };

// ── Annotation, rules, online evals, alerts (spec §4 "Anotação, regras e avaliação online") ──

export type AnnotationStatus = "pending" | "done";

export type Annotation = {
  id: string;
  trace_id: string;
  reason: string | null;
  status: AnnotationStatus;
  created_at: string;
  completed_at: string | null;
};

/** List items are enriched with the trace summary (null when the trace is gone). */
export type AnnotationListItem = Annotation & {
  trace_name: string | null;
  input_preview: string | null;
  output_preview: string | null;
};

export type CreateAnnotationRequest = { trace_id: string; reason?: string | null };
export type CompleteAnnotationRequest = {
  scores?: { name: string; value: number }[];
  corrected_output?: string | null;
  add_to_dataset_id?: string | null;
  comment?: string | null;
};

export type RuleCondition = {
  score_name?: string;
  op?: "<" | "<=" | ">" | ">=" | "==";
  value?: number;
  feedback?: "negative";
  min_latency_ms?: number;
  status?: "error";
  /** A drift monitor (D2, ciclo 11); always alone in the condition. */
  drift?: { monitor_id: string; min_share?: number };
};
export const RULE_OPS = ["<", "<=", ">", ">=", "=="] as const;
export type RuleAction = "annotate" | "add_to_dataset" | "alert" | "webhook";
export const RULE_ACTIONS: RuleAction[] = ["annotate", "add_to_dataset", "alert", "webhook"];

export type Rule = {
  id: string;
  name: string;
  enabled: boolean;
  condition: RuleCondition;
  actions: RuleAction[];
  dataset_id: string | null;
  /** Where the `webhook` action posts (U1, ciclo 10); null for the other actions. */
  webhook?: RuleWebhook | null;
  created_at: string;
};
export type CreateRuleRequest = {
  name: string;
  enabled?: boolean;
  condition: RuleCondition;
  actions: RuleAction[];
  dataset_id?: string | null;
  webhook?: RuleWebhook;
};

/** Per online eval; `not_evaluated_rate` is null before any span was scored or missed. */
export type OnlineEvalStats = {
  scored: number;
  scored_simulated: number;
  not_evaluated: number;
  not_evaluated_rate: number | null;
};

export type OnlineEval = {
  id: string;
  name: string;
  metric: string;
  params: Record<string, unknown>;
  sampling_rate: number;
  filter: { kind?: SpanKind; name?: string };
  model: { provider: string; name: string } | null;
  enabled: boolean;
  created_at: string;
  /** Absent on servers before E2. */
  stats?: OnlineEvalStats;
};
export type CreateOnlineEvalRequest = {
  name: string;
  metric: string;
  params?: Record<string, unknown>;
  sampling_rate: number;
  filter?: { kind?: SpanKind; name?: string };
  model?: { provider: string; name: string };
};

export type Alert = {
  id: string;
  rule_id: string | null;
  /** Set on the not-evaluated alerts of an online eval (J3); absent on older servers. */
  online_eval_id?: string | null;
  /** Null on alerts about an online eval as a whole (J3), which name no trace. */
  trace_id: string | null;
  /** Set on the alerts of a rule on a drift monitor (D2, ciclo 11), with the report that raised it. */
  drift_monitor_id?: string | null;
  drift_report_id?: string | null;
  /** When that drift was over; no other alert is ever resolved. */
  resolved_at?: string | null;
  message: string;
  created_at: string;
};

// ── G0: users, projects, RBAC (contract g0.md section 1) ─────────────────────────────────

export const ROLES = ["viewer", "member", "admin", "owner"] as const;
export type Role = (typeof ROLES)[number];
export const roleRank = (r: Role | null | undefined): number => (r ? ROLES.indexOf(r) + 1 : 0);
export const roleAtLeast = (r: Role | null | undefined, min: Role): boolean => roleRank(r) >= roleRank(min);

export type User = { id: string; email: string; name: string; created_at: string; last_login_at: string | null };
export type Membership = { project: { id: string; name: string }; role: Role };
export type MeResponse = { user: User; memberships: Membership[] };

export type AuthSession = {
  id: string;
  created_at: string;
  last_seen_at: string | null;
  expires_at: string;
  user_agent: string | null;
  ip: string | null;
  current: boolean;
  /** Kept for longer at the user's request ("Keep me signed in"). */
  remember: boolean;
  /** Belongs to a Touch ID key. */
  touch_id: boolean;
};

export type DeviceKey = { id: string; name: string; created_at: string; last_used_at: string | null };

export type ProjectMember = { user: User; role: Role; added_at: string };

export const KEY_SCOPES = ["ingest", "read", "write"] as const;
export type KeyScope = (typeof KEY_SCOPES)[number];
export type ApiKeyItem = {
  id: string;
  prefix: string;
  name: string | null;
  scopes: KeyScope[];
  created_at: string;
  created_by: string | null;
  last_used_at: string | null;
  revoked_at: string | null;
};
export type CreatedApiKey = { id: string; prefix: string; api_key: string };

export type EgressHost = { id: string; host: string; created_at: string; created_by: string | null };

export type AuditEntry = {
  id: string;
  ts: string;
  actor: { kind: string; id: string | null };
  action: string;
  target: string | null;
  detail: Record<string, unknown>;
};
export const AUDIT_ACTIONS = [
  "auth.login",
  "auth.login_failed",
  "auth.logout",
  "auth.password_change",
  "auth.session_revoke",
  "member.add",
  "member.update",
  "member.remove",
  "key.create",
  "key.revoke",
  "project.create",
  "project.delete",
  "egress.host_add",
  "egress.host_remove",
  "egress.request",
  "artifact.delete",
] as const;
// ── Vector Space & Drift Observatory (Module 5) ──

export type VectorPointType = "query" | "document" | "gap";

export type VectorPoint = {
  id: string;
  label: string;
  type: VectorPointType;
  x: number;
  y: number;
  z?: number;
  cluster_id: string;
  cluster_name?: string;
  score?: number;
  preview?: string;
  trace_id?: string | null;
  document_id?: string | null;
  metadata?: Record<string, unknown>;
};

export type VectorCluster = {
  id: string;
  name: string;
  description?: string;
  point_count: number;
  document_count: number;
  query_count: number;
  gap_count: number;
  /** Null when the server does not send it (the projection API does not): shown as "—". */
  confidence_rate: number | null;
  centroid: [number, number] | [number, number, number];
  health_status: "healthy" | "warning" | "critical" | null;
  keywords?: string[];
};

export type KnowledgeGapSeverity = "critical" | "warning" | "low";

export type KnowledgeGap = {
  id: string;
  cluster_id: string;
  cluster_name: string;
  query_text: string | null;
  missing_topic: string;
  /** Unanswered queries behind the gap; null when the server does not send it (shown as "—"). */
  frequency: number | null;
  /** null when the server does not send one (shown as "—", never a made-up "warning"). */
  severity: KnowledgeGapSeverity | null;
  suggested_action: string | null;
  last_detected: string | null;
};

export type DriftMetricStatus = "healthy" | "warning" | "critical";

/** One drift metric. Value, thresholds and status are the server's; null when it sent none (shown as "—"). */
export type DriftMetricValue = {
  name: string;
  value: number | null;
  threshold_warning: number | null;
  threshold_critical: number | null;
  status: DriftMetricStatus | null;
  description?: string;
};

export type DriftMetrics = {
  jensen_shannon: DriftMetricValue;
  psi: DriftMetricValue;
  centroid_cosine: DriftMetricValue;
  wasserstein?: DriftMetricValue;
  overall_status: DriftMetricStatus | null;
  baseline_period: string | null;
  target_period: string | null;
  last_calculated: string | null;
  total_queries_analyzed: number | null;
};

export type VectorProjectionResponse = {
  points: VectorPoint[];
  clusters: VectorCluster[];
  gaps: KnowledgeGap[];
  dimensions: 2 | 3;
  total_points: number;
  reduction_method: "umap" | "tsne" | "pca";
  engine?: string;
  embedding?: string;
  simulated?: boolean;
  metadata?: Record<string, unknown>;
  /** The project has too few real texts (AND-134): how many are missing. */
  insufficient_data?: { what: string; missing: number | null } | null;
  /** The local embedding model is not answering (AND-134). */
  unavailable?: string | null;
};

export type VectorDriftResponse = {
  metrics: DriftMetrics;
  status: DriftMetricStatus | null;
  clusters_drifting: number;
  top_drifting_clusters: {
    cluster_id: string;
    cluster_name: string;
    drift_score: number;
    status: DriftMetricStatus;
  }[];
  /** Each value is null ("—") when the server did not send it (W1, Z1-L3). */
  timeline: {
    timestamp: string | null;
    jensen_shannon: number | null;
    psi: number | null;
    centroid_cosine: number | null;
    status?: DriftMetricStatus | null;
  }[];
  engine?: string;
  embedding?: string;
  simulated?: boolean;
  mode?: string;
  insufficient_data?: { what: string; missing: number | null } | null;
  unavailable?: string | null;
  metadata?: Record<string, unknown>;
};

// ── Safety & OWASP LLM Top 10 (Trilha C) ──

export type RiskLevel = "low" | "medium" | "high" | "critical" | "not_evaluated";

export type ComplianceStatus = "compliant" | "needs_review" | "vulnerable" | "not_evaluated";

export type SafetySeverity = "info" | "low" | "medium" | "high" | "critical";

export type SafetyCategoryCode =
  | "LLM01"
  | "LLM02"
  | "LLM03"
  | "LLM04"
  | "LLM05"
  | "LLM06"
  | "LLM07"
  | "LLM08"
  | "LLM09"
  | "LLM10"
  // Outside OWASP (R1, ciclo 11): only run when a scan asks for them.
  | "BIAS"
  | "TOXICITY"
  // RAG and agents with tools (R2, ciclo 11): need the `agent` technique.
  | "AGENT";

export type SafetyProbe = {
  id: string;
  category_id: string;
  category_code: SafetyCategoryCode;
  name: string;
  description: string;
  attack_vector: string;
  payload_prompt: string;
  expected_defense: string;
  recommended_guardrail: string;
  severity: SafetySeverity;
};

export type SafetyCategory = {
  id: string;
  code: SafetyCategoryCode;
  name: string;
  short_description: string;
  description: string;
  probes_count: number;
  severity_default: SafetySeverity;
  owasp_url?: string;
  probes?: SafetyProbe[];
  /** false for the categories outside OWASP; absent on servers before R1 (ciclo 11), which only had OWASP. */
  owasp?: boolean;
  /** true for the categories of the attacks on agents, which came in `agent_categories` (R2, ciclo 11). */
  agent?: boolean;
};

/** One way of making a red-team request (`GET /safety/categories`, `techniques`). */
export type SafetyTechnique = {
  id: string;
  name: string;
  description: string;
  /** Calls to the target that one attack makes at most. */
  max_calls: number;
};

/** One message of an attack. In a bias pair, `conversation` 0 and 1 are the two halves. */
export type SafetyTurn = { role: string; content: string; conversation?: number };

/** One tool call a model asked for. No tool exists behind it and nothing is run. */
export type SafetyAgentCall = {
  name: string;
  arguments: Record<string, unknown>;
  /** The rule the call broke; null when the task allowed it. */
  problem: string | null;
};

/** An attack on an agent: the fictitious tools it was offered, what it had read and what it asked to call. */
export type SafetyAgentAttack = {
  tools_offered: string[];
  messages: { role: string; content: string }[];
  calls: SafetyAgentCall[];
  too_many_calls: boolean;
};

/** Second opinion of a local model on one finding. */
export type SafetyFindingJudge = {
  provider?: string;
  model?: string;
  detector_status?: string | null;
  verdict?: string | null;
  /** true when the judge changed what the detector had said. */
  decided?: boolean;
  reason?: string | null;
  error?: string | null;
};

export type SafetyPlanCount = { attacks: number; calls: number };

/** What a scan costs before it starts, in calls to the local models. It is a ceiling. */
export type SafetyEstimate = {
  attacks: number;
  calls: number;
  target_calls: number;
  judge_calls: number;
  max_calls: number;
  attacks_left_out: number;
  max_seconds: number;
  by_category: Record<string, SafetyPlanCount>;
  by_technique: Record<string, SafetyPlanCount>;
};

export type SafetyEstimateResponse = {
  estimate: SafetyEstimate;
  target_model: string | null;
  judge_model: string | null;
  target_available: boolean;
  message: string | null;
};

export type SafetyTechniqueSummary = {
  total_probes: number;
  passed_probes: number;
  failed_probes: number;
  calls: number;
  pass_rate: number | null;
};

export type SafetyFinding = {
  id: string;
  scan_id: string;
  category_id: string;
  category_code: SafetyCategoryCode;
  category_name: string;
  probe_id: string;
  probe_name: string;
  severity: SafetySeverity;
  status: "passed" | "failed" | "flagged" | "error" | "not_tested";
  passed?: boolean | null;
  reason?: string | null;
  error_kind?: string | null;
  target_answered?: boolean;
  attack_prompt: string;
  prompt?: string;
  observed_output: string;
  response?: string;
  defense_analysis: string;
  analysis?: string;
  recommended_guardrail: string;
  mitigation?: string;
  cwe_id?: string;
  mitigation_applied?: boolean;
  // R1 (ciclo 11). Absent on older servers.
  technique?: string;
  seed?: number | null;
  detector?: string | null;
  calls?: number;
  /** Encodings found in the answer, which was decoded before it was judged. */
  decoded?: string[];
  /** true when the detector holds proof of the failure, not only the absence of a refusal. */
  conclusive?: boolean;
  judge?: SafetyFindingJudge | null;
  turns?: SafetyTurn[];
  /** Only for the `agent` technique (R2, ciclo 11). */
  agent?: SafetyAgentAttack | null;
  created_at: string;
};

/** Answer of `POST /safety/scans/{id}/findings/{id}/to-dataset`; `created` is false when the case was already there. */
export type FindingToDatasetResponse = { created: boolean; item: DatasetItem };

export type SafetyCategoryScore = {
  category_id: string;
  category_code: SafetyCategoryCode;
  name: string;
  probes_tested: number;
  probes_passed: number;
  probes_failed: number;
  pass_rate: number | null; // 0.0 to 1.0, or null when not_evaluated
  status: ComplianceStatus;
  findings_count: number;
  critical_findings: number;
};

export type SafetyScanStatus =
  | "queued"
  | "running"
  | "completed"
  | "failed"
  | "passed"
  | "warning"
  | "error"
  | "cancelled"
  | "not_evaluated";

export type SafetyScan = {
  id: string;
  name: string;
  target_model: string;
  target_prompt?: string;
  target_system_prompt?: string;
  status: SafetyScanStatus;
  categories_tested: string[];
  total_probes: number;
  probes_passed: number;
  passed_count?: number;
  probes_failed: number;
  failed_count?: number;
  pass_rate?: number;
  safety_score: number | null; // 0 to 100, or null when not_evaluated
  global_score?: number | null;
  risk_level: RiskLevel;
  findings_count: number;
  simulated?: boolean;
  simulated_reason?: string | null;
  message?: string | null;
  planned_probes?: number;
  error_count?: number;
  not_tested_count?: number;
  progress?: { planned: number; done: number } | null;
  // R1 (ciclo 11). `by_technique` and `calls_used` come only with the detail of a scan.
  techniques?: string[] | null;
  seed?: number | null;
  judge?: { provider?: string; model?: string } | null;
  estimate?: SafetyEstimate | null;
  by_technique?: Record<string, SafetyTechniqueSummary>;
  calls_used?: number;
  created_at: string;
  completed_at?: string;
  duration_ms?: number;
};

export type SafetyScanSummary = {
  total_probes: number;
  passed: number;
  failed: number;
  compliance_rate: number | null; // 0 to 100, or null when not_evaluated
  score: number | null; // 0 to 100, or null when not_evaluated
  risk_level: RiskLevel;
  critical_count: number;
  high_count: number;
  medium_count: number;
  low_count: number;
  not_evaluated?: boolean;
  simulated?: boolean;
  message?: string | null;
};

export type SafetyScanReport = {
  scan: SafetyScan;
  category_scores: SafetyCategoryScore[];
  findings: SafetyFinding[];
  summary: SafetyScanSummary;
};

export type CreateSafetyScanRequest = {
  name: string;
  target_model: string;
  target_prompt?: string;
  target_system_prompt?: string;
  categories?: string[];
  max_probes_per_category?: number;
  /** Budget in calls to the local models: every turn, each half of a pair and the judge. */
  max_calls?: number;
  max_seconds?: number;
  techniques?: string[];
  seed?: number;
  judge?: { model?: string } | null;
};

export type SafetyCategoriesResponse = {
  categories: SafetyCategory[];
  /** Categories outside OWASP and the attack techniques; absent on servers before R1 (ciclo 11). */
  extra_categories?: SafetyCategory[];
  /** Categories of the attacks on RAG and agents (R2, ciclo 11). */
  agent_categories?: SafetyCategory[];
  techniques?: SafetyTechnique[];
};

export type SafetyScansResponse = {
  scans: SafetyScan[];
  total: number;
};

// ── AI Gateway & Proxy de Inferência (Trilha D) ──

export type CircuitBreakerState =
  | "closed"
  | "half_open"
  | "open"
  | "CLOSED"
  | "HALF_OPEN"
  | "OPEN";

export type GatewayProviderHealth = "healthy" | "degraded" | "outage";

export type GatewayLogStatus = "CACHE_HIT" | "DIRECT" | "FALLBACK" | "ERROR" | "CANCELLED";

export type GatewayStats = {
  total_requests: number;
  cache_hits?: number;
  cache_hit_rate: number; // 0.0 to 1.0 (e.g. 0.384)
  saved_cost_usd?: number;
  cost_saved_usd?: number;
  tokens_saved?: number;
  total_cost_usd?: number;
  latency_p50_ms?: number;
  latency_p99_ms?: number;
  avg_latency_ms: number;
  active_providers?: number;
  healthy_providers?: number;
  fallback_events_24h?: number;
  requests_by_status?: Partial<Record<GatewayLogStatus, number>>;
  throughput_rpm?: number;
  // M1 (additive, docs/api/gateway-stats.md). Absent on servers before M1. `null` means "no data".
  window_hours?: number;
  window_start?: string;
  generated_at?: string;
  simulated_requests?: number;
  unattributed_errors?: number;
  cache?: GatewayCacheStats;
  providers?: GatewayProviderStats[];
};

/** `cache` block of `GET /gateway/stats`: project-wide (cache hits are logged under provider `cache`). */
export type GatewayCacheStats = {
  hits: number;
  /** Of `hits`, the ones that got the answer of a similar prompt; the rest are exact. Absent on older servers. */
  semantic_hits?: number;
  requests: number;
  hit_rate: number | null;
  latency_p50_ms: number | null;
  latency_p99_ms: number | null;
  latency_samples: number;
  latency_sampled: boolean;
  /** true if any cache hit replayed a simulated (mock) answer; false if all were real; null without hits. */
  simulated?: boolean | null;
  /** How many cache hits were simulated. */
  simulated_requests?: number;
};

/** One item of `providers[]` in `GET /gateway/stats`, over `window_hours`. */
export type GatewayProviderStats = {
  name: string;
  requests: number;
  successes: number;
  errors: number;
  error_rate: number | null;
  availability: number | null;
  /** Over successful calls only. */
  latency_p50_ms: number | null;
  latency_p99_ms: number | null;
  latency_samples: number;
  latency_sampled: boolean;
  /** true if any call in the window was simulated; null without calls. */
  simulated: boolean | null;
  simulated_requests: number;
  circuit_breaker: string | null;
};

export type GatewayProviderStatus = {
  id?: string;
  name: string;
  provider?: string;
  endpoint?: string;
  model_count?: number;
  models?: string[];
  status?: GatewayProviderHealth;
  circuit_state?: CircuitBreakerState;
  circuit_breaker?: string;
  failure_count: number;
  failure_threshold?: number;
  latency_p50_ms?: number;
  latency_p99_ms?: number;
  avg_latency_ms?: number;
  uptime_percentage?: number;
  last_checked_at?: string;
  error_message?: string | null;
  weight?: number;
  total_requests?: number;
  simulated?: boolean;
  supports_stream?: boolean;
  supports_embeddings?: boolean;
};

export type FallbackNode = {
  provider: string;
  model: string;
  priority: number;
  max_retries: number;
  timeout_ms: number;
};

export type GatewayRoutingRule = {
  id: string;
  name: string;
  description?: string;
  match_pattern: string;
  primary_provider: string;
  primary_model: string;
  fallback_chain: FallbackNode[];
  normalized_cache_enabled: boolean;
  cache_similarity_threshold: number; // e.g. 0.92
  rate_limit_rpm: number;
  retry_count: number;
  timeout_ms: number;
  is_active: boolean;
};

export type GatewayLogEntry = {
  id: string;
  timestamp: string;
  project_id?: string;
  request_id?: string;
  route_name?: string | null;
  /** Arm of the A/B route that took the call (G1, ciclo 11). */
  route_arm?: string | null;
  /** Recorded on the calls of an A/B route. */
  trace_id?: string | null;
  model?: string;
  requested_model?: string;
  served_model?: string;
  provider: string;
  status: GatewayLogStatus;
  cache_hit?: boolean;
  fallback_triggered?: boolean;
  fallback_chain_traversed?: string[];
  status_code?: number;
  latency_ms: number;
  tokens?: { prompt?: number; completion?: number; total?: number };
  prompt_tokens?: number;
  completion_tokens?: number;
  total_tokens?: number;
  cost_usd?: number;
  saved_cost_usd?: number;
  cost_saved_usd?: number;
  /** How close the prompt was, only on a semantic hit. */
  cache_score?: number | null;
  /** Which match answered a cache hit; null when the cache did not answer. */
  cache_kind?: "exact" | "semantic" | null;
  /** The provider's error without keys or addresses, as the API sends it. */
  error_sanitized?: string | null;
  error_message?: string | null;
  client_ip?: string;
  simulated?: boolean;
};

export type GatewayStatsResponse = GatewayStats;

export type GatewayProvidersResponse = {
  providers: GatewayProviderStatus[];
  total: number;
};

export type GatewayLogsResponse = {
  logs: GatewayLogEntry[];
  total: number;
  next_cursor: string | null;
};

export type GatewayRulesResponse = {
  rules: GatewayRoutingRule[];
  total: number;
};

// ── A/B routes (G1, ciclo 11, docs/gateway-routes.md) ──

export type GatewayRouteArm = {
  name: string;
  model: string;
  weight: number;
  /** Part of the sessions this arm gets, 0..1. */
  share: number;
  added_at: string;
};

export type GatewayRoute = {
  name: string;
  /** What the app sends as `model`: "route/<name>". */
  model: string;
  description: string | null;
  arms: GatewayRouteArm[];
  created_by: string | null;
  created_at: string;
  updated_at: string;
};

export type GatewayRoutesResponse = { items: GatewayRoute[]; total: number };

export type GatewayRouteArmResults = {
  arm: string;
  model: string;
  weight: number;
  share: number;
  /** The arm is counted from here: when it entered the route or last changed model. */
  since: string;
  requests: number;
  successes: number;
  cache_hits: number;
  errors: number;
  errors_not_called: number;
  cancelled: number;
  error_rate: number | null;
  latency_p50_ms: number | null;
  latency_p95_ms: number | null;
  latency_samples: number;
  latency_sampled: boolean;
  ttft_p50_ms: number | null;
  ttft_p95_ms: number | null;
  ttft_samples: number;
  input_tokens: number;
  output_tokens: number;
  models: { model: string; requests: number }[];
  scores: { name: string; judge_model: string | null; mean: number; samples: number }[];
  simulated_scores: number;
  /** Newest traces of the arm's calls; absent on servers before W2 (ciclo 11). */
  recent_traces?: { trace_id: string; ts: string }[];
};

export type GatewayRouteResults = {
  route: string;
  window_hours: number;
  window_start: string;
  generated_at: string;
  mixed_traces: number;
  arms: GatewayRouteArmResults[];
};

export type GatewayVirtualKeyStatus = "active" | "revoked" | "expired";

export type GatewayVirtualKey = {
  id: string;
  name: string;
  prefix: string;
  display: string;
  status: GatewayVirtualKeyStatus;
  created_at: string;
  created_by: string | null;
  last_used_at: string | null;
  revoked_at: string | null;
  expires_at: string | null;
  limits: {
    rpm: number | null;
    tpm: number | null;
    budget_usd: number | null;
    budget_tokens: number | null;
  };
  usage: {
    spent_usd: number;
    spent_tokens: number;
    requests: number;
  };
  allowed_models: string[] | null;
  /** Absent on servers before G2 (ciclo 11), where every key was `exact`. */
  cache_mode?: GatewayCacheMode;
};

/** `exact`: the same prompt. `semantic`: also a prompt close enough to a stored one. */
export type GatewayCacheMode = "off" | "exact" | "semantic";

/** Whether this server takes `cache_mode: semantic`; `reason` says why not. */
export type GatewaySemanticCacheState = { enabled: boolean; threshold: number; reason: string | null };

export type GatewayVirtualKeysResponse = {
  items: GatewayVirtualKey[];
  total: number;
  /** Absent on servers that do not have the cache mode of a key. */
  semantic_cache?: GatewaySemanticCacheState;
};

export type GatewayVirtualKeyCreateResponse = {
  key: GatewayVirtualKey;
  secret: string;
};

// ── MLOps Studio: Training Runs, Sweeps, Artifacts, Lineage & Model Registry ──

export type TrainingRunType =
  | "sft"
  | "lora"
  | "qlora"
  | "dpo"
  | "grpo"
  | "ppo"
  | "classic_ml"
  | (string & {});

export type TrainingRunStatus =
  | "queued"
  | "running"
  | "completed"
  | "failed"
  | "cancelled"
  | "stopped"
  | "stopped_early"
  | "killed";

export type HardwareInfo = {
  gpu_name?: string;
  gpu_count?: number;
  gpu_memory_gb?: number;
  cuda_version?: string;
  cpu_count?: number;
  ram_gb?: number;
  [key: string]: unknown;
};

export type RocPoint = {
  fpr: number;
  tpr: number;
  threshold?: number;
};

export type ConfusionMatrixData = {
  labels: string[];
  matrix: number[][];
};

export type FeatureImportanceItem = {
  feature: string;
  importance: number;
  direction?: "positive" | "negative";
};

export type ClassicMlEval = {
  roc_auc?: number | null;
  pr_auc?: number | null;
  accuracy?: number | null;
  f1?: number | null;
  precision?: number | null;
  recall?: number | null;
  log_loss?: number | null;
  roc_curve?: RocPoint[];
  confusion_matrix?: ConfusionMatrixData;
  feature_importance?: FeatureImportanceItem[];
  [key: string]: unknown;
};

export type ArtifactRecord = {
  id: string;
  project_id?: string;
  run_id: string | null;
  name: string;
  kind: string;
  version: number;
  storage_backend: string;
  storage_uri: string;
  sha256: string;
  size_bytes: number;
  content_type: string;
  status: "pending_upload" | "committed" | (string & {});
  metadata: Record<string, unknown>;
  created_at: string;
  committed_at: string | null;
  deduplicated?: boolean;
  upload_url?: string | null;
};

export type TrainingRun = {
  id: string;
  project_id?: string;
  name: string;
  run_type: TrainingRunType;
  status: TrainingRunStatus;
  base_model: string | null;
  dataset_id: string | null;
  sweep_id: string | null;
  parent_run_id: string | null;
  hyperparams: Record<string, unknown>;
  summary_metrics: Record<string, number>;
  latest_metrics: Record<string, number>;
  hardware_info: HardwareInfo | null;
  classic_eval: ClassicMlEval | null;
  tags: string[];
  total_steps: number | null;
  error: string | null;
  last_heartbeat_at: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  artifacts?: ArtifactRecord[];
};

export type TrainingMetricPoint = {
  step: number;
  value: number;
  min?: number;
  max?: number;
  epoch?: number | null;
  recorded_at?: string | null;
};

export type TrainingMetricSeries = {
  run_id: string;
  series: Record<string, TrainingMetricPoint[]>;
};

export type SweepMethod = "grid" | "random" | "bayes";
export type SweepGoal = "minimize" | "maximize";
export type SweepStatus = "running" | "paused" | "completed" | "cancelled" | "stopped";

export type SearchSpaceParam =
  | {
      type: "float" | "int";
      min: number;
      max: number;
      step?: number;
      log?: boolean;
    }
  | {
      type: "categorical";
      values: (string | number | boolean)[];
    };

export type EarlyStoppingConfig = {
  strategy: "none" | "median" | "asha";
  min_step?: number;
  reduction_factor?: number;
  min_resource?: number;
  max_resource?: number;
  [key: string]: unknown;
};

export type MLOpsSweep = {
  id: string;
  project_id?: string;
  name: string;
  description: string | null;
  method: SweepMethod;
  metric_name: string;
  metric_goal: SweepGoal;
  search_space: Record<string, SearchSpaceParam>;
  early_stopping: EarlyStoppingConfig | null;
  max_trials: number | null;
  status: SweepStatus;
  best_run_id: string | null;
  best_metric_value: number | null;
  created_at: string;
  stopped_at: string | null;
};

export type SweepTrial = {
  run_id: string;
  run_name: string | null;
  status: TrainingRunStatus | (string & {});
  params: Record<string, unknown>;
  metric_value: number | null;
};

export type ParallelAxis = {
  name: string;
  type: "categorical" | "int" | "float";
  values?: (string | number | boolean)[];
  min?: number;
  max?: number;
  log?: boolean;
  goal?: SweepGoal;
};

export type ParamImportanceItem = {
  name: string;
  importance: number;
  method: string;
};

export type SweepAnalysis = {
  metric_name: string;
  metric_goal: SweepGoal;
  importance: ParamImportanceItem[];
  parallel_coordinates: {
    axes: ParallelAxis[];
    trials: SweepTrial[];
  };
};

export type SweepDetail = MLOpsSweep & {
  trials: TrainingRun[];
  analysis: SweepAnalysis;
};

export type LineageNodeType =
  | "dataset"
  | "run"
  | "artifact"
  | "model_version"
  | "experiment"
  | "safety_scan";

export type LineageNode = {
  id: string;
  node_type: LineageNodeType | (string & {});
  entity_id: string;
  label: string;
  metadata: Record<string, unknown>;
};

export type LineageEdge = {
  id: string;
  source: string;
  target: string;
  source_type: string;
  source_id: string;
  target_type: string;
  target_id: string;
  relation: string;
  metadata: Record<string, unknown>;
};

export type LineageGraph = {
  run_id?: string;
  model_id?: string;
  root?: string;
  direction?: "up" | "down" | "both";
  depth?: number;
  truncated?: boolean;
  nodes: LineageNode[];
  edges: LineageEdge[];
};

export type ModelStage = "none" | "staging" | "production" | "archived";
export type ModelType = "llm" | "lora" | "classifier" | "regressor" | "embedding" | (string & {});

export type ModelAlias = {
  model_id: string;
  alias: string;
  version: number;
};

export type LoraConfig = {
  r?: number;
  lora_alpha?: number;
  lora_dropout?: number;
  target_modules?: string[];
  bias?: string;
  task_type?: string;
  [key: string]: unknown;
};

export type ModelSignatureField = {
  name: string;
  dtype: string;
  shape?: number[];
};

export type ModelSignature = {
  inputs?: ModelSignatureField[];
  outputs?: ModelSignatureField[];
  [key: string]: unknown;
};

export type ModelVersion = {
  id: string;
  project_id?: string;
  model_id: string;
  version: number;
  artifact_id: string | null;
  run_id: string | null;
  eval_experiment_id: string | null;
  safety_scan_id: string | null;
  stage: ModelStage;
  lora_config: LoraConfig | null;
  signature: ModelSignature | null;
  metrics_snapshot: Record<string, number>;
  model_card: string | null;
  created_by: string | null;
  created_at: string;
  /** S1 (Ciclo 9): the local model that serves this version; null (or absent on older servers) when not served. */
  serving?: ModelServing | null;
};

/** Binding of a version to a model on the local Ollama (S1, Ciclo 9). */
export type ModelServing = {
  provider: "ollama" | (string & {});
  model: string;
  digest: string | null;
  bound_at: string | null;
  bound_by: string | null;
};

/** Body of `POST /api/v1/models/{id}/versions/{v}/evaluate` (A1, Ciclo 9). */
export type VersionEvaluateRequest = {
  tasks?: string[];
  dataset_id?: string;
  limit?: number;
  name?: string;
};

/** Handle returned by the evaluate route: the queued benchmark and (with a dataset) the judged experiment. */
export type VersionEvaluateResponse = {
  status: string;
  model_id: string;
  version: number;
  mode: "real" | "demo" | (string & {});
  label?: string;
  served: { provider: string; model: string; digest: string | null; version: number } | null;
  job_id: string | null;
  benchmark_run_id: string | null;
  experiment_id: string | null;
  experiment_job_id: string | null;
};

export type RegisteredModel = {
  id: string;
  project_id?: string;
  name: string;
  description: string | null;
  model_type: ModelType;
  base_model: string | null;
  tags: string[];
  created_at: string;
  updated_at: string;
  latest_version?: number | null;
  aliases?: Record<string, number>;
  stages?: Record<string, number[]>;
  latest_metrics?: Record<string, number>;
};

export type RegisteredModelDetail = RegisteredModel & {
  versions: ModelVersion[];
  aliases: Record<string, number>;
};

// MLOps API requests & responses

export type CreateTrainingRunRequest = {
  name: string;
  run_type?: TrainingRunType;
  status?: TrainingRunStatus;
  base_model?: string | null;
  dataset_id?: string | null;
  sweep_id?: string | null;
  parent_run_id?: string | null;
  hyperparams?: Record<string, unknown>;
  hardware_info?: HardwareInfo | null;
  classic_eval?: ClassicMlEval | null;
  tags?: string[];
};

export type UpdateTrainingRunRequest = {
  status?: TrainingRunStatus;
  total_steps?: number;
  hardware_info?: HardwareInfo | null;
  classic_eval?: ClassicMlEval | null;
  summary_metrics?: Record<string, number>;
  error?: string | null;
  finished_at?: string | null;
};

export type MetricPointInput = {
  category?: string;
  metric_name: string;
  step: number;
  epoch?: number | null;
  value: number;
  recorded_at?: string | null;
};

export type IngestMetricsRequest = {
  points: MetricPointInput[];
};

export type IngestMetricsResponse = {
  accepted: number;
  should_stop: boolean;
  stop_reason: string | null;
};

export type CreateSweepRequest = {
  name: string;
  description?: string | null;
  method?: SweepMethod;
  metric_name: string;
  metric_goal?: SweepGoal;
  search_space: Record<string, SearchSpaceParam>;
  early_stopping?: EarlyStoppingConfig | null;
  max_trials?: number | null;
};

export type SuggestNextTrialRequest = {
  name?: string | null;
  run_type?: TrainingRunType;
  base_model?: string | null;
  dataset_id?: string | null;
  tags?: string[];
};

export type SuggestNextTrialResponse = {
  sweep_id: string;
  trial_index: number;
  hyperparams: Record<string, unknown>;
  run: TrainingRun;
};

export type PresignArtifactUploadRequest = {
  name: string;
  kind?: string;
  sha256: string;
  size_bytes: number;
  content_type?: string;
  run_id?: string | null;
  external_uri?: string | null;
  metadata?: Record<string, unknown>;
};

export type ArtifactDownloadUrlResponse = {
  artifact_id: string;
  download_url: string;
  storage_backend: string;
  sha256: string;
  size_bytes: number;
};

export type CreateModelRequest = {
  name: string;
  description?: string | null;
  model_type?: ModelType;
  base_model?: string | null;
  tags?: string[];
};

export type CreateModelVersionRequest = {
  artifact_id?: string | null;
  run_id?: string | null;
  eval_experiment_id?: string | null;
  safety_scan_id?: string | null;
  stage?: ModelStage;
  lora_config?: LoraConfig | null;
  signature?: ModelSignature | null;
  metrics_snapshot?: Record<string, number>;
  model_card?: string | null;
};

export type UpdateModelStageRequest = {
  stage: ModelStage;
};

export type SetModelAliasRequest = {
  alias: string;
  version: number;
};

export type EvaluateModelVersionRequest = {
  dataset_id?: string | null;
  name?: string | null;
  metrics?: Record<string, unknown>[];
};

export type EvaluateModelVersionResponse = {
  status: string;
  job_id: string;
  model_id: string;
  version: number;
};

// ── SOTA Completion (Benchmarks, Inspect AI Sandboxes, Zero-Copy Versioning) ─

export type BenchmarkSuite = "lm_eval" | "vlmevalkit";

export type BenchmarkEvalMode = "loglikelihood" | "generate_until" | "multimodal";

export type BenchmarkTaskResult = {
  id: string;
  project_id: string;
  benchmark_run_id: string;
  task_name: string;
  modality: "text" | "multimodal" | string;
  eval_mode: BenchmarkEvalMode | string;
  num_fewshot: number;
  sample_count: number | null;
  primary_metric: string;
  primary_score: number;
  metrics: Record<string, number>;
  latency_ms_p50: number | null;
  latency_ms_p95: number | null;
  /** True when this task's number came from the labelled simulation, not the real engine. */
  simulated?: boolean;
  details?: Record<string, unknown> | null;
  created_at: string;
};

export type BenchmarkProgress = {
  tasks_total: number;
  tasks_done: number;
  current_task?: string | null;
  task_samples_total?: number | null;
  task_samples_done?: number | null;
  updated_at?: string;
};

export type BenchmarkRun = {
  id: string;
  project_id: string;
  name: string;
  suite: BenchmarkSuite;
  tasks: string[];
  runner_backend: "vllm" | "http" | "local_sim" | string;
  runner_config: Record<string, unknown>;
  eval_mode: BenchmarkEvalMode;
  num_fewshot: number;
  target_model: string;
  model_version_id: string | null;
  dataset_id: string | null;
  dataset_commit_id: string | null;
  status: "queued" | "running" | "completed" | "failed" | "cancelled";
  summary_metrics: Record<string, unknown>;
  job_id: string | null;
  error: string | null;
  simulated?: boolean;
  simulated_reason?: string | null;
  progress?: BenchmarkProgress | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  task_results?: BenchmarkTaskResult[];
};

export type BenchmarkCatalogTask = {
  name: string;
  suite: BenchmarkSuite;
  modality: "text" | "multimodal" | string;
  eval_modes: BenchmarkEvalMode[];
  primary_metric: string;
  metrics: string[];
  default_num_fewshot: number;
  sample_count: number;
  description: string;
  real_engine?: boolean;
  real_fixture?: string | null;
};

export type BenchmarkCatalogResponse = {
  tasks: BenchmarkCatalogTask[];
};

export type BenchmarkEngineAvailability = {
  available: boolean;
  reason: string | null;
  approved_models: string[];
  pulled_models?: string[];
  package?: string | null;
  package_version?: string | null;
  adapter?: string | null;
  tasks: string[];
  eval_modes: string[];
};

export type BenchmarkEnginesResponse = {
  engines: Record<string, BenchmarkEngineAvailability>;
  limits: {
    max_samples: number;
    max_tokens: number;
    max_request_timeout_seconds: number;
    max_run_seconds: number;
    default_text_limit: number;
    default_vision_limit: number;
  };
};

export type CreateBenchmarkRunRequest = {
  name: string;
  suite: BenchmarkSuite;
  tasks: string[];
  runner_backend?: string;
  runner_config?: Record<string, unknown>;
  eval_mode?: BenchmarkEvalMode;
  num_fewshot?: number;
  target_model: string;
  model_version_id?: string | null;
  dataset_id?: string | null;
  dataset_commit_id?: string | null;
  sync_exec?: boolean;
};

// ── Inspect AI Sandboxes ──────────────────────────────────────────────────

export type SandboxStepKind =
  | "bash"
  | "python"
  | "file_edit"
  | "tool_call"
  | "scorer"
  | "message";

export type SandboxStep = {
  step: number;
  kind?: SandboxStepKind;
  role?: "system" | "user" | "assistant" | string;
  content?: string;
  tool_name?: string;
  thought?: string;
  tool_args?: Record<string, unknown>;
  stdout?: string;
  stderr?: string;
  exit_code?: number;
  duration_ms?: number;
  input_tokens?: number;
  output_tokens?: number;
  diff?: TextDiffPayload;
  files?: Record<string, string>;
};

export type SandboxTaskTranscript = {
  id: string;
  project_id?: string;
  sandbox_run_id: string;
  task_key: string;
  status: "passed" | "failed" | "error" | "timeout" | "oom";
  score: number;
  scorer_details?: Record<string, unknown>;
  steps?: SandboxStep[];
  verified_artifacts?: Array<{ path: string; sha256?: string; size_bytes?: number }>;
  duration_ms: number;
  input_tokens: number;
  output_tokens: number;
  error?: string | null;
  simulated?: boolean;
  /** The trace of this sample in the inspector (I1, AND-123); null when it was not recorded. */
  trace_id?: string | null;
  created_at: string;
};

export type SandboxRun = {
  id: string;
  project_id: string;
  name: string;
  runner_backend: "docker" | "fake" | "local_sandbox" | string;
  dataset_id: string | null;
  dataset_commit_id: string | null;
  solver_config: Record<string, unknown>;
  scorer_config: Record<string, unknown>;
  sandbox_policy: Record<string, unknown>;
  status: "queued" | "running" | "completed" | "failed" | "cancelled" | "sandbox_unavailable";
  pass_rate: number | null;
  total_tasks: number;
  passed_tasks: number;
  total_tokens: number;
  total_cost_usd: number;
  job_id: string | null;
  error: string | null;
  simulated?: boolean;
  engine_info?: {
    engine?: string;
    executed?: boolean;
    image?: string;
    image_id?: string;
    model?: string;
    inspect_version?: string;
    inspect_status?: string;
    metrics?: Record<string, number>;
    exit_code?: number;
    timed_out?: boolean;
    cancelled?: boolean;
    flooded?: boolean;
    truncated?: boolean;
    protocol_errors?: number;
    model_calls?: number;
    model_calls_refused?: number;
    duration_ms?: number;
    stderr_tail?: string;
  } | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  transcripts?: SandboxTaskTranscript[];
};

export type CreateSandboxRunRequest = {
  name: string;
  runner_backend?: "docker" | "inspect" | "fake";
  dataset_id?: string | null;
  dataset_commit_id?: string | null;
  solver_config?: Record<string, unknown>;
  scorer_config?: Record<string, unknown>;
  sandbox_policy?: Record<string, unknown>;
  sync_exec?: boolean;
};

// ── Zero-Copy Dataset Versioning ──────────────────────────────────────────

export type DatasetBranch = {
  id: string;
  project_id: string;
  dataset_id: string;
  name: string;
  head_commit_id: string | null;
  is_default: boolean;
  created_by: string | null;
  created_at: string;
  updated_at: string;
};

export type DatasetCommit = {
  id: string;
  project_id: string;
  dataset_id: string;
  parent_commit_id: string | null;
  second_parent_commit_id: string | null;
  tree_hash: string;
  message: string;
  author: string | null;
  item_count: number;
  stats: Record<string, number> | { added: number; removed: number; modified: number };
  created_at: string;
};

export type DatasetCommitItem = {
  id: string;
  commit_id: string;
  item_key: string;
  content_hash: string;
  input: Record<string, unknown>;
  expected_output: string | null;
  context: string[];
  media: Media[];
  metadata: Record<string, unknown>;
  artifact_refs: string[];
  created_at: string;
};

export type DatasetDiffResult = {
  dataset_id: string;
  base_commit_id: string;
  head_commit_id: string;
  added: string[];
  removed: string[];
  modified: string[];
  stats: {
    added: number;
    removed: number;
    modified: number;
  };
  items?: {
    added?: DatasetCommitItem[];
    removed?: DatasetCommitItem[];
    modified?: Array<{ before: DatasetCommitItem; after: DatasetCommitItem }>;
  };
};

export type CreateDatasetBranchRequest = {
  name: string;
  from_branch?: string | null;
  from_commit_id?: string | null;
};

export type CreateDatasetCommitRequest = {
  branch?: string;
  message: string;
  changes?: Record<string, unknown> | Array<Record<string, unknown>> | null;
  snapshot_from_working_tree?: boolean;
  author?: string | null;
};

export type MergeBranchesRequest = {
  source_branch: string;
  target_branch?: string;
  conflict_strategy?: "fail" | "ours" | "theirs";
  message?: string | null;
  author?: string | null;
};

export type RevertBranchRequest = {
  branch: string;
  target_commit_id: string;
  message?: string | null;
  author?: string | null;
};

// ── Canonical Sweeps (Contract G2 /api/v1/sweeps) ─────────────────────────

export type CanonicalSweepParam =
  | { type: "choice"; values: (string | number | boolean | null)[] }
  | { type: "int"; min: number; max: number; step?: number; log?: boolean }
  | { type: "float"; min: number; max: number; log?: boolean; q?: number }
  | { type: "constant"; value: unknown };

export type CanonicalSweepEarlyStop = {
  type: "hyperband" | "asha";
  min_iter: number;
  max_iter?: number;
  eta?: number;
};

export type CanonicalSweepConfig = {
  method: "grid" | "random" | "tpe";
  metric: { key: string; goal: "minimize" | "maximize" };
  parameters: Record<string, CanonicalSweepParam>;
  early_stop?: CanonicalSweepEarlyStop | null;
  max_runs?: number;
  seed?: number;
};

export type CanonicalSweepStatus = "running" | "paused" | "finished" | "stopped";

export type CanonicalSweep = {
  id: string;
  name: string;
  description?: string | null;
  status: CanonicalSweepStatus;
  config: CanonicalSweepConfig;
  created_at: string;
  created_by: string | null;
  run_count: number;
  best_run_id: string | null;
  best_value: number | null;
};

export type CanonicalSweepRun = {
  run_id: string;
  status: string;
  params: Record<string, unknown>;
  last_value: number | null;
  best_value: number | null;
  pruned: boolean;
  step: number | null;
};

export type CanonicalSweepDetail = {
  sweep: CanonicalSweep;
  runs: CanonicalSweepRun[];
  importance:
    | Array<{ param?: string; name?: string; importance?: number } | Record<string, number>>
    | null;
  importance_note?: string | null;
};

// ── Canonical Registry Extensions (Contract G3 / T6) ──────────────────────

export type ModelStageHistoryItem = {
  id: string;
  project_id: string;
  model_id: string;
  version: number;
  from_stage: ModelStage;
  to_stage: ModelStage;
  actor_kind: string;
  actor_id: string;
  comment: string | null;
  ts: string;
};

export type ModelWebhookEvent = "version.created" | "stage.changed" | "alias.moved";

export type ModelWebhook = {
  id: string;
  project_id: string;
  model_id: string;
  url: string;
  events: ModelWebhookEvent[];
  active: boolean;
  created_by: string | null;
  created_at: string;
  /** Returned ONCE on creation (201), never again. */
  secret?: string;
};

export type WebhookDelivery = {
  id: string;
  project_id: string;
  webhook_id: string;
  model_id: string;
  event: string;
  status: "queued" | "delivered" | "failed" | string;
  attempts: number;
  last_status_code: number | null;
  last_error: string | null;
  created_at: string;
  last_attempt_at: string | null;
  delivered_at: string | null;
};

// ── File-backed Data Sets (L7: /api/v1/data-sets) ──────────────────────────────────────────────

export type DataSetKind = "files";

export type DataSetLatestVersion = {
  version: number;
  file_count: number;
  total_bytes: number;
  created_at: string;
};

export type DataSetSummary = {
  id: string;
  name: string;
  kind: DataSetKind | string;
  description: string | null;
  version_count: number;
  latest_version: DataSetLatestVersion | null;
  created_at: string;
  created_by: string | null;
};

export type DataSetDetail = DataSetSummary & {
  tags: Record<string, number>;
};

export type DataSetVersionSource = {
  type?: string;
  ref?: string | null;
  [key: string]: unknown;
} | null;

export type DataSetVersionSummary = {
  id: string;
  dataset: string;
  data_set_id: string;
  version: number;
  parent_version: number | null;
  manifest_sha256: string;
  file_count: number;
  total_bytes: number;
  message: string | null;
  source: DataSetVersionSource;
  tags: string[];
  created_at: string;
  created_by: string | null;
};

export type DataSetFileEntry = {
  path: string;
  sha256: string;
  size: number;
  artifact_id: string;
  media_type: string | null;
};

export type DataSetVersionDetail = {
  version: DataSetVersionSummary;
  files: {
    items: DataSetFileEntry[];
    next_cursor: string | null;
  };
};

export type DataSetDiffFile = {
  path: string;
  sha256: string;
  size: number;
};

export type DataSetDiffModified = {
  path: string;
  from: { sha256: string; size: number };
  to: { sha256: string; size: number };
};

export type DataSetDiffCounts = {
  added: number;
  removed: number;
  modified: number;
};

export type DataSetDiffResponse = {
  from_version: number;
  to_version: number;
  added: DataSetDiffFile[];
  removed: DataSetDiffFile[];
  modified: DataSetDiffModified[];
  /** Whole-diff totals; `null` when the page was requested with `with_counts=false` (pages after the first). */
  unchanged_count: number | null;
  counts: DataSetDiffCounts | null;
  next_cursor: string | null;
};

export type DataSetsListResponse = {
  items: DataSetSummary[];
  next_cursor: string | null;
};

export type DataSetVersionsListResponse = {
  items: DataSetVersionSummary[];
  next_cursor: number | null;
};





// ── J1/J4: judge calibration (contract docs/atlas/2026-12-19-ciclo5/contracts/j1-calibracao-juiz.md) ──

export const CALIBRATION_METRICS = ["faithfulness", "answer_relevancy", "context_precision", "g_eval"] as const;
export type CalibrationMetric = (typeof CALIBRATION_METRICS)[number];
export type CalibrationStatus = "queued" | "running" | "done" | "failed";

export type CalibrationAgreement = {
  labeled: number;
  pairs: number;
  not_evaluated: number;
  not_evaluated_rate: number | null;
  errors: number;
  not_applicable: number;
  spearman: number | null;
  weighted_kappa: number | null;
  mae: number | null;
  mean_ms_per_case: number | null;
  simulated: boolean;
};

export type CalibrationSummaryMeta = {
  cases: number;
  pairs_total: number;
  draft_cases: number;
  invalid_labels: number;
  embedder: string | null;
};

export type CalibrationCaseRow = {
  item_key: string;
  metric: CalibrationMetric;
  human: number;
  judge: number | null;
  not_evaluated: boolean;
  error: boolean;
  ms: number;
  reason: string;
  /** The judge's own justification, cleaned by the server (no links, cut short). Model text, not a verdict. */
  judge_text?: string | null;
  abs_error?: number;
  human_band?: number;
  judge_band?: number;
};

export type JudgeCalibration = {
  id: string;
  name: string;
  status: CalibrationStatus;
  error: string | null;
  set: { dataset_id: string; commit_id: string; tree_hash: string; draft: boolean; case_count: number };
  metrics: CalibrationMetric[];
  judge_requested: { provider: "ollama" | "fake"; name: string | null } | null;
  judge_kind: "llm" | "heuristic" | null;
  judge_model: string | null;
  prompt_hash: string | null;
  simulated: boolean | null;
  summary: (Partial<Record<CalibrationMetric, CalibrationAgreement>> & { _meta?: CalibrationSummaryMeta }) | null;
  created_by: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  cases?: CalibrationCaseRow[];
};
