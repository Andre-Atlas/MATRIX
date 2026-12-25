"""Gateway Prompt Cache with exact and normalized hashing and cost tracking (MATRIX Gateway Layer 2).

Note: Prompt cache storage is in-memory per worker process (by design in T8; Redis/shared cache
is deferred). Every cache key and telemetry counter is strictly isolated by `project_id`.

Features:
- Deterministic SHA-256 hash key of (project_id, model, messages, temperature, params), where `params`
  are the other request parameters that change the answer (`max_tokens`, `stop`, `seed`, `tools`, ...; S-5)
- Normalized prompt key (scoped to project_id) that only collapses whitespace: casing is kept, since a
  prompt in other case can ask for another answer (Z1-L15)
- Per-entry TTL; LRU eviction in O(1) with a per-project cap under the global one, so one project
  cannot push the others' entries out (Z1-L11)
- A cap in bytes as well (global and per project, G1): a few huge answers cannot take the worker's memory
  while staying under the entry counts; an answer bigger than the project's byte cap is not cached
- Each entry remembers the provider and model that produced it, so a caller can refuse an answer that
  came from a model it may not use (virtual keys, Z1-L5)
- Per-project and global metrics: hits, misses, tokens saved, USD cost saved
- Integration with MATRIX pricing engine
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from matrix_server.pricing import compute_cost

# G2: what a virtual key allows of the prompt cache. `exact` (the default, what every key did before) is the exact and
# whitespace-normalized match; `semantic` adds the embedding match; `off` skips the cache entirely.
CACHE_MODES: tuple[str, ...] = ("off", "exact", "semantic")


def _message_fields(m: Any) -> dict[str, Any]:
    if isinstance(m, dict):
        return m
    dump = getattr(m, "model_dump", None)
    if callable(dump):
        return dump(exclude_none=True)
    return {"role": getattr(m, "role", ""), "content": getattr(m, "content", "")}


def _canonicalize_messages(messages: list[dict[str, Any]] | list[Any]) -> list[dict[str, Any]]:
    """Converts messages to canonical dicts: {role, content} plus every other non-None field that reaches
    the provider (`tool_calls`, `tool_call_id`, `name`, ...), so two conversations that differ only there do
    not share a key. A plain {role, content} message keeps the historical shape."""
    canonical: list[dict[str, Any]] = []
    for m in messages:
        fields = _message_fields(m)
        entry: dict[str, Any] = {
            "role": str(fields.get("role", "") or "").strip().lower(),
            "content": str(fields.get("content", "")),
        }
        for k, v in fields.items():
            if k not in ("role", "content") and v is not None:
                entry[k] = v
        canonical.append(entry)
    return canonical


def _normalize_text(text: str) -> str:
    """Collapses whitespace for the normalized prompt lookup. Casing is kept: "List the IDs" and "list the
    ids" (or a code or a name) can need different answers (Z1-L15)."""
    return re.sub(r"\s+", " ", text).strip()


# Request fields that never change the completion: they stay out of the key so they do not split the cache.
_KEY_IGNORED_PARAMS = frozenset({"user", "stream", "stream_options", "model", "messages", "temperature"})


def _canonical_params(params: dict[str, Any] | None) -> dict[str, Any]:
    """The answer-changing parameters (`max_tokens`, `stop`, `seed`, `tools`, `top_p`, ...) with the
    `None` values dropped, so an omitted parameter and an explicit `None` share a key."""
    return {k: v for k, v in (params or {}).items() if v is not None and k not in _KEY_IGNORED_PARAMS}


def compute_cache_key(
    model: str,
    messages: list[dict[str, Any]] | list[Any],
    temperature: float,
    normalized: bool = False,
    project_id: str = "",
    params: dict[str, Any] | None = None,
) -> str:
    """Computes a SHA-256 hash key from (project_id, model, messages, temperature, params)."""
    norm_model = model.strip().lower()
    canonical_msgs = _canonicalize_messages(messages)

    if normalized:
        processed_msgs = [
            {**m, "content": _normalize_text(m["content"])}  # only the text is normalized
            for m in canonical_msgs
        ]
        # Semantic matching groups near-zero temperatures (e.g. deterministic queries)
        rounded_temp = round(float(temperature), 1)
    else:
        processed_msgs = canonical_msgs
        rounded_temp = round(float(temperature), 4)

    payload = {
        "project_id": project_id,
        "model": norm_model,
        "messages": processed_msgs,
        "temperature": rounded_temp,
    }
    extra = _canonical_params(params)
    if extra:  # no params keeps the historical key
        payload["params"] = extra
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(serialized).hexdigest()


