"""Broken-English, SMS-shorthand & informal grammar normalizer (strictly non-NN).

Runs ONLY on English matching/understanding view (`norm.cleaned`), always keeping
`norm.raw` untouched. Repairs:
- SMS/chat abbreviations (`u`, `ur`, `r`, `pls/plz`, `abt`, `wat`, `wer`, `wen`, `hw`, `hoo`, `bcz`, `tmr`, `tdy`, `def`, `smry`)
- Accidental duplicate words (`tell tell me`, `the the`, `is is`)
- Common broken-English syntax (`what u mean X`, `who make X`, `how X work`,
  `weather today delhi`, `want know X`, `why sky blue`, `tell 5 joke`)
Guards protect math expressions (`r = 5`, `20 u`), code snippets, and Indic romanized cues.
"""

from __future__ import annotations

import re

_SHORTHAND_MAP: dict[str, str] = {
    "u": "you",
    "ur": "your",
    "urs": "yours",
    "plz": "please",
    "pls": "please",
    "thx": "thanks",
    "tnx": "thanks",
    "ty": "thank you",
    "abt": "about",
    "bcz": "because",
    "cuz": "because",
    "coz": "because",
    "wat": "what",
    "wht": "what",
    "waht": "what",
    "hwat": "what",
    "wer": "where",
    "whr": "where",
    "wher": "where",
    "wen": "when",
    "whn": "when",
    "hw": "how",
    "hoo": "who",
    "whos": "who is",
    "tel": "tell",
    "giv": "give",
    "gimme": "give me",
    "shw": "show",
    "wrk": "work",
    "tdy": "today",
    "tmr": "tomorrow",
    "tmrw": "tomorrow",
    "tmrrow": "tomorrow",
    "ystdy": "yesterday",
    "def": "define",
    "defn": "definition",
    "smry": "summary",
    "msg": "message",
    "diff": "difference",
    "info": "information",
    "pic": "picture",
    "idk": "i do not know",
    "wanna": "want to",
    "gonna": "going to",
    "gotta": "got to",
    "kinda": "kind of",
    "sorta": "sort of",
    "teh": "the",
    "nd": "and",
    "bc": "because",
    "rn": "right now",
}

_DUP_WORD_RE = re.compile(r"\b([a-z]{2,})\s+\1\b", re.IGNORECASE)
_CODE_OR_MATH_RE = re.compile(r"__\w+__|\)\.\w+\(|[=<>+\-*/^]{1,2}\s*\d|\d\s*[=<>+\-*/^]")

_GRAMMAR_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # "what you mean by X" / "what mean X" / "tell meaning X" -> "what is the meaning of X"
    (re.compile(r"\b(?:what\s+(?:you\s+|do\s+)?mean(?:\s+by|\s+of)?|tell\s+(?:me\s+)?meaning(?:\s+of)?)\s+([A-Za-z][A-Za-z\- ]{1,35})$", re.IGNORECASE), r"what is the meaning of \1"),
    # "who make X" / "who build X" / "who invent X" / "who discover X"
    (re.compile(r"\bwho\s+(?:make|makes|making)\s+", re.IGNORECASE), "who created "),
    (re.compile(r"\bwho\s+(?:build|builds|building)\s+", re.IGNORECASE), "who built "),
    (re.compile(r"\bwho\s+(?:invent|invents|inventing)\s+", re.IGNORECASE), "who invented "),
    (re.compile(r"\bwho\s+(?:discover|discovers|discovering)\s+", re.IGNORECASE), "who discovered "),
    (re.compile(r"\bwho\s+(?:write|writes|writing)\s+", re.IGNORECASE), "who wrote "),
    # "how X work" / "how work X" / "how X working" -> "how does X work"
    (re.compile(r"\bhow\s+work(?:s|ing)?\s+([A-Za-z][A-Za-z0-9 \-]{1,35})\s*[?.!]*$", re.IGNORECASE), r"how does \1 work"),
    (re.compile(r"\bhow\s+(?!does\b|do\b|did\b|to\b|can\b|many\b|much\b|far\b|old\b|tall\b|high\b|long\b|is\b|are\b|was\b)([a-z][a-z0-9 \-]{1,30})\s+(?:work|working)\s*[?.!]*$", re.IGNORECASE), r"how does \1 work"),
    # "weather today delhi" / "delhi weather how" / "how weather in delhi"
    (re.compile(r"^\s*(?:how\s+(?:is\s+)?|what\s+)?(?:the\s+)?weather\s+(today|tomorrow)\s+(?:in\s+)?([A-Za-z][A-Za-z \-]{1,28})\s*[?.!]*$", re.IGNORECASE), r"weather in \2 \1"),
    (re.compile(r"^\s*([A-Za-z][A-Za-z ]{1,24}?)\s+weather(?:\s+(today|tomorrow|now|how))?\s*[?.!]*$", re.IGNORECASE), r"weather in \1 \2"),
    (re.compile(r"^\s*how\s+(?:is\s+)?weather\s+(?:in\s+|at\s+|for\s+)?([A-Za-z][A-Za-z \-]{1,28})\s*[?.!]*$", re.IGNORECASE), r"weather in \1"),
    # "want know X" / "i want learn X" / "say me about X"
    (re.compile(r"^\s*(?:i\s+)?want\s+(?:to\s+)?(?:know|learn)(?:\s+about)?\s+(.+)$", re.IGNORECASE), r"tell me about \1"),
    (re.compile(r"\bsay\s+me\s+(?:about\s+)?", re.IGNORECASE), "tell me about "),
    (re.compile(r"\btell\s+(?:about\s+)([A-Za-z])", re.IGNORECASE), r"tell me about \1"),
    # "where X born" -> "where was X born"
    (re.compile(r"\bwhere\s+(?!was\b|is\b|were\b|did\b)([A-Za-z][A-Za-z \-]{1,28})\s+born\b", re.IGNORECASE), r"where was \1 born"),
    # "when X born" -> "when was X born"
    (re.compile(r"\bwhen\s+(?!was\b|is\b|were\b|did\b)([A-Za-z][A-Za-z \-]{1,28})\s+born\b", re.IGNORECASE), r"when was \1 born"),
    # "why sky blue" / "why grass green" -> "why is sky blue"
    (re.compile(r"^\s*why\s+(?!is\b|are\b|was\b|were\b|does\b|do\b|did\b|can\b|would\b|should\b)([a-z]+)\s+(blue|green|red|white|black|dark|bright|hot|cold|wet|dry|big|small|important|famous|useful|round|flat|salty)\s*[?.!]*$", re.IGNORECASE), r"why is \1 \2"),
    # "tell me 7 joke" -> "tell me 7 jokes" / "in 1000 word" -> "in 1000 words"
    (re.compile(r"\b(\d+)\s+joke\b", re.IGNORECASE), r"\1 jokes"),
    (re.compile(r"\b(\d+)\s+word\b", re.IGNORECASE), r"\1 words"),
    # "what capital of X" / "capital X"
    (re.compile(r"^\s*(?:what\s+)?capital\s+(?!of\b)([A-Za-z][A-Za-z \-]{1,28})\s*[?.!]*$", re.IGNORECASE), r"capital of \1"),
    # "time now" / "what time now"
    (re.compile(r"^\s*(?:what\s+)?time\s+(?:is\s+)?(?:now|right now)\s*[?.!]*$", re.IGNORECASE), "what time is it"),
)


