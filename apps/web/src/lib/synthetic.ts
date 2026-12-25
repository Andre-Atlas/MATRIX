// Synthetic golden datasets (D1 of ciclo 10, AND-120): the shapes of /api/v1/synthetic/jobs and the form rules.
// Limits mirror server/src/matrix_server/api/synthetic.py; the server checks them again.
import { formatDuration } from "./format";

export const EVOLUTIONS = ["simple", "reasoning", "multi_context", "conditional"] as const;
export type Evolution = (typeof EVOLUTIONS)[number];
export const EVOLUTION_HELP: Record<Evolution, string> = {
  simple: "One fact, asked directly",
  reasoning: "Needs a step of reasoning",
  multi_context: "Joins two or three passages",
  conditional: "Adds a condition to the question",
};

export const MAX_NUM_SAMPLES = 200;
export const MIN_CHUNK_CHARS = 200;
export const MAX_CHUNK_CHARS = 4000;
export const MAX_CHUNKS = 500;
export const MAX_TEXT_CHARS = 100_000;
export const MAX_SEED = 2 ** 31 - 1;

export type SyntheticStatus = "queued" | "running" | "done" | "failed";

export type SyntheticEstimate = {
  chunks: number;
  chunks_truncated?: boolean;
  attempts_max: number;
  generation_calls_expected: number;
  critique_calls_expected: number;
  embedding_calls: number;
  calls_expected: number;
  calls_max: number;
  assumed_requests_per_second: number;
  seconds_expected: number;
  seconds_max: number;
  max_prompt_tokens: number;
  max_output_tokens_per_call: number;
};

export type SyntheticParams = { num_samples: number; evolutions: Evolution[]; seed: number; chunk_chars: number; max_chunks: number };

export type SyntheticSummary = {
  requested: number;
  kept: number;
  discarded: number;
  attempts: number;
  kept_by_evolution: Partial<Record<Evolution, number>>;
  discarded_by_reason: Record<string, number>;
  calls: { generation: number; critique: number; embedding: number };
  calls_total: number;
  provider_errors: number;
  stopped: string | null;
  chunks?: { count: number; truncated: boolean; duplicates: number; too_short: number; source_chars: number };
};

export type SyntheticDiscard = {
  attempt: number;
  evolution: string;
  reason: string;
  detail: string;
  question: string;
  source_chunks?: { index: number; source: string; hash: string }[];
};

export type SyntheticSource =
  | { type: "dataset_version"; dataset_id: string; commit_id: string; tree_hash?: string }
  | { type: "artifact"; artifact_id: string; name?: string; sha256?: string }
  | { type: "texts"; text_count: number; chars: number };

export type SyntheticJob = {
  id: string;
  name: string;
  status: SyntheticStatus;
  error: string | null;
  source: SyntheticSource;
  params: SyntheticParams;
  generator_kind: "llm" | "fake" | null;
  generator_model: string | null;
  embedder: string | null;
  simulated: boolean;
  target_dataset_id: string | null;
  output: { dataset_id: string | null; commit_id: string | null; name: string | null };
  estimate: SyntheticEstimate | null;
  summary: SyntheticSummary | null;
  created_by: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  /** Only in the detail. */
  discards?: SyntheticDiscard[];
};

export type SyntheticRequest = {
  name?: string;
  source: { type: "dataset_version"; dataset_id: string } | { type: "artifact"; artifact_id: string } | { type: "texts"; texts: string[] };
  num_samples: number;
  evolutions: Evolution[];
  seed?: number;
  chunk_chars: number;
  max_chunks: number;
  target_dataset_id?: string;
  output_name?: string;
  generator?: { provider: "ollama" | "fake"; name?: string };
  dry_run?: boolean;
};

export type SyntheticDryRun = {
  dry_run: true;
  estimate: SyntheticEstimate;
  params: SyntheticParams;
  generator: { provider: "ollama" | "fake"; name: string | null };
  simulated: boolean;
};

export type SyntheticForm = {
  sourceType: "texts" | "dataset_version" | "artifact";
  text: string;
  sourceDataset: string;
  artifact: string;
  samples: string;
  evolutions: Evolution[];
  output: "new" | "existing";
  outputName: string;
  targetDataset: string;
  generator: "ollama" | "fake";
  model: string;
  seed: string;
  chunkChars: string;
  maxChunks: string;
};

export const EMPTY_FORM: SyntheticForm = {
  sourceType: "texts",
  text: "",
  sourceDataset: "",
  artifact: "",
  samples: "10",
  evolutions: [...EVOLUTIONS],
  output: "new",
  outputName: "",
  targetDataset: "",
  generator: "ollama",
  model: "",
  seed: "",
  chunkChars: "1500",
  maxChunks: "100",
};

