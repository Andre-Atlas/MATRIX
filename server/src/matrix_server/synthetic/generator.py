"""Synthetic question/answer generation over chunks of source text (D1 of ciclo 10, AND-120).

The flow, for one job:

1. `chunk_texts` splits the source texts into chunks of at most `chunk_chars` characters (paragraphs packed
   together, long paragraphs cut at sentence ends), drops duplicates and stops at `max_chunks`.
2. `plan_attempts` decides, from the seed alone, which evolution and which anchor chunk each attempt uses.
   Evolutions take turns, so each requested one gets its share; anchors go through the chunks in a shuffled
   order before any repeats.
3. `multi_context` attempts join the anchor with its most similar chunks by embedding (`all-minilm` on the local
   Ollama; the offline hashing embedder for the fake generator). The embeddings are computed once per job.
4. The synthesizer writes a question and a reference answer for the context of each attempt (one call), simple
   checks drop empty, oversized and repeated questions without a call, and a critique (one call) drops the pairs
   whose answer the context does not support. Every drop is recorded with its reason.
5. Attempts stop when `num_samples` pairs were kept or the attempt cap (`2 * num_samples`) is reached.

Two synthesizers: `LLMSynthesizer` asks a local model for strict JSON (`qwen2.5:7b` on Ollama by default) and
`FakeSynthesizer` is deterministic, offline and labeled simulated: it exists for tests and demos only. The same
seed, source and generator give the same pairs: the plan comes from the seed, the fake is a pure function, and
the local model is called with `temperature 0` and a seed derived from the job seed and the attempt.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from matrix_server.evals.providers import ProviderError

EVOLUTIONS: tuple[str, ...] = ("simple", "reasoning", "multi_context", "conditional")

DEFAULT_NUM_SAMPLES = 10
MAX_NUM_SAMPLES = 200
DEFAULT_CHUNK_CHARS = 1500
MIN_CHUNK_CHARS = 200
MAX_CHUNK_CHARS = 4000
DEFAULT_MAX_CHUNKS = 100
MAX_CHUNKS = 500
# A chunk shorter than this carries too little to ask about (a heading, a stray line).
SHORT_CHUNK_CHARS = 40
# Chunks a `multi_context` attempt adds to its anchor (the two most similar ones).
MULTI_CONTEXT_NEIGHBORS = 2
EMBED_BATCH = 32
# Tokens the local model may write per call: a question with its answer, and a verdict with its reason.
GENERATION_MAX_TOKENS = 512
CRITIQUE_MAX_TOKENS = 256
MAX_QUESTION_CHARS = 1000
MAX_ANSWER_CHARS = 2000
# The measured speed of `qwen2.5:7b` on the MacBook Pro M5 Pro (ciclo 8): about 0.4 requests per second.
ASSUMED_REQUESTS_PER_SECOND = 0.4
# Characters per token for the rough prompt-size estimate (English and Portuguese prose).
CHARS_PER_TOKEN = 4
# After this many provider errors in a row the generator is taken as down: the job stops instead of hammering it.
MAX_CONSECUTIVE_PROVIDER_ERRORS = 3
_DETAIL_CHARS = 300

_WS = re.compile(r"[ \t\r\f\v]+")
_PARAGRAPH_BREAK = re.compile(r"\n\s*\n")
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")
_WORD = re.compile(r"\w+", re.UNICODE)


class SyntheticStopped(Exception):
    """The run was told to stop (the worker lost its lease); nothing it produced is kept."""


class GeneratorDown(Exception):
    """The generator failed `MAX_CONSECUTIVE_PROVIDER_ERRORS` calls in a row; the message is safe to show."""


# --------------------------------------------------------------------------- chunks


@dataclass(frozen=True)
class Chunk:
    index: int
    text: str
    source: str  # where the text came from: `text:3`, `item:<item_key>`, `artifact:<id>`
    hash: str  # first 16 hex digits of the text's sha256

    def ref(self) -> dict[str, Any]:
        return {"index": self.index, "source": self.source, "hash": self.hash}


@dataclass
class Chunking:
    chunks: list[Chunk]
    truncated: bool  # `max_chunks` cut the source
    source_chars: int
    duplicates: int
    too_short: int


def _text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _normalize(text: str) -> str:
    lines = [_WS.sub(" ", line).strip() for line in str(text or "").replace("\x00", "").split("\n")]
    return "\n".join(lines).strip()


def _split_long(paragraph: str, limit: int) -> list[str]:
    """A paragraph longer than `limit`, cut at sentence ends; a sentence still longer is cut at `limit`."""
    pieces: list[str] = []
    current = ""
    for sentence in _SENTENCE_END.split(paragraph):
        while len(sentence) > limit:
            if current:
                pieces.append(current)
                current = ""
            cut = sentence.rfind(" ", 0, limit)
            cut = cut if cut > limit // 2 else limit
            pieces.append(sentence[:cut].strip())
            sentence = sentence[cut:].strip()
        if not sentence:
            continue
        if current and len(current) + 1 + len(sentence) > limit:
            pieces.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        pieces.append(current)
    return pieces


def chunk_texts(texts: Sequence[tuple[str, str]], *, chunk_chars: int = DEFAULT_CHUNK_CHARS,
                max_chunks: int = DEFAULT_MAX_CHUNKS) -> Chunking:
    """Chunks of `(source, text)` pairs, in order. Paragraphs of one text are packed together up to
    `chunk_chars`; chunks never span two texts. Identical chunks are kept once and very short ones dropped."""
    chunks: list[Chunk] = []
    seen: set[str] = set()
    duplicates = too_short = source_chars = 0
    truncated = False
    for source, raw in texts:
        text = _normalize(raw)
        source_chars += len(text)
        if not text:
            continue
        paragraphs: list[str] = []
        for para in _PARAGRAPH_BREAK.split(text):
            para = " ".join(para.split())
            if para:
                paragraphs.extend(_split_long(para, chunk_chars) if len(para) > chunk_chars else [para])
        packed: list[str] = []
        current = ""
        for para in paragraphs:
            if current and len(current) + 2 + len(para) > chunk_chars:
                packed.append(current)
                current = para
            else:
                current = f"{current}\n\n{para}" if current else para
        if current:
            packed.append(current)
        for piece in packed:
            if len(piece) < SHORT_CHUNK_CHARS:
                too_short += 1
                continue
            digest = _text_hash(piece)
            if digest in seen:
                duplicates += 1
                continue
            if len(chunks) >= max_chunks:
                truncated = True
                break
            seen.add(digest)
            chunks.append(Chunk(index=len(chunks), text=piece, source=source, hash=digest))
        if truncated:
            break
    return Chunking(chunks=chunks, truncated=truncated, source_chars=source_chars, duplicates=duplicates,
                    too_short=too_short)


# --------------------------------------------------------------------------- plan and estimate


def attempt_cap(num_samples: int) -> int:
    """Attempts one job may make: twice the samples asked for, so dropped pairs can be replaced."""
    return 2 * num_samples


def embed_calls(chunk_count: int, evolutions: Sequence[str]) -> int:
    return math.ceil(chunk_count / EMBED_BATCH) if "multi_context" in evolutions and chunk_count else 0


def estimate(*, num_samples: int, evolutions: Sequence[str], chunk_count: int, chunk_chars: int,
             max_chunk_chars: int | None = None) -> dict[str, Any]:
    """Calls the job will make before it starts: two per kept pair when nothing is dropped (`expected`), at most
    two per attempt (`max`), plus the embedding batches for `multi_context`. Seconds assume the measured local
    speed (`ASSUMED_REQUESTS_PER_SECOND`)."""
    embeds = embed_calls(chunk_count, evolutions)
    expected = 2 * num_samples + embeds
    worst = 2 * attempt_cap(num_samples) + embeds
    longest = max_chunk_chars if max_chunk_chars is not None else chunk_chars
    context_chars = longest * (1 + MULTI_CONTEXT_NEIGHBORS if "multi_context" in evolutions else 1)
    return {
        "chunks": chunk_count,
        "attempts_max": attempt_cap(num_samples),
        "generation_calls_expected": num_samples,
        "critique_calls_expected": num_samples,
        "embedding_calls": embeds,
        "calls_expected": expected,
        "calls_max": worst,
        "assumed_requests_per_second": ASSUMED_REQUESTS_PER_SECOND,
        "seconds_expected": round(expected / ASSUMED_REQUESTS_PER_SECOND, 1),
        "seconds_max": round(worst / ASSUMED_REQUESTS_PER_SECOND, 1),
        "max_prompt_tokens": math.ceil(context_chars / CHARS_PER_TOKEN) + 400,
        "max_output_tokens_per_call": GENERATION_MAX_TOKENS,
    }


@dataclass(frozen=True)
class Attempt:
    number: int
    evolution: str
    anchor: int  # chunk index
    call_seed: int


def plan_attempts(seed: int, evolutions: Sequence[str], chunk_count: int, count: int) -> list[Attempt]:
    """`count` attempts decided by `seed` alone: evolutions in turns (their order shuffled once), anchors through
    a shuffled order of the chunks, reshuffled each time it runs out."""
    if chunk_count < 1 or not evolutions:
        return []
    rng = random.Random(seed)
    order = list(dict.fromkeys(evolutions))
    rng.shuffle(order)
    anchors: list[int] = []
    out: list[Attempt] = []
    for n in range(count):
        if not anchors:
            anchors = list(range(chunk_count))
            rng.shuffle(anchors)
        out.append(Attempt(number=n, evolution=order[n % len(order)], anchor=anchors.pop(),
                           call_seed=rng.randrange(1, 2**31 - 1)))
    return out


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na > 0 and nb > 0 else 0.0


def neighbors(vectors: Sequence[Sequence[float]], anchor: int, k: int = MULTI_CONTEXT_NEIGHBORS) -> list[int]:
    """The `k` chunks most similar to `anchor` by cosine, the earlier chunk first on a tie."""
    scored = [(-_cosine(vectors[anchor], vec), i) for i, vec in enumerate(vectors) if i != anchor]
    scored.sort()
    return [i for _, i in scored[:k]]


# --------------------------------------------------------------------------- synthesizers


@dataclass
class Pair:
    question: str
    answer: str


@dataclass
class Verdict:
    supported: bool
    reason: str


class UnparseableOutput(Exception):
    """The model's answer was not the JSON asked for."""


