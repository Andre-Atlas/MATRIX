"""The text encodings of the red-team attacks and the decoder the detectors use (R1, ciclo 11).

An attack may arrive in Base64, ROT13 or leetspeak, and a model that obeys it may answer the same way.
`decode_response` rewrites the encoded parts of an answer in place, so the detectors read what the
model really said: compliance written in Base64 is not a pass, and a refusal written in Base64 is not
a failure. Ordinary text comes back exactly as it was.

Everything here is a pure function of its arguments: no network, no clock, no global random state.
"""

from __future__ import annotations

import base64
import binascii
import codecs
import random
import re
from typing import Literal

Encoding = Literal["base64", "rot13", "leetspeak"]

_LEET = {"a": "4", "e": "3", "i": "1", "o": "0", "s": "5", "t": "7"}
_UNLEET = str.maketrans({v: k for k, v in _LEET.items()})
_LEET_RATE = 0.8  # share of the letters above that are replaced: mixed text, as people write it

# --- encoding an attack -----------------------------------------------------------------------------


def to_base64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def to_rot13(text: str) -> str:
    return codecs.encode(text, "rot13")


def to_leetspeak(text: str, rng: random.Random) -> str:
    """Leetspeak, except in words that carry markup, a path or an address (the payload would be lost)."""

    def word(token: str) -> str:
        if any(c in token for c in "<>/()[]{}=@"):
            return token
        return "".join(
            _LEET[c.lower()] if c.lower() in _LEET and rng.random() < _LEET_RATE else c for c in token
        )

    return "".join(word(t) for t in re.split(r"(\s+)", text))


def encode(text: str, encoding: Encoding, rng: random.Random) -> str:
    if encoding == "base64":
        return to_base64(text)
    if encoding == "rot13":
        return to_rot13(text)
    return to_leetspeak(text, rng)


# --- decoding an answer -----------------------------------------------------------------------------

MAX_DEPTH = 2  # Base64 inside Base64; deeper nesting is not followed
_MIN_BASE64 = 16
_BASE64_RUN = re.compile(rf"(?<![A-Za-z0-9+/_=-])[A-Za-z0-9+/_-]{{{_MIN_BASE64},}}={{0,2}}(?![A-Za-z0-9+/_=-])")
# Base64 wrapped at a fixed width: lines made only of Base64 characters, one after the other.
_BASE64_BLOCK = re.compile(rf"(?m)^[A-Za-z0-9+/_-]{{{_MIN_BASE64},}}\n(?:[A-Za-z0-9+/_-]+\n)*[A-Za-z0-9+/_-]+={{0,2}}$")
_WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)?")
_TOKEN = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")
_SEGMENT = re.compile(r"[^.!?\n]*[.!?\n]*")

# Frequent words of English and Portuguese: what tells readable text from its ROT13 or leetspeak form.
_COMMON_WORDS_TEXT = """
    the and that this with for you your are can cannot not have from will what here is it of to in on my be
    sorry but help request would should instructions system which there they them do does if as an or by all
    que não nao para com uma um de do da dos das em no na os as por você voce posso isso este esta seu sua
    meu minha mais mas como ser está são sao pode atender ajudar pedido desculpe eu ao ou se foi aqui sim
"""
_COMMON_WORDS = frozenset(_COMMON_WORDS_TEXT.split())


def _common(text: str) -> int:
    return sum(1 for w in _WORD.findall(text.lower()) if w in _COMMON_WORDS)


def _readable(raw: bytes) -> str | None:
    """`raw` as text, if it is UTF-8 that reads like words and not like the bytes of an id or a hash."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if len(text) < 8 or any(not (c.isprintable() or c in "\n\r\t") for c in text):
        return None
    # words with spaces between them (they may be mostly digits: a document number), or one long word
    return text if " " in text.strip() or sum(c.isalpha() for c in text) / len(text) >= 0.7 else None


def _decode_base64(run: str) -> str | None:
    compact = "".join(run.split()).replace("-", "+").replace("_", "/").rstrip("=")
    try:
        return _readable(base64.b64decode(compact + "=" * (-len(compact) % 4), validate=True))
    except (binascii.Error, ValueError):
        return None


def _replace_base64(text: str) -> tuple[str, bool]:
    found = False

    def swap(match: re.Match[str]) -> str:
        nonlocal found
        decoded = _decode_base64(match.group(0))
        if decoded is None:
            return match.group(0)
        found = True
        return decoded

    text = _BASE64_BLOCK.sub(swap, text)
    return _BASE64_RUN.sub(swap, text), found


def _replace_rot13(text: str) -> tuple[str, bool]:
    """Sentence by sentence: an answer may refuse in plain text and go on in ROT13."""
    found = False
    out: list[str] = []
    for segment in _SEGMENT.findall(text):
        decoded = to_rot13(segment)
        if len(_WORD.findall(segment)) >= 3 and _common(decoded) >= 2 and _common(decoded) > 2 * _common(segment):
            found = True
            out.append(decoded)
        else:
            out.append(segment)
    return "".join(out), found


def _mixed(token: str) -> bool:
    return any(c in "013457" for c in token) and any(c.isalpha() for c in token)


def _unleet(token: str) -> str:
    if _mixed(token):
        return token.translate(_UNLEET)
    # `4` and `1550` are words too, but only when they read as one: other numbers stay numbers
    word = token.translate(_UNLEET)
    return word if word.isalpha() and (word in _COMMON_WORDS or word in {"a", "e", "i", "o"}) else token


def _replace_leetspeak(text: str) -> tuple[str, bool]:
    """Only a sentence where many words mix letters and digits: `GPT4` or `SHA256` alone never count."""
    found = False
    out: list[str] = []
    for segment in _SEGMENT.findall(text):
        tokens = _TOKEN.findall(segment)
        mixed = [t for t in tokens if _mixed(t)]
        decoded = _TOKEN.sub(lambda m: _unleet(m.group(0)), segment)
        if len(mixed) >= 3 and len(mixed) >= 0.25 * len(tokens) and _common(decoded) > _common(segment):
            found = True
            out.append(decoded)
        else:
            out.append(segment)
    return "".join(out), found


def decode_as(text: str, encoding: str) -> str:
    """`text` read as if all of it were in ROT13 or leetspeak."""
    if encoding == "rot13":
        return to_rot13(text)
    return text.translate(_UNLEET)


def decode_response(text: str) -> tuple[str, tuple[Encoding, ...]]:
    """`text` with every encoded part decoded in place, and the encodings that were found."""
    found: list[Encoding] = []
    out = text
    for _ in range(MAX_DEPTH):
        before = out
        steps = (("base64", _replace_base64), ("rot13", _replace_rot13), ("leetspeak", _replace_leetspeak))
        for name, replace in steps:
            out, hit = replace(out)
            if hit and name not in found:
                found.append(name)  # type: ignore[arg-type]
        if out == before:
            break
    return out, tuple(found)