function whole(raw: string, min: number, max: number): number | null {
  const n = Number(raw);
  return raw.trim() !== "" && Number.isInteger(n) && n >= min && n <= max ? n : null;
}

/** The request of the form, or the first problem to fix. */
export function buildSyntheticRequest(f: SyntheticForm): { body: SyntheticRequest } | { error: string } {
  let source: SyntheticRequest["source"];
  if (f.sourceType === "texts") {
    if (!f.text.trim()) return { error: "Paste the text to generate from." };
    if (f.text.length > MAX_TEXT_CHARS) return { error: `The text has ${f.text.length} characters; the limit is ${MAX_TEXT_CHARS}.` };
    source = { type: "texts", texts: [f.text] };
  } else if (f.sourceType === "dataset_version") {
    if (!f.sourceDataset) return { error: "Pick the source dataset." };
    source = { type: "dataset_version", dataset_id: f.sourceDataset };
  } else {
    if (!f.artifact.trim()) return { error: "Give the id of the artifact." };
    source = { type: "artifact", artifact_id: f.artifact.trim() };
  }
  const samples = whole(f.samples, 1, MAX_NUM_SAMPLES);
  if (samples === null) return { error: `Pairs must be a whole number from 1 to ${MAX_NUM_SAMPLES}.` };
  if (!f.evolutions.length) return { error: "Pick at least one kind of question." };
  const chunkChars = whole(f.chunkChars, MIN_CHUNK_CHARS, MAX_CHUNK_CHARS);
  if (chunkChars === null) return { error: `Passage size must be a whole number from ${MIN_CHUNK_CHARS} to ${MAX_CHUNK_CHARS}.` };
  const maxChunks = whole(f.maxChunks, 1, MAX_CHUNKS);
  if (maxChunks === null) return { error: `Passages must be a whole number from 1 to ${MAX_CHUNKS}.` };
  const seed = f.seed.trim() ? whole(f.seed, 0, MAX_SEED) : undefined;
  if (seed === null) return { error: `Seed must be a whole number from 0 to ${MAX_SEED}.` };
  if (f.output === "existing" && !f.targetDataset) return { error: "Pick the dataset that gets the pairs." };
  return {
    body: {
      source,
      num_samples: samples,
      evolutions: EVOLUTIONS.filter((e) => f.evolutions.includes(e)),
      chunk_chars: chunkChars,
      max_chunks: maxChunks,
      ...(seed !== undefined ? { seed } : {}),
      ...(f.output === "existing" ? { target_dataset_id: f.targetDataset } : f.outputName.trim() ? { output_name: f.outputName.trim() } : {}),
      generator: { provider: f.generator, ...(f.generator === "ollama" && f.model.trim() ? { name: f.model.trim() } : {}) },
    },
  };
}

const REASONS: Record<string, string> = {
  unsupported: "The passage does not support the answer",
  duplicate: "Repeated question",
  empty: "Empty question or answer",
  too_long: "Question or answer too long",
  unparseable_generation: "The model's pair could not be read",
  unparseable_critique: "The model's critique could not be read",
  provider_error: "The model did not answer",
  not_enough_chunks: "Not enough passages to join",
};
/** A drop reason in words; one the web does not know is shown as the server wrote it. */
export const discardReason = (code: string): string => REASONS[code] ?? code;

export function secondsText(seconds: number | null | undefined): string {
  if (typeof seconds !== "number" || !Number.isFinite(seconds)) return "—";
  return seconds < 60 ? `${Math.round(seconds)} s` : formatDuration(seconds * 1000);
}

/** Time the job has been running (or ran), in seconds; null before it starts. */
export function elapsedSeconds(job: Pick<SyntheticJob, "started_at" | "finished_at">, now: number): number | null {
  if (!job.started_at) return null;
  const end = job.finished_at ? Date.parse(job.finished_at) : now;
  const s = (end - Date.parse(job.started_at)) / 1000;
  return Number.isFinite(s) ? Math.max(0, s) : null;
}

export function sourceText(source: SyntheticSource, datasetName?: string): string {
  if (source.type === "dataset_version") return `Dataset ${datasetName ?? source.dataset_id}, commit ${source.commit_id.slice(0, 8)}`;
  if (source.type === "artifact") return `Artifact ${source.name ?? source.artifact_id}`;
  return `${source.text_count} pasted ${source.text_count === 1 ? "text" : "texts"}, ${source.chars} characters`;
}