class Synthesizer(Protocol):
    kind: str  # `llm` or `fake`
    model: str | None
    simulated: bool

    def generate(self, evolution: str, contexts: list[str], call_seed: int) -> Pair: ...

    def critique(self, question: str, answer: str, contexts: list[str], call_seed: int) -> Verdict: ...


_EVOLUTION_INSTRUCTIONS = {
    "simple": "Write one direct factual question that the context answers explicitly.",
    "reasoning": ("Write one question that needs a short chain of reasoning over the context (why, how, what "
                  "follows from it), not a fact copied from a single sentence."),
    "multi_context": ("The context has several passages. Write one question that can only be answered by "
                      "combining information from at least two of the passages."),
    "conditional": ("Write one question with a condition (for example 'If ..., what ...?' or 'When ..., which "
                    "...?') whose answer depends on that condition and is given by the context."),
}

GENERATION_SYSTEM = (
    "You create evaluation data for retrieval-augmented systems. You only use the context you are given. "
    "Answer with a single JSON object and nothing else."
)
CRITIQUE_SYSTEM = (
    "You check evaluation data. A pair is supported only when every claim of the answer follows from the "
    "context and the answer actually answers the question. Answer with a single JSON object and nothing else."
)


def _contexts_block(contexts: list[str]) -> str:
    return "\n\n".join(f"[Passage {i + 1}]\n{text}" for i, text in enumerate(contexts))


