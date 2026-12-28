"""Builds offline built-in mini dictionary + large POS/Pronoun/Verb/Name/Phrase lexicon.

Downloads the Public Domain Webster's 1913 compact JSON into gitignored `data/runtime/`,
filters to the top ~18,000 high-frequency modern words (using `pyspellchecker` word frequencies),
classifies POS (nouns, verbs with inflections, adjectives, adverbs), and merges comprehensive
pronoun grammar metadata, 240+ diverse names (male/female/neutral), and everyday phrases.

Outputs (compact gzipped JSON inside `data/lexicon/`):
  - `dictionary_mini.json.gz`
  - `pos_lexicon.json.gz`
"""

from __future__ import annotations

import gzip
import json
import re
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
RAW_CACHE = REPO_ROOT / "data" / "runtime" / "websters_compact_raw.json"
OUT_DIR = REPO_ROOT / "data" / "lexicon"
WEBSTERS_URL = "https://raw.githubusercontent.com/matthewreagan/WebstersEnglishDictionary/master/dictionary_compact.json"
USER_AGENT = "NonNNChatbotLexiconBuilder/0.1 (public-domain-websters-1913)"

# Comprehensive structured English pronoun table powering context-pointing & coreference rules.
PRONOUNS: dict[str, dict[str, str]] = {
    "i": {"person": "1", "number": "sg", "gender": "any", "case": "subject", "category": "personal"},
    "me": {"person": "1", "number": "sg", "gender": "any", "case": "object", "category": "personal"},
    "my": {"person": "1", "number": "sg", "gender": "any", "case": "poss_det", "category": "possessive"},
    "mine": {"person": "1", "number": "sg", "gender": "any", "case": "poss_pro", "category": "possessive"},
    "myself": {"person": "1", "number": "sg", "gender": "any", "case": "reflexive", "category": "reflexive"},
    "we": {"person": "1", "number": "pl", "gender": "any", "case": "subject", "category": "personal"},
    "us": {"person": "1", "number": "pl", "gender": "any", "case": "object", "category": "personal"},
    "our": {"person": "1", "number": "pl", "gender": "any", "case": "poss_det", "category": "possessive"},
    "ours": {"person": "1", "number": "pl", "gender": "any", "case": "poss_pro", "category": "possessive"},
    "ourselves": {"person": "1", "number": "pl", "gender": "any", "case": "reflexive", "category": "reflexive"},
    "you": {"person": "2", "number": "any", "gender": "any", "case": "subj_obj", "category": "personal"},
    "your": {"person": "2", "number": "any", "gender": "any", "case": "poss_det", "category": "possessive"},
    "yours": {"person": "2", "number": "any", "gender": "any", "case": "poss_pro", "category": "possessive"},
    "yourself": {"person": "2", "number": "sg", "gender": "any", "case": "reflexive", "category": "reflexive"},
    "yourselves": {"person": "2", "number": "pl", "gender": "any", "case": "reflexive", "category": "reflexive"},
    "he": {"person": "3", "number": "sg", "gender": "male", "case": "subject", "category": "personal"},
    "him": {"person": "3", "number": "sg", "gender": "male", "case": "object", "category": "personal"},
    "his": {"person": "3", "number": "sg", "gender": "male", "case": "possessive", "category": "possessive"},
    "himself": {"person": "3", "number": "sg", "gender": "male", "case": "reflexive", "category": "reflexive"},
    "she": {"person": "3", "number": "sg", "gender": "female", "case": "subject", "category": "personal"},
    "her": {"person": "3", "number": "sg", "gender": "female", "case": "obj_poss", "category": "personal"},
    "hers": {"person": "3", "number": "sg", "gender": "female", "case": "poss_pro", "category": "possessive"},
    "herself": {"person": "3", "number": "sg", "gender": "female", "case": "reflexive", "category": "reflexive"},
    "it": {"person": "3", "number": "sg", "gender": "neutral", "case": "subj_obj", "category": "personal"},
    "its": {"person": "3", "number": "sg", "gender": "neutral", "case": "poss_det", "category": "possessive"},
    "itself": {"person": "3", "number": "sg", "gender": "neutral", "case": "reflexive", "category": "reflexive"},
    "they": {"person": "3", "number": "pl", "gender": "any", "case": "subject", "category": "personal"},
    "them": {"person": "3", "number": "pl", "gender": "any", "case": "object", "category": "personal"},
    "their": {"person": "3", "number": "pl", "gender": "any", "case": "poss_det", "category": "possessive"},
    "theirs": {"person": "3", "number": "pl", "gender": "any", "case": "poss_pro", "category": "possessive"},
    "themselves": {"person": "3", "number": "pl", "gender": "any", "case": "reflexive", "category": "reflexive"},
    "this": {"person": "3", "number": "sg", "gender": "neutral", "case": "subj_obj", "category": "demonstrative"},
    "that": {"person": "3", "number": "sg", "gender": "neutral", "case": "subj_obj", "category": "demonstrative"},
    "these": {"person": "3", "number": "pl", "gender": "any", "case": "subj_obj", "category": "demonstrative"},
    "those": {"person": "3", "number": "pl", "gender": "any", "case": "subj_obj", "category": "demonstrative"},
    "who": {"person": "3", "number": "any", "gender": "person", "case": "subject", "category": "interrogative"},
    "whom": {"person": "3", "number": "any", "gender": "person", "case": "object", "category": "interrogative"},
    "whose": {"person": "3", "number": "any", "gender": "person", "case": "possessive", "category": "interrogative"},
    "which": {"person": "3", "number": "any", "gender": "neutral", "case": "subj_obj", "category": "relative"},
    "what": {"person": "3", "number": "sg", "gender": "neutral", "case": "subj_obj", "category": "interrogative"},
    "someone": {"person": "3", "number": "sg", "gender": "person", "case": "subj_obj", "category": "indefinite"},
    "anyone": {"person": "3", "number": "sg", "gender": "person", "case": "subj_obj", "category": "indefinite"},
    "everyone": {"person": "3", "number": "sg", "gender": "person", "case": "subj_obj", "category": "indefinite"},
    "nobody": {"person": "3", "number": "sg", "gender": "person", "case": "subj_obj", "category": "indefinite"},
    "something": {"person": "3", "number": "sg", "gender": "neutral", "case": "subj_obj", "category": "indefinite"},
    "anything": {"person": "3", "number": "sg", "gender": "neutral", "case": "subj_obj", "category": "indefinite"},
    "everything": {"person": "3", "number": "sg", "gender": "neutral", "case": "subj_obj", "category": "indefinite"},
    "nothing": {"person": "3", "number": "sg", "gender": "neutral", "case": "subj_obj", "category": "indefinite"},
    "each": {"person": "3", "number": "sg", "gender": "any", "case": "subj_obj", "category": "indefinite"},
    "both": {"person": "3", "number": "pl", "gender": "any", "case": "subj_obj", "category": "indefinite"},
    "several": {"person": "3", "number": "pl", "gender": "any", "case": "subj_obj", "category": "indefinite"},
    "others": {"person": "3", "number": "pl", "gender": "any", "case": "subj_obj", "category": "indefinite"},
    "another": {"person": "3", "number": "sg", "gender": "any", "case": "subj_obj", "category": "indefinite"},
}

