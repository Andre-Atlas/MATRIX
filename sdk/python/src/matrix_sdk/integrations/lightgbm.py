"""LightGBM: `lgb.train(..., callbacks=[callback(run)])` logs every eval metric per iteration.

`load_model(path)` opens a model file safely. LightGBM (every release up to 4.7.0, CVE-2026-92786) trusts the
node and feature indices written in the file, so a crafted model makes SHAP write outside its buffers and a plain
`predict` read outside them. `load_model` checks every index BEFORE LightGBM parses the text; use it instead of
`lgb.Booster(model_file=...)` for any file you did not train yourself.

`check_model(model)` is the second line, used by `matrix_sdk.evaluation`, for a model already in memory. It stops
the crafted trees of the CVE before SHAP or `predict` runs, but it is weaker: LightGBM itself exports the text it
checks, and that export already counts splits by feature index.
"""

from __future__ import annotations

import itertools
import os
import re
from collections.abc import Callable
from typing import Any

from ..tracking import Run, resolve_run, safe_key, to_metric_value
from . import require

_lgb = require("lightgbm", "lightgbm")

_INT = re.compile(rb"-?[0-9]{1,10}")
_HEADER = re.compile(rb"[A-Za-z_]+(=[^=]*)?")
_FREE_TEXT = (b"feature_names=", b"monotone_constraints=")  # the only header values that may hold a "="
_MAX_TREE_LINES = 22  # LightGBM stops reading a tree there


class UnsafeModelError(ValueError):
    """The LightGBM model text is malformed; running it could corrupt memory."""


def load_model(path: str | os.PathLike[str]) -> Any:
    """`lgb.Booster` from a model file, only after `check_model_text` accepts it."""
    with open(path, "rb") as fh:
        data = fh.read()
    check_model_text(data)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise UnsafeModelError("LightGBM model refused: the file is not UTF-8 text") from exc
    return _lgb.Booster(model_str=text)  # the bytes that were checked, not a second read of the file


def check_model(model: Any) -> None:
    """Checks a `Booster` or a fitted scikit-learn wrapper (see the module docstring for what it cannot do)."""
    booster = model if isinstance(model, _lgb.Booster) else model.booster_
    check_model_text(booster.model_to_string(num_iteration=-1))  # -1: every tree, not only the best iteration


def check_model_text(text: str | bytes) -> None:
    """Raises `UnsafeModelError` unless every index in the model text stays inside its own tree.

    Stricter than LightGBM's reader on purpose: whatever the two could read differently (repeated keys, offsets in
    `tree_sizes`, stray `\\r` or NUL) is refused, so what is checked here is what LightGBM loads.
    """
    data = text.encode("utf-8") if isinstance(text, str) else text
    if b"\r" in data or b"\0" in data:
        raise UnsafeModelError("LightGBM model refused: unexpected control characters")
    try:
        _check_model(data)
    except (KeyError, IndexError) as exc:
        raise UnsafeModelError(f"LightGBM model refused: missing or short field {exc}") from exc


def _refuse(cond: bool, why: str) -> None:
    if cond:
        raise UnsafeModelError(f"LightGBM model refused: {why}")


def _tokens(raw: bytes) -> list[bytes]:
    return [t for t in raw.split(b" ") if t]


def _ints(raw: bytes, count: int, what: str) -> list[int]:
    tokens = _tokens(raw)
    _refuse(len(tokens) != count, f"{what} has {len(tokens)} values, expected {count}")
    _refuse(not all(_INT.fullmatch(t) for t in tokens), f"{what} is not a list of integers")
    return [int(t) for t in tokens]


def _int(raw: bytes, what: str) -> int:
    return _ints(raw, 1, what)[0]


def _check_model(data: bytes) -> None:
    header: dict[bytes, bytes] = {}
    pos = 0
    while pos < len(data) and not data.startswith(b"Tree=", pos):
        line, pos = _line(data, pos)
        if not line:
            continue
        _refuse(not line.startswith(_FREE_TEXT) and not _HEADER.fullmatch(line), "malformed header line")
        key, _, value = line.partition(b"=")
        _refuse(key in header, "repeated header key")
        header[key] = value
    n_features = _int(header[b"max_feature_idx"], "max_feature_idx") + 1
    _refuse(n_features < 1, "no features")
    classes = _int(header[b"num_class"], "num_class")
    per_iteration = _int(header.get(b"num_tree_per_iteration", header[b"num_class"]), "num_tree_per_iteration")
    _refuse(classes < 1 or per_iteration != classes, "num_tree_per_iteration does not match num_class")

    first, starts = pos, []
    while data.startswith(b"Tree=", pos):
        starts.append(pos - first)
        _, pos = _line(data, pos)
        tree: dict[bytes, bytes] = {}
        while True:
            _refuse(pos >= len(data), "tree cut short")
            line, pos = _line(data, pos)
            if not line:
                break
            key, eq, value = line.partition(b"=")
            _refuse(not eq or key in tree or len(tree) >= _MAX_TREE_LINES, "malformed tree")
            tree[key] = value
        _check_tree(tree, n_features)
        while data.startswith(b"\n", pos):
            pos += 1
    _refuse(len(starts) % per_iteration != 0, "incomplete last iteration")
    if b"tree_sizes" in header:  # LightGBM jumps by these offsets: they must land on the trees checked above
        sizes = _ints(header[b"tree_sizes"], len(starts), "tree_sizes")
        offset = 0
        for start, size in zip(starts, sizes, strict=True):
            _refuse(offset != start, "tree_sizes does not match the trees")
            offset += size
    else:
        _refuse(not starts and b"Tree=" in data, "tree outside the tree section")