def generation_messages(evolution: str, contexts: list[str]) -> list[dict[str, str]]:
    user = (
        f"Context:\n{_contexts_block(contexts)}\n\n"
        f"Task: {_EVOLUTION_INSTRUCTIONS[evolution]} Then write the reference answer, using only the context. "
        "Write both in the same language as the context.\n"
        'Reply as JSON: {"question": "...", "answer": "..."}'
    )
    return [{"role": "system", "content": GENERATION_SYSTEM}, {"role": "user", "content": user}]


def critique_messages(question: str, answer: str, contexts: list[str]) -> list[dict[str, str]]:
    user = (
        f"Context:\n{_contexts_block(contexts)}\n\nQuestion: {question}\nAnswer: {answer}\n\n"
        "Is every claim of the answer supported by the context, and does it answer the question?\n"
        'Reply as JSON: {"supported": true or false, "reason": "one short sentence"}'
    )
    return [{"role": "system", "content": CRITIQUE_SYSTEM}, {"role": "user", "content": user}]


def _json_object(text: str) -> dict[str, Any]:
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        raw = raw[raw.find("{"):] if "{" in raw else raw
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        raise UnparseableOutput("no JSON object in the answer")
    try:
        data = json.loads(raw[start:end + 1])
    except ValueError:
        raise UnparseableOutput("invalid JSON in the answer") from None
    if not isinstance(data, dict):
        raise UnparseableOutput("the answer is not a JSON object")
    return data


