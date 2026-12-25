// In-memory synthetic dataset jobs for MATRIX_MOCK=1 (W2, ciclo 10). Mirrors
// server/src/matrix_server/api/synthetic.py closely enough for the UI; no model runs, so a job made here is
// always labeled simulated.
import { ApiError } from "./api-error";
import { evalGet, evalSend, MOCK_DATASET_ID } from "./mock-evals";
import {
  EVOLUTIONS,
  MAX_NUM_SAMPLES,
  type Evolution,
  type SyntheticDiscard,
  type SyntheticEstimate,
  type SyntheticJob,
  type SyntheticRequest,
  type SyntheticSource,
  type SyntheticSummary,
} from "./synthetic";
import type { Dataset, DatasetDetail } from "./types";

const BASE = "/api/v1/synthetic/jobs";
const RPS = 0.4;
type Store = { jobs: SyntheticJob[]; seq: number };

function bad(detail: string, status = 422): never {
  throw new ApiError(status, JSON.stringify({ detail }));
}
const iso = (ms: number) => new Date(ms).toISOString();

function estimate(samples: number, evolutions: Evolution[], chunks: number): SyntheticEstimate {
  const embeds = evolutions.includes("multi_context") ? Math.ceil(chunks / 32) : 0;
  const expected = 2 * samples + embeds;
  const worst = 4 * samples + embeds;
  return {
    chunks,
    chunks_truncated: false,
    attempts_max: 2 * samples,
    generation_calls_expected: samples,
    critique_calls_expected: samples,
    embedding_calls: embeds,
    calls_expected: expected,
    calls_max: worst,
    assumed_requests_per_second: RPS,
    seconds_expected: expected / RPS,
    seconds_max: worst / RPS,
    max_prompt_tokens: 1525,
    max_output_tokens_per_call: 512,
  };
}

function summary(samples: number, evolutions: Evolution[], discards: SyntheticDiscard[], chunks: number, kept = samples): SyntheticSummary {
  const by: Partial<Record<Evolution, number>> = {};
  evolutions.forEach((e, i) => (by[e] = Math.floor(kept / evolutions.length) + (i < kept % evolutions.length ? 1 : 0)));
  const reasons: Record<string, number> = {};
  for (const d of discards) reasons[d.reason] = (reasons[d.reason] ?? 0) + 1;
  const attempts = kept + discards.length;
  const critique = attempts - discards.filter((d) => d.reason === "duplicate").length;
  const embedding = evolutions.includes("multi_context") ? 1 : 0;
  return {
    requested: samples,
    kept,
    discarded: discards.length,
    attempts,
    kept_by_evolution: by,
    discarded_by_reason: reasons,
    calls: { generation: attempts, critique, embedding },
    calls_total: attempts + critique + embedding,
    provider_errors: 0,
    stopped: null,
    chunks: { count: chunks, truncated: false, duplicates: 1, too_short: 0, source_chars: chunks * 1400 },
  };
}

const DISCARDS: SyntheticDiscard[] = [
  { attempt: 2, evolution: "reasoning", reason: "unsupported", detail: "The passage does not say who approves the refund.", question: "Who approves a refund above the limit?" },
  { attempt: 5, evolution: "simple", reason: "duplicate", detail: "the same question was already kept", question: "How long does a refund take?" },
  { attempt: 7, evolution: "conditional", reason: "unsupported", detail: "The passage covers cards only, not bank slips.", question: "If the customer paid by bank slip, when does the money return?" },
];

function job(over: Partial<SyntheticJob> & Pick<SyntheticJob, "id" | "name" | "status" | "created_at">): SyntheticJob {
  const evolutions = [...EVOLUTIONS];
  return {
    error: null,
    source: { type: "texts", text_count: 1, chars: 16_200 },
    params: { num_samples: 10, evolutions, seed: 1912, chunk_chars: 1500, max_chunks: 100 },
    generator_kind: "llm",
    generator_model: "qwen2.5:7b",
    embedder: null,
    simulated: false,
    target_dataset_id: null,
    output: { dataset_id: null, commit_id: null, name: null },
    estimate: estimate(10, evolutions, 12),
    summary: null,
    created_by: "demo",
    started_at: null,
    finished_at: null,
    discards: [],
    ...over,
  };
}

function seed(): Store {
  const now = Date.now();
  const min = 60_000;
  return {
    seq: 0,
    jobs: [
      job({ id: "syn_running", name: "Gateway runbook", status: "running", created_at: iso(now - 2 * min), started_at: iso(now - 2 * min + 3000) }),
      job({
        id: "syn_refunds",
        name: "Refund policy, 10 pairs",
        status: "done",
        created_at: iso(now - 26 * 60 * min),
        started_at: iso(now - 26 * 60 * min + 2000),
        finished_at: iso(now - 26 * 60 * min + 74_000),
        embedder: "OllamaEmbedder:all-minilm",
        output: { dataset_id: MOCK_DATASET_ID, commit_id: "c0ffee1234567890", name: null },
        summary: summary(10, [...EVOLUTIONS], DISCARDS, 12),
        discards: DISCARDS,
      }),
      job({
        id: "syn_failed",
        name: "Release notes",
        status: "failed",
        created_at: iso(now - 50 * 60 * min),
        started_at: iso(now - 50 * 60 * min + 2000),
        finished_at: iso(now - 50 * 60 * min + 9000),
        error: "the generator failed 3 calls in a row: ollama: connection refused",
      }),
    ],
  };
}

function store(): Store {
  const g = globalThis as unknown as { __matrixSyntheticStore?: Store };
  g.__matrixSyntheticStore ??= seed();
  return g.__matrixSyntheticStore;
}