FEMALE_NAMES: list[str] = [
    "Aaradhya", "Aarya", "Aditi", "Aisha", "Akanksha", "Alisha", "Amelia", "Amrita",
    "Ananya", "Anika", "Anjali", "Annika", "Aria", "Asha", "Avni", "Bhavna",
    "Camila", "Chhavi", "Chloe", "Clara", "Deepa", "Deepika", "Devika", "Diya",
    "Elena", "Eliza", "Emma", "Eva", "Farah", "Fatima", "Freya", "Gargi",
    "Gauri", "Grace", "Hana", "Hannah", "Harshita", "Heena", "Ira", "Irene",
    "Isha", "Ishita", "Janhvi", "Jasmine", "Julia", "Jyoti", "Kajal", "Kamini",
    "Kanika", "Kavita", "Kavya", "Komal", "Kriti", "Lakshmi", "Lara", "Lata",
    "Leela", "Lena", "Lily", "Madhuri", "Mahi", "Mala", "Manisha", "Maya",
    "Meena", "Meera", "Mehak", "Mila", "Mira", "Miriam", "Mona", "Nadia",
    "Naina", "Nandini", "Navya", "Neha", "Nidhi", "Nikita", "Nina", "Nisha",
    "Noor", "Nora", "Olivia", "Padma", "Palak", "Pallavi", "Parvati", "Payal",
    "Pooja", "Prachi", "Pragya", "Priya", "Priyanka", "Rachna", "Radha", "Ragini",
    "Rashmi", "Rekha", "Rhea", "Riddhi", "Ritu", "Riya", "Roshni", "Saanvi",
    "Sadhana", "Sakshi", "Saloni", "Sanya", "Sara", "Sarita", "Seema", "Shalini",
    "Shikha", "Shilpa", "Shreya", "Shruti", "Simran", "Sita", "Sneha", "Sofia",
    "Sonal", "Sonia", "Suhani", "Sunita", "Swati", "Tanvi", "Tara", "Tina",
    "Trisha", "Uma", "Urvi", "Vaishali", "Vandana", "Vidya", "Yashika", "Zara", "Zoya",
]

