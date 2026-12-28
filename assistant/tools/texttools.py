"""Local text tools: counting, palindromes, anagrams, transforms, hashing and emoji.

Ported from the Aira rule engine (count / palindrome / anagram / textops /
tool-hash) so the assistant can answer them without any network call.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter

_EMOJI_CLASS = (
    "\U0001F000-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U00002B00-\U00002BFF"
    "\U00002190-\U000021FF"
)
# One emoji per match: a base pictograph plus any variation selector / skin-tone
# modifier / ZWJ join that belongs to it, but never two separate emoji in a row.
EMOJI_RE = re.compile(
    f"[{_EMOJI_CLASS}]"
    "(?:\U0000FE0F|\U0001F3FB-\U0001F3FF)?"
    "(?:\U0000200D[\U0001F000-\U0001FAFF])*",
    flags=re.UNICODE,
)

_WORD_RE = re.compile(r"[A-Za-z][A-Za-z'’\-]*", re.UNICODE)
_QUOTED_RE = re.compile(r"[\"“'‘]([^\"”'’]{1,400})[\"”'’]")
_AFTER_VERB_RE = re.compile(
    r"(?:count|number of|how many)\s+(words?|letters?|characters?|vowels?|consonants?|lines?|emojis?|emojis)\s+"
    r"(?:are\s+)?(?:in|does|do|of)?\s*(.+)$",
    re.IGNORECASE | re.DOTALL,
)
_PALINDROME_RE = re.compile(
    r"(?:is\s+(.+?)\s+(?:a\s+)?palindrome|check\s+(?:if\s+)?(.+?)\s+(?:is\s+)?(?:a\s+)?palindrome|palindrome\s+(?:for|of)?\s*(.+)$)",
    re.IGNORECASE | re.DOTALL,
)
_ANAGRAM_RE = re.compile(r"are\s+(.+?)\s+and\s+(.+?)\s+anagrams?", re.IGNORECASE)
_TRANSFORM_RE = re.compile(
    r"^(uppercase|upper case|lowercase|lower case|reverse|sort the lines|sort lines|"
    r"remove duplicate lines|dedupe lines|capitalize|title case)\s+"
    r"(?:(?:this|the)\s+)?(?:text|string|lines)?\s*(?:[:\-]|\bof\b)?\s*(.+)$",
    re.IGNORECASE | re.DOTALL,
)
_HASH_RE = re.compile(
    r"\b(sha-?256|sha-?1|sha-?512|md5)\s+(?:hash\s+)?(?:of|for)\s+(.+)$", re.IGNORECASE
)
_COUNT_CHAR_RE = re.compile(
    r"(?:count|number of|how many(?:\s+times)?)\s+(?:the\s+)?(?:letter|character|char)\s+"
    r"[\"\'‘’]?([A-Za-z0-9])[\"\'‘’]?\s*(?:in|appears?\s+in|occurs?\s+in|does)\s*(.+)$",
    re.IGNORECASE | re.DOTALL,
)
_COUNT_CHAR_SHORT_RE = re.compile(
    r"how many\s+[\"\'‘’]?([A-Za-z0-9])[\"\'‘’]?s(?![A-Za-z])\s+(?:are\s+)?(?:in|does)\s+(.+)$",
    re.IGNORECASE | re.DOTALL,
)
_STRIP_EMOJI_RE = re.compile(r"(?:remove|strip|delete)\s+(?:the\s+)?emojis?\s+from\s+(.+)$", re.IGNORECASE)
_COUNT_EMOJI_RE = re.compile(r"how many emojis?\s+(?:are\s+)?(?:in|does)\s+(.+)$", re.IGNORECASE)


def _strip_quotes(text: str) -> str:
    t = text.strip()
    m = _QUOTED_RE.fullmatch(t)
    if m:
        return m.group(1).strip()
    return t.rstrip(" ?!.")


def count_text(kind: str, text: str) -> int:
    k = kind.casefold().rstrip("s")
    if k == "word":
        return len(_WORD_RE.findall(text))
    if k == "line":
        return len([line for line in text.splitlines() if line.strip()])
    if k == "character":
        return len(text)
    if k == "letter":
        return sum(1 for ch in text if ch.isalpha())
    if k == "vowel":
        return sum(1 for ch in text.casefold() if ch in "aeiou")
    if k == "consonant":
        return sum(1 for ch in text.casefold() if ch.isalpha() and ch not in "aeiou")
    if k == "emoji":
        return len(EMOJI_RE.findall(text))
    return 0


def is_palindrome(text: str) -> bool:
    cleaned = [ch.casefold() for ch in text if ch.isalnum()]
    return bool(cleaned) and cleaned == cleaned[::-1]


def are_anagrams(first: str, second: str) -> bool:
    def norm(value: str) -> Counter[str]:
        return Counter(ch for ch in value.casefold() if ch.isalnum())

    a, b = norm(first), norm(second)
    return bool(a) and a == b


def transform_text(op: str, text: str) -> str:
    key = op.casefold()
    if key in {"uppercase", "upper case"}:
        return text.upper()
    if key in {"lowercase", "lower case"}:
        return text.lower()
    if key in {"capitalize", "title case"}:
        return text.title()
    if key == "reverse":
        return text[::-1]
    if key in {"sort the lines", "sort lines"}:
        return "\n".join(sorted(line for line in text.splitlines() if line.strip()))
    if key in {"remove duplicate lines", "dedupe lines"}:
        seen: set[str] = set()
        out: list[str] = []
        for line in text.splitlines():
            if line.strip() and line not in seen:
                seen.add(line)
                out.append(line)
        return "\n".join(out)
    return text


def hash_text(algo: str, text: str) -> str:
    key = algo.casefold().replace("-", "")
    if key == "md5":
        return hashlib.md5(text.encode("utf-8")).hexdigest()
    if key == "sha1":
        return hashlib.sha1(text.encode("utf-8")).hexdigest()
    if key == "sha512":
        return hashlib.sha512(text.encode("utf-8")).hexdigest()
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def strip_emojis(text: str) -> str:
    return re.sub(r"\s+", " ", EMOJI_RE.sub("", text)).strip()


def count_emojis(text: str) -> int:
    return len(EMOJI_RE.findall(text))


def emoji_inventory(text: str) -> list[tuple[str, int]]:
    return Counter(EMOJI_RE.findall(text)).most_common()


def parse_text_tool(raw: str) -> dict[str, object] | None:
    """Parse a local text-tool request into {tool, ...} or return None."""
    text = raw.strip()
    m = _STRIP_EMOJI_RE.search(text)
    if m:
        return {"tool": "strip_emoji", "text": _strip_quotes(m.group(1))}
    m = _COUNT_EMOJI_RE.search(text)
    if m:
        return {"tool": "count_emoji", "text": _strip_quotes(m.group(1))}
    m = _PALINDROME_RE.search(text)
    if m:
        value = next((g for g in m.groups() if g), "")
        return {"tool": "palindrome", "text": _strip_quotes(value)}
    m = _ANAGRAM_RE.search(text)
    if m:
        return {"tool": "anagram", "first": _strip_quotes(m.group(1)), "second": _strip_quotes(m.group(2))}
    m = _HASH_RE.search(text)
    if m:
        return {"tool": "hash", "algo": m.group(1), "text": _strip_quotes(m.group(2))}
    m = _TRANSFORM_RE.search(text)
    if m:
        return {"tool": "transform", "op": m.group(1), "text": _strip_quotes(m.group(2))}
    m = _COUNT_CHAR_RE.search(text) or _COUNT_CHAR_SHORT_RE.search(text)
    if m:
        return {"tool": "count_char", "char": m.group(1), "text": _strip_quotes(m.group(2))}
    m = _AFTER_VERB_RE.search(text)
    if m:
        return {"tool": "count", "kind": m.group(1), "text": _strip_quotes(m.group(2))}
    return None


def count_char(char: str, text: str) -> int:
    """Case-insensitive count of one character inside text."""
    if not char:
        return 0
    return text.casefold().count(char.casefold())