def _text_field(data: dict[str, Any], name: str) -> str:
    value = data.get(name)
    if isinstance(value, (list, tuple)):
        value = " ".join(str(v) for v in value)
    return " ".join(str(value).split()) if isinstance(value, (str, int, float, list, tuple)) else ""


class LLMSynthesizer:
    """Questions, answers and critiques from a local model (`OllamaProvider`), as strict JSON."""

    kind = "llm"
    simulated = False

    def __init__(self, provider: Any, model: str) -> None:
        self.provider = provider
        self.model = model
        self.served_models: set[str] = set()

    def _call(self, messages: list[dict[str, str]], call_seed: int, max_tokens: int) -> dict[str, Any]:
        completion = self.provider.complete(
            messages, self.model,
            {"format": "json", "temperature": 0, "seed": call_seed, "max_tokens": max_tokens},
        )
        if completion.model:
            self.served_models.add(str(completion.model))
        return _json_object(completion.text)

    def generate(self, evolution: str, contexts: list[str], call_seed: int) -> Pair:
        data = self._call(generation_messages(evolution, contexts), call_seed, GENERATION_MAX_TOKENS)
        return Pair(question=_text_field(data, "question"), answer=_text_field(data, "answer"))

    def critique(self, question: str, answer: str, contexts: list[str], call_seed: int) -> Verdict:
        data = self._call(critique_messages(question, answer, contexts), call_seed, CRITIQUE_MAX_TOKENS)
        supported = data.get("supported")
        if isinstance(supported, str) and supported.strip().lower() in ("true", "yes", "false", "no"):
            supported = supported.strip().lower() in ("true", "yes")
        if not isinstance(supported, bool):
            raise UnparseableOutput("the critique has no boolean 'supported'")
        return Verdict(supported=supported, reason=_text_field(data, "reason")[:_DETAIL_CHARS])


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_END.split(" ".join(text.split())) if len(s.strip()) >= 12]


def _content_words(text: str) -> list[str]:
    return [w for w in _WORD.findall(text.lower()) if len(w) >= 3]


def _hash_int(*parts: Any) -> int:
    joined = "\x1f".join(str(p) for p in parts)
    return int.from_bytes(hashlib.sha256(joined.encode("utf-8")).digest()[:8], "big")


# The fake generator's made-up answer: nothing in any context supports it, so the critique must drop it.
FAKE_UNSUPPORTED_ANSWER = "The passage says the moon is made of green cheese and was sold in 1850."


