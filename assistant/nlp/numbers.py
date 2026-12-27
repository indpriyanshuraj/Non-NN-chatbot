"""English number-word to numeric parser shared by length control and maths."""

from __future__ import annotations

import re

_UNITS: dict[str, int] = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
}
_TENS: dict[str, int] = {
    "twenty": 20, "thirty": 30, "forty": 40, "fourty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
_SCALES: dict[str, int] = {
    "hundred": 100,
    "thousand": 1000,
    "million": 1_000_000,
}
_ALL_NUM_WORDS = set(_UNITS) | set(_TENS) | set(_SCALES) | {"a", "an", "and", "dozen", "half"}

_NUM_PHRASE_RE = re.compile(
    r"\b(?:(?:half\s+a\s+(?:hundred|thousand|page)|a\s+couple\s+of|a\s+few|a\s+dozen|"
    r"(?:(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|"
    r"twenty|thirty|forty|fourty|fifty|sixty|seventy|eighty|ninety|a|an|hundred|thousand|million|dozen)(?:[\s\-]+(?:and[\s\-]+)?|$))+))\b",
    re.IGNORECASE,
)


def parse_number_words(phrase: str) -> int | None:
    """Parse an English word-number phrase like 'two hundred and fifty' -> 250."""
    low = re.sub(r"[-]+", " ", phrase.casefold()).strip()
    if not low:
        return None
    if low.isdigit():
        return int(low)
    if low == "half a hundred":
        return 50
    if low == "half a thousand":
        return 500
    if low == "a couple of":
        return 2
    if low == "a few":
        return 3
    if low == "a dozen":
        return 12

    tokens = low.split()
    if not tokens:
        return None
    # Reject bare "a"/"an"/"and"
    if all(t in {"a", "an", "and"} for t in tokens):
        return None
    if not any(t in _UNITS or t in _TENS or t in _SCALES or t == "dozen" for t in tokens):
        return None

    total = 0
    current = 0
    saw_value = False
    for tok in tokens:
        if tok == "and":
            continue
        if tok in {"a", "an"}:
            current = max(current, 1) if not saw_value else current
            continue
        if tok in _UNITS:
            current += _UNITS[tok]
            saw_value = True
        elif tok in _TENS:
            current += _TENS[tok]
            saw_value = True
        elif tok == "dozen":
            current = (current or 1) * 12
            saw_value = True
        elif tok == "hundred":
            current = (current or 1) * 100
            saw_value = True
        elif tok in {"thousand", "million"}:
            total += (current or 1) * _SCALES[tok]
            current = 0
            saw_value = True
        else:
            return None
    return (total + current) if saw_value else None


def normalize_word_numbers(text: str) -> str:
    """Replace standalone English number-word phrases with digits (keeps prose intact)."""
    # Protect common non-count idioms like "a hundred" ONLY when followed by a countable unit or math op,
    # or multi-word / explicit number words (never replace plain article "a" or "one" mid-story arbitrarily).
    def repl(match: re.Match[str]) -> str:
        raw = match.group(0).strip()
        if raw.casefold() in {"a", "an", "and"}:
            return match.group(0)
        val = parse_number_words(raw)
        if val is None:
            return match.group(0)
        return str(val)

    # First replace explicit multi-word phrases & "half a hundred/thousand".
    out = re.sub(
        r"\b(half\s+a\s+(?:hundred|thousand)|a\s+couple\s+of|a\s+few|a\s+dozen)\b",
        repl,
        text,
        flags=re.IGNORECASE,
    )
    # Replace word-numbers directly before length units or math operators/keywords.
    unit_pat = re.compile(
        r"\b((?:(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|"
        r"twenty|thirty|forty|fourty|fifty|sixty|seventy|eighty|ninety|a|an)(?:[\s\-]+(?:and[\s\-]+)?(?:hundred|thousand|million|one|two|three|four|five|six|seven|eight|nine|twenty|thirty|forty|fourty|fifty|sixty|seventy|eighty|ninety))*)"
        r"|(?:hundred|thousand|million))"
        r"(?=\s+(?:words?|wrods?|wrds?|sentences?|sentenses?|sents?|paragraphs?|paragrafs?|paras?|lines?|chars?|characters?|pages?|%|percent(?:age)?|plus|minus|times|multiplied|divided|divide|to\s+the\s+power|squared|cubed|factorial)\b)",
        re.IGNORECASE,
    )
    out = unit_pat.sub(repl, out)
    # Also handle word-number directly after math verbs/ops like "plus five", "divide by two", "power of three".
    after_math_pat = re.compile(
        r"(\b(?:plus|minus|times|by|of|and|equals)\s+)"
        r"((?:(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|"
        r"twenty|thirty|forty|fourty|fifty|sixty|seventy|eighty|ninety)(?:[\s\-]+(?:hundred|thousand|one|two|three|four|five|six|seven|eight|nine))?))\b",
        re.IGNORECASE,
    )
    out = after_math_pat.sub(lambda m: m.group(1) + str(parse_number_words(m.group(2)) if parse_number_words(m.group(2)) is not None else m.group(2)), out)
    # Handle "a hundred words" / "a thousand words"
    out = re.sub(
        r"\b(a|an)\s+(hundred|thousand)\b",
        lambda m: "100" if m.group(2).casefold() == "hundred" else "1000",
        out,
        flags=re.IGNORECASE,
    )
    return out