MALE_NAMES: list[str] = [
    "Aadi", "Aarav", "Abhay", "Abhishek", "Adam", "Aditya", "Advait", "Ajay",
    "Akash", "Akhil", "Alex", "Aman", "Amar", "Amit", "Amir", "Anand",
    "Aniket", "Ankit", "Ansh", "Arjun", "Armaan", "Arnav", "Aryan", "Ashok",
    "Atharv", "Atul", "Ayaan", "Ben", "Bharat", "Bhavesh", "Caleb", "Chirag",
    "Daniel", "Darshan", "David", "Deepak", "Dev", "Devansh", "Dheeraj", "Dhruv",
    "Dinesh", "Divyansh", "Eli", "Ethan", "Farhan", "Gaurav", "Gautam", "Gopal",
    "Hari", "Harish", "Harsh", "Hemant", "Hitesh", "Hrithik", "Ibrahim", "Imran",
    "Isaac", "Ishan", "Jacob", "Jai", "Jay", "Jayesh", "Jitin", "Kabir",
    "Kamal", "Kapil", "Karan", "Kartik", "Keshav", "Kishan", "Kunal", "Lakshya",
    "Leo", "Liam", "Lucas", "Madhav", "Mahesh", "Manav", "Manish", "Mateo",
    "Mayank", "Mihir", "Milan", "Mohan", "Mohit", "Mukesh", "Nakul", "Naman",
    "Naresh", "Naveen", "Neeraj", "Nikhil", "Nilesh", "Nishant", "Nitin", "Noah",
    "Om", "Omar", "Owen", "Pankaj", "Paras", "Parth", "Piyush", "Pranav",
    "Prashant", "Pratik", "Prem", "Pulkit", "Raghav", "Rahul", "Raj", "Rajat",
    "Rajesh", "Rakesh", "Ramesh", "Rishi", "Ritesh", "Rohan", "Rohit", "Rudra",
    "Sagar", "Sahil", "Samar", "Sameer", "Sandeep", "Sanjay", "Sarthak", "Saurabh",
    "Shaurya", "Shiv", "Shivam", "Shubham", "Siddharth", "Soham", "Suhas", "Sumeet",
    "Suresh", "Tanmay", "Tarun", "Tejas", "Tushar", "Uday", "Vaibhav", "Varun",
    "Vedant", "Vihaan", "Vijay", "Vikas", "Vikram", "Vinay", "Vishal", "Vivek", "Yash",
]

NEUTRAL_NAMES: list[str] = [
    "Avery", "Blake", "Charlie", "Darcy", "Devon", "Ellis", "Harmeet", "Indu",
    "Jamie", "Jordan", "Kiran", "Logan", "Morgan", "Noorie", "Parker", "Quinn",
    "Riley", "Robin", "Rowan", "Sage", "Sam", "Sasha", "Sky", "Sonal",
    "Taylor", "Yuki",
]

IRREGULAR_VERBS: dict[str, tuple[str, str, str]] = {
    # base: (3sg, past, gerund)
    "be": ("is", "was", "being"), "have": ("has", "had", "having"),
    "do": ("does", "did", "doing"), "go": ("goes", "went", "going"),
    "come": ("comes", "came", "coming"), "see": ("sees", "saw", "seeing"),
    "say": ("says", "said", "saying"), "make": ("makes", "made", "making"),
    "take": ("takes", "took", "taking"), "give": ("gives", "gave", "giving"),
    "find": ("finds", "found", "finding"), "think": ("thinks", "thought", "thinking"),
    "know": ("knows", "knew", "knowing"), "get": ("gets", "got", "getting"),
    "tell": ("tells", "told", "telling"), "feel": ("feels", "felt", "feeling"),
    "leave": ("leaves", "left", "leaving"), "keep": ("keeps", "kept", "keeping"),
    "let": ("lets", "let", "letting"), "begin": ("begins", "began", "beginning"),
    "bring": ("brings", "brought", "bringing"), "write": ("writes", "wrote", "writing"),
    "read": ("reads", "read", "reading"), "run": ("runs", "ran", "running"),
    "sit": ("sits", "sat", "sitting"), "stand": ("stands", "stood", "standing"),
    "lose": ("loses", "lost", "losing"), "pay": ("pays", "paid", "paying"),
    "meet": ("meets", "met", "meeting"), "build": ("builds", "built", "building"),
    "hold": ("holds", "held", "holding"), "speak": ("speaks", "spoke", "speaking"),
    "grow": ("grows", "grew", "growing"), "draw": ("draws", "drew", "drawing"),
    "break": ("breaks", "broke", "breaking"), "spend": ("spends", "spent", "spending"),
    "cut": ("cuts", "cut", "cutting"), "rise": ("rises", "rose", "rising"),
    "drive": ("drives", "drove", "driving"), "buy": ("buys", "bought", "buying"),
    "send": ("sends", "sent", "sending"), "fall": ("falls", "fell", "falling"),
    "hear": ("hears", "heard", "hearing"), "understand": ("understands", "understood", "understanding"),
    "fly": ("flies", "flew", "flying"), "teach": ("teaches", "taught", "teaching"),
    "catch": ("catches", "caught", "catching"), "choose": ("chooses", "chose", "choosing"),
    "forget": ("forgets", "forgot", "forgetting"), "sing": ("sings", "sang", "singing"),
    "sleep": ("sleeps", "slept", "sleeping"), "shine": ("shines", "shone", "shining"),
    "swim": ("swims", "swam", "swimming"), "win": ("wins", "won", "winning"),
}

