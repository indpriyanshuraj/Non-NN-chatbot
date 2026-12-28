"""MaxEnt (multinomial logistic regression) intent classifier using numpy (§8.3, §9.1).

Features: L2-normalized TF-IDF word unigrams/bigrams + hand-crafted pragmatic
and syntactic features. Trained once in-memory on general domain prototypes
(distinct from eval/questions.jsonl to keep evaluation honest).
"""

from __future__ import annotations

import math
import re
from collections import Counter

import numpy as np

INTENT_LABELS: tuple[str, ...] = (
    "factoid",
    "definition",
    "live_data",
    "place",
    "computation",
    "comparison",
    "memory",
    "pragmatic",
    "creative",
    "composition",
    "procedural",
    "social",
    "ambiguous",
    "unknown",
)

# General training prototypes per class (kept distinct from eval/questions.jsonl).
_TRAINING_DATA: tuple[tuple[str, str], ...] = (
    # factoid
    ("who built the first steam locomotive", "factoid"),
    ("when was the taj opened to visitors", "factoid"),
    ("what is the capital city of italy", "factoid"),
    ("what country is machu picchu located in", "factoid"),
    ("which ocean lies east of africa", "factoid"),
    ("population of nigeria", "factoid"),
    ("who discovered radioactivity", "factoid"),
    ("what is the symbol for silver", "factoid"),
    ("when did the berlin wall fall", "factoid"),
    ("which scientist studied black holes", "factoid"),
    ("who wrote war and peace", "factoid"),
    ("what is the longest river in europe", "factoid"),
    ("where was nikola born", "factoid"),
    ("which planet has prominent rings", "factoid"),
    ("tell me about ancient mesopotamia", "factoid"),
    ("who founded the red cross", "factoid"),
    ("atomic mass of helium", "factoid"),
    ("which element is liquid at room temperature", "factoid"),
    ("who invented the compass", "factoid"),
    ("in which continent is the sahara", "factoid"),
    # definition
    ("what does austere mean", "definition"),
    ("define benevolent", "definition"),
    ("meaning of plethora", "definition"),
    ("definition of laconic", "definition"),
    ("what is the meaning of candidness", "definition"),
    ("explain what recalcitrant means", "definition"),
    ("give me the dictionary definition of zenith", "definition"),
    ("what does anachronism mean", "definition"),
    ("define empathy in simple words", "definition"),
    # live_data
    ("weather in pune next week", "live_data"),
    ("will it rain in kochi today", "live_data"),
    ("forecast for chennai tomorrow", "live_data"),
    ("is it hot in jaipur right now", "live_data"),
    ("temperature outside in berlin", "live_data"),
    ("should i carry an umbrella in goa", "live_data"),
    ("current humidity in singapore", "live_data"),
    ("weather report for hyderabad", "live_data"),
    ("what is the rain forecast tonight", "live_data"),
    ("wind speed in chicago", "live_data"),
    # place
    ("how far is pune from nashik", "place"),
    ("driving distance between jaipur and udaipur", "place"),
    ("directions to the nearest metro station", "place"),
    ("find pharmacies near me", "place"),
    ("route to bhopal airport from downtown", "place"),
    ("distance from bangalore to mysore", "place"),
    ("how many kilometres from kolkata to darjeeling", "place"),
    ("walking directions to the museum", "place"),
    ("locate bakeries nearby", "place"),
    # computation
    ("compute 22 percent of 450", "computation"),
    ("solve 4y - 8 = 20", "computation"),
    ("convert 75 kg into pounds", "computation"),
    ("convert 32 fahrenheit to celsius", "computation"),
    ("what is 19 times 14", "computation"),
    ("calculate the square root of 256", "computation"),
    ("find the average of 4, 8, and 12", "computation"),
    ("area of a circle with radius 5", "computation"),
    ("calculate 350 plus 128", "computation"),
    ("convert 12 miles to kilometres", "computation"),
    ("divide 81 by 9", "computation"),
    ("8% of 1500", "computation"),
    # comparison
    ("firefox vs chrome memory usage", "comparison"),
    ("android versus ios battery life", "comparison"),
    ("compare wool and cotton jackets", "comparison"),
    ("postgres vs mysql indexing", "comparison"),
    ("compare bicycles and scooters for commuting", "comparison"),
    ("rust vs go compilation speed", "comparison"),
    ("tea versus coffee caffeine", "comparison"),
    ("ssd vs hdd durability", "comparison"),
    ("compare wifi 6 and ethernet", "comparison"),
    ("is python preferable to java", "comparison"),
    ("what advantages does sqlite have over postgres", "comparison"),
    ("which is better, solar or wind power", "comparison"),
    ("should i choose rust instead of c++", "comparison"),
    ("pros and cons of linux compared to windows", "comparison"),
    ("difference between ram and storage", "comparison"),
    ("how does tcp compare with udp", "comparison"),
    # expanded paraphrases & typo variants (kept strictly separate from eval sets)
    ("wat is the capital of brazil", "factoid"),
    ("who created the linux kernel", "factoid"),
    ("tell me about photosynthesis", "factoid"),
    ("give me the origin of chess", "factoid"),
    ("explain what osmosis means", "definition"),
    ("what is meant by entropy", "definition"),
    ("meaning of the word resilient", "definition"),
    ("how warm is it in surat today", "live_data"),
    ("is it going to drizzle tonight in mumbai", "live_data"),
    ("what is the temperature in london right now", "live_data"),
    ("figure out 15 percent of 640", "computation"),
    ("whats 48 divided by 6", "computation"),
    ("simplify the ratio of 12 and 18", "computation"),
    ("how far is surat from ahmedabad", "place"),
    ("nearest hospital around me", "place"),
    ("remind me what we talked about", "memory"),
    ("do you recall my favorite snack", "memory"),
    ("forget my old city", "memory"),
    ("oh brilliant another crash right after saving", "pragmatic"),
    ("spent all afternoon fixing bugs and it broke immediately", "pragmatic"),
    ("how do i bake sourdough bread step by step", "procedural"),
    ("steps to set up ssh keys on linux", "procedural"),
    # memory
    ("who am i", "memory"),
    ("what is my name", "memory"),
    ("do you remember where i live", "memory"),
    ("what do you know about me", "memory"),
    ("what did i mention earlier", "memory"),
    ("summarize what we discussed so far", "memory"),
    ("my name is kiran", "memory"),
    ("i live in vadodara", "memory"),
    ("what did you tell me previously", "memory"),
    # pragmatic
    ("five hours assembling this shelf and it collapsed in one minute", "pragmatic"),
    ("oh wonderful, another power cut right before saving", "pragmatic"),
    ("great, my laptop restarted during the final export", "pragmatic"),
    ("just love waiting in line for nothing", "pragmatic"),
    ("awesome, spilled tea straight onto my notes", "pragmatic"),
    ("spent all afternoon fixing one issue and broke three more", "pragmatic"),
    ("fantastic, the elevator broke the second i arrived with groceries", "pragmatic"),
    ("brilliant, lost my keys right when leaving for work", "pragmatic"),
    ("so frustrating after working on this all night only to lose it", "pragmatic"),
    ("took two weeks to build and crashed in ten seconds", "pragmatic"),
    ("i am completely drained after fighting this error for hours", "pragmatic"),
    ("waited forty minutes for a train that got cancelled", "pragmatic"),
    ("three days planning the picnic and now it is pouring", "pragmatic"),
    ("worked hard all day just to find the wrong file was edited", "pragmatic"),
    ("love it when the app freezes right at checkout", "pragmatic"),
    ("oh sure, that was super helpful when the server died", "pragmatic"),
    # creative
    ("write a poem about autumn rain", "creative"),
    ("tell me a short story about a baker", "creative"),
    ("compose a haiku on night clouds", "creative"),
    ("draft a limerick about a parrot", "creative"),
    ("make a rhyming verse about rivers", "creative"),
    ("invent a bedtime story with a fox", "creative"),
    ("write four rhyming lines about sunrise", "creative"),
    ("short poem on silence", "creative"),
    # composition
    ("write a formal letter to the principal for leave", "composition"),
    ("draft an email about project deadline with subject", "composition"),
    ("compose a descriptive essay on monsoon in two hundred words", "composition"),
    ("write a narrative essay about my first train journey", "composition"),
    ("write an argumentative essay on remote work", "composition"),
    ("diary writing about a rainy afternoon", "composition"),
    ("write an sms to my friend confirming dinner", "composition"),
    ("draft a speech on renewable energy", "composition"),
    ("prepare a notice about office maintenance", "composition"),
    ("write an article about urban cycling", "composition"),
    # procedural
    ("how to brew green tea", "procedural"),
    ("how do i install python packages", "procedural"),
    ("steps to renew a passport", "procedural"),
    ("how to tighten a loose cabinet hinge", "procedural"),
    ("how do i archive logs safely", "procedural"),
    ("guide to germinating tomato seeds", "procedural"),
    ("how to configure ssh keys", "procedural"),
    ("how do i sharpen kitchen knives", "procedural"),
    # social
    ("hello good morning", "social"),
    ("hi there how is it going", "social"),
    ("hey friend", "social"),
    ("thanks a lot for helping", "social"),
    ("thank you so much", "social"),
    ("bye see you tomorrow", "social"),
    ("good night", "social"),
    ("who are you", "social"),
    ("what can you assist with", "social"),
    ("no i meant the other library", "social"),
    # ambiguous
    ("book it", "ambiguous"),
    ("cancel it", "ambiguous"),
    ("open that", "ambiguous"),
    ("fix them", "ambiguous"),
    ("send it now", "ambiguous"),
    ("check it", "ambiguous"),
    ("move this", "ambiguous"),
    # unknown
    ("blorp snizzle qux", "unknown"),
    ("zzzz qqqq xxxx", "unknown"),
    ("asdf hjkl qwerty", "unknown"),
    ("random noise tokens here", "unknown"),
    ("hmm okay maybe later", "unknown"),
    ("interesting thought", "unknown"),
    ("nothing special", "unknown"),
    ("whatever happens happens", "unknown"),
    # P7 multilingual: native Hindi (Devanagari), Gujarati, and romanized (disjoint from eval sets)
    ("भारत के प्रथम प्रधानमंत्री कौन थे", "factoid"),
    ("ताजमहल कहाँ स्थित है", "factoid"),
    ("सौरमंडल में कितने ग्रह हैं", "factoid"),
    ("दिल्ली में कल मौसम कैसा रहेगा", "live_data"),
    ("अभी समय क्या हुआ है", "live_data"),
    ("25 और 17 का जोड़ कितना होगा", "computation"),
    ("100 का 20 प्रतिशत निकालो", "computation"),
    ("लोकतंत्र का अर्थ क्या है", "definition"),
    ("मेरा शहर याद रखो", "memory"),
    ("नमस्ते कैसे हैं", "social"),
    ("बहुत धन्यवाद", "social"),
    ("अंतर बताओ पानी और बर्फ में", "comparison"),
    ("બરોડા ક્યાં આવેલું છે", "factoid"),
    ("આજે અમદાવાદમાં હવામાન કેવું છે", "live_data"),
    ("અત્યારે કેટલા વાગ્યા છે", "live_data"),
    ("40 અને 15 નો સરવાળો કેટલો થાય", "computation"),
    ("વિજ્ઞાન નો અર્થ શું છે", "definition"),
    ("મારું નામ યાદ રાખજો", "memory"),
    ("નમસ્તે મજામાં", "social"),
    ("ખૂબ આભાર", "social"),
    ("kal barish hogi kya delhi me", "live_data"),
    ("abhi kitne baje hai", "live_data"),
    ("mera naam yaad rakho", "memory"),
    ("25 aur 35 jodo", "computation"),
    ("aaje havaman kevu che", "live_data"),
    ("maru naam yaad rakhjo", "memory"),
    ("namaste bhai", "social"),
    ("aabhar mitra", "social"),
    # General paraphrase prototypes for Tier 2 generalization (disjoint from eval sets).
    ("give me the definition of gravity", "definition"),
    ("what is the meaning of entropy", "definition"),
    ("explain what osmosis means", "definition"),
    ("tell me the meaning of velocity", "definition"),
    ("define democracy in simple words", "definition"),
    ("can you forecast rain in Boston tomorrow", "live_data"),
    ("check temperature outside in Seattle", "live_data"),
    ("is it cloudy in Denver tonight", "live_data"),
    ("fotecast for Rome this weekend", "live_data"),
    ("wheater update for Madrid", "live_data"),
    ("share the latest world headlines", "live_data"),
    ("what are today's breaking news stories", "live_data"),
    ("fetch recent tech news updates", "live_data"),
    ("whos the creater of chess", "factoid"),
    ("who built the compass", "factoid"),
    ("where is Mount Kilimanjaro situated", "factoid"),
    ("tell me iron's melting point", "factoid"),
    ("what is the boiling temperature of ethanol", "factoid"),
    ("give me facts about Saturn", "factoid"),
    ("contrast MySQL and MariaDB", "comparison"),
    ("stack up bicycles against scooters", "comparison"),
    ("how do two tools differ", "comparison"),
    ("which option is preferable to the other", "comparison"),
    ("recommend a few hobbies to try", "procedural"),
    ("brainstorm weekend activities for kids", "procedural"),
    ("write a short haiku about autumn", "creative"),
    ("compose a brief fable on patience", "creative"),
    ("how do i configure ssh keys", "procedural"),
    ("walk me through baking sourdough bread", "procedural"),
    ("what is the route from Austin to Dallas", "place"),
    ("directions to the nearest pharmacy", "place"),
)

