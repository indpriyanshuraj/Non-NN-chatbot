"""Compact SymSpell (symmetric-delete) English spelling corrector (build-plan §8.1).

Runs selectively on lowercase English alphabetic tokens only so proper nouns,
technical terms, and romanized Hindi/Gujarati words are never silently corrupted.
"""

from __future__ import annotations

import re

# Compact starter frequency dictionary covering everyday questions, assistant
# domains, and high-frequency vocabulary. Larger dictionary can load offline later.
_BASE_VOCAB_WORDS = (
    "about above across after again against all almost alone along already also although "
    "always among and another answer any anyone anything around ask average away back "
    "because been before behind being below between bicycle boiling book both break "
    "calculate call came camera can cannot capital carbon card carry cause celsius "
    "change check chemical city clean clear close cloud cloudy code coding cold colour "
    "color compare comparison compute computer condition convert could country create "
    "created current date day define definition degree delhi delete desert detail details did "
    "diff difference differences different direction directions discover discovered distance document documents does done down during "
    "earth east egg electric electricity element elements elephant eloquent email english error evening "
    "every everything exact example explain fact factoid fahrenheit famous far fast "
    "file files find first fix flat flow forecast forget forgot found france free "
    "from front funny future gas general genetic get girl give good goodbye great "
    "green group gujarat half happen happy have hello help here high history home "
    "helium honest hour hours house how humidity hydrogen image important india indian "
    "information internet invent invented invention iron island issue java javascript "
    "junagadh just keep kernel key know known language large largest last late later "
    "laugh learn left less life light like limit linux list little live local location "
    "london long look lost love machine made main make many maps mars maths mean "
    "meaning meant memory message mile miles minute minutes mistake mitigate mobile model "
    "modern molecule money month moon more morning most mountain much mumbai music "
    "name national natural nature near need never new news next night nitrogen north "
    "not nothing now number ocean office often old only open opinion orange order "
    "other out over overcast oxygen page paint painted paper paris park part past "
    "people percent percentage perimeter period periodic pernicious phone photo "
    "photosynthesis pixel place planet plant plants poem poetry point population "
    "power pragmatic pressure pretty printing problem process program programming "
    "project protocol python question quick rain rainbow rainstorm rainy ratio read "
    "really reason recover red relative relativity reliability repair reply report "
    "request reset resilient result right river road robot room route router run "
    "safe safely samsung saturday say school science screen script search second "
    "seconds security see seen send sentence series server session short show signal "
    "simple since sky sleepy small snow solar solve some someone something sorry "
    "sound south space speak speed spell square star stars start state station "
    "storage story street student sun sunday sunny surat summarize summarise summary symbol syntax system table "
    "take talk tallest tea telephone telescope tell temperature tenacious termux "
    "test thank thanks that their them then there these they thing think this "
    "thought told took said went gone knew kept felt gave "
    "three through thunder thunderstorm time today tokyo tomorrow tonight too top "
    "train travel tree true turn two ubiquitous umbrella under understand unit "
    "units until up use used useful user value verbose version versus very video "
    "wait want warm was water way weather week weekend west what when where which "
    "while who why wide wife wind window windows winter with without word words "
    "work world write written wrote year yes yesterday you young your zero "
    "going doing coming looking making taking getting saying seeing trying using "
    "working talking asking giving finding feeling thinking knowing telling needing "
    "wanting waiting playing running walking reading writing sitting standing starting "
    "stopping living moving turning bringing calling happening looking meaning asking "
    "remove strip delete add count reverse sort dedupe uppercase lowercase capitalize hash "
    "encrypt decrypt compress archive joke jokes news headline headlines emoji emojis "
    "palindrome anagram letter letters vowel vowels consonant consonants line lines "
    "sentence sentences character characters tell show give list check verify explain "
    "describe summarize translate weather forecast temperature rain umbrella city country "
    "distance route directions near far hour minute second today tomorrow yesterday morning "
    "evening night week month year number numbers math arithmetic calculate solve compute "
    "definition mean meaning quick fast easy simple correct wrong right left top bottom "
    "open close start stop begin finish read write speak listen watch play run walk talk "
    "text texts string strings message messages sentence sentences example examples sample "
    "list item items order sequence result output input question answer reply value values "
    "summary details detail note notes word words letter letter case capital punctuation "
    "translate translation language english hindi gujarati convert conversion unit units "
    "chart graph table row rows column columns file files data record records "
    "first second third last next previous final total sum count amount "
    "prime primes square root squared cubed power decimal circle radius diameter "
    "triangle cube volume circumference percentage discount increase decrease average "
    "ratio perimeter factorial solve equation expression plus minus divided choose "
    "digit digits product quotient remainder modulo fraction numerator denominator "
    "angle degrees area length width height weight speed distance time"
)

