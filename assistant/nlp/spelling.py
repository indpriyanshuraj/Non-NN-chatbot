"""Enhanced English spell corrector: pretrained `pyspellchecker` (160k words) + SymSpell fallback.

Non-neural, MIT-licensed frequency dictionary (`pyspellchecker` 0.9.1) with:
- High-precision common-misspelling table (`wirte`, `programing`, `cunolosry`, `wrods`, etc.)
- Sentence-initial typo repair (`"Wirte a story"` -> `"write a story"`) while preserving
  mid-sentence proper nouns (`Steve`, `Alex`, `Junagadh`, `Gujarat`)
- Strict protection for technical terms and romanized Hindi/Gujarati cues
"""

from __future__ import annotations

import re

try:
    from spellchecker import SpellChecker as _PkgSpellChecker
except Exception:  # pragma: no cover - optional fallback
    _PkgSpellChecker = None  # type: ignore[misc,assignment]

_COMMON_TYPOS: dict[str, str] = {
    "wirte": "write",
    "wriite": "write",
    "wrte": "write",
    "wrods": "words",
    "wrds": "words",
    "wodrs": "words",
    "sentenses": "sentences",
    "sentances": "sentences",
    "paragrafs": "paragraphs",
    "paragraphes": "paragraphs",
    "programing": "programming",
    "cunolosry": "compulsory",
    "compulsary": "compulsory",
    "compulsry": "compulsory",
    "minimun": "minimum",
    "maximun": "maximum",
    "betwen": "between",
    "approxmately": "approximately",
    "aprox": "approx",
    "custimization": "customization",
    "custimizable": "customizable",
    "sacrism": "sarcasm",
    "sarcsm": "sarcasm",
    "sarcasum": "sarcasm",
    "sumarize": "summarize",
    "sumnarize": "summarize",
    "summrize": "summarize",
    "smmarize": "summarize",
    "mesage": "message",
    "messge": "message",
    "esay": "essay",
    "esays": "essays",
    "descritive": "descriptive",
    "discriptive": "descriptive",
    "narative": "narrative",
    "argumentive": "argumentative",
    "arguementative": "argumentative",
    "arguement": "argument",
    "infomal": "informal",
    "fomal": "formal",
    "emial": "email",
    "emali": "email",
    "leter": "letter",
    "lettre": "letter",
    "recieve": "receive",
    "beleive": "believe",
    "thier": "their",
    "wierd": "weird",
    "occured": "occurred",
    "seperate": "separate",
    "definately": "definitely",
    "goverment": "government",
    "enviroment": "environment",
    "tommorow": "tomorrow",
    "tomorow": "tomorrow",
    "calender": "calendar",
    "begining": "beginning",
    "neccessary": "necessary",
    "adress": "address",
    "succesful": "successful",
    "diffrence": "difference",
    "differnce": "difference",
    "comparision": "comparison",
    "cmpare": "compare",
    "calulate": "calculate",
    "calcualte": "calculate",
    "divid": "divide",
    "multipli": "multiply",
    "substract": "subtract",
    "percantage": "percentage",
    "persent": "percent",
    "speling": "spelling",
    "speach": "speech",
    "artical": "article",
    "invitaiton": "invitation",
    "fourty": "forty",
    "wikipidea": "wikipedia",
    "fuent": "fluent",
    "fuently": "fluently",
    "charecter": "character",
    "charecters": "characters",
    "charcter": "character",
    "charcters": "characters",
    "diery": "diary",
    "diray": "diary",
    "wether": "weather",
    "wheather": "weather",
    "wheater": "weather",
    "weater": "weather",
    "waether": "weather",
    "fotecast": "forecast",
    "forcast": "forecast",
    "modrint": "modrinth",
    "modrith": "modrinth",
    "creater": "creator",
    "definiton": "definition",
    "defination": "definition",
    "defintion": "definition",
    "explian": "explain",
    "explan": "explain",
    "engish": "english",
    "grammer": "grammar",
    "langauge": "language",
    "histroy": "history",
    "histry": "history",
    "scince": "science",
    "sceince": "science",
    "geograpy": "geography",
    "biograpy": "biography",
    "phillosophy": "philosophy",
    "wich": "which",
    "whch": "which",
    "becuase": "because",
    "beacuse": "because",
    "alot": "a lot",
    "teh": "the",
    "waht": "what",
    "hwat": "what",
    "wher": "where",
    "doesnt": "doesn't",
    "didnt": "didn't",
    "cant": "can't",
    "wont": "won't",
    "summery": "summary",
    "sumary": "summary",
    "reffer": "refer",
    "rember": "remember",
    "remembr": "remember",
    "hauntd": "haunted",
    "poam": "poem",
    "pome": "poem",
    "stroy": "story",
    "jock": "joke",
    "joks": "jokes",
    "lates": "latest",
    "queston": "question",
    "questin": "question",
    "answr": "answer",
    "knwo": "know",
    "konw": "know",
    "abot": "about",
    "abuot": "about",
    "inveted": "invented",
    "invnted": "invented",
    "discovred": "discovered",
    "temprature": "temperature",
    "temparature": "temperature",
}

