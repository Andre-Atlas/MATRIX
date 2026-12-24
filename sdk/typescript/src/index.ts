export { MatrixClient, init, DEFAULT_ENDPOINT, type ClientOptions, type InitOptions } from "./client.js";
export { MatrixError, MatrixApiError } from "./errors.js";
export { HttpClient, seg, type FetchLike } from "./http.js";
export { Prompt, PromptsClient, type ChatMessage, type GetPromptOptions } from "./prompts.js";
export {
  DatasetsClient,
  type ConversationTurn,
  type Dataset,
  type DatasetItem,
  type NewDatasetItem,
  type Page,
  type ToolCall,
} from "./datasets.js";
export {
  DataSetsClient,
  filesFromDirectory,
  guessMediaType,
  type DataSet,
  type DataSetDiff,
  type DataSetDiffChange,
  type DataSetDiffFile,
  type DataSetFile,
  type DataSetVersion,
  type FileSource,
} from "./data-sets.js";
export {
  ExperimentsClient,
  type Experiment,
  type ExperimentDetail,
  type ExperimentResult,
  type ExperimentStatus,
  type ExperimentSummary,
  type IncomparableCell,
  type IncomparableReason,
  type JudgeProvenance,
  type MetricSpec,
  type NewExperiment,
  type PromptRef,
  type RejudgeOptions,
  type Variant,
} from "./experiments.js";
export {
  ModelsClient,
  type BenchmarkRun,
  type BenchmarkTaskResult,
  type EvaluateOptions,
  type Evaluation,
  type EvaluationHandle,
  type ServedModel,
} from "./models.js";
export {
  BlindComparisonsClient,
  type BlindChoice,
  type BlindComparison,
  type BlindItemResult,
  type BlindPair,
  type BlindProgress,
  type BlindResults,
  type BlindVoteResult,
  type NewBlindComparison,
} from "./blind-comparisons.js";
export { SafetyClient, type FindingCase, type SafetyFinding, type SafetyScan } from "./safety.js";
export { TracesClient, type NewScore, type TraceListQuery } from "./traces.js";
export {
  SPAN_KIND,
  SessionSpanProcessor,
  SpanHandle,
  currentTraceId,
  matrixSpanProcessors,
  setupTracing,
  traceAgent,
  traceChain,
  traceLlm,
  traceRetriever,
  traceTool,
  withSession,
  withSpan,
  type Document,
  type Message,
  type OpenInferenceKind,
  type Tracing,
  type TracingOptions,
} from "./tracing.js";
export type * from "./types.js";
export type { components, paths } from "./generated/openapi.js";
