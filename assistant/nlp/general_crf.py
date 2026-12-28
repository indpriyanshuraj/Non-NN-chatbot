"""General BIO Linear-Chain CRF for query slot tagging (CITY, DATE, COUNT, STYLE, NEG, ENTITY).

Uses pure-Python exact log-space Forward-Backward training + Viterbi decoding
enriched with POS tags from our built-in 16k `assistant.nlp.lexicon`, word shapes,
affixes, and cue windows. Strictly non-neural, < 1 MB RAM, < 1 ms per utterance.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from assistant.nlp.lexicon import lookup_pos

_TOK_RE = re.compile(r"[A-Za-z0-9'\-]+|[:,;?.!]")

GEN_TAGS: tuple[str, ...] = (
    "O",
    "B-CITY", "I-CITY",
    "B-DATE", "I-DATE",
    "B-COUNT",
    "B-STYLE",
    "B-NEG",
    "B-ENTITY", "I-ENTITY",
)
_TAG_ID = {t: i for i, t in enumerate(GEN_TAGS)}
_K = len(GEN_TAGS)
_NEG_INF = -1e18

_CITY_CUES = frozenset({"in", "at", "for", "around", "near", "city", "weather", "wheater", "weater", "forecast", "temperature"})
_ENTITY_CUES = frozenset({"about", "of", "define", "definition", "meaning", "compare", "contrast", "vs", "versus", "invented", "created", "discovered", "is", "was", "does"})
_DATE_WORDS = frozenset({"today", "tomorrow", "tonight", "yesterday", "weekend", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "now"})
_STYLE_WORDS = frozenset({"concise", "brief", "briefly", "short", "detailed", "simple", "simply", "formal", "informal", "casual", "friendly", "academic", "bullet", "bullets"})
_NEG_WORDS = frozenset({"not", "never", "no", "dont", "don't", "without", "avoid", "except", "stop"})
_COUNT_WORDS = frozenset({"one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"})
_NON_ENTITY = frozenset({"the", "a", "an", "my", "your", "our", "me", "you", "it", "this", "that", "please", "thanks", "thanks!", "if", "possible", "weather", "wheater", "forecast", "joke", "jokes", "news", "latest", "city", "today", "tomorrow", "tonight", "capital", "population", "meaning", "definition", "what", "who", "when", "where", "why", "how", "and", "or"})


def _logsumexp(vals: list[float]) -> float:
    m = max(vals)
    if m <= _NEG_INF / 2:
        return _NEG_INF
    return m + math.log(sum(math.exp(v - m) for v in vals))


def _word_shape(w: str) -> str:
    if not w:
        return ""
    out = []
    for ch in w[:8]:
        if ch.isupper():
            out.append("X")
        elif ch.islower():
            out.append("x")
        elif ch.isdigit():
            out.append("d")
        else:
            out.append(ch)
    return "".join(out)


def _gen_features(tokens: list[str], pos_seq: list[str], i: int) -> list[str]:
    w = tokens[i]
    low = w.casefold()
    pos = pos_seq[i]
    p1 = tokens[i - 1].casefold() if i > 0 else "<BOS>"
    p2 = tokens[i - 2].casefold() if i > 1 else "<BOS2>"
    n1 = tokens[i + 1].casefold() if i + 1 < len(tokens) else "<EOS>"
    feats = [
        "bias",
        f"w={low}",
        f"pos={pos}",
        f"p1={p1}",
        f"p2={p2}",
        f"n1={n1}",
        f"p1_pos={pos_seq[i - 1] if i > 0 else 'BOS'}",
        f"n1_pos={pos_seq[i + 1] if i + 1 < len(tokens) else 'EOS'}",
        f"shape={_word_shape(w)}",
        f"pref3={low[:3]}",
        f"suff3={low[-3:]}",
        f"is_title={int(w[:1].isupper() and w[1:].islower())}",
        f"is_digit={int(w.isdigit())}",
        f"is_count_w={int(low in _COUNT_WORDS)}",
        f"is_date={int(low in _DATE_WORDS)}",
        f"is_style={int(low in _STYLE_WORDS)}",
        f"is_neg={int(low in _NEG_WORDS)}",
        f"is_stop={int(low in _NON_ENTITY)}",
        f"p1_city_cue={int(p1 in _CITY_CUES)}",
        f"p1_ent_cue={int(p1 in _ENTITY_CUES)}",
        f"bos={int(i == 0)}",
    ]
    if p1 == "my" and i >= 2:
        feats.append(f"p2={p2}|my")
    for back in range(1, min(4, i + 1)):
        bw = tokens[i - back].casefold()
        if bw in {"weather", "wheater", "weater", "forecast", "temperature", "city"}:
            feats.append("win_weather=1")
            break
    for back in range(1, min(4, i + 1)):
        bw = tokens[i - back].casefold()
        if bw in {"define", "meaning", "definition", "compare", "contrast", "capital", "invented", "created", "discovered", "about"}:
            feats.append(f"win_ent={bw}")
            break
    return feats


def _lbl(pairs: list[tuple[str, str]]) -> tuple[list[str], list[str]]:
    return ([w for w, _ in pairs], [t for _, t in pairs])


# Strictly disjoint from eval/general_crf_eval.jsonl.
_TRAIN_DATA: tuple[tuple[list[str], list[str]], ...] = (
    _lbl([("weather", "O"), ("in", "O"), ("Mumbai", "B-CITY"), ("today", "B-DATE")]),
    _lbl([("forecast", "O"), ("for", "O"), ("New", "B-CITY"), ("York", "I-CITY"), ("tomorrow", "B-DATE")]),
    _lbl([("temperature", "O"), ("at", "O"), ("London", "B-CITY"), ("tonight", "B-DATE")]),
    _lbl([("weather", "O"), ("in", "O"), ("my", "O"), ("city", "O"), ("Pune", "B-CITY")]),
    _lbl([("wheater", "O"), ("for", "O"), ("Tokyo", "B-CITY"), ("weekend", "B-DATE")]),
    _lbl([("check", "O"), ("weather", "O"), ("in", "O"), ("San", "B-CITY"), ("Francisco", "I-CITY")]),
    _lbl([("give", "O"), ("me", "O"), ("5", "B-COUNT"), ("jokes", "O")]),
    _lbl([("return", "O"), ("3", "B-COUNT"), ("quotes", "O"), ("please", "O")]),
    _lbl([("tell", "O"), ("me", "O"), ("seven", "B-COUNT"), ("facts", "O"), ("about", "O"), ("Mars", "B-ENTITY")]),
    _lbl([("top", "O"), ("4", "B-COUNT"), ("headlines", "O"), ("today", "B-DATE")]),
    _lbl([("define", "O"), ("resilience", "B-ENTITY"), ("simply", "B-STYLE")]),
    _lbl([("meaning", "O"), ("of", "O"), ("ephemeral", "B-ENTITY")]),
    _lbl([("definition", "O"), ("of", "O"), ("gravity", "B-ENTITY"), ("concise", "B-STYLE")]),
    _lbl([("explain", "O"), ("photosynthesis", "B-ENTITY"), ("brief", "B-STYLE")]),
    _lbl([("explain", "O"), ("quantum", "B-ENTITY"), ("mechanics", "I-ENTITY"), ("detailed", "B-STYLE")]),
    _lbl([("compare", "O"), ("Rust", "B-ENTITY"), ("and", "O"), ("Go", "B-ENTITY")]),
    _lbl([("contrast", "O"), ("Solar", "B-ENTITY"), ("power", "I-ENTITY"), ("and", "O"), ("Wind", "B-ENTITY")]),
    _lbl([("capital", "O"), ("of", "O"), ("France", "B-ENTITY")]),
    _lbl([("who", "O"), ("invented", "O"), ("radio", "B-ENTITY")]),
    _lbl([("who", "O"), ("created", "O"), ("Linux", "B-ENTITY")]),
    _lbl([("do", "O"), ("not", "B-NEG"), ("search", "O"), ("web", "O"), ("be", "O"), ("brief", "B-STYLE")]),
    _lbl([("without", "B-NEG"), ("jargon", "O"), ("describe", "O"), ("DNA", "B-ENTITY"), ("formal", "B-STYLE")]),
    _lbl([("never", "B-NEG"), ("skip", "O"), ("steps", "O"), ("solve", "O"), ("this", "O")]),
    _lbl([("tell", "O"), ("me", "O"), ("about", "O"), ("Marie", "B-ENTITY"), ("Curie", "I-ENTITY"), ("short", "B-STYLE")]),
    _lbl([("weather", "O"), ("in", "O"), ("Jaipur", "B-CITY"), ("on", "O"), ("Monday", "B-DATE")]),
    _lbl([("avoid", "B-NEG"), ("spoilers", "O"), ("about", "O"), ("Dune", "B-ENTITY")]),
    _lbl([("make", "O"), ("it", "O"), ("2", "B-COUNT"), ("sentences", "O"), ("academic", "B-STYLE")]),
    _lbl([("forecast", "O"), ("in", "O"), ("Berlin", "B-CITY"), ("tomorrow", "B-DATE")]),
    _lbl([("what", "O"), ("is", "O"), ("the", "O"), ("capital", "O"), ("of", "O"), ("Japan", "B-ENTITY")]),
    _lbl([("don't", "B-NEG"), ("use", "O"), ("bullets", "B-STYLE"), ("about", "O"), ("Coffee", "B-ENTITY")]),
)


@dataclass
class GeneralSlots:
    cities: list[str] = field(default_factory=list)
    dates: list[str] = field(default_factory=list)
    counts: list[str] = field(default_factory=list)
    styles: list[str] = field(default_factory=list)
    negations: list[str] = field(default_factory=list)
    entities: list[str] = field(default_factory=list)
    tags: list[tuple[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "cities": self.cities,
            "dates": self.dates,
            "counts": self.counts,
            "styles": self.styles,
            "negations": self.negations,
            "entities": self.entities,
        }


class GeneralSlotCRF:
    """Exact log-space Linear-Chain CRF for general utterance slot extraction."""

    def __init__(self, *, epochs: int = 38, lr: float = 0.25, l2: float = 0.02) -> None:
        self.feat_id: dict[str, int] = {}
        self.w_emit: list[list[float]] = []
        self.w_trans: list[list[float]] = [[0.0] * _K for _ in range(_K)]
        self.w_start: list[float] = [0.0] * _K
        self.w_end: list[float] = [0.0] * _K
        self._fit(_TRAIN_DATA, epochs=epochs, lr=lr, l2=l2)

    def _encode(self, tokens: list[str], *, freeze: bool) -> list[list[int]]:
        pos_seq = [lookup_pos(tok) for tok in tokens]
        out: list[list[int]] = []
        for i in range(len(tokens)):
            ids: list[int] = []
            for f in _gen_features(tokens, pos_seq, i):
                fid = self.feat_id.get(f)
                if fid is None:
                    if freeze:
                        continue
                    fid = len(self.feat_id)
                    self.feat_id[f] = fid
                    self.w_emit.append([0.0] * _K)
                ids.append(fid)
            out.append(ids)
        return out

    def _fit(
        self,
        data: tuple[tuple[list[str], list[str]], ...],
        *,
        epochs: int,
        lr: float,
        l2: float,
    ) -> None:
        encoded = [(self._encode(toks, freeze=False), [_TAG_ID[t] for t in tags]) for toks, tags in data]
        n = len(encoded)
        for _ in range(epochs):
            g_emit: dict[int, list[float]] = {}
            g_trans = [[0.0] * _K for _ in range(_K)]
            g_start = [0.0] * _K
            g_end = [0.0] * _K

            for f_seq, y_seq in encoded:
                t_len = len(y_seq)
                emit = [[sum(self.w_emit[fid][k] for fid in f_seq[t]) for k in range(_K)] for t in range(t_len)]
                # Forward pass (log-space)
                alpha = [[_NEG_INF] * _K for _ in range(t_len)]
                for k in range(_K):
                    alpha[0][k] = self.w_start[k] + emit[0][k]
                for t in range(1, t_len):
                    for k in range(_K):
                        alpha[t][k] = emit[t][k] + _logsumexp([alpha[t - 1][j] + self.w_trans[j][k] for j in range(_K)])
                log_z = _logsumexp([alpha[t_len - 1][k] + self.w_end[k] for k in range(_K)])
                # Backward pass (log-space)
                beta = [[_NEG_INF] * _K for _ in range(t_len)]
                for k in range(_K):
                    beta[t_len - 1][k] = self.w_end[k]
                for t in range(t_len - 2, -1, -1):
                    for j in range(_K):
                        beta[t][j] = _logsumexp([self.w_trans[j][k] + emit[t + 1][k] + beta[t + 1][k] for k in range(_K)])

                # Expected vs empirical counts
                for k in range(_K):
                    p0 = math.exp(alpha[0][k] + beta[0][k] - log_z)
                    g_start[k] += (1.0 if y_seq[0] == k else 0.0) - p0
                    pe = math.exp(alpha[t_len - 1][k] + beta[t_len - 1][k] - log_z)
                    g_end[k] += (1.0 if y_seq[t_len - 1] == k else 0.0) - pe
                for t in range(t_len):
                    for k in range(_K):
                        pt = math.exp(alpha[t][k] + beta[t][k] - log_z)
                        diff = (1.0 if y_seq[t] == k else 0.0) - pt
                        if abs(diff) > 1e-9:
                            for fid in f_seq[t]:
                                row = g_emit.get(fid)
                                if row is None:
                                    row = [0.0] * _K
                                    g_emit[fid] = row
                                row[k] += diff
                for t in range(1, t_len):
                    for j in range(_K):
                        for k in range(_K):
                            pjk = math.exp(alpha[t - 1][j] + self.w_trans[j][k] + emit[t][k] + beta[t][k] - log_z)
                            g_trans[j][k] += (1.0 if (y_seq[t - 1] == j and y_seq[t] == k) else 0.0) - pjk

            scale = lr / n
            for fid, row in g_emit.items():
                we = self.w_emit[fid]
                for k in range(_K):
                    we[k] += scale * row[k] - lr * l2 * we[k]
            for j in range(_K):
                self.w_start[j] += scale * g_start[j] - lr * l2 * self.w_start[j]
                self.w_end[j] += scale * g_end[j] - lr * l2 * self.w_end[j]
                for k in range(_K):
                    self.w_trans[j][k] += scale * g_trans[j][k] - lr * l2 * self.w_trans[j][k]

    def tag_tokens(self, tokens: list[str]) -> list[str]:
        if not tokens:
            return []
        f_seq = self._encode(tokens, freeze=True)
        t_len = len(tokens)
        emit = [[sum(self.w_emit[fid][k] for fid in f_seq[t]) for k in range(_K)] for t in range(t_len)]
        dp = [[_NEG_INF] * _K for _ in range(t_len)]
        bp = [[0] * _K for _ in range(t_len)]
        for k in range(_K):
            dp[0][k] = self.w_start[k] + emit[0][k]
        for t in range(1, t_len):
            for k in range(_K):
                best_j = 0
                best_s = _NEG_INF
                for j in range(_K):
                    sc = dp[t - 1][j] + self.w_trans[j][k]
                    if sc > best_s:
                        best_s = sc
                        best_j = j
                dp[t][k] = best_s + emit[t][k]
                bp[t][k] = best_j
        best_last = max(range(_K), key=lambda k: dp[t_len - 1][k] + self.w_end[k])
        ids = [best_last]
        for t in range(t_len - 1, 0, -1):
            ids.append(bp[t][ids[-1]])
        ids.reverse()
        return [GEN_TAGS[i] for i in ids]

    def extract(self, text: str) -> GeneralSlots:
        tokens = _TOK_RE.findall(text or "")
        tags = self.tag_tokens(tokens)
        slots = GeneralSlots(tags=list(zip(tokens, tags)))

        cur_label = ""
        cur_words: list[str] = []

        def _flush() -> None:
            nonlocal cur_label, cur_words
            if not cur_label or not cur_words:
                cur_label, cur_words = "", []
                return
            span = " ".join(w for w in cur_words if any(ch.isalnum() for ch in w)).strip()
            if not span:
                cur_label, cur_words = "", []
                return
            if cur_label == "CITY":
                slots.cities.append(span)
            elif cur_label == "DATE":
                slots.dates.append(span)
            elif cur_label == "COUNT":
                slots.counts.append(span)
            elif cur_label == "STYLE":
                slots.styles.append(span)
            elif cur_label == "NEG":
                slots.negations.append(span)
            elif cur_label == "ENTITY":
                slots.entities.append(span)
            cur_label, cur_words = "", []

        for tok, tag in zip(tokens, tags):
            if tag.startswith("B-"):
                _flush()
                cur_label = tag[2:]
                cur_words = [tok]
            elif tag.startswith("I-") and tag[2:] == cur_label:
                cur_words.append(tok)
            else:
                _flush()
        _flush()
        return slots


_DEFAULT_GENERAL_CRF: GeneralSlotCRF | None = None


def get_general_crf() -> GeneralSlotCRF:
    global _DEFAULT_GENERAL_CRF
    if _DEFAULT_GENERAL_CRF is None:
        _DEFAULT_GENERAL_CRF = GeneralSlotCRF()
    return _DEFAULT_GENERAL_CRF
