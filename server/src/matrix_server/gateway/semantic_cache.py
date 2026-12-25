"""Semantic prompt cache of the gateway (G2, ciclo 11, AND-138): a paraphrase hits, a near-copy with another
meaning does not.

Off unless a virtual key says `cache_mode: semantic` (`gateway.cache.CACHE_MODES`). The cache of every key
stays what it was (exact, plus the whitespace-normalized match, `gateway.cache`); this module adds an index of
embeddings beside it. The answers themselves live in `GatewayCache` (TTL, LRU, byte caps and counters stay in
one place); the index only says which stored answer a new prompt is close enough to.

What counts as a hit, all of it:

1. **Same context.** Entries are only compared with the ones of the same project, the same model key, the same
   system message and history before the last user message, the same answer-changing parameters and the same
   rounded temperature (`context_key`). Nothing crosses projects, models or keys with other allowed models (the
   `accept` filter of the cache still applies).
2. **Eligible request.** Low temperature (`MAX_TEMPERATURE`), no tools or functions, one choice, the last
   message a plain user text of a sensible size. Streaming never reaches the cache.
3. **Close enough.** Cosine similarity of the embedding of the last user message (the local `all-minilm` of
   Ollama) at or above the threshold. The threshold is measured, not guessed: `docs/semantic-cache.md`.
4. **No guard trips.** Past the threshold, a different number or date (or the same ones in another order), a
   different code, id, e-mail or URL, a different symbol (`+`, `<`, `%`, `$`, an emoji), a different count of
   negations ("not", "não", "never", "sem"...), the same words in another order, or a word that only differs by
   its accents is never a hit (`guards_agree`).

The embedding never holds the answer: it runs off the event loop under `TIMEOUT_SECONDS`, and any failure or
slowness is a counted cache error that falls through to the normal call. After `FAILURES_BEFORE_PAUSE`
consecutive failures the semantic lookup pauses for `PAUSE_SECONDS`, so a Ollama that is down costs one
timeout, not one per request.

The index is in memory per process, like the cache it points to.
"""

from __future__ import annotations

import array
import asyncio
import concurrent.futures
import hashlib
import json
import logging
import math
import re
import threading
import time
import unicodedata
from collections import Counter, OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, NamedTuple

from matrix_server.gateway.cache import _KEY_IGNORED_PARAMS, _canonical_params, _canonicalize_messages

log = logging.getLogger("matrix.gateway.semantic_cache")

# Own, small pool: a slow embedding keeps its thread until it ends, so it must not sit in the event loop's default
# executor (which the loop waits for on shutdown) nor pile up without bound.
_EMBED_POOL = concurrent.futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix="semantic-embed")

Embedder = Callable[[str, "str | None"], list[float]]  # (text, project_id)

DEFAULT_THRESHOLD = 0.92
MAX_TEMPERATURE = 0.3
# The local embedding model reads only its first 256 tokens and ignores the rest without saying so: two long prompts
# that differ at the end would look identical (cosine 1.0). Past this size a prompt is not eligible.
MAX_TEXT_CHARS = 250
MIN_TEXT_CHARS = 3
TIMEOUT_SECONDS = 2.0
FAILURES_BEFORE_PAUSE = 3
PAUSE_SECONDS = 30.0
MAX_ITEMS_PER_CONTEXT = 32
MAX_CONTEXTS = 1_000  # 32k vectors of 384 floats in `array('f')`: about 50 MB
MAX_CONTEXTS_PER_PROJECT = 100

# Request fields that make an answer depend on more than the prompt: no semantic match for them.
_BLOCKING_PARAMS = frozenset({"tools", "tool_choice", "functions", "function_call", "response_format"})

_NUMBER_RE = re.compile(r"\d+(?:[.,:/\-]\d+)*")
_TOKEN_RE = re.compile(r"[\w@./:#\-+]+", re.UNICODE)
_URL_RE = re.compile(r"\S*(?:://|\w\?\w)\S*")  # with its query: `?file=a` and `?file=b` are two pages
_WORD_RE = re.compile(r"[^\W\d_]+", re.UNICODE)
_MINUS_RE = re.compile(r"[-\u2010-\u2015\u2212](?=\s?\d)")  # a minus or a dash right before a number
# Punctuation that carries meaning like a symbol does. The quoting marks are category S too, but say nothing.
_SYMBOL_PUNCTUATION = frozenset("%*/#&\\")
_NOT_SYMBOLS = frozenset("`\u00b4\u00a8")
_NEGATIONS = frozenset(
    {
        "not", "no", "never", "none", "nobody", "nothing", "neither", "nor", "without", "cannot", "dont", "doesnt",
        "didnt", "isnt", "arent", "wasnt", "werent", "wont", "wouldnt", "shouldnt", "cant", "couldnt", "hasnt",
        "havent", "hadnt", "nowhere", "aint", "mustnt", "neednt", "shant", "mightnt",
        "não", "nao", "nunca", "nenhum", "nenhuma", "ninguém", "ninguem", "nada", "sem", "jamais", "nem", "tampouco",
    }
)