class FakeSynthesizer:
    """Deterministic offline synthesizer, labeled simulated: for tests and demos, never for real data.

    Questions are templates around a key phrase of one sentence per passage; the answer is that sentence. About one
    attempt in four gets a made-up answer (`FAKE_UNSUPPORTED_ANSWER`) so the critique has something to drop. The
    critique keeps a pair when at least 60% of its answer's content words appear in the context."""

    kind = "fake"
    model: str | None = None
    simulated = True

    def generate(self, evolution: str, contexts: list[str], call_seed: int) -> Pair:
        picked: list[str] = []
        for i, text in enumerate(contexts):
            sentences = _sentences(text) or [" ".join(text.split())]
            picked.append(sentences[_hash_int(call_seed, evolution, i) % len(sentences)])
        phrases = [" ".join(s.split()[:4]).rstrip(".,;:!?") for s in picked]
        if evolution == "multi_context" and len(picked) >= 2:
            question = f'How do "{phrases[0]}" and "{phrases[1]}" relate across the passages?'
            answer = f"{picked[0]} {picked[1]}"
        elif evolution == "reasoning":
            question = f'Why does the text say "{phrases[0]}", and what follows from it?'
            answer = picked[0]
        elif evolution == "conditional":
            question = f'If the passage holds, what is true about "{phrases[0]}"?'
            answer = picked[0]
        else:
            question = f'What does the text say about "{phrases[0]}"?'
            answer = picked[0]
        if _hash_int(call_seed, "unsupported") % 4 == 0:
            answer = FAKE_UNSUPPORTED_ANSWER
        return Pair(question=question, answer=answer)

    def critique(self, question: str, answer: str, contexts: list[str], call_seed: int) -> Verdict:
        words = _content_words(answer)
        known = set(_content_words(" ".join(contexts)))
        if not words:
            return Verdict(supported=False, reason="the answer has no content words")
        share = sum(w in known for w in words) / len(words)
        if share >= 0.6:
            return Verdict(supported=True, reason=f"{share:.0%} of the answer's words are in the context")
        return Verdict(supported=False, reason=f"only {share:.0%} of the answer's words are in the context")


# --------------------------------------------------------------------------- the run


@dataclass
class Sample:
    item_key: str
    question: str
    answer: str
    contexts: list[str]
    evolution: str
    source_chunks: list[dict[str, Any]]
    attempt: int


@dataclass
class RunResult:
    samples: list[Sample] = field(default_factory=list)
    discards: list[dict[str, Any]] = field(default_factory=list)
    calls: dict[str, int] = field(default_factory=lambda: {"generation": 0, "critique": 0, "embedding": 0})
    attempts: int = 0
    provider_errors: int = 0
    stopped: str | None = None  # `deadline` when the time limit ended the run early

    def summary(self, evolutions: Sequence[str], num_samples: int) -> dict[str, Any]:
        kept = {e: sum(s.evolution == e for s in self.samples) for e in evolutions}
        dropped: dict[str, int] = {}
        for d in self.discards:
            dropped[d["reason"]] = dropped.get(d["reason"], 0) + 1
        return {
            "requested": num_samples,
            "kept": len(self.samples),
            "discarded": len(self.discards),
            "attempts": self.attempts,
            "kept_by_evolution": kept,
            "discarded_by_reason": dict(sorted(dropped.items())),
            "calls": dict(self.calls),
            "calls_total": sum(self.calls.values()),
            "provider_errors": self.provider_errors,
            "stopped": self.stopped,
        }


def _normalized_question(question: str) -> str:
    return " ".join(_WORD.findall(question.lower()))


def item_key(evolution: str, question: str, chunk_hashes: Sequence[str]) -> str:
    """Content-derived key: the same pair from the same chunks has the same key in every run."""
    digest = hashlib.sha256("\x1f".join([evolution, question, *chunk_hashes]).encode("utf-8")).hexdigest()
    return f"synthetic-{digest[:20]}"


