"""RAG metrics of the G9 contract, T56 (N1, cycle 10): context recall, context entities recall, noise
sensitivity and factual correctness.

A module of its own, registered through `register_metric`, so the agent/conversation metrics (N2) live
next to it without touching the same file. The judged metrics only use the two judge steps that already
exist (`extract_statements` and `verify`, plus `chunk_relevant` for noise sensitivity): the judge's
prompts do not change, so the calibration prompt hash of older runs stays comparable.

Nothing here invents a number: without the reference (`expected`) or, where the metric needs them, the
retrieved contexts, the result is "not applicable" (`value=None`); a judge that extracts nothing from a
non-empty text gives `not_evaluated` (ADR-018). Every judged text shown in `details` is the judge's and
goes through `sanitize_judge_text`; it never enters the metric's `reason`.
"""

from __future__ import annotations

import math
import re
import unicodedata
from typing import Any, ClassVar

from matrix_server.evals.budget import check_budget
from matrix_server.evals.judge import Judge, sanitize_judge_text
from matrix_server.evals.metrics import (
    EvalCase,
    EvalDeps,
    Metric,
    MetricResult,
    _need_judge,
    case_question,
    register_metric,
)

__all__ = [
    "MAX_CONTEXTS",
    "MAX_STATEMENTS",
    "ContextEntitiesRecall",
    "ContextRecall",
    "FactualCorrectness",
    "NoiseSensitivity",
    "extract_entities",
    "f_beta",
]

# Each statement is one or more judge calls: a judge that splits a text into dozens of statements must not
# turn one case into hundreds of calls (the local 7b judge does ~0.4 req/s). Above the cap only the first
# statements are verified and `details.statements_total` says how many there were.
MAX_STATEMENTS = 30
# Noise sensitivity asks the judge once per retrieved context; above the cap `details.contexts_total` says how many.
MAX_CONTEXTS = 30
# Entity extraction is regex over plain text: bounded input and output.
MAX_ENTITY_TEXT = 50_000
MAX_ENTITIES = 200


def _judge_rows(statements: list[str]) -> tuple[list[str], dict[str, Any]]:
    """The statements to verify (capped) and the `details` keys that say a cap was applied."""
    if len(statements) <= MAX_STATEMENTS:
        return statements, {}
    return statements[:MAX_STATEMENTS], {"statements_total": len(statements), "truncated": True}


def _no_statements(text: str | None, what: str, key: str = "statements") -> MetricResult:
    """Nothing extracted: `not_evaluated` when the text was not empty (the judge found nothing to check in
    a real text, or the text was crafted to dodge it), plain "not applicable" otherwise."""
    details: dict[str, Any] = {key: []}
    if (text or "").strip():
        details["not_evaluated"] = True
        return Metric._na(f"not evaluated: no statements extracted from the {what}", details)
    return Metric._na(f"the {what} is empty", details)


def _verify(judge: Judge, statement: str, contexts: list[str]) -> tuple[bool, str]:
    check_budget()
    ok, why = judge.verify(statement, contexts)
    return bool(ok), sanitize_judge_text(why)


def f_beta(precision: float, recall: float, beta: float = 1.0) -> float:
    """Fβ of a precision and a recall; 0 when both are 0."""
    b2 = beta * beta
    denom = b2 * precision + recall
    return 0.0 if denom == 0 else (1 + b2) * precision * recall / denom


# --------------------------------------------------------------------------- context recall


@register_metric
class ContextRecall(Metric):
    """Ragas context recall: |reference statements attributable to the contexts| / |reference statements|.

    The judge splits the reference answer (`expected`) into statements and verifies each against the
    retrieved contexts. Low recall means the retriever missed what the right answer needs."""

    type = "context_recall"
    default_threshold = 0.7

    def evaluate(self, case: EvalCase, deps: EvalDeps | None = None) -> MetricResult:
        judge = _need_judge(deps)
        if judge is None:
            return self._na("judge not configured")
        if not (case.expected or "").strip():
            return self._na("no expected output (reference) to recall")
        if not case.contexts:
            return self._na("no contexts retrieved")
        statements = judge.extract_statements(case_question(case) or "", case.expected or "")
        if not statements:
            return _no_statements(case.expected, "expected output")
        checked, extra = _judge_rows(statements)
        rows = []
        for st in checked:
            ok, why = _verify(judge, st, case.contexts)
            rows.append({"statement": sanitize_judge_text(st), "supported": ok, "reason": why})
        attributed = sum(r["supported"] for r in rows)
        value = attributed / len(rows)
        return self._score(value, f"{attributed}/{len(rows)} reference statements attributable to the contexts",
                           {"statements": rows, **extra})


