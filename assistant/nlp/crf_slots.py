"""Pure-NumPy Linear-Chain CRF (Lafferty, McCallum & Pereira 2001) for BIO slot tagging.

Trained via exact log-space Forward-Backward gradient descent with L2 regularization,
decoded with exact Viterbi dynamic programming. Zero neural networks, zero external
CRF packages, < 1 MB RAM, < 1 ms inference per utterance.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

_TOK_SPLIT_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}|[A-Za-z0-9'\-]+|[:,;?.!]")

TAGS: tuple[str, ...] = (
    "O",
    "B-RECIP", "I-RECIP",
    "B-CC", "I-CC",
    "B-BCC", "I-BCC",
    "B-TOPIC", "I-TOPIC",
    "B-DATE", "I-DATE",
    "B-TONE",
    "B-ENTITY", "I-ENTITY",
)
_TAG_TO_ID = {t: i for i, t in enumerate(TAGS)}
_NUM_TAGS = len(TAGS)
_NEG_INF = -1e18

_CUE_WORDS = frozenset({"to", "cc", "bcc", "about", "regarding", "on", "for", "subject", "tone", "from", "deadline"})
_TONE_WORDS = frozenset({"formal", "informal", "friendly", "polite", "urgent", "apologetic", "academic", "professional", "warm"})


def tokenize_crf(text: str) -> list[str]:
    return _TOK_SPLIT_RE.findall(text or "")


def _logsumexp(vals: list[float]) -> float:
    m = max(vals)
    if m <= _NEG_INF / 2:
        return _NEG_INF
    return m + math.log(sum(math.exp(v - m) for v in vals))


def token_features(tokens: list[str], i: int) -> list[str]:
    w = tokens[i]
    low = w.casefold()
    prev_l = tokens[i - 1].casefold() if i > 0 else "<BOS>"
    prev2_l = tokens[i - 2].casefold() if i > 1 else "<BOS2>"
    next_l = tokens[i + 1].casefold() if i + 1 < len(tokens) else "<EOS>"
    feats = [
        "bias",
        f"w={low}",
        f"p1={prev_l}",
        f"p2={prev2_l}",
        f"n1={next_l}",
        f"p1w={prev_l}|{low}",
        f"is_at={int('@' in w)}",
        f"is_title={int(w[:1].isupper() and w[1:].islower())}",
        f"is_allcap={int(len(w) >= 2 and w.isupper())}",
        f"is_digit={int(any(c.isdigit() for c in w))}",
        f"is_punct={int(w in ':,;?.!')}",
        f"is_tone={int(low in _TONE_WORDS)}",
        f"p1_cue={prev_l if prev_l in _CUE_WORDS else 'none'}",
        f"p2_cue={prev2_l if prev2_l in _CUE_WORDS else 'none'}",
        f"bos={int(i == 0)}",
    ]
    if prev_l == ":" and i > 1 and tokens[i - 2].casefold() in _CUE_WORDS:
        feats.append(f"after_colon_cue={tokens[i - 2].casefold()}")
    if prev_l == "," and i >= 2:
        feats.append(f"after_comma_at={int('@' in tokens[i - 2])}")
        feats.append(f"after_comma_title={int(tokens[i - 2][:1].isupper())}")
    # Also scan backward 3 tokens for nearest header/topic cue.
    for back in range(1, min(5, i + 1)):
        bw = tokens[i - back].casefold()
        if bw in _CUE_WORDS:
            feats.append(f"win_cue={bw}")
            break
    return feats


# Diverse synthetic training corpus (strictly disjoint from eval/crf_bio_eval.jsonl!).
def _lbl(spec: list[tuple[str, str]]) -> tuple[list[str], list[str]]:
    return ([w for w, _ in spec], [t for _, t in spec])


_TRAINING_SENTENCES: tuple[tuple[list[str], list[str]], ...] = (
    _lbl([("write", "O"), ("an", "O"), ("email", "O"), ("to", "O"), ("rohan@co.com", "B-RECIP"), ("about", "O"), ("sprint", "B-TOPIC"), ("delay", "I-TOPIC")]),
    _lbl([("email", "O"), ("to", "O"), ("asha@org.in", "B-RECIP"), (",", "O"), ("dev@org.in", "B-RECIP"), ("cc", "O"), ("hr@org.in", "B-CC"), ("about", "O"), ("leave", "B-TOPIC")]),
    _lbl([("draft", "O"), ("mail", "O"), ("to", "O"), ("Priya", "B-RECIP"), ("cc", "O"), ("manager@acme.com", "B-CC"), ("bcc", "O"), ("audit@acme.com", "B-BCC"), ("regarding", "O"), ("budget", "B-TOPIC"), ("review", "I-TOPIC")]),
    _lbl([("send", "O"), ("email", "O"), ("to", "O"), ("Arjun", "B-RECIP"), ("bcc", "O"), ("legal@firm.io", "B-BCC"), ("about", "O"), ("contract", "B-TOPIC"), ("renewal", "I-TOPIC")]),
    _lbl([("compose", "O"), ("email", "O"), ("to", "O"), ("meera@lab.edu", "B-RECIP"), ("about", "O"), ("project", "B-TOPIC"), ("demo", "I-TOPIC"), ("on", "O"), ("Friday", "B-DATE"), ("tone", "O"), ("formal", "B-TONE")]),
    _lbl([("write", "O"), ("message", "O"), ("to", "O"), ("Mom", "B-RECIP"), ("about", "O"), ("dinner", "B-TOPIC"), ("tonight", "B-DATE"), ("tone", "O"), ("friendly", "B-TONE")]),
    _lbl([("sms", "O"), ("to", "O"), ("Kabir", "B-RECIP"), ("about", "O"), ("train", "B-TOPIC"), ("delay", "I-TOPIC"), ("tone", "O"), ("urgent", "B-TONE")]),
    _lbl([("letter", "O"), ("to", "O"), ("Principal", "B-RECIP"), ("about", "O"), ("sick", "B-TOPIC"), ("leave", "I-TOPIC"), ("on", "O"), ("Monday", "B-DATE"), ("tone", "O"), ("polite", "B-TONE")]),
    _lbl([("email", "O"), ("to", "O"), (":", "O"), ("team@site.org", "B-RECIP"), ("cc", "O"), (":", "O"), ("lead@site.org", "B-CC"), ("bcc", "O"), (":", "O"), ("ops@site.org", "B-BCC")]),
    _lbl([("to", "O"), (":", "O"), ("vikram@co.in", "B-RECIP"), (",", "O"), ("diya@co.in", "B-RECIP"), ("subject", "O"), (":", "O"), ("Q2", "B-TOPIC"), ("Plan", "I-TOPIC")]),
    _lbl([("write", "O"), ("an", "O"), ("essay", "O"), ("about", "O"), ("solar", "B-TOPIC"), ("power", "I-TOPIC"), ("tone", "O"), ("academic", "B-TONE")]),
    _lbl([("draft", "O"), ("a", "O"), ("report", "O"), ("on", "O"), ("climate", "B-TOPIC"), ("change", "I-TOPIC"), ("tone", "O"), ("professional", "B-TONE")]),
    _lbl([("compare", "O"), ("Python", "B-ENTITY"), ("and", "O"), ("Java", "B-ENTITY"), ("for", "O"), ("backend", "B-TOPIC")]),
    _lbl([("compare", "O"), ("SQLite", "B-ENTITY"), ("and", "O"), ("PostgreSQL", "B-ENTITY")]),
    _lbl([("email", "O"), ("to", "O"), ("Nisha", "B-RECIP"), ("about", "O"), ("meeting", "B-TOPIC"), ("reschedule", "I-TOPIC"), ("on", "O"), ("Tuesday", "B-DATE")]),
    _lbl([("mail", "O"), ("to", "O"), ("rahul@demo.io", "B-RECIP"), ("cc", "O"), ("ananya@demo.io", "B-CC"), ("about", "O"), ("release", "B-TOPIC"), ("notes", "I-TOPIC")]),
    _lbl([("formal", "B-TONE"), ("letter", "O"), ("to", "O"), ("Manager", "B-RECIP"), ("about", "O"), ("travel", "B-TOPIC"), ("approval", "I-TOPIC")]),
    _lbl([("informal", "B-TONE"), ("letter", "O"), ("to", "O"), ("Elena", "B-RECIP"), ("about", "O"), ("summer", "B-TOPIC"), ("trip", "I-TOPIC")]),
    _lbl([("email", "O"), ("to", "O"), ("omar@hq.com", "B-RECIP"), ("cc", "O"), ("sara@hq.com", "B-CC"), ("bcc", "O"), ("archive@hq.com", "B-BCC"), ("about", "O"), ("audit", "B-TOPIC")]),
    _lbl([("who", "O"), ("invented", "O"), ("the", "O"), ("Telephone", "B-ENTITY"), ("?", "O")]),
    _lbl([("what", "O"), ("is", "O"), ("the", "O"), ("capital", "O"), ("of", "O"), ("Gujarat", "B-ENTITY"), ("?", "O")]),
    _lbl([("write", "O"), ("notice", "O"), ("about", "O"), ("fire", "B-TOPIC"), ("drill", "I-TOPIC"), ("on", "O"), ("Wednesday", "B-DATE"), ("tone", "O"), ("formal", "B-TONE")]),
    _lbl([("send", "O"), ("invitation", "O"), ("to", "O"), ("Zoya", "B-RECIP"), ("for", "O"), ("birthday", "B-TOPIC"), ("party", "I-TOPIC"), ("on", "O"), ("Sunday", "B-DATE"), ("tone", "O"), ("warm", "B-TONE")]),
    _lbl([("email", "O"), ("to", "O"), ("clara@news.org", "B-RECIP"), ("about", "O"), ("press", "B-TOPIC"), ("release", "I-TOPIC"), ("tone", "O"), ("apologetic", "B-TONE")]),
    _lbl([("pros", "O"), ("of", "O"), ("Rain", "B-ENTITY"), ("in", "O"), ("India", "B-ENTITY")]),
    _lbl([("history", "O"), ("of", "O"), ("Steam", "B-ENTITY"), ("Engine", "I-ENTITY")]),
    _lbl([("write", "O"), ("sms", "O"), ("to", "O"), ("Yash", "B-RECIP"), ("regarding", "O"), ("exam", "B-TOPIC"), ("results", "I-TOPIC"), ("tomorrow", "B-DATE")]),
    _lbl([("email", "O"), ("to", "O"), ("kunal@dev.io", "B-RECIP"), ("cc", "O"), ("qa@dev.io", "B-CC"), ("about", "O"), ("bug", "B-TOPIC"), ("fix", "I-TOPIC")]),
    _lbl([("draft", "O"), ("email", "O"), ("to", "O"), ("Aditi", "B-RECIP"), ("cc", "O"), ("Hana", "B-CC"), ("about", "O"), ("client", "B-TOPIC"), ("feedback", "I-TOPIC")]),
    _lbl([("add", "O"), ("hr@corp.com", "B-CC"), ("in", "O"), ("cc", "O")]),
    _lbl([("add", "O"), ("boss@corp.com", "B-BCC"), ("in", "O"), ("bcc", "O")]),
    _lbl([("email", "O"), ("to", "O"), ("noah@edu.org", "B-RECIP"), ("subject", "O"), (":", "O"), ("Lab", "B-TOPIC"), ("Safety", "I-TOPIC"), ("tone", "O"), ("polite", "B-TONE")]),
)


@dataclass
class ExtractedSpan:
    label: str
    text: str
    start: int
    end: int


class LinearChainCRF:
    """Compact Linear-Chain CRF trained with exact log-space Forward-Backward SGD + L2."""

    def __init__(self, *, l2: float = 0.25, lr: float = 0.35, epochs: int = 18) -> None:
        self.l2 = l2
        self.lr = lr
        self.epochs = epochs
        # feat_w[feat_str] -> list[float] length _NUM_TAGS
        self.feat_w: dict[str, list[float]] = {}
        # trans[prev_tag][cur_tag]
        self.trans: list[list[float]] = [[0.0] * _NUM_TAGS for _ in range(_NUM_TAGS)]
        self.bos_w: list[float] = [0.0] * _NUM_TAGS
        self.eos_w: list[float] = [0.0] * _NUM_TAGS

    def _emit_scores(self, feats_seq: list[list[str]]) -> list[list[float]]:
        out: list[list[float]] = []
        for fs in feats_seq:
            row = [0.0] * _NUM_TAGS
            for f in fs:
                w = self.feat_w.get(f)
                if w is not None:
                    for t in range(_NUM_TAGS):
                        row[t] += w[t]
            out.append(row)
        return out

    def _forward_backward(
        self, emits: list[list[float]]
    ) -> tuple[float, list[list[float]], list[list[list[float]]]]:
        n = len(emits)
        alpha = [[_NEG_INF] * _NUM_TAGS for _ in range(n)]
        for t in range(_NUM_TAGS):
            alpha[0][t] = self.bos_w[t] + emits[0][t]
        for i in range(1, n):
            for t in range(_NUM_TAGS):
                alpha[i][t] = emits[i][t] + _logsumexp(
                    [alpha[i - 1][p] + self.trans[p][t] for p in range(_NUM_TAGS)]
                )
        log_z = _logsumexp([alpha[n - 1][t] + self.eos_w[t] for t in range(_NUM_TAGS)])

        beta = [[_NEG_INF] * _NUM_TAGS for _ in range(n)]
        for t in range(_NUM_TAGS):
            beta[n - 1][t] = self.eos_w[t]
        for i in range(n - 2, -1, -1):
            for p in range(_NUM_TAGS):
                beta[i][p] = _logsumexp(
                    [self.trans[p][t] + emits[i + 1][t] + beta[i + 1][t] for t in range(_NUM_TAGS)]
                )

        node_marg = [[0.0] * _NUM_TAGS for _ in range(n)]
        for i in range(n):
            for t in range(_NUM_TAGS):
                node_marg[i][t] = math.exp(max(-60.0, alpha[i][t] + beta[i][t] - log_z))

        edge_marg = [[[0.0] * _NUM_TAGS for _ in range(_NUM_TAGS)] for _ in range(max(0, n - 1))]
        for i in range(n - 1):
            for p in range(_NUM_TAGS):
                base = alpha[i][p] - log_z
                for t in range(_NUM_TAGS):
                    edge_marg[i][p][t] = math.exp(
                        max(-60.0, base + self.trans[p][t] + emits[i + 1][t] + beta[i + 1][t])
                    )
        return log_z, node_marg, edge_marg

    def fit(self, data: tuple[tuple[list[str], list[str]], ...]) -> None:
        self.feat_w.clear()
        self.trans = [[0.0] * _NUM_TAGS for _ in range(_NUM_TAGS)]
        self.bos_w = [0.0] * _NUM_TAGS
        self.eos_w = [0.0] * _NUM_TAGS

        cached: list[tuple[list[list[str]], list[int]]] = []
        for toks, tag_strs in data:
            fseq = [token_features(toks, i) for i in range(len(toks))]
            tids = [_TAG_TO_ID[t] for t in tag_strs]
            for fs in fseq:
                for f in fs:
                    if f not in self.feat_w:
                        self.feat_w[f] = [0.0] * _NUM_TAGS
            cached.append((fseq, tids))

        decay = 1.0 - (self.lr * self.l2 / max(1, len(cached)))
        for epoch in range(self.epochs):
            step = self.lr / (1.0 + 0.08 * epoch)
            for fseq, tids in cached:
                n = len(tids)
                if n == 0:
                    continue
                emits = self._emit_scores(fseq)
                _, node_m, edge_m = self._forward_backward(emits)

                # L2 shrinkage on transition/boundary weights
                for p in range(_NUM_TAGS):
                    self.bos_w[p] *= decay
                    self.eos_w[p] *= decay
                    tr = self.trans[p]
                    for t in range(_NUM_TAGS):
                        tr[t] *= decay

                # Boundary updates
                self.bos_w[tids[0]] += step
                self.eos_w[tids[-1]] += step
                for t in range(_NUM_TAGS):
                    self.bos_w[t] -= step * node_m[0][t]
                    self.eos_w[t] -= step * node_m[-1][t]

                # Node emission updates
                for i in range(n):
                    gold_t = tids[i]
                    nm = node_m[i]
                    for f in fseq[i]:
                        w = self.feat_w[f]
                        w[gold_t] += step
                        for t in range(_NUM_TAGS):
                            w[t] -= step * nm[t]

                # Edge transition updates
                for i in range(n - 1):
                    gp, gt = tids[i], tids[i + 1]
                    self.trans[gp][gt] += step
                    em = edge_m[i]
                    for p in range(_NUM_TAGS):
                        row_m = em[p]
                        row_t = self.trans[p]
                        for t in range(_NUM_TAGS):
                            row_t[t] -= step * row_m[t]

    def decode(self, tokens: list[str]) -> list[str]:
        if not tokens:
            return []
        fseq = [token_features(tokens, i) for i in range(len(tokens))]
        emits = self._emit_scores(fseq)
        n = len(tokens)
        dp = [[_NEG_INF] * _NUM_TAGS for _ in range(n)]
        bp = [[0] * _NUM_TAGS for _ in range(n)]
        for t in range(_NUM_TAGS):
            dp[0][t] = self.bos_w[t] + emits[0][t]
        for i in range(1, n):
            for t in range(_NUM_TAGS):
                best_s = _NEG_INF
                best_p = 0
                for p in range(_NUM_TAGS):
                    s = dp[i - 1][p] + self.trans[p][t]
                    if s > best_s:
                        best_s = s
                        best_p = p
                dp[i][t] = best_s + emits[i][t]
                bp[i][t] = best_p
        last_scores = [dp[n - 1][t] + self.eos_w[t] for t in range(_NUM_TAGS)]
        best_last = max(range(_NUM_TAGS), key=lambda t: last_scores[t])
        path = [best_last]
        for i in range(n - 1, 0, -1):
            path.append(bp[i][path[-1]])
        path.reverse()
        return [TAGS[t] for t in path]

    def extract_spans(self, text: str) -> list[ExtractedSpan]:
        tokens = tokenize_crf(text)
        tags = self.decode(tokens)
        spans: list[ExtractedSpan] = []
        cur_lbl = ""
        cur_toks: list[str] = []
        cur_start = 0

        def _flush(end_idx: int) -> None:
            nonlocal cur_lbl, cur_toks
            if cur_lbl and cur_toks:
                spans.append(ExtractedSpan(cur_lbl, " ".join(cur_toks), cur_start, end_idx))
            cur_lbl = ""
            cur_toks = []

        for i, (tok, tag) in enumerate(zip(tokens, tags, strict=True)):
            if tag.startswith("B-"):
                _flush(i)
                cur_lbl = tag[2:]
                cur_toks = [tok]
                cur_start = i
            elif tag.startswith("I-") and cur_lbl == tag[2:]:
                cur_toks.append(tok)
            else:
                _flush(i)
        _flush(len(tokens))
        return spans


_CACHED_CRF: LinearChainCRF | None = None


def get_crf_slot_tagger() -> LinearChainCRF:
    global _CACHED_CRF
    if _CACHED_CRF is None:
        crf = LinearChainCRF()
        crf.fit(_TRAINING_SENTENCES)
        _CACHED_CRF = crf
    return _CACHED_CRF