_PROTECTED_WORDS = frozenset(
    {
        # Technical / app / proper names
        "termux", "sqlite", "fts", "aiohttp", "sympy", "langid", "cmudict",
        "pyspellchecker", "github", "yaml", "json", "html", "css", "xml",
        "pdf", "docx", "ocr", "sms", "whatsapp", "email", "http", "https",
        "localhost", "api", "sse", "ppm", "ctw", "ppmi", "svd", "bm25",
        "kneser", "ney", "textrank", "lesk", "wordnet", "wikidata", "wikipedia",
        "wiktionary", "nominatim", "osrm", "overpass", "frankfurter", "crossref",
        "junagadh", "rajkot", "gujarat", "gandhinagar", "ahmedabad", "surat",
        "vadodara", "mumbai", "delhi", "india", "steve", "alex", "maya", "rohan",
        "asha", "kiran", "priyanshu", "python", "java", "javascript", "rust",
        "linux", "android", "regex", "token", "tokens", "emoji", "haiku",
        "difference", "differences", "helium", "iridium", "hydrogen", "summary",
        "summarize", "summarise", "compulsory", "diary", "dairy", "essay",
        "narrative", "descriptive", "argumentative", "informal", "formal",
        "syntax", "elements", "atomic", "nope", "nah", "yeah", "okay", "tldr",
        "sqrt", "cbrt", "calc", "lcm", "gcd", "hcf", "sin", "cos", "tan", "log",
        "paise", "rupee", "rupees", "litre", "litres", "liter", "liters",
        "millilitre", "millilitres", "cuboid", "pentagon", "hexagon", "heptagon",
        "octagon", "successor", "predecessor", "unitary", "distributive",
        # Romanized Hindi/Gujarati cues
        "hai", "hain", "nahi", "nahin", "kya", "aap", "kaise", "kaisa", "kaisi",
        "ho", "hoon", "namaste", "mujhe", "mera", "meri", "mere", "tum", "main",
        "mein", "aur", "kyun", "kahan", "kab", "kaun", "accha", "acha", "theek",
        "thik", "shukriya", "dhanyavad", "chhe", "che", "nathi", "kem", "cho",
        "tame", "tamne", "tamaru", "tamaro", "maru", "maro", "mari", "shu", "su",
        "kyan", "kyare", "kon", "saru", "saras", "majama", "aabhar", "namaskar",
        "mane", "bhai", "aaj", "aaje", "kale", "bahut", "varsad", "mausam",
        "havaman", "batao", "bataiye", "karo", "kaam", "ghar", "mitra", "dost",
        "aavyu", "khabar", "madad", "paani", "yaar", "kripya", "chahiye",
        # Irregular verbs that short fallback dictionaries might mangle
        "meant", "said", "told", "took", "went", "gone", "knew", "kept", "felt", "gave",
        "thought", "wrote", "written", "built", "spent", "broke", "broken",
    }
)

_BASE_FALLBACK_WORDS = (
    "about above across after again against all almost alone along already also although "
    "always among and another answer any anyone anything around ask average away back "
    "because been before behind being below between book break calculate capital change "
    "character check city clean clear close compare comparison compute condition convert "
    "could create current date day define definition detail details diary diff difference "
    "differences different direction discover distance divide email essay explain fact "
    "file files find first fix forecast formal form from give good goodbye great help "
    "history home hour hours how informal letter line lines list live long make maths "
    "mean message minimum maximum multiply narrative nature near note number page "
    "paragraph paragraphs percent percentage poem poetry problem program programming "
    "question rain ratio read report right route school sentence sentences short show "
    "simple solve speech spell spelling story subtract summarize summary table tell "
    "temperature thank thanks that their them then there these they thing think this "
    "time today tomorrow tonight under unit units very weather week word words work "
    "world write wrote year yesterday you your zero"
)


