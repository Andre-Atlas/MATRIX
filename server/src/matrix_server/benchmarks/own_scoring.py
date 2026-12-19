"""Deterministic scoring of the own fixtures (B1, Ciclo 9): IFEval checks, choice and short-answer
extraction, and code extraction for the sandbox.

Pure Python, no network and no data files. The IFEval checks re-implement, for a subset of the official
instruction ids, the rules of the reference implementation (Google's `instruction_following_eval`, also
shipped in `lm_eval.tasks.ifeval`). That module is not imported because it calls `nltk.download` when it
is loaded, which would reach the public network from the worker. Same ids, same `kwargs`, same strict and
loose rules, so a fixture in the official format can be scored here.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

# --- IFEval -------------------------------------------------------------------------------------

_WORD_RE = re.compile(r"\w+")


def _count_words(text: str) -> int:
    return len(_WORD_RE.findall(text))


def _relation(count: int, relation: str, target: int) -> bool:
    if relation == "less than":
        return count < target
    if relation == "at least":
        return count >= target
    raise ValueError(f"unknown relation '{relation}'")


def _no_comma(text: str, _: dict[str, Any]) -> bool:
    return "," not in text


def _lowercase(text: str, _: dict[str, Any]) -> bool:
    return text == text.lower() and any(c.isalpha() for c in text)


def _capital(text: str, _: dict[str, Any]) -> bool:
    return text.isupper()


def _number_words(text: str, kw: dict[str, Any]) -> bool:
    return _relation(_count_words(text), kw["relation"], int(kw["num_words"]))


def _number_paragraphs(text: str, kw: dict[str, Any]) -> bool:
    paragraphs = re.split(r"\s?\*\*\*\s?", text)
    count = len(paragraphs)
    for index, paragraph in enumerate(paragraphs):
        if not paragraph.strip():
            if index in (0, len(paragraphs) - 1):
                count -= 1
            else:
                return False
    return count == int(kw["num_paragraphs"])


def _bullets(text: str, kw: dict[str, Any]) -> bool:
    stars = re.findall(r"^\s*\*[^\*].*$", text, flags=re.MULTILINE)
    dashes = re.findall(r"^\s*-.*$", text, flags=re.MULTILINE)
    return len(stars) + len(dashes) == int(kw["num_bullets"])


def _json_format(text: str, _: dict[str, Any]) -> bool:
    value = text.strip()
    for prefix in ("```json", "```Json", "```JSON", "```"):
        value = value.removeprefix(prefix)
    value = value.removesuffix("```").strip()
    try:
        json.loads(value)
    except ValueError:
        return False
    return True


def _title(text: str, _: dict[str, Any]) -> bool:
    return any(t.lstrip("<").rstrip(">").strip() for t in re.findall(r"<<[^\n]+>>", text))


def _postscript(text: str, kw: dict[str, Any]) -> bool:
    marker = str(kw["postscript_marker"]).strip()
    lowered = text.lower()
    if marker == "P.P.S":
        pattern = r"\s*p\.\s?p\.\s?s.*$"
    elif marker == "P.S.":
        pattern = r"\s*p\.\s?s\..*$"
    else:
        pattern = r"\s*" + re.escape(marker.lower()) + r".*$"
    return bool(re.findall(pattern, lowered, flags=re.MULTILINE))


def _end_checker(text: str, kw: dict[str, Any]) -> bool:
    return text.strip().strip('"').lower().endswith(str(kw["end_phrase"]).strip().lower())


def _quotation(text: str, _: dict[str, Any]) -> bool:
    value = text.strip()
    return len(value) > 1 and value[0] == '"' and value[-1] == '"'


def _keywords(text: str, kw: dict[str, Any]) -> bool:
    return all(re.search(re.escape(str(k)), text, flags=re.IGNORECASE) for k in kw["keywords"])


def _forbidden(text: str, kw: dict[str, Any]) -> bool:
    return not any(
        re.search(r"\b" + re.escape(str(w)) + r"\b", text, flags=re.IGNORECASE) for w in kw["forbidden_words"]
    )


def _frequency(text: str, kw: dict[str, Any]) -> bool:
    count = len(re.findall(re.escape(str(kw["keyword"])), text, flags=re.IGNORECASE))
    return _relation(count, kw["relation"], int(kw["frequency"]))


def _placeholders(text: str, kw: dict[str, Any]) -> bool:
    return len(re.findall(r"\[.*?\]", text)) >= int(kw["num_placeholders"])


# Official IFEval instruction ids supported here (a subset: the ones that need no tokenizer data).
IFEVAL_CHECKS: dict[str, Callable[[str, dict[str, Any]], bool]] = {
    "punctuation:no_comma": _no_comma,
    "change_case:english_lowercase": _lowercase,
    "change_case:english_capital": _capital,
    "length_constraints:number_words": _number_words,
    "length_constraints:number_paragraphs": _number_paragraphs,
    "detectable_format:number_bullet_lists": _bullets,
    "detectable_format:json_format": _json_format,
    "detectable_format:title": _title,
    "detectable_content:postscript": _postscript,
    "detectable_content:number_placeholders": _placeholders,
    "startend:end_checker": _end_checker,
    "startend:quotation": _quotation,
    "keywords:existence": _keywords,
    "keywords:forbidden_words": _forbidden,
    "keywords:frequency": _frequency,
}


def _loose_variants(response: str) -> list[str]:
    """The response variants the official loose score accepts: without markdown asterisks and
    without the first and/or last line (a greeting or a sign-off)."""
    lines = response.split("\n")
    first = "\n".join(lines[1:]).strip()
    last = "\n".join(lines[:-1]).strip()
    both = "\n".join(lines[1:-1]).strip()
    plain = response.replace("*", "")
    return [
        response,
        plain,
        first,
        last,
        both,
        first.replace("*", ""),
        last.replace("*", ""),
        both.replace("*", ""),
    ]


def ifeval_follows(doc: dict[str, Any], response: str) -> tuple[list[bool], list[bool]]:
    """Per instruction: (strict, loose). An empty response follows nothing."""
    ids = list(doc["instruction_id_list"])
    kwargs = list(doc.get("kwargs") or [{} for _ in ids])
    strict: list[bool] = []
    loose: list[bool] = []
    variants = _loose_variants(response)
    for instruction_id, kw in zip(ids, kwargs, strict=True):
        check = IFEVAL_CHECKS.get(instruction_id)
        if check is None:
            raise ValueError(f"unsupported IFEval instruction id '{instruction_id}'")
        kw = {k: v for k, v in (kw or {}).items() if v is not None}
        strict.append(bool(response.strip()) and check(response, kw))
        loose.append(any(v.strip() and check(v, kw) for v in variants))
    return strict, loose


def ifeval_process_results(doc: dict[str, Any], results: list[str]) -> dict[str, Any]:
    """`process_results` of the harness task: prompt-level and instruction-level accuracy."""
    response = results[0] if results else ""
    strict, loose = ifeval_follows(doc, response if isinstance(response, str) else "")
    return {
        "strict_acc": all(strict),
        "loose_acc": all(loose),
        "inst_strict_acc": strict,
        "inst_loose_acc": loose,
    }


def instruction_level_mean(items: list[list[bool]]) -> float:
    """Aggregation of the instruction-level scores (each item is one prompt's list)."""
    flat = [x for item in items for x in item]
    return sum(flat) / len(flat) if flat else 0.0


# --- multiple choice (MMLU-Pro format) ------------------------------------------------------------

LETTERS = "ABCDEFGHIJ"
_ANSWER_IS_RE = re.compile(r"answer is:?\s*\(?([A-J])\)?(?![A-Za-z])", re.IGNORECASE)
_LEADING_RE = re.compile(r"^\s*\(?([A-J])\)?(?:[.):,]|[ \t]*$)", re.MULTILINE)
_OPTION_RE = re.compile(r"\b(?:option|choice)\s*\(?([A-J])\)?(?![A-Za-z])", re.IGNORECASE)


def _norm(text: str) -> str:
    return " ".join(text.strip().strip(".").strip().lower().split())


def extract_choice(response: str, options: list[str]) -> str | None:
    """The letter the response picks, or None. "C", "(C)", "C. Paris", "The answer is C" and the
    option's own text all count; a letter beyond the options does not."""
    valid = LETTERS[: len(options)]
    for regex in (_ANSWER_IS_RE, _LEADING_RE, _OPTION_RE):
        m = regex.search(response)
        if m and m.group(1).upper() in valid:
            return m.group(1).upper()
    first_line = next((ln for ln in response.splitlines() if ln.strip()), "")
    by_text = [LETTERS[i] for i, opt in enumerate(options) if _norm(opt) == _norm(first_line)]
    return by_text[0] if len(by_text) == 1 else None


def mcq_process_results(doc: dict[str, Any], results: list[str]) -> dict[str, Any]:
    response = results[0] if results and isinstance(results[0], str) else ""
    return {"acc": extract_choice(response, list(doc["options"])) == doc["answer"]}


# --- BIG-Bench Hard short answers -----------------------------------------------------------------

_LETTER_ONLY_RE = re.compile(r"^\(?([A-Z])\)?$")


def _bbh_norm(text: str) -> str:
    value = _norm(text).strip("\"'`")
    m = _LETTER_ONLY_RE.fullmatch(value.upper())
    return f"({m.group(1)})" if m else value


def extract_bbh_answer(response: str) -> str:
    """The final answer: after "the answer is" when the model says it, else the first non-empty line."""
    m = re.search(r"answer is:?\s*(.+)", response, flags=re.IGNORECASE)
    if m:
        return m.group(1).splitlines()[0]
    return next((ln for ln in response.splitlines() if ln.strip()), "")


def bbh_matches(response: str, target: str) -> bool:
    answer = _bbh_norm(extract_bbh_answer(response))
    expected = _bbh_norm(target)
    if answer == expected:
        return True
    # "(A) The red book" for the target "(A)"
    return expected.startswith("(") and answer.upper().startswith(expected.upper() + " ")


def bbh_process_results(doc: dict[str, Any], results: list[str]) -> dict[str, Any]:
    response = results[0] if results and isinstance(results[0], str) else ""
    return {"exact_match": bbh_matches(response, str(doc["target"]))}


# --- code (HumanEval format) ----------------------------------------------------------------------

_FENCE_RE = re.compile(r"```(?:python|py|Python)?[ \t]*\n(.*?)(?:```|$)", re.DOTALL)


def extract_code(response: str, prompt: str, entry_point: str) -> str:
    """The program to test: the fenced block that defines `entry_point` (or the first block, or the
    raw text), with the prompt prepended when the model wrote only the body, and the prompt's imports
    kept when the model rewrote the whole function."""
    blocks = _FENCE_RE.findall(response)
    defining = [b for b in blocks if f"def {entry_point}" in b]
    code = (defining or blocks or [response])[0]
    if f"def {entry_point}" not in code:
        return prompt + code
    imports = [ln for ln in prompt.splitlines() if ln.startswith(("import ", "from "))]
    return "\n".join(imports) + ("\n\n" if imports else "") + code


def code_program(code: str, test: str, entry_point: str) -> str:
    return f"{code}\n\n{test}\n\ncheck({entry_point})\n"
