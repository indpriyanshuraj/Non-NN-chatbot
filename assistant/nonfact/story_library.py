"""Richer multi-archetype story scene library, fragment bank, LM fluency ranker & Markdown styling.

Implements the classical creativity improvements reviewed in `grok`:
1. 6 distinct story archetypes with varied scene-ordering rules (no single rigid skeleton).
2. 50+ unique reusable descriptive/action/reflection fragments tagged by scene role.
3. Classical LM fluency & anti-repetition selector using PPM-D + Modified Kneser-Ney
   (already loaded via `assistant.lm.loader`, zero extra RAM).
4. Topic/pronoun phrasing helpers & tasteful Markdown highlighting (**bold**, *italic*, __underline__).
5. Creative quality metrics (unique bigram ratio, repeated sentences, beat-label leak, LM scores).
"""

from __future__ import annotations

import random
import re
from collections import Counter
from dataclasses import dataclass
from typing import Sequence

from assistant.lm.loader import LanguageLayerBundle, load_language_layer
from assistant.nlp.lexicon import (
    all_names as _lex_all_names,
    is_name_token as _lex_is_name_token,
    lookup_pos as _lex_lookup_pos,
    name_gender as _lex_name_gender,
)

_STOP_WORDS = frozenset(
    {
        "the", "and", "for", "that", "this", "with", "from", "into", "over", "under",
        "was", "were", "are", "had", "has", "have", "not", "but", "they", "them",
        "their", "she", "her", "his", "him", "its", "who", "what", "when", "where",
        "which", "while", "then", "than", "just", "only", "also", "very", "more",
        "some", "such", "each", "even", "back", "down", "upon", "onto", "across",
        "about", "after", "before", "around", "through", "toward", "without", "again",
        "still", "there", "here", "one", "two", "could", "would", "should", "been",
    }
)

_FALLBACK_FEMALE_NAMES = frozenset(
    {
        "asha", "maya", "meera", "riya", "ananya", "tina", "sita", "priya", "diya",
        "kavya", "nina", "elena", "sara", "clara", "lena", "tara", "radha", "neha",
        "isha", "aditi", "pooja", "nisha", "hana", "sofia", "miriam", "zoya",
    }
)
_FALLBACK_MALE_NAMES = frozenset(
    {
        "rohan", "aarav", "kiran", "sam", "arjun", "vikram", "raj", "dev", "kabir",
        "omar", "leo", "noah", "amir", "adi", "rahul", "yash", "kunal", "mohan",
        "nikhil", "varun", "farhan", "mateo", "ethan", "sid", "pratik", "vihaan",
    }
)

_FALLBACK_NAME_POOL: tuple[str, ...] = (
    "Asha", "Maya", "Meera", "Ananya", "Priya", "Diya", "Kavya", "Isha",
    "Aditi", "Nisha", "Radha", "Neha", "Elena", "Clara", "Lena", "Tara",
    "Hana", "Sofia", "Zoya", "Miriam",
    "Rohan", "Aarav", "Arjun", "Vikram", "Dev", "Kabir", "Nikhil", "Varun",
    "Rahul", "Yash", "Kunal", "Farhan", "Omar", "Leo", "Noah", "Amir",
    "Mateo", "Ethan", "Pratik", "Vihaan",
)

_FEMALE_NAMES = _FALLBACK_FEMALE_NAMES
_MALE_NAMES = _FALLBACK_MALE_NAMES
CHARACTER_NAME_POOL: tuple[str, ...] = _FALLBACK_NAME_POOL


def get_character_name_pool() -> tuple[str, ...]:
    """Return expanded 300+ built-in lexicon names merged with fallback pool (lazy)."""
    extra = _lex_all_names()
    if not extra:
        return _FALLBACK_NAME_POOL
    seen: set[str] = set()
    merged: list[str] = []
    for n in (*extra, *_FALLBACK_NAME_POOL):
        k = n.casefold()
        if k not in seen:
            seen.add(k)
            merged.append(n)
    return tuple(merged)


def pick_fresh_name(
    rng: random.Random,
    *,
    avoid: Sequence[str] = (),
    exclude_set: set[str] | None = None,
) -> str:
    """Select a character name not recently used in this session (300+ name LRU pool)."""
    pool = get_character_name_pool()
    blocked = {n.casefold() for n in avoid} | {n.casefold() for n in (exclude_set or ())}
    fresh = [n for n in pool if n.casefold() not in blocked]
    if not fresh:
        oldest = [n for n in pool if n.casefold() not in {x.casefold() for x in avoid[-24:]}]
        fresh = oldest or list(pool)
    return rng.choice(fresh)