@dataclass
class CacheEntry:
    key: str
    normalized_key: str
    project_id: str
    response: dict[str, Any]
    model: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cost_usd: float
    created_at: float
    expires_at: float
    origin_provider: str | None = None  # who produced the answer (Z1-L5); None when the caller did not say
    origin_model: str | None = None
    size_bytes: int = 0  # what the entry counts against the byte caps (`entry_size_bytes`)


# What an entry costs besides its answer: the two keys (64 hex chars each), the indexes and the object.
ENTRY_OVERHEAD_BYTES = 512


def entry_size_bytes(response: Any) -> int:
    """Approximate memory of a cached answer: its compact JSON length plus a fixed overhead. Not exact
    (Python objects take more than their JSON), but proportional, which is what a cap needs."""
    try:
        body = json.dumps(response, separators=(",", ":"), default=str)
    except (TypeError, ValueError):
        body = str(response)
    return len(body.encode("utf-8")) + ENTRY_OVERHEAD_BYTES


# `accept(entry)` decides whether a caller may receive an entry (e.g. a virtual key limited to some models).
EntryFilter = Callable[[CacheEntry], bool]


@dataclass
class _ProjectCacheCounters:
    hits: int = 0
    misses: int = 0
    tokens_saved: int = 0
    cost_saved_usd: float = 0.0