_TOKEN_RE = re.compile(r"[a-z0-9]+|%|°[cfk]?|[+\-*/=^]")
_SARCASM_WORDS = frozenset(
    {"great", "fantastic", "wonderful", "awesome", "brilliant", "love", "lovely", "perfect", "super"}
)
_NEGATIVE_WORDS = frozenset(
    {
        "died", "broke", "broken", "crashed", "crash", "dropped", "drops", "corrupted",
        "lost", "missed", "left", "closed", "cancelled", "canceled", "dead", "stuck",
        "forgot", "ruin", "ruined", "spilled", "failed", "bug", "bugs", "error", "freezes",
        "exhausted", "drained", "frustrating", "pouring", "rainstorm", "waiting", "waited",
        "wrestling", "debugging", "collapse", "collapsed", "power", "cut", "minutes",
    }
)
_TIME_EFFORT_RE = re.compile(r"\b(?:hours?|days?|weeks?|minutes?|seconds?|all (?:day|week|night|evening|afternoon))\b", re.IGNORECASE)
_HAND_FEATURE_NAMES = (
    "__qmark__",
    "__digits__",
    "__math_op__",
    "__percent__",
    "__vs__",
    "__starts_wh__",
    "__starts_how_to__",
    "__sarcasm_cue__",
    "__disproportion__",
    "__short_pronoun__",
    "__effort_neg__",
    "__len_short__",
)