_BEAT_LABEL_RE = re.compile(
    r"\*\*(?:Setup|Problem|Attempt|Complication|Climax|Resolution|Introduction|Development|Sensory Details|Key Context|Further Details|Turning Point|Counterargument & Response|Conclusion):\*\*",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Pronouns:
    subj: str
    obj: str
    poss: str
    refl: str
    verb_s: bool  # True -> singular verb ("watches", "keeps")


def char_pronouns(chars: Sequence[str]) -> Pronouns:
    if len(chars) >= 2:
        return Pronouns("they", "them", "their", "themselves", verb_s=False)
    name = chars[0].casefold() if chars else ""
    g = _lex_name_gender(name)
    if g == "female" or name in _FEMALE_NAMES:
        return Pronouns("she", "her", "her", "herself", verb_s=True)
    if g == "male" or name in _MALE_NAMES:
        return Pronouns("he", "him", "his", "himself", verb_s=True)
    return Pronouns("they", "them", "their", "themselves", verb_s=False)


_KNOWN_SURNAMES_PERSON_CUES = frozenset(
    {
        "modi", "gandhi", "nehru", "tagore", "patel", "sharma", "verma", "singh",
        "gupta", "khan", "kapoor", "einstein", "newton", "darwin", "tesla", "curie",
        "shakespeare", "turing", "lovelace", "raman", "bose", "kalam", "angelou",
    }
)


def classify_entity_type(topic: str, facts: Sequence[str] = ()) -> str:
    """Lightweight non-NN entity classifier (`person`, `place`, `concept`, `object`)."""
    t = (topic or "").strip()
    if not t:
        return "concept"
    raw_words = t.split()
    low_words = [w.casefold().strip(".,!?") for w in raw_words]
    joined_facts = " ".join(facts or ()).casefold()

    if (
        _lex_is_name_token(raw_words[0])
        or low_words[0] in _FEMALE_NAMES
        or low_words[0] in _MALE_NAMES
        or any(w in _KNOWN_SURNAMES_PERSON_CUES for w in low_words)
        or re.search(r"\b(?:was born|is an? (?:indian |american |british )?(?:politician|author|poet|scientist|actor|leader|prime minister|president|inventor|composer)|born\s+\d{1,2}\s+\w+\s+\d{4})\b", joined_facts)
    ):
        if not (len(raw_words) == 1 and raw_words[0][:1].islower() and _lex_lookup_pos(raw_words[0]) in {"noun", "adjective", "verb", "adverb"} and low_words[0] not in _KNOWN_SURNAMES_PERSON_CUES):
            return "person"
    if re.search(r"\b(?:is a (?:city|town|country|state|river|mountain|continent|village|capital|district)|located in)\b", joined_facts):
        return "place"
    if len(raw_words) >= 2 and sum(1 for w in raw_words if w[:1].isupper()) >= 2:
        return "person" if any(w in _KNOWN_SURNAMES_PERSON_CUES for w in low_words) else "concept"
    if len(raw_words) == 1 and _lex_lookup_pos(low_words[0]) in {"adjective", "adverb", "verb", "pronoun"}:
        return "concept"
    return "object"


def format_topic_phrase(topic: str, *, facts: Sequence[str] = ()) -> str:
    """Attach a natural article only to singular common nouns (never PERSON/PLACE/verbs/adjectives/phrases!)."""
    t = topic.strip()
    if not t:
        return "an unexpected discovery"
    low = t.casefold()
    if low.startswith(("a ", "an ", "the ", "my ", "our ", "his ", "her ", "their ", "this ", "that ")):
        return t
    raw_words = t.split()
    words = low.split()
    ent_type = classify_entity_type(t, facts)
    if ent_type in {"person", "place"}:
        return t
    # Never prepend "a"/"an" to multi-word capitalized proper nouns (e.g. "Maya Angelou", "Tomar Rajput").
    if (
        len(raw_words) >= 2
        and sum(1 for w in raw_words if w[:1].isupper()) >= 2
    ) or _lex_is_name_token(raw_words[0]) or (words[0] in _FEMALE_NAMES or words[0] in _MALE_NAMES):
        if not (len(raw_words) == 1 and raw_words[0][:1].islower() and _lex_lookup_pos(raw_words[0]) in {"noun", "adjective", "verb", "adverb"}):
            return t
    # Never prepend "a"/"an" to phrases, pronouns, verbs, adjectives, or adverbs.
    if _lex_lookup_pos(t) == "phrase":
        return t
    if len(raw_words) == 1 and _lex_lookup_pos(raw_words[0]) in {"verb", "adjective", "adverb", "pronoun", "phrase"}:
        return t
    if words[-1].endswith("s") and not words[-1].endswith("ss"):
        return t
    # Abstract / uncountable nouns typically take no indefinite article.
    if words[-1] in {
        "rain", "snow", "monsoon", "summer", "winter", "spring", "autumn", "morning",
        "music", "silence", "hope", "time", "water", "light", "energy", "homework",
        "friendship", "courage", "kindness", "honesty", "nature", "science", "history",
        "space", "travel", "freedom", "peace", "fog", "wind", "thunder", "love", "sleep",
        "coffee", "tea", "honey", "traffic", "reading", "writing", "learning", "cycling",
    }:
        return t
    art = "an" if low[0] in "aeiou" else "a"
    return f"{art} {t}"


@dataclass(frozen=True)
class StoryArchetype:
    key: str
    label: str
    settings: tuple[str, ...]
    scene_order: tuple[str, ...]
    moods: tuple[str, ...]
    props: tuple[str, ...]


ARCHETYPES: tuple[StoryArchetype, ...] = (
    StoryArchetype(
        key="coastal_mystery",
        label="coastal mystery",
        settings=(
            "a salt-stained harbor watchhouse",
            "a windswept stone quay above the tide line",
            "a cedar boathouse smelling of rope and tar",
            "a cliffside signal station veiled in sea mist",
        ),
        scene_order=("arrival", "discovery", "obstacle", "quiet_moment", "turning_point", "return"),
        moods=("curious", "tense", "expectant"),
        props=("brass barometer", "waterproof ledger", "coiled hemp line", "wax-sealed tin"),
    ),
    StoryArchetype(
        key="journey_rail",
        label="overland journey",
        settings=(
            "a dusty branch-line station where bells rang twice an hour",
            "a slow wooden sleeper carriage crossing dry scrubland",
            "a shaded courtyard depot beneath banyan branches",
            "a limestone viaduct echoing above a seasonal riverbed",
        ),
        scene_order=("arrival", "quiet_moment", "discovery", "obstacle", "turning_point", "return"),
        moods=("restless", "observant", "hopeful"),
        props=("punched ticket stub", "dog-eared timetable", "insulated steel flask", "chalk slate"),
    ),
    StoryArchetype(
        key="community_slice",
        label="everyday community",
        settings=(
            "a sunlit corner bookshop tucked behind tamarind trees",
            "a busy neighborhood bakery still warm before sunrise",
            "a rooftop veranda lined with clay pots and folding chairs",
            "a tiled courtyard library where ceiling fans hummed softly",
        ),
        scene_order=("arrival", "quiet_moment", "obstacle", "discovery", "turning_point", "return"),
        moods=("warm", "reflective", "gentle"),
        props=("ring-bound notebook", "ceramic teacup", "pencil stub", "borrowed atlas"),
    ),
    StoryArchetype(
        key="craft_workshop",
        label="craft and invention",
        settings=(
            "a cluttered terrace workshop smelling of solder and sawdust",
            "a bright bicycle repair shed opening onto a quiet lane",
            "an attic radio desk humming with faint shortwave static",
            "a cool pottery courtyard stacked with drying clay vessels",
        ),
        scene_order=("arrival", "discovery", "obstacle", "turning_point", "quiet_moment", "return"),
        moods=("focused", "inventive", "patient"),
        props=("scratched caliper", "graph-paper sketch", "copper coil", "wooden mallet"),
    ),
    StoryArchetype(
        key="weather_rescue",
        label="storm and resolve",
        settings=(
            "a narrow river jetty swaying beside swollen brown currents",
            "a hillside schoolyard as monsoon clouds pressed low overhead",
            "a market alley glowing beneath sputtering backup bulbs",
            "a low concrete bridge linking two sleepy hamlets",
        ),
        scene_order=("arrival", "obstacle", "discovery", "turning_point", "quiet_moment", "return"),
        moods=("urgent", "steady", "determined"),
        props=("canvas satchel", "folded tarp", "whistle cord", "spare battery torch"),
    ),
    StoryArchetype(
        key="wonder_evening",
        label="evening wonder",
        settings=(
            "an old observatory terrace clear of city glare",
            "a lantern-lit canal walkway after dusk settled in",
            "a quiet tide-pool cove dotted with glass-smooth shallows",
            "a wide botanical glasshouse alive with dripping ferns",
        ),
        scene_order=("arrival", "discovery", "quiet_moment", "obstacle", "turning_point", "return"),
        moods=("wistful", "amazed", "calm"),
        props=("folding lens", "pressed leaf card", "cloth star chart", "small bell"),
    ),
)

# Each template uses safe format keys:
# {duo}, {lead}, {setting}, {topic}, {tp} (with article), {prop}, {mood},
# {subj}, {Subj}, {obj}, {poss}, {verb_keep}/{verb_pause}/{verb_smile}, {was_were}
SCENE_FRAGMENTS: dict[str, tuple[tuple[str, str], ...]] = {
    "arrival": (
        ("arr_1", "Late afternoon light slanted across {setting} when {duo} first arrived, carrying a {prop} and a single stubborn question about {tp}."),
        ("arr_2", "Nobody expected much from a quiet afternoon at {setting}, yet {duo} had come specifically to see what remained of {tp}."),
        ("arr_3", "The air outside {setting} carried an unfamiliar hum that day. {duo} stepped inside, set down a {prop}, and listened before saying a word about {tp}."),
        ("arr_4", "By the time {duo} reached {setting}, shadows already pooled along the doorstep. Every detail here seemed to whisper something unfinished about {tp}."),
        ("arr_5", "Morning had barely warmed the walls of {setting} when {duo} arrived {mood}, determined to look closer at {tp} than anyone had bothered to before."),
        ("arr_6", "Rain-washed steps led {duo} up to {setting}, where a {prop} rested beside fresh footprints pointing toward {tp}."),
    ),
    "discovery": (
        ("dis_1", "Tucked behind a weathered shelf, {duo} uncovered a folded sheet describing {tp} in cramped, unmistakable handwriting—a clue nobody remembered keeping."),
        ("dis_2", "What looked like ordinary clutter turned out to hold a pattern. Comparing marks against the {prop}, {duo} realized {tp} followed a quieter rhythm than the rumors suggested."),
        ("dis_3", "A half-erased tally on the painted wall caught {lead}'s eye first. Counting backward carefully revealed when {tp} had last changed hands."),
        ("dis_4", "Beneath a stack of faded receipts lay an unsigned note tied with cotton twine, pointing straight toward the forgotten edge of {tp}."),
        ("dis_5", "Listening patiently rather than rushing paid off: an offhand remark from a passerby linked {setting} directly to an older chapter of {tp}."),
        ("dis_6", "Spread flat under steady light, the small diagrams beside the {prop} began matching up, showing how {tp} connected three separate corners of the story."),
        ("dis_7", "A tiny brass tag stamped with a date sat wedged near the sill, proving {tp} was far older—and far more deliberate—than anyone assumed."),
        ("dis_8", "Tracing the faint chalk arrow outside {setting}, {duo} noticed a detail everyone else had walked right past: {tp} had left a clear trail."),
    ),
    "obstacle": (
        ("obs_1", "Before {duo} could finish verifying that lead, a sharp change in the breeze slammed the shutter and scattered two crucial pages across the damp floor."),
        ("obs_2", "Then the easy part ended. The outer latch jammed fast, daylight thinned rapidly, and the only readable copy mentioning {tp} had faded almost white along the crease."),
        ("obs_3", "An awkward silence followed when their first theory failed to hold up against plain arithmetic—forcing {duo} to discard a neat answer in favor of the truth."),
        ("obs_4", "Power flickered out for twenty long minutes, leaving only a thin beam over the {prop} while distant thunder rolled closer around {setting}."),
        ("obs_5", "Half the trail led nowhere at all, blocked by stacked crates and contradictory memories from locals who each swore their version of {tp} was right."),
        ("obs_6", "Time squeezed tighter than expected: the last door would lock within half an hour, and chasing the wrong hunch would erase the whole afternoon's work."),
        ("obs_7", "Doubt crept in gently when nothing matched on the first pass. {lead} stared at the {prop}, wondering if {tp} had simply outgrown the records left behind."),
        ("obs_8", "A sudden downpour drummed so loudly on the roof that conversation dropped to gestures, testing how steadily {duo} could keep track of the clues."),
    ),
    "quiet_moment": (
        ("qui_1", "For a brief spell, nobody spoke. Steam curled slowly from a warm cup while {setting} settled into its familiar background rhythm of creaking timber and distant voices."),
        ("qui_2", "Stepping back for two unhurried minutes cleared the clutter in {poss} thoughts. Sometimes {tp} made sense only once you stopped staring too tightly at it."),
        ("qui_3", "Outside, sparrows quarrelled briefly along the wire and flew off. Looking up from the {prop}, {lead} caught the ordinary humor tucked inside a serious search."),
        ("qui_4", "The scent of wet dust and crushed cardamom drifted past the open doorway, grounding {duo} in the plain, reassuring weight of the present moment."),
        ("qui_5", "Checking the quiet margin notes showed how carefully someone else had cared about {tp} years ago—patience written in ink rather than loud speeches."),
        ("qui_6", "Sitting side by side on the low step, {duo} traded small observations, letting each stray detail settle naturally into place."),
        ("qui_7", "A sliver of evening amber caught the edge of the {prop}, reminding {obj} that unfinished work still leaves room for wonder."),
        ("qui_8", "Between hurried errands, the steady tick of an old wall clock gave {setting} a calm pulse that eased the rush around {tp}."),
    ),
    "turning_point": (
        ("trn_1", "The real break arrived quietly—not from a grand guess, but from flipping the last page upside down. Instantly, the missing link in {tp} locked into view."),
        ("trn_2", "Connecting the date beside the {prop} with the overheard detail changed everything. Suddenly every loose thread surrounding {tp} pointed in one unmistakable direction."),
        ("trn_3", "Taking a breath, {duo} tested the simplest explanation left standing—and watched it solve in seconds what three complicated theories had missed."),
        ("trn_4", "When {lead} stopped trying to force the old story to fit and listened to what the evidence actually showed, {tp} clicked together with startling clarity."),
        ("trn_5", "A single overlooked hinge yielded with a soft sigh. Inside rested the exact piece needed to answer the question that had drawn {duo} to {setting}."),
        ("trn_6", "Working methodically instead of hurriedly, {duo} lined up the scattered scraps by timestamp—and finally read the true sequence behind {tp}."),
    ),
    "extra_scene": (
        ("ext_1", "A neighbor paused near the doorway, surprised to see anyone still curious about {tp}, and shared one crisp detail that brightened the whole picture."),
        ("ext_2", "Sketches scribbled along the margin looked clumsy at first, yet placing them side by side exposed a symmetry invisible in plain paragraphs."),
        ("ext_3", "Farther down the corridor, a painted signboard peeled softly at the corners, preserving an older name for {tp} that matched the ledger verbatim."),
        ("ext_4", "Every floorboard in {setting} seemed to hold a different note, turning a careful walk from one end to the other into an unplanned map of the place."),
        ("ext_5", "Comparing dry dates against lived memory revealed why small human habits mattered just as much as the headline version of {tp}."),
        ("ext_6", "Even after double-checking twice, one stubborn question refused to vanish: who had bothered leaving the {prop} where a curious stranger might find it?"),
        ("ext_7", "Laughter broke the tension briefly when a stray gust spun the loose draft cleanly onto the windowsill instead of into the street."),
        ("ext_8", "Rather than trusting a single neat rumor, {duo} cross-checked two independent accounts until the rough edges stopped arguing with each other."),
        ("ext_9", "Cool air slipped through the cracked louver, lifting the corner of the map and uncovering a pencil arrow drawn months earlier."),
        ("ext_10", "Marking every verified fact cleanly apart from open guesses kept the trail readable—and saved {duo} from chasing shadows twice."),
    ),
    "return": (
        ("ret_1", "By the time {duo} stepped back out past the gate of {setting}, the evening looked softer than before. {tp.capitalize()} no longer felt like a sealed rumor, only a story waiting for someone attentive enough to read it right."),
        ("ret_2", "They left the {prop} neatly where it belonged and walked away lighter than they had arrived—carrying verified notes, fresh curiosity, and a quiet grin."),
        ("ret_3", "Night settled gently over {setting} as {duo} closed the notebook for good. Whatever waited tomorrow, the honest thread of {tp} was safely recorded."),
        ("ret_4", "Looking back once from the corner, {lead} saw warm light lingering in the window of {setting}. Some mysteries end with fireworks; {tp} ended with clarity worth keeping."),
        ("ret_5", "No plaque marked the spot and nobody cheered, yet the whole afternoon changed how {duo} would remember {setting}—and how carefully {subj} would look next time."),
        ("ret_6", "With the last loose detail confirmed and tucked safely away, {duo} headed home along the quiet lane, already thinking of one small thing to tell the morning crowd about {tp}."),
    ),
}

# Genre-specific non-repeating expansion sentences for compositions.
COMP_EXPANSION_BANK: dict[str, tuple[str, ...]] = {
    "essay": (
        "Viewed closely, *{topic}* sits at the intersection of daily habit and long-term consequence.",
        "Real progress around {topic} rarely comes from grand slogans alone; it grows out of patient, measurable choices.",
        "When people examine {topic} with honest curiosity rather than bias, disagreements become far more productive.",
        "Historically, societies that documented both failures and successes in {topic} adapted faster than those chasing quick fixes.",
        "Education plays a quiet but decisive role here, equipping ordinary readers to distinguish evidence from hype.",
        "Cost, fairness, and accessibility often decide whether good ideas surrounding {topic} actually reach everyone who needs them.",
        "Comparing two practical settings reveals that context matters: what works smoothly in one community may need tuning in another.",
        "Even small pilot experiments around {topic} reveal surprising friction points that abstract theory overlooks.",
        "Clear benchmarks keep everyone accountable and stop well-meaning efforts from drifting off course.",
        "Listening to people directly affected by {topic} consistently surfaces details missing from distant summaries.",
        "Long-term sustainability requires balancing immediate convenience with the quiet obligations owed to future years.",
        "Technology can widen the reach of {topic}, yet human judgment still anchors the choices that matter most.",
        "Transparent reporting builds trust faster than defensive promises, especially when unexpected setbacks appear.",
        "Ultimately, how seriously a generation treats {topic} says something lasting about the standards it wants to keep.",
    ),
    "argumentative_essay": (
        "Supporters of a measured stance on *{topic}* point to clear, repeatable gains visible across real communities.",
        "Skeptics raise legitimate concerns about workload, hidden costs, and unequal access—points that deserve direct answers rather than dismissal.",
        "A policy that sounds effortless on paper often behaves differently once pressed into real schedules and limited budgets.",
        "Pilot programs offer a sensible middle ground, testing whether claims about {topic} survive contact with everyday constraints.",
        "Evidence carries far more weight than repetition; a single well-checked example outweighs ten vague generalizations.",
        "Setting clear limits prevents the benefits of {topic} from quietly tipping into burnout or unintended side effects.",
        "Transparency about trade-offs actually strengthens an argument by showing that opposing views were seriously weighed.",
        "Revising an approach when fresh facts arrive is not weakness—it is the hallmark of honest reasoning.",
        "Fair comparison requires judging both the status quo and the proposed alternative by the same realistic yardstick.",
        "Over time, communities that balance ambition with safeguards tend to keep gains that rushed mandates quickly lose.",
        "Personal stories illustrate why numbers matter, while reliable data prevents rare anecdotes from distorting the whole picture.",
        "Responsible advocacy means naming who benefits first, who carries the cost, and how any gap can be narrowed.",
    ),
    "descriptive_essay": (
        "Up close, *{topic}* reveals layered textures that disappear from a rushed glance across the room.",
        "Subtle contrasts carry the mood—cool shadow beside sudden warmth, sharp outline beside soft movement.",
        "Even the quiet background sounds surrounding {topic} shape how vividly the scene stays lodged in memory.",
        "Light transforms the mood hour by hour, shifting familiar surfaces from crisp morning clarity to softer evening amber.",
        "Small imperfections often hold the most character, hinting at steady use rather than showroom stillness.",
        "Noticing one concrete detail—a crease, a glint, a faint rhythm—anchors the wider scene far better than broad adjectives.",
        "Motion and stillness take turns here, giving the observer room to notice how every element answers the others.",
        "Observers often walk away carrying a distinct scent or sound tied permanently to {topic} long after the day ends.",
        "Space feels subtly rearranged by its presence, drawing attention naturally toward what matters most in the frame.",
        "Taken as a whole, the impression is neither loud nor hurried; it lingers quietly like a well-remembered photograph.",
    ),
    "narrative_essay": (
        "At the time, I had no idea how much that small hour around *{topic}* would stick with me afterward.",
        "Every awkward first attempt taught me something practical that no tidy instruction sheet had warned about.",
        "Halfway through, my confidence dipped sharply, and walking away looked tempting for a few quiet minutes.",
        "A passing remark from someone nearby steadied me just enough to slow down and try again carefully.",
        "Once I stopped rushing to look effortless, the rhythm of the moment softened and started making sense.",
        "Small missteps turned into the exact details I remember clearest—the wobble before balance, the sigh after relief.",
        "By the end, nothing dramatic had changed on the outside, yet my own hesitation had quietly shrunk.",
        "Looking back now, the real milestone was learning to stay patient during the messy middle rather than skipping past it.",
        "I still smile whenever {topic} comes up in conversation, remembering how uncertain the first step felt.",
        "That afternoon became a quiet reminder that steady curiosity carries you much farther than waiting to feel ready.",
    ),
    "diary_entry": (
        "Writing this down keeps the sharper edges of *{topic}* from blurring together before morning arrives.",
        "Part of me kept replaying one tiny moment from the afternoon, wondering if I could have handled it more calmly.",
        "Stepping outside for a breather helped more than overthinking; the cooler air reset my mood almost immediately.",
        "It felt surprisingly reassuring to notice the small ordinary things that stayed steady while everything else shifted.",
        "I caught myself smiling at a passing detail I would normally have rushed right past on a busy weekday.",
        "Tomorrow I want to keep things simple: tackle one honest priority first and leave room to breathe afterward.",
        "Maybe progress does not need to feel dramatic to count—just staying attentive through the quiet stretches matters too.",
        "I am glad I took a few unhurried lines tonight instead of scrolling past how the day actually felt.",
    ),
    "formal_letter": (
        "This adjustment regarding {topic} would support smoother coordination and clearer expectations for everyone involved.",
        "Several practical benefits stand out immediately, including better time management and fewer avoidable delays.",
        "Should approval require additional background notes, attendance records, or a concise schedule, I would be glad to furnish them promptly.",
        "I remain flexible regarding exact timings and am happy to align with whatever arrangement best suits your office.",
        "A brief written confirmation once reviewed will help us communicate accurate details without confusion.",
        "We value the consistent guidance your office provides and seek to follow every established guideline carefully.",
    ),
    "informal_letter": (
        "Honestly, talking it through with you always makes half the tangles feel way simpler than they look alone.",
        "Life here has been moving in small steady bursts, with plenty of ordinary laughs tucked between deadlines.",
        "Promise you will fill me in on everything happening at your end too—even the tiny mundane updates count.",
        "If our schedules line up next month, let us actually catch up properly over tea instead of trading hasty texts.",
        "Funny how certain weeks fly by until something like {topic} makes you stop and appreciate the people around you.",
    ),
    "email": (
        "Please let me know if you need any additional details or would like to confirm next steps.",
        "I will follow up promptly as soon as there is an update from my side.",
        "Feel free to reply directly to this email if any change is needed.",
    ),
}


def _content_tokens(text: str) -> set[str]:
    plain = re.sub(r"[*_`~]", "", text.casefold())
    return {w for w in re.findall(r"[a-z]{3,}", plain) if w not in _STOP_WORDS}


def _bigrams(text: str) -> set[tuple[str, str]]:
    plain = re.sub(r"[*_`~]", "", text.casefold())
    toks = re.findall(r"[a-z0-9']+", plain)
    return {(toks[i], toks[i + 1]) for i in range(len(toks) - 1)}


def _jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


class FluencyRanker:
    """Classical candidate selector combining PPM-D, Modified Kneser-Ney & anti-repetition."""

    def __init__(self, bundle: LanguageLayerBundle | None = None) -> None:
        self.bundle = bundle if bundle is not None else load_language_layer()

    def score_candidate(
        self,
        text: str,
        *,
        used_tokens: list[set[str]] | None = None,
        used_bigrams: set[tuple[str, str]] | None = None,
    ) -> float:
        plain = re.sub(r"[*_`~]", "", text).strip()
        if not plain:
            return 0.0
        # 1. Classical LM fluency signals (already loaded, ~0.39 MB on disk).
        ppm_s = self.bundle.ppm_model.fluency_score(plain) if self.bundle.ppm_model else 0.55
        kn_s = self.bundle.kn_model.fluency_score(plain) if self.bundle.kn_model else 0.55
        fluency = 0.5 * ppm_s + 0.5 * kn_s

        # 2. Strong anti-repetition penalty against already emitted sentences/paragraphs.
        toks = _content_tokens(plain)
        max_sim = max((_jaccard(toks, prev) for prev in (used_tokens or [])), default=0.0)
        bgs = _bigrams(plain)
        bg_overlap = (len(bgs & used_bigrams) / len(bgs)) if (bgs and used_bigrams) else 0.0
        novelty = max(0.0, 1.0 - (1.25 * max_sim + 0.75 * bg_overlap))

        return round(0.35 * fluency + 0.65 * novelty, 4)

    def pick_best(
        self,
        candidates: Sequence[tuple[str, str]],
        *,
        used_ids: set[str],
        used_tokens: list[set[str]],
        used_bigrams: set[tuple[str, str]],
        rng: random.Random,
        max_jaccard: float = 0.55,
    ) -> tuple[str, str] | None:
        """Pick a fresh, fluent, non-repetitive (id, text) from candidates."""
        fresh = [(cid, txt) for cid, txt in candidates if cid not in used_ids]
        if not fresh:
            return None
        scored: list[tuple[float, str, str]] = []
        for cid, txt in fresh:
            toks = _content_tokens(txt)
            sim = max((_jaccard(toks, prev) for prev in used_tokens), default=0.0)
            if sim > max_jaccard:
                continue
            s = self.score_candidate(txt, used_tokens=used_tokens, used_bigrams=used_bigrams)
            # Small jitter keeps repeated runs lively while keeping top fluent picks.
            scored.append((s + rng.uniform(0.0, 0.14), cid, txt))
        if not scored:
            # Relax similarity gate once rather than returning empty, still strictly excluding used_ids.
            for cid, txt in fresh:
                s = self.score_candidate(txt, used_tokens=used_tokens, used_bigrams=used_bigrams)
                scored.append((s + rng.uniform(0.0, 0.1), cid, txt))
        scored.sort(key=lambda item: item[0], reverse=True)
        _, cid, txt = scored[0]
        return cid, txt


def _safe_replace_once(text: str, phrase: str, wrapper_open: str, wrapper_close: str) -> str:
    """Wrap the first unformatted occurrence of `phrase` in Markdown emphasis."""
    clean = phrase.strip()
    if len(clean) < 3 or any(ch in clean for ch in "*_`"):
        return text
    pat = re.compile(rf"(?<![\w*_])({re.escape(clean)})(?![\w*_])", re.IGNORECASE)
    m = pat.search(text)
    if not m:
        return text
    return text[: m.start()] + wrapper_open + m.group(1) + wrapper_close + text[m.end() :]


def highlight_prose_md(
    paragraphs: list[str],
    *,
    topic: str = "",
    characters: Sequence[str] = (),
    key_terms: Sequence[str] = (),
) -> list[str]:
    """Tastefully highlight main words via **bold**, *italic*, and __underline__."""
    out: list[str] = []
    topic_bolded = False
    topic_italiced = False
    chars_bolded: set[str] = set()
    underlined_once = False
    italic_hits = 0

    for idx, raw_p in enumerate(paragraphs):
        p = raw_p
        # Don't double-style headings, list items, or pre-formatted lines.
        if p.lstrip().startswith(("#", "-", "*", ">", "**Date:", "**To:", "**Subject:", "**NOTICE**")):
            out.append(p)
            continue

        # Bold characters on first appearance.
        for ch in characters:
            if ch and ch not in chars_bolded:
                new_p = _safe_replace_once(p, ch, "**", "**")
                if new_p != p:
                    p = new_p
                    chars_bolded.add(ch)

        # Bold topic once early, italicize softly once later.
        if topic and len(topic) >= 3:
            if not topic_bolded:
                new_p = _safe_replace_once(p, topic, "**", "**")
                if new_p != p:
                    p = new_p
                    topic_bolded = True
            elif not topic_italiced and idx >= max(1, len(paragraphs) // 2):
                new_p = _safe_replace_once(p, topic, "*", "*")
                if new_p != p:
                    p = new_p
                    topic_italiced = True

        # Underline one pivotal insight / clue / key term near the turning point or end.
        if not underlined_once and idx >= max(1, len(paragraphs) - 2):
            for pivot in ("clarity worth keeping", "honest thread", "simple explanation", "missing link", "unmistakable direction", "true sequence", "measurable choices", "honest reasoning", "patient during the messy middle"):
                if pivot in p.casefold():
                    p = _safe_replace_once(p, pivot, "__", "__")
                    underlined_once = True
                    break
            if not underlined_once and key_terms:
                for kt in key_terms:
                    if kt and kt.casefold() != topic.casefold() and len(kt) >= 5:
                        new_p = _safe_replace_once(p, kt, "__", "__")
                        if new_p != p:
                            p = new_p
                            underlined_once = True
                            break

        # Italicize up to 2 tasteful sensory/key terms across the whole piece.
        if italic_hits < 2 and key_terms:
            for kt in key_terms:
                if italic_hits >= 2:
                    break
                if kt and kt.casefold() != topic.casefold() and len(kt) >= 5:
                    new_p = _safe_replace_once(p, kt, "*", "*")
                    if new_p != p:
                        p = new_p
                        italic_hits += 1

        out.append(p)
    return out


def measure_creative_quality(text: str, *, bundle: LanguageLayerBundle | None = None) -> dict[str, object]:
    """Compute classical diversity, repetition, label-leak & LM fluency metrics."""
    plain = re.sub(r"[*_`#>]", "", text)
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n\n+", plain) if len(s.strip().split()) >= 5]
    norm_sents = [re.sub(r"\s+", " ", s.casefold()) for s in sents]
    counts = Counter(norm_sents)
    repeated = sum(c - 1 for c in counts.values() if c > 1)

    toks = re.findall(r"[a-z0-9']+", plain.casefold())
    bigrams = [(toks[i], toks[i + 1]) for i in range(len(toks) - 1)]
    uniq_bg_ratio = (len(set(bigrams)) / len(bigrams)) if bigrams else 1.0

    lm = bundle if bundle is not None else load_language_layer()
    ppm_bpc = round(lm.ppm_model.bits_per_char(plain[:600]), 3) if lm.ppm_model else None
    kn_ppl = round(lm.kn_model.perplexity(plain[:600]), 2) if lm.kn_model else None

    return {
        "word_count": len(toks),
        "sentence_count": len(sents),
        "repeated_sentences": repeated,
        "unique_bigram_ratio": round(uniq_bg_ratio, 4),
        "has_beat_labels": bool(_BEAT_LABEL_RE.search(text)),
        "ppm_bpc": ppm_bpc,
        "kn_ppl": kn_ppl,
    }