@dataclass
class GatewayCache:
    default_ttl_seconds: int = 3600
    max_entries: int = 10_000
    max_entries_per_project: int = 2_000
    max_bytes: int = 256 * 1024 * 1024
    max_bytes_per_project: int = 64 * 1024 * 1024
    enable_normalized_cache: bool = True

    # Both in least-recently-used order (oldest first): a hit or a set moves the entry to the end.
    _entries: OrderedDict[str, CacheEntry] = field(default_factory=OrderedDict)
    _project_keys: dict[str, OrderedDict[str, None]] = field(default_factory=dict)
    _normalized_index: dict[str, str] = field(default_factory=dict)  # normalized_key -> primary_key
    _project_stats: dict[str, _ProjectCacheCounters] = field(default_factory=dict)
    _project_bytes: dict[str, int] = field(default_factory=dict)
    _bytes: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock)

    _hits: int = 0
    _misses: int = 0
    _tokens_saved: int = 0
    _cost_saved_usd: float = 0.0

    @property
    def hits(self) -> int:
        return self._hits

    @property
    def misses(self) -> int:
        return self._misses

    @property
    def tokens_saved(self) -> int:
        return self._tokens_saved

    @property
    def cost_saved_usd(self) -> float:
        return round(self._cost_saved_usd, 6)

    @property
    def hit_rate(self) -> float:
        total = self._hits + self._misses
        return round(self._hits / total, 4) if total > 0 else 0.0

    def get(
        self,
        model: str,
        messages: list[dict[str, Any]] | list[Any],
        temperature: float = 0.7,
        project_id: str = "",
        params: dict[str, Any] | None = None,
        accept: EntryFilter | None = None,
    ) -> dict[str, Any] | None:
        """Looks up a cached response by exact SHA-256 hash or normalized prompt hash (scoped by project_id).

        An entry that `accept` refuses is a miss for this caller and stays cached for the others."""
        now = time.monotonic()
        exact_key = compute_cache_key(model, messages, temperature, normalized=False, project_id=project_id, params=params)

        # Hashing a large prompt is CPU work: both keys are computed before taking the lock (audit R-5).
        norm_key = (
            compute_cache_key(model, messages, temperature, normalized=True, project_id=project_id, params=params)
            if self.enable_normalized_cache
            else None
        )

        with self._lock:
            proj_counters = self._project_stats.setdefault(project_id, _ProjectCacheCounters())

            # 1. Try exact match
            entry = self._entries.get(exact_key)

            # 2. If no exact match and the normalized cache is enabled, try the normalized key
            if entry is None and norm_key is not None:
                mapped_key = self._normalized_index.get(norm_key)
                if mapped_key:
                    candidate = self._entries.get(mapped_key)
                    if candidate is not None and candidate.project_id == project_id:
                        entry = candidate

            if entry is not None and entry.project_id == project_id:
                if entry.expires_at > now and (accept is None or accept(entry)):
                    # Cache Hit!
                    self._touch(entry)
                    self._hits += 1
                    self._tokens_saved += entry.total_tokens
                    self._cost_saved_usd += entry.cost_usd
                    proj_counters.hits += 1
                    proj_counters.tokens_saved += entry.total_tokens
                    proj_counters.cost_saved_usd += entry.cost_usd
                    return copy.deepcopy(entry.response)
                elif entry.expires_at <= now:
                    # Expired, evict
                    self._evict_entry(entry.key)

            # Cache Miss
            self._misses += 1
            proj_counters.misses += 1
            return None

    def get_by_key(
        self, key: str, project_id: str, accept: EntryFilter | None = None, *, count: bool = True
    ) -> dict[str, Any] | None:
        """The live entry stored under `key` for `project_id` (the semantic cache finds its candidates by
        embedding and reads them here, so TTL, eviction, the model filter and the counters stay in one place).
        None when it is gone, expired, of another project or refused by `accept`; a refusal is not a miss
        of the caller's lookup, which `get` already counted."""
        now = time.monotonic()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None or entry.project_id != project_id:
                return None
            if entry.expires_at <= now:
                self._evict_entry(key)
                return None
            if accept is not None and not accept(entry):
                return None
            self._touch(entry)
            if count:
                counters = self._project_stats.setdefault(project_id, _ProjectCacheCounters())
                self._misses = max(0, self._misses - 1)  # `get` counted this lookup as a miss; it is a hit
                counters.misses = max(0, counters.misses - 1)
                self._hits += 1
                self._tokens_saved += entry.total_tokens
                self._cost_saved_usd += entry.cost_usd
                counters.hits += 1
                counters.tokens_saved += entry.total_tokens
                counters.cost_saved_usd += entry.cost_usd
            return copy.deepcopy(entry.response)

    def set(
        self,
        model: str,
        messages: list[dict[str, Any]] | list[Any],
        temperature: float,
        response: dict[str, Any],
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
        ttl_seconds: int | None = None,
        project_id: str = "",
        params: dict[str, Any] | None = None,
        origin_provider: str | None = None,
        origin_model: str | None = None,
    ) -> str:
        """Stores a completion response in the cache scoped by project_id. `origin_provider` and
        `origin_model` name who produced it, for `get(..., accept=...)`. An answer bigger than the
        project's (or the global) byte cap is not stored; the key is returned all the same."""
        now = time.monotonic()
        ttl = ttl_seconds if ttl_seconds is not None else self.default_ttl_seconds
        expires_at = now + ttl

        # Extract tokens from response usage if not directly provided
        usage = response.get("usage", {}) if isinstance(response, dict) else {}
        p_tokens = (
            prompt_tokens
            if prompt_tokens is not None
            else usage.get("prompt_tokens", 0)
        )
        c_tokens = (
            completion_tokens
            if completion_tokens is not None
            else usage.get("completion_tokens", 0)
        )
        tot_tokens = usage.get("total_tokens", p_tokens + c_tokens)

        cost_usd = compute_cost(model, input_tokens=p_tokens, output_tokens=c_tokens)

        exact_key = compute_cache_key(model, messages, temperature, normalized=False, project_id=project_id, params=params)
        norm_key = compute_cache_key(model, messages, temperature, normalized=True, project_id=project_id, params=params)
        size = entry_size_bytes(response)  # serializing a large answer is CPU work: outside the lock

        with self._lock:
            self._evict_entry(exact_key)  # a replaced entry leaves both orders before the caps are checked
            if size > min(max(1, int(self.max_bytes_per_project)), max(1, int(self.max_bytes))):
                return exact_key  # would evict everything and still not fit
            self._make_room(project_id, now, size)

            entry = CacheEntry(
                key=exact_key,
                normalized_key=norm_key,
                project_id=project_id,
                response=copy.deepcopy(response),
                model=model,
                prompt_tokens=p_tokens,
                completion_tokens=c_tokens,
                total_tokens=tot_tokens,
                cost_usd=cost_usd,
                created_at=now,
                expires_at=expires_at,
                origin_provider=origin_provider,
                origin_model=origin_model,
                size_bytes=size,
            )

            self._entries[exact_key] = entry
            self._bytes += size
            self._project_bytes[project_id] = self._project_bytes.get(project_id, 0) + size
            self._project_keys.setdefault(project_id, OrderedDict())[exact_key] = None
            if self.enable_normalized_cache:
                self._normalized_index[norm_key] = exact_key

        return exact_key

    def _touch(self, entry: CacheEntry) -> None:
        """Marks an entry as the most recently used (caller must hold _lock). O(1)."""
        self._entries.move_to_end(entry.key)
        keys = self._project_keys.get(entry.project_id)
        if keys is not None and entry.key in keys:
            keys.move_to_end(entry.key)

    def _evict_entry(self, key: str) -> None:
        """Evicts an entry by exact key (caller must hold _lock)."""
        entry = self._entries.pop(key, None)
        if entry is None:
            return
        # Only drop the normalized mapping if it still points here: a newer entry may own that key.
        if self._normalized_index.get(entry.normalized_key) == key:
            self._normalized_index.pop(entry.normalized_key, None)
        keys = self._project_keys.get(entry.project_id)
        if keys is not None:
            keys.pop(key, None)
            if not keys:
                self._project_keys.pop(entry.project_id, None)
        self._bytes -= entry.size_bytes
        left = self._project_bytes.get(entry.project_id, 0) - entry.size_bytes
        if left > 0:
            self._project_bytes[entry.project_id] = left
        else:
            self._project_bytes.pop(entry.project_id, None)

    def _make_room(self, project_id: str, now: float, size: int = 0) -> None:
        """Before storing one entry of `project_id` of `size` bytes (caller must hold _lock), in
        amortized O(1): expired entries at the old end go first, then the project's own least recently
        used entries down to its caps (entries and bytes), then the globally least recently used down
        to the global caps."""
        while self._entries:
            oldest = next(iter(self._entries.values()))
            if oldest.expires_at > now:
                break
            self._evict_entry(oldest.key)
        own = self._project_keys.get(project_id)
        per_project = max(1, int(self.max_entries_per_project))
        per_project_bytes = max(1, int(self.max_bytes_per_project))
        while own and (
            len(own) >= per_project or self._project_bytes.get(project_id, 0) + size > per_project_bytes
        ):
            self._evict_entry(next(iter(own)))
            own = self._project_keys.get(project_id)
        limit = max(1, int(self.max_entries))
        limit_bytes = max(1, int(self.max_bytes))
        while self._entries and (len(self._entries) >= limit or self._bytes + size > limit_bytes):
            self._evict_entry(next(iter(self._entries)))

    def clear(self) -> None:
        """Clears all cached entries and normalized indexes."""
        with self._lock:
            self._entries.clear()
            self._project_keys.clear()
            self._normalized_index.clear()
            self._project_bytes.clear()
            self._bytes = 0

    def reset_stats(self) -> None:
        """Resets telemetry metrics."""
        with self._lock:
            self._hits = 0
            self._misses = 0
            self._tokens_saved = 0
            self._cost_saved_usd = 0.0
            self._project_stats.clear()

    def stats(self, project_id: str | None = None) -> dict[str, Any]:
        """Returns cache telemetry summary (per-project if project_id is provided)."""
        with self._lock:
            if project_id is not None:
                c = self._project_stats.get(project_id, _ProjectCacheCounters())
                total = c.hits + c.misses
                rate = round(c.hits / total, 4) if total > 0 else 0.0
                entries_count = len(self._project_keys.get(project_id, ()))
                return {
                    "hits": c.hits,
                    "misses": c.misses,
                    "total_requests": total,
                    "hit_rate": rate,
                    "tokens_saved": c.tokens_saved,
                    "cost_saved_usd": round(c.cost_saved_usd, 6),
                    "cached_entries": entries_count,
                    "cached_bytes": self._project_bytes.get(project_id, 0),
                }
            total = self._hits + self._misses
            rate = round(self._hits / total, 4) if total > 0 else 0.0
            return {
                "hits": self._hits,
                "misses": self._misses,
                "total_requests": total,
                "hit_rate": rate,
                "tokens_saved": self._tokens_saved,
                "cost_saved_usd": round(self._cost_saved_usd, 6),
                "cached_entries": len(self._entries),
                "cached_bytes": self._bytes,
            }