def _extract_tokens_and_hand(text: str) -> dict[str, float]:
    from assistant.nlp.multilingual import extract_indic_intent_features, tokenize_multilingual

    low = text.casefold().strip()
    words = _TOKEN_RE.findall(low)
    feats: dict[str, float] = {}
    for w in words:
        key = f"w:{w}"
        feats[key] = feats.get(key, 0.0) + 1.0
    for i in range(len(words) - 1):
        key = f"b:{words[i]}_{words[i + 1]}"
        feats[key] = feats.get(key, 0.0) + 1.0

    # Tier 2: word-bounded character 3-5 grams (built-in typo & morphology resilience!).
    for w in words:
        if len(w) < 3 or w.isdigit():
            continue
        padded = f"<{w}>"
        for n in (3, 4, 5):
            if len(padded) < n:
                continue
            for j in range(len(padded) - n + 1):
                ck = f"c:{padded[j : j + n]}"
                feats[ck] = feats.get(ck, 0.0) + 0.15

    # P7: Add native-script Indic tokens, morphological stems, and romanized normalized cues.
    if any("\u0900" <= ch <= "\u097F" or "\u0A80" <= ch <= "\u0AFF" for ch in text):
        feats.update(extract_indic_intent_features(text))
    else:
        norm_toks = tokenize_multilingual(text)
        for nt in norm_toks:
            key = f"w:{nt}"
            if key not in feats:
                feats[key] = 0.6
        ind_cues = extract_indic_intent_features(text)
        for k, v in ind_cues.items():
            if k.startswith("ind_cue:"):
                feats[k] = v

    # Hand features
    if "?" in text:
        feats["__qmark__"] = 1.5
    if any(ch.isdigit() for ch in text):
        feats["__digits__"] = 1.5
    if re.search(r"[+\-*/=^]|sqrt|factorial", low):
        feats["__math_op__"] = 1.5
    if "%" in text or "percent" in low:
        feats["__percent__"] = 1.8
    if re.search(r"\b(?:vs\.?|versus|compare)\b", low):
        feats["__vs__"] = 2.0
    if re.match(r"^(?:who|what|when|where|which|in which)\b", low):
        feats["__starts_wh__"] = 1.2
    if re.match(r"^how (?:to|do i)\b", low):
        feats["__starts_how_to__"] = 2.0

    word_set = set(words)
    has_pos = bool(word_set & _SARCASM_WORDS)
    has_neg = bool(word_set & _NEGATIVE_WORDS)
    has_time = bool(_TIME_EFFORT_RE.search(low))
    if has_pos and has_neg:
        feats["__sarcasm_cue__"] = 2.5
    if has_time and has_neg:
        feats["__effort_neg__"] = 2.2
    num_hits = len(re.findall(r"\b(?:one|two|three|four|five|ten|twenty|thirty|forty|fifty|\d+)\b", low))
    if num_hits >= 2 and has_time and has_neg:
        feats["__disproportion__"] = 2.8
    if len(words) <= 3 and bool(word_set & {"it", "that", "this", "them"}):
        feats["__short_pronoun__"] = 2.0
    if len(words) <= 2:
        feats["__len_short__"] = 1.0
    return feats