PHRASES: dict[str, str] = {
    "at the end of the day": "when everything is considered",
    "break a leg": "good luck (used informally before a performance)",
    "by the way": "introducing a related side note",
    "call it a day": "stop working for the rest of the day",
    "cut corners": "do something cheaply or carelessly, often skipping steps",
    "for the most part": "mostly; generally speaking",
    "get the hang of": "learn how to do something smoothly",
    "hit the ground running": "start a task energetically and effectively",
    "in a nutshell": "summarized in a few words",
    "in the long run": "over a long period of time",
    "keep in mind": "remember and consider carefully",
    "make sense": "be logical or understandable",
    "on the other hand": "presenting a contrasting point of view",
    "on the same page": "in agreement and sharing the same understanding",
    "once in a blue moon": "very rarely",
    "piece of cake": "something very easy to do",
    "pros and cons": "advantages and disadvantages",
    "rule of thumb": "a practical, approximate guideline",
    "so far": "up to this point in time",
    "take a break": "pause for rest",
    "touch base": "briefly contact someone for an update",
    "under the weather": "feeling slightly ill",
    "up to date": "current with the latest information",
    "word of mouth": "information passed informally from person to person",
}


def _regular_inflect(verb: str) -> tuple[str, str, str]:
    if verb in IRREGULAR_VERBS:
        return IRREGULAR_VERBS[verb]
    if verb.endswith(("s", "x", "z", "ch", "sh", "o")):
        sg3 = verb + "es"
    elif verb.endswith("y") and len(verb) >= 2 and verb[-2] not in "aeiou":
        sg3 = verb[:-1] + "ies"
    else:
        sg3 = verb + "s"

    if verb.endswith("e"):
        past = verb + "d"
        ger = verb[:-1] + "ing" if not verb.endswith(("ee", "ye", "oe")) else verb + "ing"
    elif verb.endswith("y") and len(verb) >= 2 and verb[-2] not in "aeiou":
        past = verb[:-1] + "ied"
        ger = verb + "ing"
    else:
        past = verb + "ed"
        ger = verb + "ing"
    return (sg3, past, ger)


def _infer_pos_from_def(word: str, definition: str) -> str:
    low_w = word.casefold()
    if low_w in PRONOUNS:
        return "pronoun"
    if low_w in IRREGULAR_VERBS:
        return "verb"
    low_d = definition.strip().casefold()
    if low_d.startswith(("to ", "to cause ", "to make ", "to become ", "to put ", "to move ")):
        return "verb"
    if low_w.endswith("ly") and len(low_w) >= 5:
        return "adverb"
    if low_w.endswith(("ous", "ful", "less", "able", "ible", "al", "ic", "ive", "ish")) and len(low_w) >= 5:
        return "adjective"
    if low_d.startswith(("having ", "characterized by ", "relating to ", "pertaining to ", "of or pertaining", "full of ", "tending to ")):
        return "adjective"
    if low_w.endswith(("tion", "sion", "ment", "ness", "ity", "ship", "ance", "ence", "ism", "ist")):
        return "noun"
    if low_d.startswith(("a ", "an ", "the ", "one who ", "any ", "that which ")):
        return "noun"
    return "noun"