def repair_broken_english(text: str) -> tuple[str, list[tuple[str, str]]]:
    """Repair informal shorthand, repeated words, and broken-English query grammar."""
    raw = (text or "").strip()
    if not raw or _CODE_OR_MATH_RE.search(raw):
        return raw, []
    # Never alter quoted titles or multiline pasted payloads.
    if "\n" in raw or len(raw.split()) > 60:
        return raw, []
    # Preserve Romanized Hindi/Gujarati turns.
    if re.search(r"\b(?:hai|hain|kya|kaise|chhe|che|kem|cho|namaste|batao|bataiye|havaman|mausam|varsad|mera|maru)\b", raw, re.IGNORECASE):
        return raw, []

    changes: list[tuple[str, str]] = []

    def _expand_tok(m: re.Match[str]) -> str:
        tok = m.group(0)
        low = tok.casefold()
        # Keep uppercase single-letter physics/chem symbols or math vars like "U" / "R" untouched.
        if len(tok) == 1 and tok.isupper():
            return tok
        rep = _SHORTHAND_MAP.get(low)
        if rep is None:
            return tok
        # Avoid expanding "u" right after a digit ("20 u" atomic mass unit!).
        if low == "u" and m.start() >= 2 and raw[: m.start()].rstrip()[-1:].isdigit():
            return tok
        # Avoid expanding "def" in Python function syntax ("def foo(").
        if low == "def" and "(" in raw:
            return tok
        # Avoid expanding "r" unless clear ("u r").
        changes.append((tok, rep))
        return rep

    out = re.sub(r"\b[A-Za-z]{1,8}\b", _expand_tok, raw)
    # Expand "r" only in clear pronoun-verb contexts ("you r", "they r", "we r", "where r").
    r_fixed = re.sub(r"\b(you|we|they|where|what|who|how)\s+r\b", r"\1 are", out, flags=re.IGNORECASE)
    if r_fixed != out:
        changes.append(("r", "are"))
        out = r_fixed

    # Collapse accidental doubled words (except quoted titles).
    if '"' not in out and "“" not in out:
        deduped = _DUP_WORD_RE.sub(r"\1", out)
        if deduped != out:
            changes.append(("dup_word", "deduped"))
            out = deduped

    # Apply broken-English grammar normalization rules.
    for pat, repl in _GRAMMAR_PATTERNS:
        new_out, n = pat.subn(repl, out, count=1)
        if n and new_out.strip() != out.strip():
            # Clean trailing dangling space left by optional weather group.
            new_out = re.sub(r"\s+", " ", new_out).strip()
            new_out = re.sub(r"\s+how$", "", new_out, flags=re.IGNORECASE).strip()
            changes.append(("grammar", f"{out} -> {new_out}"))
            out = new_out

    return out.strip(), changes