/** For tests: drop every job and reseed. */
export function resetMockSynthetic() {
  (globalThis as unknown as { __matrixSyntheticStore?: Store }).__matrixSyntheticStore = undefined;
}

/** A job made in the mock waits 1.5 s, runs 4 s and ends, whatever its size. */
function advance(j: SyntheticJob): SyntheticJob {
  if (!j.id.startsWith("syn_new_") || j.status === "done") return j;
  const age = Date.now() - Date.parse(j.created_at);
  if (age < 1500) return j;
  j.status = "running";
  j.started_at = iso(Date.parse(j.created_at) + 1500);
  if (age < 5500) return j;
  const discards = DISCARDS.slice(0, Math.min(2, j.params.num_samples)).map((d) => ({ ...d, evolution: j.params.evolutions[0] }));
  j.status = "done";
  j.finished_at = iso(Date.parse(j.created_at) + 5500);
  j.discards = discards;
  j.summary = summary(j.params.num_samples, j.params.evolutions, discards, j.estimate?.chunks ?? 1);
  let datasetId = j.target_dataset_id;
  if (!datasetId) datasetId = (evalSend("POST", "/api/v1/datasets", { name: j.output.name ?? `synthetic-${j.id}` }) as Dataset).id;
  for (let i = 0; i < j.params.num_samples; i++) {
    evalSend("POST", `/api/v1/datasets/${datasetId}/items`, {
      input: { question: `Simulated question ${i + 1}` },
      expected_output: `Simulated answer ${i + 1}`,
      context: ["Passage of the source text."],
      metadata: { source: "synthetic", synthetic: { evolution: j.params.evolutions[i % j.params.evolutions.length], simulated: true } },
    });
  }
  j.output = { ...j.output, dataset_id: datasetId, commit_id: `mock${j.id}` };
  return j;
}

export function syntheticGet(p: string): unknown {
  if (p === BASE) {
    const items = store().jobs.map(advance).map(({ discards: _discards, ...rest }) => rest);
    return { items };
  }
  const m = /^\/api\/v1\/synthetic\/jobs\/([^/]+)$/.exec(p);
  if (!m) return undefined;
  const found = store().jobs.find((j) => j.id === m[1]);
  return found ? advance(found) : bad("synthetic job not found", 404);
}

function sourceOf(src: SyntheticRequest["source"] | undefined): { source: SyntheticSource; chars: number } {
  if (src?.type === "texts") {
    const chars = src.texts.reduce((n, t) => n + t.length, 0);
    if (!src.texts.some((t) => t.trim())) bad("the source has no text to generate from");
    return { source: { type: "texts", text_count: src.texts.length, chars }, chars };
  }
  if (src?.type === "dataset_version") {
    const d = evalGet(`/api/v1/datasets/${src.dataset_id}`) as DatasetDetail;
    return { source: { type: "dataset_version", dataset_id: d.dataset.id, commit_id: "c0ffee1234567890" }, chars: d.items.length * 800 };
  }
  if (src?.type === "artifact") bad("artifact not found", 404);
  return bad("source is required");
}

export function syntheticSend(method: string, p: string, body: unknown): unknown {
  if (method !== "POST" || p !== BASE) return undefined;
  const b = (body ?? {}) as Partial<SyntheticRequest>;
  const { source, chars } = sourceOf(b.source);
  const samples = b.num_samples ?? 10;
  if (!Number.isInteger(samples) || samples < 1 || samples > MAX_NUM_SAMPLES) bad(`num_samples: 1 to ${MAX_NUM_SAMPLES}`);
  const evolutions = b.evolutions ?? [...EVOLUTIONS];
  if (!evolutions.length) bad("evolutions: at least one");
  const chunkChars = b.chunk_chars ?? 1500;
  const chunks = Math.max(1, Math.min(b.max_chunks ?? 100, Math.ceil(chars / chunkChars)));
  if (evolutions.includes("multi_context") && chunks < 2)
    bad("multi_context needs at least two chunks: give more text, a smaller chunk_chars, or leave multi_context out");
  if (b.output_name && (evalGet("/api/v1/datasets") as { items: Dataset[] }).items.some((d) => d.name === b.output_name))
    bad(`a dataset named '${b.output_name}' already exists; use target_dataset_id to add to it`, 409);
  const s = store();
  const params = { num_samples: samples, evolutions, seed: b.seed ?? 424242, chunk_chars: chunkChars, max_chunks: b.max_chunks ?? 100 };
  const est = estimate(samples, evolutions, chunks);
  const fake = b.generator?.provider === "fake";
  const generator = { provider: fake ? "fake" : "ollama", name: fake ? null : (b.generator?.name ?? "qwen2.5:7b") };
  if (b.dry_run) return { dry_run: true, estimate: est, params, generator, simulated: fake, source };
  if (s.jobs.filter((j) => advance(j).id.startsWith("syn_new_") && j.status !== "done").length >= 2)
    throw new ApiError(429, JSON.stringify({ detail: { code: "synthetic_quota_exceeded", message: "2 synthetic jobs already queued or running", limit: 2 } }), 60);
  s.seq += 1;
  const created = job({
    id: `syn_new_${s.seq}`,
    name: b.name ?? `synthetic ${source.type} (${samples} pairs)`,
    status: "queued",
    created_at: iso(Date.now()),
    source,
    params,
    estimate: est,
    // No model runs in the mock, whatever was asked for.
    simulated: true,
    generator_kind: "fake",
    generator_model: null,
    target_dataset_id: b.target_dataset_id ?? null,
    output: { dataset_id: null, commit_id: null, name: b.output_name ?? null },
  });
  s.jobs.unshift(created);
  return { id: created.id, status: created.status, estimate: est, params, generator, simulated: true };
}