def _clean_definition(raw: str, *, max_len: int = 190) -> str:
    s = re.sub(r"\s+", " ", raw.strip())
    # Keep first crisp definition sentence/clause without archaic numbered junk.
    s = re.sub(r"^\d+\.\s*", "", s)
    parts = re.split(r"(?<=[.;])\s+(?=[A-Z0-9])", s)
    picked = parts[0].strip() if parts else s
    if len(picked) < 25 and len(parts) >= 2:
        picked = f"{picked} {parts[1].strip()}"
    if len(picked) > max_len:
        picked = picked[:max_len].rsplit(" ", 1)[0].rstrip(" ,;:-") + "…"
    return picked


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    RAW_CACHE.parent.mkdir(parents=True, exist_ok=True)
    if not RAW_CACHE.is_file():
        req = urllib.request.Request(WEBSTERS_URL, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=45) as resp:
            RAW_CACHE.write_bytes(resp.read())

    raw_dict: dict[str, str] = json.loads(RAW_CACHE.read_text(encoding="utf-8"))
    # Rank by pyspellchecker frequency so dictionary_mini holds the MOST useful everyday words!
    from spellchecker import SpellChecker

    sc = SpellChecker()
    freq = sc.word_frequency.dictionary

    # Normalize & score entries (prefer simple alphabetic words len 2..20).
    scored: list[tuple[int, str, str]] = []
    for k, v in raw_dict.items():
        w = k.strip().casefold()
        if not re.fullmatch(r"[a-z]{2,20}", w) or not isinstance(v, str) or len(v.strip()) < 8:
            continue
        scored.append((int(freq.get(w, 0)), w, v))
    scored.sort(key=lambda t: (-t[0], t[1]))

    # Keep top 16,000 high-frequency words + all pronouns + all irregular verbs.
    must_keep = set(PRONOUNS.keys()) | set(IRREGULAR_VERBS.keys())
    dict_mini: dict[str, list[str]] = {}
    nouns: list[str] = []
    verbs: dict[str, list[str]] = {}
    adjectives: list[str] = []
    adverbs: list[str] = []

    for f_score, w, raw_def in scored:
        if len(dict_mini) >= 16_000 and w not in must_keep:
            continue
        if f_score <= 0 and w not in must_keep and len(dict_mini) >= 10_000:
            continue
        cleaned = _clean_definition(raw_def)
        if not cleaned:
            continue
        pos = _infer_pos_from_def(w, cleaned)
        dict_mini[w] = [pos, cleaned]

        if pos == "noun" and len(nouns) < 4000:
            nouns.append(w)
        elif pos == "verb" and len(verbs) < 1800:
            verbs[w] = list(_regular_inflect(w))
        elif pos == "adjective" and len(adjectives) < 1800:
            adjectives.append(w)
        elif pos == "adverb" and len(adverbs) < 900:
            adverbs.append(w)

    # Guarantee all irregular verbs & pronouns appear in pos_lexicon even if omitted in raw source.
    for v in IRREGULAR_VERBS:
        if v not in verbs:
            verbs[v] = list(IRREGULAR_VERBS[v])

    pos_lexicon: dict[str, Any] = {
        "nouns": sorted(set(nouns)),
        "verbs": verbs,
        "adjectives": sorted(set(adjectives)),
        "adverbs": sorted(set(adverbs)),
        "pronouns": PRONOUNS,
        "names": {
            "female": sorted(set(FEMALE_NAMES)),
            "male": sorted(set(MALE_NAMES)),
            "neutral": sorted(set(NEUTRAL_NAMES)),
        },
        "phrases": PHRASES,
    }

    p_dict = OUT_DIR / "dictionary_mini.json.gz"
    p_pos = OUT_DIR / "pos_lexicon.json.gz"
    with gzip.open(p_dict, "wb") as f:
        f.write(json.dumps(dict_mini, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    with gzip.open(p_pos, "wb") as f:
        f.write(json.dumps(pos_lexicon, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))

    print(
        json.dumps(
            {
                "dictionary_mini_entries": len(dict_mini),
                "dictionary_mini_bytes": p_dict.stat().st_size,
                "pos_lexicon_bytes": p_pos.stat().st_size,
                "counts": {
                    "nouns": len(pos_lexicon["nouns"]),
                    "verbs": len(pos_lexicon["verbs"]),
                    "adjectives": len(pos_lexicon["adjectives"]),
                    "adverbs": len(pos_lexicon["adverbs"]),
                    "pronouns": len(pos_lexicon["pronouns"]),
                    "names_total": sum(len(v) for v in pos_lexicon["names"].values()),
                    "phrases": len(pos_lexicon["phrases"]),
                },
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