def _line(data: bytes, pos: int) -> tuple[bytes, int]:
    end = data.find(b"\n", pos)
    _refuse(end < 0, "last line has no line break")
    return data[pos:end], end + 1


def _check_tree(tree: dict[bytes, bytes], n_features: int) -> None:
    leaves = _int(tree[b"num_leaves"], "num_leaves")
    _refuse(leaves < 1, "tree without leaves")
    _refuse(len(_tokens(tree[b"leaf_value"])) != leaves, "leaf_value does not match num_leaves")
    if b"leaf_count" in tree:
        _ints(tree[b"leaf_count"], leaves, "leaf_count")

    if _int(tree.get(b"is_linear", b"0"), "is_linear"):
        counts = _ints(tree[b"num_features"], leaves, "num_features")
        _refuse(min(counts) < 0, "negative num_features")
        used = _ints(tree[b"leaf_features"], sum(counts), "leaf_features")
        _refuse(any(not 0 <= f < n_features for f in used), "leaf_features out of range")
        _refuse(len(_tokens(tree[b"leaf_coeff"])) != sum(counts), "leaf_coeff does not match num_features")
        _refuse(len(_tokens(tree[b"leaf_const"])) != leaves, "leaf_const does not match num_leaves")

    nodes = leaves - 1
    n_cat = _int(tree[b"num_cat"], "num_cat")
    _refuse(n_cat < 0, "negative num_cat")
    if n_cat:
        bounds = _ints(tree[b"cat_boundaries"], n_cat + 1, "cat_boundaries")
        _refuse(bounds[0] != 0 or any(a > b for a, b in itertools.pairwise(bounds)),
                "cat_boundaries out of order")
        _ints(tree[b"cat_threshold"], bounds[-1], "cat_threshold")
    if not nodes:
        return

    features = _ints(tree[b"split_feature"], nodes, "split_feature")
    _refuse(any(not 0 <= f < n_features for f in features), "split_feature out of range")
    thresholds = _tokens(tree[b"threshold"])
    _refuse(len(thresholds) != nodes, "threshold does not match num_leaves")
    if b"decision_type" in tree:
        for kind, threshold in zip(_ints(tree[b"decision_type"], nodes, "decision_type"), thresholds, strict=True):
            _refuse(not 0 <= kind <= 127, "decision_type out of range")
            if kind & 1:  # categorical split: the threshold is an index into cat_boundaries
                _refuse(not _INT.fullmatch(threshold) or not 0 <= int(threshold) < n_cat,
                        "categorical threshold out of range")

    left = _ints(tree[b"left_child"], nodes, "left_child")
    right = _ints(tree[b"right_child"], nodes, "right_child")
    seen_nodes, seen_leaves, stack = {0}, set(), [0]
    while stack:  # from the root, every node and every leaf exactly once: no cycle, nothing out of range
        node = stack.pop()
        for child in (left[node], right[node]):
            seen, index, size = (seen_nodes, child, nodes) if child >= 0 else (seen_leaves, ~child, leaves)
            _refuse(index >= size or index in seen, "child index out of range or repeated")
            seen.add(index)
            if child >= 0:
                stack.append(child)
    _refuse(len(seen_nodes) != nodes or len(seen_leaves) != leaves, "tree with unreachable nodes")


def callback(run: Run | None = None) -> Callable[[Any], None]:
    """Logs `<data>/<metric>` (e.g. `valid_0/l2`) at step = iteration."""

    def _callback(env: Any) -> None:
        target = resolve_run(run)
        if target is None:
            return
        metrics: dict[str, Any] = {}
        for item in env.evaluation_result_list or []:
            data, metric, value = item[0], item[1], item[2]
            try:
                metrics[safe_key(f"{data}/{metric}")] = to_metric_value(value)
            except TypeError:
                continue
        if metrics:
            target.log(metrics, step=int(env.iteration))

    _callback.order = 30  # after LightGBM's own record_evaluation / early stopping
    return _callback