class MaxEntIntentClassifier:
    """L2-regularized multinomial logistic regression trained with batch gradient descent."""

    def __init__(self) -> None:
        self.labels = INTENT_LABELS
        self.label_to_idx = {lbl: i for i, lbl in enumerate(self.labels)}
        self.vocab: dict[str, int] = {}
        self.idf: np.ndarray = np.empty(0)
        self.weights: np.ndarray = np.empty((0, 0))
        self.bias: np.ndarray = np.empty(0)
        self.temperature: float = 1.0
        self._fit(_TRAINING_DATA)

    def _fit(self, data: tuple[tuple[str, str], ...]) -> None:
        doc_feats = [_extract_tokens_and_hand(text) for text, _ in data]
        df: Counter[str] = Counter()
        for feats in doc_feats:
            for k in feats:
                df[k] += 1

        # Keep word/bigram/hand features with df >= 1, and char_wb n-grams with df >= 2 (compact & fast!).
        kept = sorted(k for k, c in df.items() if (c >= 2 if k.startswith("c:") else c >= 1))
        self.vocab = {k: i for i, k in enumerate(kept)}
        n_docs = len(data)
        n_feats = len(kept)
        n_classes = len(self.labels)

        self.idf = np.ones(n_feats, dtype=np.float64)
        for k, idx in self.vocab.items():
            if not k.startswith("__"):
                self.idf[idx] = math.log((1.0 + n_docs) / (1.0 + df[k])) + 1.0

        x = np.zeros((n_docs, n_feats), dtype=np.float64)
        y = np.zeros(n_docs, dtype=np.int64)
        for row_i, (feats, (_, label)) in enumerate(zip(doc_feats, data)):
            for k, val in feats.items():
                vidx = self.vocab.get(k)
                if vidx is not None:
                    x[row_i, vidx] = val * self.idf[vidx]
            norm = np.linalg.norm(x[row_i])
            if norm > 0.0:
                x[row_i] /= norm
            y[row_i] = self.label_to_idx[label]

        y_onehot = np.zeros((n_docs, n_classes), dtype=np.float64)
        y_onehot[np.arange(n_docs), y] = 1.0

        w = np.zeros((n_feats, n_classes), dtype=np.float64)
        b = np.zeros(n_classes, dtype=np.float64)
        lr = 3.5
        reg = 0.002

        for _ in range(180):
            logits = x @ w + b
            logits -= np.max(logits, axis=1, keepdims=True)
            exp_l = np.exp(logits)
            probs = exp_l / np.sum(exp_l, axis=1, keepdims=True)
            diff = (probs - y_onehot) / n_docs
            grad_w = x.T @ diff + reg * w
            grad_b = np.sum(diff, axis=0)
            w -= lr * grad_w
            b -= lr * grad_b

        self.weights = w
        self.bias = b
        # Mild temperature calibration via NLL grid search (keeps confidence honest on OOD inputs).
        raw_logits = x @ w + b
        best_t = 1.0
        best_nll = 1e18
        for t_cand in (0.7, 0.85, 1.0, 1.15, 1.35, 1.6):
            sl = raw_logits / t_cand
            sl -= np.max(sl, axis=1, keepdims=True)
            ex = np.exp(sl)
            pr = ex / np.sum(ex, axis=1, keepdims=True)
            nll = -float(np.mean(np.log(np.clip(pr[np.arange(n_docs), y], 1e-12, 1.0))))
            if nll < best_nll:
                best_nll = nll
                best_t = t_cand
        self.temperature = best_t

    def vectorize(self, text: str) -> np.ndarray:
        vec = np.zeros(len(self.vocab), dtype=np.float64)
        feats = _extract_tokens_and_hand(text)
        for k, val in feats.items():
            idx = self.vocab.get(k)
            if idx is not None:
                vec[idx] = val * self.idf[idx]
        norm = np.linalg.norm(vec)
        if norm > 0.0:
            vec /= norm
        return vec

    def predict(self, text: str) -> tuple[str, float, dict[str, float]]:
        # Refuse to hallucinate intents for raw code-like snippets.
        if re.search(r"__\w+__|\)\.\w+\(", text):
            return "unknown", 0.0, {}
        vec = self.vectorize(text)
        if not np.any(vec):
            return "unknown", 0.0, {}
        logits = (vec @ self.weights + self.bias) / max(0.5, self.temperature)
        logits -= np.max(logits)
        exp_l = np.exp(logits)
        probs = exp_l / np.sum(exp_l)
        best_idx = int(np.argmax(probs))
        top_pairs = sorted(
            ((self.labels[i], round(float(probs[i]), 4)) for i in range(len(self.labels))),
            key=lambda kv: kv[1],
            reverse=True,
        )[:3]
        return self.labels[best_idx], float(probs[best_idx]), dict(top_pairs)


_DEFAULT_CLASSIFIER: MaxEntIntentClassifier | None = None


def get_intent_classifier() -> MaxEntIntentClassifier:
    global _DEFAULT_CLASSIFIER
    if _DEFAULT_CLASSIFIER is None:
        _DEFAULT_CLASSIFIER = MaxEntIntentClassifier()
    return _DEFAULT_CLASSIFIER