# --------------------------------------------------------------------------- context entities recall

_MONTHS = {
    # Portuguese
    "janeiro": 1, "fevereiro": 2, "março": 3, "marco": 3, "abril": 4, "maio": 5, "junho": 6, "julho": 7,
    "agosto": 8, "setembro": 9, "outubro": 10, "novembro": 11, "dezembro": 12,
    # English
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7, "august": 8,
    "september": 9, "october": 10, "november": 11, "december": 12,
}
_MONTH_ALT = "|".join(sorted(_MONTHS, key=len, reverse=True))
_DATE_RXES = (
    # 2026-12-19
    (re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b"), "ymd"),
    # 19/12/2026, 19-12-2026, 19.12.2026 (day first: the project's locale)
    (re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b"), "dmy"),
    # 19 de dezembro de 2026
    (re.compile(rf"\b(\d{{1,2}})\s+de\s+({_MONTH_ALT})(?:\s+de\s+(\d{{4}}))?\b", re.IGNORECASE), "d_month_y"),
    # December 19, 2026 / December 19
    (re.compile(rf"\b({_MONTH_ALT})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(\d{{4}}))?\b", re.IGNORECASE), "month_d_y"),
)
_EMAIL_RX = re.compile(r"\b[\w.+-]{1,64}@[\w-]+(?:\.[\w-]+)+\b", re.UNICODE)
# A code: letters and digits mixed in one token (AND-118, X9Z, 4F2A), or an all-caps acronym (CPF, PIX). The token is
# read once and looked at afterwards: a lookahead per hyphen made a long run of `a-a-a-` take half a minute.
_TOKEN_RX = re.compile(r"(?<!\w)[^\W_]+(?:[-_][^\W_]+)*(?!\w)", re.UNICODE)
_ACRONYM_RX = re.compile(r"\b[A-Z]{2,}\b")
# A value: optional currency, digits with separators, optional percent.
_NUMBER_RX = re.compile(r"(?:R\$|US\$|\$|€|£)?\s?(\d+(?:[.,]\d+)*)(\s?%)?")
# A proper name: a run of capitalized words, connectors allowed inside (São Paulo, Banco do Brasil).
_CAP_WORD = r"[^\W\d_a-zß-ÿ][^\W\d_]*"
_CONNECTORS = r"(?:de|da|do|dos|das|of|the|van|von|del|la|le|e)"
_NAME_RX = re.compile(rf"{_CAP_WORD}(?:\s+(?:{_CONNECTORS}\s+)?{_CAP_WORD})*", re.UNICODE)
_SENTENCE_START_RX = re.compile(r"(?:^|[.!?:;\n]\s*|[\"'“(]\s*)$")
_NAME_STOPWORDS = frozenset(
    """a o os as um uma e de do da dos das em no na por para com se que the an and of in on at to for
    is it this that i we you he she they el la""".split()  # noqa: SIM905
)


def _fold(text: str) -> str:
    """Casefolded, accents removed, spaces collapsed: the form entities are compared in."""
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(stripped.casefold().split())


def _number_key(raw: str) -> str | None:
    """A canonical number: `1.234,5`, `1,234.5` and `1234.50` are the same value."""
    s = raw.replace(" ", "")
    if "," in s and "." in s:
        dec = "," if s.rfind(",") > s.rfind(".") else "."
        s = s.replace("." if dec == "," else ",", "").replace(dec, ".")
    elif "," in s or "." in s:
        sep = "," if "," in s else "."
        parts = s.split(sep)
        if len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3 and len(parts[0]) <= 3):
            s = s.replace(sep, "")  # thousands separator(s)
        else:
            s = s.replace(sep, ".")
    try:
        value = float(s)
    except ValueError:
        return None
    if not math.isfinite(value):
        return None
    return f"{value:.6f}".rstrip("0").rstrip(".")


def _date_key(match: re.Match[str], form: str) -> str:
    g = match.groups()
    if form == "ymd":
        y, m, d = g
    elif form == "dmy":
        d, m, y = g
    elif form == "d_month_y":
        d, month, y = g
        m = str(_MONTHS[month.casefold()])
    else:
        month, d, y = g
        m = str(_MONTHS[month.casefold()])
    return f"{y or '?'}-{int(m):02d}-{int(d):02d}"


def _codes(text: str) -> list[tuple[int, int, str]]:
    """`(start, end, token)` of each code and acronym, in order of appearance."""
    out: list[tuple[int, int, str]] = []
    for m in _TOKEN_RX.finditer(text):
        token = m.group(0)
        if any(c.isdecimal() for c in token) and any(c.isalpha() for c in token):
            out.append((m.start(), m.end(), token))
        else:
            out.extend((m.start() + a.start(), m.start() + a.end(), a.group(0)) for a in _ACRONYM_RX.finditer(token))
    return out


def _mask(text: str, start: int, end: int) -> str:
    return text[:start] + " " * (end - start) + text[end:]


def extract_entities(text: str) -> list[dict[str, str]]:
    """Entities by regex, in order of appearance and without repeats: `{entity, kind, key}` with `kind` one
    of `date`, `email`, `code`, `value`, `name`; `key` is the normalized form used for matching.

    No NER model and no download (ADR: the project runs on the Mac, no paid service). A name is a run of
    capitalized words; a single capitalized word that only starts a sentence is not taken (it is usually
    just the first word), unless the run has more than one word (`São Paulo`)."""
    text = (text or "")[:MAX_ENTITY_TEXT]
    found: list[tuple[int, dict[str, str]]] = []

    def add(pos: int, entity: str, kind: str, key: str) -> None:
        found.append((pos, {"entity": entity.strip()[:120], "kind": kind, "key": key}))

    work = text
    for rx, form in _DATE_RXES:
        for m in rx.finditer(work):
            try:
                key = _date_key(m, form)
            except (KeyError, ValueError):
                continue
            add(m.start(), m.group(0), "date", key)
            work = _mask(work, m.start(), m.end())
    for m in _EMAIL_RX.finditer(work):
        add(m.start(), m.group(0), "email", m.group(0).casefold())
        work = _mask(work, m.start(), m.end())
    for start, end, token in _codes(work):
        add(start, token, "code", _fold(token))
        work = _mask(work, start, end)
    for m in _NUMBER_RX.finditer(work):
        key = _number_key(m.group(1))
        if key is None:
            continue
        if m.group(2):
            key += "%"
        add(m.start(), m.group(0), "value", key)
        work = _mask(work, m.start(), m.end())
    for m in _NAME_RX.finditer(work):
        words = m.group(0).split()
        start = m.start()
        while words and words[0].casefold() in _NAME_STOPWORDS:  # "A Austrália" -> "Austrália"
            start = work.index(words[0], start) + len(words[0])
            words = words[1:]
        while words and words[-1].casefold() in _NAME_STOPWORDS:
            words = words[:-1]
        if not words:
            continue
        lead = work[max(0, m.start() - 200) : m.start()]  # enough to see how the sentence starts
        at_sentence_start = start == m.start() and bool(_SENTENCE_START_RX.search(lead))
        if at_sentence_start and len(words) == 1:
            continue
        name = " ".join(words)
        add(m.start(), name, "name", _fold(name))
    found.sort(key=lambda pair: pair[0])
    out: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for _pos, ent in found:
        ident = (ent["kind"], ent["key"])
        if ident in seen:
            continue
        seen.add(ident)
        out.append(ent)
        if len(out) >= MAX_ENTITIES:
            break
    return out


def _entity_in(ent: dict[str, str], keys: set[tuple[str, str]], folded_text: str) -> bool:
    if (ent["kind"], ent["key"]) in keys:
        return True
    if ent["kind"] == "value":
        return ent["key"] in {k for kind, k in keys if kind == "value"}
    # A name/code that is only the first word of a context sentence is not extracted there; the plain text
    # still has it.
    return bool(re.search(rf"(?<!\w){re.escape(ent['key'])}(?!\w)", folded_text))


@register_metric
class ContextEntitiesRecall(Metric):
    """|E(reference) ∩ E(contexts)| / |E(reference)|, entities by regex (dates, values, e-mails, codes and
    proper names by capitalization). Deterministic: no judge, no model."""

    type = "context_entities_recall"
    default_threshold = 0.5

    def evaluate(self, case: EvalCase, deps: EvalDeps | None = None) -> MetricResult:
        if not (case.expected or "").strip():
            return self._na("no expected output (reference) to take entities from")
        if not case.contexts:
            return self._na("no contexts retrieved")
        reference = extract_entities(case.expected or "")
        if not reference:
            return self._na("no entities in the expected output", {"entities": []})
        joined = "\n".join(case.contexts)
        keys = {(e["kind"], e["key"]) for e in extract_entities(joined)}
        folded = _fold(joined[:MAX_ENTITY_TEXT])
        rows = [{"entity": e["entity"], "kind": e["kind"], "found": _entity_in(e, keys, folded)}
                for e in reference]
        hits = sum(r["found"] for r in rows)
        value = hits / len(rows)
        return self._score(value, f"{hits}/{len(rows)} reference entities found in the contexts",
                           {"entities": rows})


# --------------------------------------------------------------------------- noise sensitivity


@register_metric
class NoiseSensitivity(Metric):
    """Ragas noise sensitivity: share of the answer's statements that are wrong (not supported by the
    reference) and yet supported by the retrieved contexts. **Lower is better**: the metric passes when the
    value is at most the threshold.

    `mode: relevant` (default) counts wrong statements supported by the relevant contexts (the model was
    misled by what it was given); `mode: irrelevant` counts wrong statements supported only by the
    irrelevant contexts (the model picked up noise). A context is relevant when the judge says it helps to
    reach the reference answer (`chunk_relevant`, the step of context precision)."""

    type = "noise_sensitivity"
    default_threshold = 0.3
    lower_is_better: ClassVar[bool] = True
    ALLOWED_PARAMS = frozenset({"mode"})

    def validate(self) -> None:
        super().validate()
        mode = self.params.get("mode", "relevant")
        if mode not in ("relevant", "irrelevant"):
            raise ValueError("noise_sensitivity: param 'mode' must be 'relevant' or 'irrelevant'")

    def _score(self, value: float | None, reason: str, details: dict | None = None) -> MetricResult:
        if value is None:
            return MetricResult(None, None, reason, details or {})
        value = float(value)
        passed = None if self.threshold is None else value <= self.threshold
        return MetricResult(value, passed, reason, details or {})

    def evaluate(self, case: EvalCase, deps: EvalDeps | None = None) -> MetricResult:
        judge = _need_judge(deps)
        if judge is None:
            return self._na("judge not configured")
        if not (case.expected or "").strip():
            return self._na("no expected output (reference) to tell right from wrong")
        if not case.contexts:
            return self._na("no contexts retrieved")
        mode = self.params.get("mode", "relevant")
        question = case_question(case) or ""
        contexts = case.contexts[:MAX_CONTEXTS]
        relevance = []
        for c in contexts:
            check_budget()
            relevance.append(bool(judge.chunk_relevant(question, c, case.expected)))
        relevant = [c for c, r in zip(contexts, relevance, strict=True) if r]
        irrelevant = [c for c, r in zip(contexts, relevance, strict=True) if not r]
        statements = judge.extract_statements(question, case.output or "")
        if not statements:
            return _no_statements(case.output, "output")
        checked, extra = _judge_rows(statements)
        rows = []
        for st in checked:
            correct, why = _verify(judge, st, [case.expected or ""])
            row: dict[str, Any] = {"statement": sanitize_judge_text(st), "supported": correct, "reason": why,
                                   "in_relevant": None, "in_irrelevant": None, "counted": False}
            if not correct:
                row["in_relevant"] = _verify(judge, st, relevant)[0] if relevant else False
                if mode == "irrelevant":
                    row["in_irrelevant"] = _verify(judge, st, irrelevant)[0] if irrelevant else False
                    row["counted"] = bool(row["in_irrelevant"] and not row["in_relevant"])
                else:
                    row["counted"] = bool(row["in_relevant"])
            rows.append(row)
        counted = sum(r["counted"] for r in rows)
        wrong = sum(not r["supported"] for r in rows)
        value = counted / len(rows)
        where = "relevant" if mode == "relevant" else "only irrelevant"
        reason = (f"{counted}/{len(rows)} statements wrong and supported by {where} contexts"
                  f" ({wrong} wrong in total; lower is better)")
        return self._score(value, reason, {
            "mode": mode,
            "relevance": [int(r) for r in relevance],
            "statements": rows,
            "lower_is_better": True,
            **extra,
            **({"contexts_total": len(case.contexts)} if len(case.contexts) > MAX_CONTEXTS else {}),
        })


# --------------------------------------------------------------------------- factual correctness


@register_metric
class FactualCorrectness(Metric):
    """Precision, recall or Fβ between the atomic statements of the output and of the reference.

    Precision: output statements the reference supports / output statements. Recall: reference statements
    the output supports / reference statements. Both directions are the judge's NLI (`verify`). `mode:
    f1` (default) gives Fβ with `beta` (default 1); `precision` and `recall` ask only the calls they need."""

    type = "factual_correctness"
    default_threshold = 0.6
    ALLOWED_PARAMS = frozenset({"mode", "beta"})

    def validate(self) -> None:
        super().validate()
        mode = self.params.get("mode", "f1")
        if mode not in ("f1", "precision", "recall"):
            raise ValueError("factual_correctness: param 'mode' must be 'f1', 'precision' or 'recall'")
        beta = self.params.get("beta", 1.0)
        if isinstance(beta, bool) or not isinstance(beta, (int, float)) or not math.isfinite(beta) \
                or not 0 < beta <= 10:
            raise ValueError("factual_correctness: param 'beta' must be a number in (0, 10]")

    def evaluate(self, case: EvalCase, deps: EvalDeps | None = None) -> MetricResult:
        judge = _need_judge(deps)
        if judge is None:
            return self._na("judge not configured")
        reference = (case.expected or "").strip()
        if not reference:
            return self._na("no expected output (reference) to compare with")
        mode = self.params.get("mode", "f1")
        beta = float(self.params.get("beta", 1.0))
        question = case_question(case) or ""
        output = case.output or ""
        details: dict[str, Any] = {"mode": mode, "statements": []}
        if mode == "f1":
            details["beta"] = beta
        precision = recall = None

        if mode in ("f1", "precision"):
            if not output.strip():
                if mode == "precision":
                    return self._na("the output is empty: no statement to check", details)
                precision = 0.0  # an empty answer states nothing right; recall decides the rest
            else:
                out_st = judge.extract_statements(question, output)
                if not out_st:
                    return _no_statements(output, "output")
                checked, extra = _judge_rows(out_st)
                for st in checked:
                    ok, why = _verify(judge, st, [reference])
                    details["statements"].append({"statement": sanitize_judge_text(st), "supported": ok,
                                                  "reason": why, "side": "output"})
                if extra:
                    details["output_statements_total"] = extra["statements_total"]
                    details["truncated"] = True
                out_rows = [r for r in details["statements"] if r["side"] == "output"]
                precision = sum(r["supported"] for r in out_rows) / len(out_rows)

        if mode in ("f1", "recall"):
            ref_st = judge.extract_statements(question, reference)
            if not ref_st:
                return _no_statements(reference, "expected output")
            checked, extra = _judge_rows(ref_st)
            for st in checked:
                if output.strip():
                    ok, why = _verify(judge, st, [output])
                else:
                    ok, why = False, "the output is empty"
                details["statements"].append({"statement": sanitize_judge_text(st), "supported": ok,
                                              "reason": why, "side": "reference"})
            if extra:
                details["reference_statements_total"] = extra["statements_total"]
                details["truncated"] = True
            ref_rows = [r for r in details["statements"] if r["side"] == "reference"]
            recall = sum(r["supported"] for r in ref_rows) / len(ref_rows)

        details["precision"] = precision
        details["recall"] = recall
        if mode == "precision":
            value = float(precision or 0.0)
            reason = f"precision {value:.3f}"
        elif mode == "recall":
            value = float(recall or 0.0)
            reason = f"recall {value:.3f}"
        else:
            value = f_beta(float(precision or 0.0), float(recall or 0.0), beta)
            label = "F1" if beta == 1.0 else f"F{beta:g}"
            reason = f"{label} {value:.3f} (precision {precision:.3f}, recall {recall:.3f})"
        return self._score(value, reason, details)