def _damerau_levenshtein(a: str, b: str, max_dist: int = 2) -> int:
    if abs(len(a) - len(b)) > max_dist:
        return max_dist + 1
    la, lb = len(a), len(b)
    dp = [[0] * (lb + 1) for _ in range(la + 1)]
    for i in range(la + 1):
        dp[i][0] = i
    for j in range(lb + 1):
        dp[0][j] = j
    for i in range(1, la + 1):
        row_min = max_dist + 1
        for j in range(1, lb + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            val = min(dp[i - 1][j] + 1, dp[i][j - 1] + 1, dp[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                val = min(val, dp[i - 2][j - 2] + 1)
            dp[i][j] = val
            if val < row_min:
                row_min = val
        if row_min > max_dist:
            return max_dist + 1
    return dp[la][lb]


class EnhancedSpellCorrector:
    """Uses pretrained `pyspellchecker` (160k words, MIT) with common-typo map & SymSpell fallback."""

    def __init__(self, max_edit_distance: int = 2) -> None:
        self.max_edit_distance = max_edit_distance
        self._pkg_checker = None
        if _PkgSpellChecker is not None:
            try:
                # Single 160k-word instance (cuts RAM in half vs separate d1+d2 copies).
                self._pkg_checker = _PkgSpellChecker(language="en", distance=2)
                self._pkg_checker.word_frequency.load_words(list(_PROTECTED_WORDS))
            except Exception:  # pragma: no cover
                self._pkg_checker = None
        self._fallback_vocab = frozenset(_BASE_FALLBACK_WORDS.split()) | _PROTECTED_WORDS

    @property
    def backend(self) -> str:
        return "pyspellchecker_160k" if self._pkg_checker is not None else "symspell_fallback"

    @property
    def vocab_size(self) -> int:
        if self._pkg_checker is not None:
            return len(self._pkg_checker.word_frequency.dictionary)
        return len(self._fallback_vocab)

    def is_common_word(self, word: str, *, min_count: int = 2) -> bool:
        """Return True for familiar everyday English words (filters obscure surnames like 'clyatt')."""
        low = word.casefold().strip()
        if not low.isascii() or not low.isalpha():
            return False
        if self._pkg_checker is not None:
            cnt = self._pkg_checker.word_frequency.dictionary.get(low, 0)
            return cnt >= min_count
        return low in self._fallback_vocab

    def correct_word(self, word: str, *, allow_capitalized: bool = False) -> str:
        low = word.casefold()
        if len(low) < 4 or not low.isascii() or not low.isalpha():
            return word
        # High-precision common typo map runs even if capitalized at sentence start!
        if low in _COMMON_TYPOS:
            if not word[0].isupper() or allow_capitalized:
                return _COMMON_TYPOS[low]
        if low in _PROTECTED_WORDS:
            return word
        # Preserve mid-sentence capitalized proper nouns (Steve, Alex, Gujarat, Java...).
        if word[0].isupper() and not allow_capitalized:
            return word
        # Inflected forms of known words are valid English, not typos.
        known_check = self._pkg_checker if self._pkg_checker is not None else self._fallback_vocab
        for suffix in ("ing", "ed", "es", "ly", "er", "est", "s"):
            if low.endswith(suffix) and len(low) - len(suffix) >= 3:
                if low[: -len(suffix)] in known_check:
                    return word

        if self._pkg_checker is not None:
            # Skip already-known English words quickly.
            if low in self._pkg_checker:
                return word
            # Check edit-distance-1 candidates first for precision & speed using the single instance.
            e1 = self._pkg_checker.known(self._pkg_checker.edit_distance_1(low))
            if e1:
                best1 = max(e1, key=lambda w: self._pkg_checker.word_frequency[w])  # type: ignore[union-attr]
                if best1 != low and best1.isalpha():
                    return best1
            if len(low) >= 6:
                c2 = self._pkg_checker.correction(low)
                if c2 and c2 != low and c2.isalpha():
                    return c2
            return word

        if low in self._fallback_vocab:
            return word
        # Without the 160k dictionary the fallback vocabulary is far too small to
        # guess from: it "corrected" hello -> tell and what -> that. Only the
        # explicit typo map above is trusted when pyspellchecker is missing.
        return word

    def correct_text(self, text: str) -> tuple[str, list[tuple[str, str]]]:
        """Return (corrected_text_for_matching, [(original, corrected), ...])."""
        changes: list[tuple[str, str]] = []

        def repl(match: re.Match[str]) -> str:
            tok = match.group(0)
            start = match.start()
            # Sentence-initial words (index 0 or preceded by sentence terminator) allow typo repair.
            prefix = text[:start].rstrip()
            at_sent_start = not prefix or prefix[-1] in ".!?\n"
            fixed = self.correct_word(tok, allow_capitalized=at_sent_start)
            if fixed != tok:
                changes.append((tok, fixed))
            return fixed

        corrected = re.sub(r"\b[a-zA-Z]{4,}\b", repl, text)
        # Context-sensitive real-word typo: "dairy writing" / "dairy entry" -> "diary ..."
        if re.search(r"\bdairy\s+(?:writing|entry|note|page|log)\b", corrected, re.IGNORECASE):
            corrected = re.sub(r"\bdairy(?=\s+(?:writing|entry|note|page|log)\b)", "diary", corrected, flags=re.IGNORECASE)
            changes.append(("dairy", "diary"))
        return corrected, changes


# Keep historical alias used across tests and imports.
SymSpellCorrector = EnhancedSpellCorrector
_DEFAULT_CORRECTOR: EnhancedSpellCorrector | None = None


def get_spell_corrector() -> EnhancedSpellCorrector:
    global _DEFAULT_CORRECTOR
    if _DEFAULT_CORRECTOR is None:
        _DEFAULT_CORRECTOR = EnhancedSpellCorrector()
    return _DEFAULT_CORRECTOR