def _fold(text: str) -> str:
    return text.lower().replace("’", "'").replace("'", "")


class Guard(NamedTuple):
    """What the embedding does not see, or sees too weakly to tell two prompts apart."""

    numbers: tuple[str, ...]  # numbers and dates, in the order they appear: "10 to 5" is not "5 to 10"
    codes: frozenset[str]  # tokens with letters and digits, e-mails, URLs, `#ids`
    negations: tuple[tuple[str, int], ...]
    symbols: tuple[str, ...]  # operators, currency, emoji, in order; the local model reads most as "unknown"
    words: tuple[str, ...]


def _strip_accents(word: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", word) if not unicodedata.combining(c))


def _symbols(text: str) -> tuple[str, ...]:
    minus = {m.start() for m in _MINUS_RE.finditer(text)}
    return tuple(
        "-" if i in minus else c
        for i, c in enumerate(text)
        if i in minus
        or c in _SYMBOL_PUNCTUATION
        or (unicodedata.category(c).startswith("S") and c not in _NOT_SYMBOLS)
    )


def guard_signature(text: str) -> Guard:
    """What two prompts are compared by besides closeness (`guards_agree`)."""
    text = unicodedata.normalize("NFC", text)
    urls = _URL_RE.findall(text)
    codes = {
        tok.lower().strip(".,;:!?)")
        for tok in _TOKEN_RE.findall(text)
        if (any(c.isdigit() for c in tok) and any(c.isalpha() for c in tok))
        or "@" in tok
        or tok.startswith("#")
    }
    words = tuple(_WORD_RE.findall(_fold(text)))
    return Guard(
        numbers=tuple(_NUMBER_RE.findall(text)),
        codes=frozenset(codes | {u.rstrip(".,;:!?)") for u in urls}),  # a path is case-sensitive
        negations=tuple(sorted(Counter(w for w in words if w in _NEGATIONS).items())),
        symbols=_symbols(text),
        words=words,
    )


def guards_agree(a: Guard, b: Guard) -> bool:
    """Whether nothing the embedding misses tells the two prompts apart. Errs on the side of a cache miss."""
    if a[:4] != b[:4]:
        return False
    if a.words == b.words:
        return True
    if sorted(a.words) == sorted(b.words):
        return False  # the same words in another order: "Celsius to Fahrenheit" and back
    # The local model drops accents: "avô" and "avó", "pôde" and "pode" are one word to it. One-letter words are
    # left out ("e" and "é", "a" and "à"): both appear in half of the prompts and would block nearly all of them.
    ours, theirs = ({w for w in g.words if len(w) > 1} for g in (a, b))
    return not (
        {_strip_accents(w) for w in ours - theirs} & {_strip_accents(w) for w in theirs}
        or {_strip_accents(w) for w in theirs - ours} & {_strip_accents(w) for w in ours}
    )


def _last_user_text(messages: list[Any]) -> str | None:
    canonical = _canonicalize_messages(messages)
    if not canonical or canonical[-1]["role"] != "user":
        return None
    last = canonical[-1]
    if set(last) - {"role", "content"}:
        return None  # a name or another field on the message: not a plain prompt
    content = last["content"]
    if not isinstance(content, str):
        return None
    text = re.sub(r"\s+", " ", content).strip()
    return text if MIN_TEXT_CHARS <= len(text) <= MAX_TEXT_CHARS else None


def eligible_text(messages: list[Any], temperature: float, params: dict[str, Any] | None) -> str | None:
    """The text to embed when this request may use the semantic cache, else None."""
    try:
        if float(temperature) > MAX_TEMPERATURE:
            return None
    except (TypeError, ValueError):
        return None
    given = {k for k, v in (params or {}).items() if v is not None}
    if given & _BLOCKING_PARAMS:
        return None
    n = (params or {}).get("n")
    if n is not None and n != 1:
        return None
    return _last_user_text(messages)


def context_key(
    project_id: str,
    model: str,
    messages: list[Any],
    temperature: float,
    params: dict[str, Any] | None,
    scope: str = "",
) -> str:
    """Hash of everything that must be identical besides the last user message. `scope` is the virtual key (and the
    end user): closeness is a weaker secret than knowing the exact prompt, so an answer is shared only by callers
    that already share a key, never across the keys of one project."""
    canonical = _canonicalize_messages(messages)[:-1]
    payload = {
        "project_id": project_id,
        "scope": scope,
        "model": model.strip().lower(),
        "history": canonical,
        "temperature": round(float(temperature), 1),
        "params": {k: v for k, v in _canonical_params(params).items() if k not in _KEY_IGNORED_PARAMS},
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _unit(vector: list[float]) -> array.array[float] | None:
    try:
        norm = math.sqrt(math.sumprod(vector, vector))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(norm) or norm <= 0:
        return None
    return array.array("f", (float(x) / norm for x in vector))


def cosine(a: Any, b: Any) -> float:
    return math.sumprod(a, b) if len(a) == len(b) else -1.0


@dataclass
class SemanticMatch:
    key: str
    similarity: float


@dataclass
class _Item:
    key: str  # the exact key of the answer in `GatewayCache`
    vector: Any  # array('f')
    guard: Guard


@dataclass
class SemanticStats:
    hits: int = 0
    misses: int = 0
    errors: int = 0
    guard_blocks: int = 0  # close enough, refused by a guard (`guards_agree`)
    skipped: int = 0  # not eligible, or paused


@dataclass
class SemanticCache:
    embedder: Embedder
    threshold: float = DEFAULT_THRESHOLD
    timeout_seconds: float = TIMEOUT_SECONDS
    stats: SemanticStats = field(default_factory=SemanticStats)
    _contexts: OrderedDict[tuple[str, str], list[_Item]] = field(default_factory=OrderedDict)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _failures: int = 0
    _paused_until: float = 0.0

    # --- embedding (never holds the answer) -------------------------------------------------------------

    def paused(self) -> bool:
        return time.monotonic() < self._paused_until

    async def embed(self, text: str, project_id: str | None = None) -> Any:
        """The unit embedding of `text`, or None on any failure or timeout (a counted cache error)."""
        if self.paused():
            self.stats.skipped += 1
            return None
        try:
            raw = await asyncio.wait_for(
                asyncio.get_running_loop().run_in_executor(_EMBED_POOL, self.embedder, text, project_id),
                timeout=self.timeout_seconds,
            )
            vector = _unit(list(raw))
            if vector is None:
                raise ValueError("empty or non-finite embedding")
        except BaseException as exc:
            if isinstance(exc, asyncio.CancelledError):
                raise
            self.stats.errors += 1
            self._failures += 1
            if self._failures >= FAILURES_BEFORE_PAUSE:
                self._paused_until = time.monotonic() + PAUSE_SECONDS
                self._failures = 0
                log.warning("semantic cache paused for %.0fs after repeated embedding failures", PAUSE_SECONDS)
            log.info("semantic cache embedding failed: %s", type(exc).__name__)
            return None
        self._failures = 0
        return vector

    # --- index ------------------------------------------------------------------------------------------

    def find(
        self, project_id: str, ctx: str, vector: Any, text: str,
        usable: Callable[[str], bool] | None = None,
    ) -> SemanticMatch | None:
        """The most similar stored answer of this context at or above the threshold whose guards agree.
        `usable(key)` lets the caller skip an answer it may not receive (gone, expired, model filter)."""
        guard = guard_signature(text)
        best: SemanticMatch | None = None
        blocked = False
        with self._lock:
            items = list(self._contexts.get((project_id, ctx), ()))
        for item in items:
            sim = cosine(vector, item.vector)
            if sim < self.threshold or (best is not None and sim <= best.similarity):
                continue
            if not guards_agree(item.guard, guard):
                blocked = True
                continue
            if usable is not None and not usable(item.key):
                continue
            best = SemanticMatch(key=item.key, similarity=round(sim, 4))
        if best is None:
            self.stats.misses += 1
            if blocked:
                self.stats.guard_blocks += 1
        else:
            self.stats.hits += 1
        return best

    def add(self, project_id: str, ctx: str, vector: Any, text: str, key: str) -> None:
        with self._lock:
            ident = (project_id, ctx)
            items = self._contexts.setdefault(ident, [])
            self._contexts.move_to_end(ident)
            items[:] = [i for i in items if i.key != key]
            items.append(_Item(key=key, vector=vector, guard=guard_signature(text)))
            del items[:-MAX_ITEMS_PER_CONTEXT]
            mine = [k for k in self._contexts if k[0] == project_id]
            for k in mine[: max(0, len(mine) - MAX_CONTEXTS_PER_PROJECT)]:
                del self._contexts[k]  # one project's many contexts never push out another project's
            while len(self._contexts) > MAX_CONTEXTS:
                self._contexts.popitem(last=False)

    def forget(self, project_id: str, ctx: str, key: str) -> None:
        with self._lock:
            items = self._contexts.get((project_id, ctx))
            if items is not None:
                items[:] = [i for i in items if i.key != key]

    def clear(self) -> None:
        with self._lock:
            self._contexts.clear()

    def snapshot(self) -> dict[str, Any]:
        s = self.stats
        total = s.hits + s.misses
        return {
            "threshold": self.threshold,
            "hits": s.hits,
            "misses": s.misses,
            "errors": s.errors,
            "guard_blocks": s.guard_blocks,
            "skipped": s.skipped,
            "hit_rate": round(s.hits / total, 4) if total else 0.0,
            "paused": self.paused(),
            "indexed_entries": sum(len(v) for v in self._contexts.values()),
        }


def ollama_embedder(session_factory: Any = None) -> Embedder:
    """The embedder of production: the local `all-minilm` through the operator-trusted local model client."""

    def embed(text: str, project_id: str | None = None) -> list[float]:
        from matrix_server.vectors.embeddings import embed_texts_ollama

        vectors = embed_texts_ollama([text], project_id=project_id, session_factory=session_factory, timeout=1.8)
        return vectors[0]

    return embed