_IGNORE_WORDS = frozenset(
    {
        "hai", "hain", "nahi", "nahin", "kya", "aap", "kaise", "kaisa", "kaisi",
        "ho", "hoon", "namaste", "mujhe", "mera", "meri", "tum", "main", "mein",
        "aur", "kyun", "kahan", "kab", "kaun", "accha", "theek", "shukriya",
        "chhe", "che", "nathi", "kem", "cho", "tame", "tamne", "tamaru", "maru",
        "shu", "kyan", "kyare", "kon", "saru", "aabhar", "namaskar", "mane",
        "bhai", "aaj", "bahut", "varsad", "mausam", "batao",
    }
)


def _edits_delete(word: str, max_dist: int) -> set[str]:
    deletes: set[str] = set()
    queue = {word}
    for _ in range(max_dist):
        next_q: set[str] = set()
        for w in queue:
            if len(w) <= 1:
                continue
            for i in range(len(w)):
                d = w[:i] + w[i + 1 :]
                if d not in deletes:
                    deletes.add(d)
                    next_q.add(d)
        queue = next_q
    return deletes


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


class SymSpellCorrector:
    """Symmetric-delete spell corrector with edit distance <= 2."""

    def __init__(self, words: dict[str, int] | None = None, max_edit_distance: int = 2) -> None:
        self.max_edit_distance = max_edit_distance
        if words is None:
            words = {}
            for rank, tok in enumerate(_BASE_VOCAB_WORDS.split(), start=1):
                # Higher weight for earlier/shorter core words if ties occur.
                words[tok] = max(words.get(tok, 0), 1000 - rank)
        self.freq: dict[str, int] = dict(words)
        self.deletes: dict[str, list[str]] = {}
        for word in self.freq:
            for d in _edits_delete(word, max_edit_distance):
                self.deletes.setdefault(d, []).append(word)

    def correct_word(self, word: str) -> str:
        low = word.casefold()
        if (
            len(low) < 4
            or not low.isascii()
            or not low.isalpha()
            or low in self.freq
            or low in _IGNORE_WORDS
        ):
            return word
        # Preserve capitalized proper nouns (unless sentence-initial handled by caller).
        if word[0].isupper():
            return word
        # Inflected forms of known words are valid English, not typos.
        for suffix in ("ing", "ed", "es", "ly", "er", "est", "s"):
            if low.endswith(suffix) and len(low) - len(suffix) >= 3:
                if low[: -len(suffix)] in self.freq:
                    return word

        candidates: dict[str, tuple[int, int]] = {}
        lookup_keys = {low} | _edits_delete(low, self.max_edit_distance)
        for key in lookup_keys:
            if key in self.freq:
                dist = _damerau_levenshtein(low, key, self.max_edit_distance)
                if dist <= self.max_edit_distance:
                    candidates[key] = (dist, -self.freq[key])
            for cand in self.deletes.get(key, ()):
                if cand in candidates:
                    continue
                dist = _damerau_levenshtein(low, cand, self.max_edit_distance)
                if dist <= self.max_edit_distance:
                    candidates[cand] = (dist, -self.freq[cand])

        if not candidates:
            return word
        best_word, (best_dist, _) = min(candidates.items(), key=lambda kv: kv[1])
        # Distance-2 edits are only trusted on longer words. On 5-6 letter words
        # they turn real words into other words ("prime" -> "time").
        if len(low) <= 6 and best_dist > 1:
            return word
        return best_word

    def correct_text(self, text: str) -> tuple[str, list[tuple[str, str]]]:
        """Return (corrected_text_for_matching, [(original, corrected), ...])."""
        changes: list[tuple[str, str]] = []

        def repl(match: re.Match[str]) -> str:
            tok = match.group(0)
            fixed = self.correct_word(tok)
            if fixed != tok:
                changes.append((tok, fixed))
            return fixed

        corrected = re.sub(r"\b[a-zA-Z]{4,}\b", repl, text)
        return corrected, changes


_DEFAULT_CORRECTOR: SymSpellCorrector | None = None


def get_spell_corrector() -> SymSpellCorrector:
    global _DEFAULT_CORRECTOR
    if _DEFAULT_CORRECTOR is None:
        _DEFAULT_CORRECTOR = SymSpellCorrector()
    return _DEFAULT_CORRECTOR