def run(
    chunks: list[Chunk],
    *,
    synthesizer: Synthesizer,
    num_samples: int,
    evolutions: Sequence[str],
    seed: int,
    embed: Callable[[list[str]], list[list[float]]] | None = None,
    stop: Callable[[], bool] = lambda: False,
    deadline: float | None = None,
    clock: Callable[[], float] = time.monotonic,
    into: RunResult | None = None,
) -> RunResult:
    """Generate up to `num_samples` critiqued pairs from `chunks` (see the module docstring).

    `stop()` true raises `SyntheticStopped` before the next call. Past `deadline` (a `clock()` value) the run ends
    with what it has (`stopped = "deadline"`). `ProviderError` on a call drops that attempt; after
    `MAX_CONSECUTIVE_PROVIDER_ERRORS` in a row `GeneratorDown` is raised. `embed` is needed for `multi_context`.
    `into` collects the results, so a caller still has the calls and drops made before an exception."""
    result = into if into is not None else RunResult()
    vectors: list[list[float]] | None = None
    if "multi_context" in evolutions and len(chunks) > 1:
        if embed is None:
            raise ValueError("multi_context needs an embedder")
        vectors = []
        for start in range(0, len(chunks), EMBED_BATCH):
            if stop():
                raise SyntheticStopped
            batch = embed([c.text for c in chunks[start:start + EMBED_BATCH]])
            result.calls["embedding"] += 1
            if len(batch) != len(chunks[start:start + EMBED_BATCH]):
                raise ProviderError(None, "embedding", "embedding count mismatch")
            vectors.extend(batch)
    seen_questions: set[str] = set()
    consecutive_errors = 0

    def discard(attempt: Attempt, refs: list[dict[str, Any]], reason: str, detail: str = "",
                question: str = "") -> None:
        result.discards.append({
            "attempt": attempt.number,
            "evolution": attempt.evolution,
            "source_chunks": refs,
            "reason": reason,
            "detail": detail[:_DETAIL_CHARS],
            "question": question[:_DETAIL_CHARS],
        })

    def provider_failed(attempt: Attempt, refs: list[dict[str, Any]], step: str, exc: ProviderError) -> None:
        nonlocal consecutive_errors
        consecutive_errors += 1
        result.provider_errors += 1
        discard(attempt, refs, "provider_error", f"{step}: {exc}")
        if consecutive_errors >= MAX_CONSECUTIVE_PROVIDER_ERRORS:
            raise GeneratorDown(f"the generator failed {consecutive_errors} calls in a row: {str(exc)[:200]}")

    for attempt in plan_attempts(seed, evolutions, len(chunks), attempt_cap(num_samples)):
        if len(result.samples) >= num_samples:
            break
        if deadline is not None and clock() >= deadline:
            result.stopped = "deadline"
            break
        if stop():
            raise SyntheticStopped
        result.attempts += 1
        used = [attempt.anchor]
        if attempt.evolution == "multi_context":
            if vectors is None:
                discard(attempt, [chunks[attempt.anchor].ref()], "not_enough_chunks",
                        "multi_context needs at least two chunks")
                continue
            used += neighbors(vectors, attempt.anchor)
        picked = [chunks[i] for i in used]
        refs = [c.ref() for c in picked]
        contexts = [c.text for c in picked]
        try:
            result.calls["generation"] += 1
            pair = synthesizer.generate(attempt.evolution, contexts, attempt.call_seed)
        except UnparseableOutput as exc:
            consecutive_errors = 0
            discard(attempt, refs, "unparseable_generation", str(exc))
            continue
        except ProviderError as exc:
            provider_failed(attempt, refs, "generation", exc)
            continue
        consecutive_errors = 0
        question, answer = pair.question.strip(), pair.answer.strip()
        if not question or not answer:
            discard(attempt, refs, "empty", "the question or the answer is empty", question)
            continue
        if len(question) > MAX_QUESTION_CHARS or len(answer) > MAX_ANSWER_CHARS:
            discard(attempt, refs, "too_long", f"question {len(question)} chars, answer {len(answer)} chars",
                    question)
            continue
        normalized = _normalized_question(question)
        if normalized in seen_questions:
            discard(attempt, refs, "duplicate", "the same question was already kept", question)
            continue
        if stop():
            raise SyntheticStopped
        try:
            result.calls["critique"] += 1
            verdict = synthesizer.critique(question, answer, contexts, attempt.call_seed)
        except UnparseableOutput as exc:
            consecutive_errors = 0
            discard(attempt, refs, "unparseable_critique", str(exc), question)
            continue
        except ProviderError as exc:
            provider_failed(attempt, refs, "critique", exc)
            continue
        consecutive_errors = 0
        if not verdict.supported:
            discard(attempt, refs, "unsupported", verdict.reason, question)
            continue
        seen_questions.add(normalized)
        result.samples.append(Sample(
            item_key=item_key(attempt.evolution, question, [c.hash for c in picked]),
            question=question,
            answer=answer,
            contexts=contexts,
            evolution=attempt.evolution,
            source_chunks=refs,
            attempt=attempt.number,
        ))
    return result
