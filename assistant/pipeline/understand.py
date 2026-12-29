"""Stage 3: Understanding with MaxEnt classifier, slots, SymSpell, and coref (§8.3)."""

from __future__ import annotations

import re

from assistant.nlp.coref import resolve_coreference
from assistant.nlp.intent_classifier import get_intent_classifier
from assistant.nlp.length_control import compute_length_spec
from assistant.nlp.numbers import normalize_word_numbers
from assistant.nlp.slots import extract_comparison_pair, extract_slots
from assistant.nonfact.compositions import detect_composition_kind
from assistant.nonfact.pragmatics import analyze_pragmatics
from assistant.pipeline.normalise import NormalisedInput, apply_spell_correction
from assistant.types import LanguageInfo, SemanticFrame, SessionState

_GREETING_RE = re.compile(
    r"^(?:hi|hello|hey|good (?:morning|afternoon|evening)|namaste|namaskar|kem cho)(?:\s+(?:there|again|assistant|bot))?\b[.!?]*$",
    re.IGNORECASE,
)
_WHO_ARE_YOU_RE = re.compile(
    r"\b(?:who are you|what are you|what can you do|your name|introduce yourself)\b",
    re.IGNORECASE,
)
_THANKS_RE = re.compile(
    r"^(?:thanks|thank you|thankyou|thx|shukriya|dhanyavad|aabhar)(?:\s+(?:a lot|so much|again))?\b[.!?]*$",
    re.IGNORECASE,
)
_GOODBYE_RE = re.compile(r"^(?:bye|goodbye|see you|good night|exit|quit)\b[.!?]*$", re.IGNORECASE)
_REPAIR_RE = re.compile(
    r"^(?:no[, ]+i meant|actually[, ]+i meant|sorry[, ]+i meant|i meant|"
    r"that(?:\'?s| is) not what i asked|not what i asked|no[, ]+i said|"
    r"i was asking about|please answer the question)\b",
    re.IGNORECASE,
)
_HOW_ARE_YOU_RE = re.compile(
    r"\b(?:how are you(?: doing)?|how(?:\'?s| is) it going|what(?:\'?s| is) up|"
    r"how do you feel|kaise ho|kaisi ho|kem cho)\b",
    re.IGNORECASE,
)
_IDENTITY_RE = re.compile(
    r"\b(?:are you (?:a )?(?:human|real|ai|robot|bot|machine|person)|"
    r"who (?:made|created|built|trained) you|what model are you|what are you running on|"
    r"are you (?:chatgpt|an llm|a neural network|gpt))\b",
    re.IGNORECASE,
)
_HELP_RE = re.compile(
    r"^(?:help|commands|what can i ask(?: you)?|what do you support|how do you work|"
    r"what are your capabilities)\b[?.!]*$",
    re.IGNORECASE,
)
_ACK_RE = re.compile(
    r"^(?:ok(?:ay)?|k|cool|nice|great|got it|alright|all right|sure|fine|noted|understood)\b[.!]*$",
    re.IGNORECASE,
)
_SORRY_RE = re.compile(r"^(?:sorry|my bad|apologies|apologise|apologize|oops)\b[.!]*$", re.IGNORECASE)

_WHO_AM_I_RE = re.compile(
    r"\b(?:who am i|what(?:\'?s| is) my name|do you remember (?:my name|what i asked you to call me)|what (?:did i ask|i asked) you to call me|what should you call me)\b",
    re.IGNORECASE,
)
_KNOW_ABOUT_ME_RE = re.compile(r"\bwhat do you know about me\b", re.IGNORECASE)
_YOU_SAID_RE = re.compile(r"\b(?:you said earlier|what did you say earlier|did you say earlier)\b", re.IGNORECASE)
_I_SAID_RE = re.compile(r"\bwhat did i say earlier\b", re.IGNORECASE)
_TALK_ABOUT_RE = re.compile(r"\bwhat did we talk about\b", re.IGNORECASE)
_MY_CITY_RE = re.compile(
    r"\b(?:where do i live|what city do i live in|which city do i live in|what(?:\'?s| is) my city)\b",
    re.IGNORECASE,
)
_REMEMBER_ME_RE = re.compile(
    r"\b(?:do you remember me|what do you remember(?: about me)?|do you know me|"
    r"what have you remembered)\b",
    re.IGNORECASE,
)
_SET_NAME_RE = re.compile(
    r"(?:\bmy name is\s+|\bcall me\s+(?!back\b|later\b|again\b|now\b|when\b))([A-Za-z][A-Za-z0-9 '\-]{0,40})",
    re.IGNORECASE,
)
_SET_CITY_RE = re.compile(r"\bi live in\s+([A-Za-z][A-Za-z '\-]{1,40})", re.IGNORECASE)
_SET_ATTR_RE = re.compile(
    r"\b(?:remember(?:\s+that)?\s+)?my\s+(age|city|school|class|grade|birthday|pet|hobby|job|role|country|email|phone|favorite\s+\w+|favourite\s+\w+)\s+is\s+([^?.!\n]{1,60})",
    re.IGNORECASE,
)
_REMEMBER_FACT_RE = re.compile(
    r"^\s*remember(?:\s+that)?\s+([A-Za-z][A-Za-z0-9 _\-]{1,35})\s+(?:is|=)\s+([^?.!\n]{1,80})",
    re.IGNORECASE,
)
_GET_ATTR_RE = re.compile(
    r"\bwhat\s+is\s+my\s+(age|school|class|grade|birthday|pet|hobby|job|role|country|city|email|phone|favorite\s+\w+|favourite\s+\w+)\b",
    re.IGNORECASE,
)
_VAR_LIST_RE = re.compile(r"^\s*(?:show|list|what\s+are)\s+(?:my\s+|all\s+)?(?:math\s+|maths\s+)?(?:vars|variables)\s*[?.!]*$", re.IGNORECASE)
_VAR_CLEAR_RE = re.compile(r"^\s*(?:clear|reset|forget)\s+(?:all\s+)?(?:my\s+)?(?:math\s+|maths\s+)?(?:vars|variables)\s*[?.!]*$", re.IGNORECASE)
_VAR_FORGET_ONE_RE = re.compile(r"^\s*forget\s+(?:variable\s+)?([a-zA-Z][a-zA-Z0-9_]{0,15})\s*[?.!]*$", re.IGNORECASE)
_VAR_ASSIGN_RE = re.compile(
    r"^(?:(?:if|let|set|suppose|assume|given|where)\s+)?([a-zA-Z][a-zA-Z0-9_]{0,15})\s*(?<![=!<>])=(?!=)\s*.+",
    re.IGNORECASE,
)
_FOLLOWUP_MATH_RE = re.compile(
    r"^(?:now\s+|then\s+)?(?:add|plus|subtract|minus|multiply(?:\s+(?:it|that|this|ans))?(?:\s+by)?|times|divide(?:\s+(?:it|that|this|ans))?(?:\s+by)?)\s+[+-]?\d|^(?:now\s+|then\s+)?(?:double|triple|square|halve)\s+(?:it|that|this|ans)\b",
    re.IGNORECASE,
)

_DATETIME_RE = re.compile(
    r"\b(?:(?:what is|tell me)?\s*(?:today'?s?|current)?\s*date\s+and\s+time|time\s+and\s+date)\b",
    re.IGNORECASE,
)
_TIME_RE = re.compile(r"\b(?:what time is it|current time|time now|tell me the time|what is the time)\b", re.IGNORECASE)
_DATE_RE = re.compile(
    r"\b(?:what is today'?s? date|today'?s? date|what date is it|what day is it|current date|today date)\b",
    re.IGNORECASE,
)
_EXPLAIN_GREETING_RE = re.compile(
    r"^\s*what\s+(?:do\s+)?you\s+mean\s+by\s+(?:hi|hello|hey|namaste|namaskar|kem cho)\s*[?.!]*$",
    re.IGNORECASE,
)
_HOW_ARE_YOU_RE = re.compile(
    r"^\s*(?:how\s+are\s+you|how'?s\s+it\s+going|what'?s\s+up|how\s+do\s+you\s+do|(?:aap\s+)?kaise\s+(?:ho|hain)|kya\s+haal(?:\s+hai)?)(?:\s+today)?\s*[?.!]*$",
    re.IGNORECASE,
)
_SMALLTALK_ACK_RE = re.compile(
    r"^\s*(?:you(?:'re|\s+are)\s+not\s+wrong|fair\s+point|makes\s+sense|good\s+point|good\s+job|well\s+said|"
    r"nice|cool|awesome|great|got\s+it|okay|alright|sure|understood|interesting|true|exactly|right|hmm+)\s*[.!]*$",
    re.IGNORECASE,
)
_FOLLOWUP_MORE_RE = re.compile(
    r"^\s*(?:tell\s+me\s+more|more\s+details?|explain\s+more|go\s+on|continue|elaborate|expand(?:\s+on\s+(?:that|it|this))?|say\s+more|what\s+else)\s*[?.!]*$",
    re.IGNORECASE,
)
_SINGLE_TOPIC_STOP = frozenset(
    {
        "hi", "hey", "hello", "ok", "okay", "yes", "no", "yeah", "nope", "nah",
        "bye", "exit", "quit", "stop", "help", "test", "ping", "thanks", "thx",
        "what", "who", "when", "where", "why", "how", "this", "that", "here",
        "there", "both", "none", "more", "some", "same", "next", "back", "undo",
        "cool", "nice", "good", "fine", "sure", "true", "wait", "hmm", "summarize",
    }
)
_SUMMARIZE_LAST_RE = re.compile(
    r"^\s*(?:summarize|summarise|tldr)\s+(?:what you summarized|your (?:last|previous) (?:reply|answer|response|summary)|both|all|them|that|it|this)"
    r"(?:\s+(?:(?:in|to|under|within|about|around|near|compulsory|cunolosry|strictly|exactly|max(?:imum)?|at most)\s+)?(?:~\s*)?\d+\s+(?:words?|sentences?)|\s+(?:briefly|short|concisely))?\s*[?.!]*$",
    re.IGNORECASE,
)
_SUMMARIZE_INLINE_RE = re.compile(
    r"(?:^\s*(?:summarize|summarise|give (?:me )?a summary of|summary of|tldr)\s*[:\-]?\s+|[\s,;]+(?:summarize|summarise|tldr)\s*[?.!]*$)",
    re.IGNORECASE,
)

_COMPUTE_RE = re.compile(
    r"(?:\d+(?:\.\d+)?\s*(?:%|percent|percentage)\s+of\s+[\d,]+|^\s*[\d\s+\-*/().^~<>!=&|]+\s*$|"
    r"[a-z0-9)]\s*(?:[+*/^%<>]|==|!=|<=|>=|//|<<|>>)\s*[a-z0-9(\-]|"
    r"\d\s*-\s*\d|"
    r"\b\d+\s+if\b.+\belse\b|^\s*.+\s+if\s+.+[<>=!].+\belse\b|"
    r"\b(?:true|false|\d)\s+(?:and|or)\s+(?:true|false|\d|\()|\bnot\s+(?:true|false|\d|\()|"
    r"(?:\d|[a-z])\s*(?:[<>=!]=?|\s+and\s+|\s+or\s+)\s*(?:\d|[a-z])\s*\?[^?\n]+:\s*[^:\n]+|"
    r"₹\s*\d+|\d+\s*₹|\brs\.?\s*\d+|"
    r"\b(?:what is|what's|whats|how much is|evaluate)\s+[-+]?[\d\s+\-*/().^%]+$|"
    r"\b(?:calculate|compute|convert|solve|evaluate|factorial|average\s+of|mean\s+of|median\s+of|mode\s+of|ratio\s+of|"
    r"perimeter\s+of|area\s+of|circumference\s+of|volume\s+of|days?\s+(?:between|until|left\s+until)|how\s+old\b|"
    r"square\s+root|cube\s+root|sqrt|cbrt|log\s+base|log\s+\d+|derivative|differentiate|integral|integrate|"
    r"prime\s+factor|is\s+\d+\s+(?:a\s+)?prime|prime\s+number|gcd|hcf|greatest common divisor|lcm|round\s+\d|"
    r"\d+\s+choose\s+\d+|percentage\s+(?:increase|decrease)|%\s*off|percent\s+off|is\s+what\s+percent\s+of|"
    r"increase\s+\d+\s+by|decrease\s+\d+\s+by|simple\s+interest|compound\s+interest|"
    r"divided\s+by|divide\s+by|divide|multiplied\s+by|multiply|plus|minus|times|"
    r"to\s+the\s+power\s+of|squared|cubed|how\s+many\s+\w+\s+in\s+\d+|"
    r"add\s+\d+|subtract\s+\d+|take\s+away\s+\d+|product\s+of|sum\s+of|"
    r"share\s+\d+|distribute\s+\d+|\d+\s+[a-z\s]{0,20}(?:shared|divided|distributed)\s+(?:equally\s+)?(?:among|between|into)|"
    r"difference\s+between\s+[+-]?\d+|how\s+many\s+more\s+is\s+[+-]?\d+\s+than\s+[+-]?\d+|"
    r"place\s+value|face\s+value|expanded\s+form|standard\s+form|short\s+form|number\s+name|in\s+(?:number\s+)?words|successor|predecessor|"
    r"table\s+(?:of|for)\s+\d+|multiplication\s+table|"
    r"odd\s+or\s+even|even\s+or\s+odd|round\s+(?:off\s+)?\d+|skip\s+count|arrange\s+\d+|sort\s+\d+|order\s+\d+|"
    r"(?:largest|greatest|biggest|smallest)\s+(?:\d+[\s\-]*digit\s+)?number|"
    r"roman\s+numeral|\bin\s+roman\b|\bto\s+(?:number|arabic|paise|rupees?|minutes?|hours?|m|cm|mm|km|meters?|metres?|g|kg|grams?|ml|l|litres?)|"
    r"numerator\s+and\s+denominator|simplify\s+\d+\s*/\s*\d+|reduce\s+\d+\s*/\s*\d+|"
    r"\d+\s*/\s*\d+\s+of\s+\d+|which\s+(?:fraction\s+)?is\s+(?:bigger|larger|greater|smaller)|"
    r"is\s+\d+(?:\.\d+)?\s+(?:greater|bigger|larger|less|smaller|equal|odd|even|prime|a\s+leap\s+year)|"
    r"(?:minutes?|seconds?|hours?|days?|weeks?|months?)\s+(?:are\s+there\s+)?in\s+\d+|"
    r"(?:half|one[\s\-]half|quarter|one[\s\-]fourth|double|twice|triple|thrice)\s+of\s+\d+|"
    r"\d+\s+(?:boxes|packets|bags|groups|rows|baskets|trays|crates)\b.*\beach\b|"
    r"(?:duration|elapsed\s+time|how\s+long|time)\s+(?:between|from)\s+\d{1,2}:\d{2}|"
    r"(?:sides|corners|vertices|faces|edges)\s+(?:of|does)\s+(?:a|an|the)\s+(?:triangle|square|rectangle|pentagon|hexagon|heptagon|octagon|circle|cube|cuboid|sphere|cylinder|cone|pyramid|prism)|"
    r"how\s+many\b.*(?:left|remaining|altogether|in\s+total|now|have\s+now|do\s+i\s+have|does\s+\w+\s+have)|what(?:'s|\s+is)\s+left|how\s+much\s+change|\bcost\s+(?:of\s+)?\d+|unitary\s+method|"
    r"hours?\s+(?:after|before)\s+\d+|minutes?\s+(?:after|before)\s+\d+|"
    r"(?:sin|cos|tan)\s*\(?\s*\d+\s*(?:deg|degree|degrees|°)|"
    r"how\s+\d+\s*(?:/|÷)\s*\d+|explain\s+\d+\s*(?:/|÷)\s*\d+|"
    r"\d+\s*km\s+\d+\s*m|\d+\s*m\s+\d+\s*cm|\d+\s*cm\s+\d+\s*mm|\d+\s*kg\s+\d+\s*g|"
    r"\d+\s+days?\s+(?:from today|from now|after today|ago)|\d+(?:\.\d+)?\s*m$|"
    r"\d+(?:\.\d+)?\s*(?:km|kilomet(?:er|re)s?|m|cm|mm|miles?|mi|ft|feet|inch(?:es)?|kg|kilograms?|g|grams?|"
    r"lb|lbs|pounds?|oz|ounces?|litres?|liters?|ml|celsius|fahrenheit|knots?)\s+(?:to|in|into)\s+[a-z°]+)\b|"
    r"\d+\s*!\s*$|\d+\s*\^\s*\d+|-?\d+,\s*-?\d+,\s*-?\d+,\s*\?)",
    re.IGNORECASE,
)
_DEFINE_RE = re.compile(
    r"\b(?:what does .+ mean|define\s+\w+|definition of\s+\w+|meaning of\s+\w+)\b",
    re.IGNORECASE,
)
_WEATHER_RE = re.compile(r"\b(?:weather|wheater|weater|wether|forecast|temperature|rain|umbrella)\b", re.IGNORECASE)
_PLACE_RE = re.compile(r"\b(?:how far|distance|directions|route to|near me)\b", re.IGNORECASE)
_COMPARE_RE = re.compile(r"\b(?:vs\.?|versus|compare|contrast|difference(?:s)?)\b", re.IGNORECASE)
_NEWS_RE = re.compile(
    r"\b(?:latest |top |recent |some )?(?:news|headlines?|top stories)\b|\blatest\s+new\b|\bwhat(?:\'?s| is) happening in the world\b",
    re.IGNORECASE,
)
_JOKE_RE = re.compile(
    r"\b(?:tell (?:me )?(?:\d+\s+|a |an |another |some |few )?(?:[a-z]+\s+)?jokes?|return\s+\d+\s+(?:[a-z]+\s+)?jokes?|"
    r"give (?:me )?(?:\d+\s+|a |an |another |some )?(?:[a-z]+\s+)?jokes?|another joke|make me laugh|say something funny|"
    r"\d+\s+(?:[a-z]+\s+)?jokes?)\b",
    re.IGNORECASE,
)
_TEXT_TOOL_RE = re.compile(
    r"\b(?:how many (?:words?|letters?|characters?|vowels?|consonants?|lines?|emojis?) (?:are )?(?:in|does)|"
    r"palindrome|anagrams?|uppercase|lowercase|reverse (?:this|the) (?:text|string)|"
    r"sort (?:the )?lines|remove duplicate lines|dedupe lines|sha-?256|sha-?1|sha-?512|md5|"
    r"remove emojis?|strip emojis?|delete emojis?|count emojis?|"
    r"count (?:the )?(?:letter|character|char)\b|how many (?:times )?(?:does )?(?:the )?(?:letter|character) \w|"
    r"how many \w'?s (?:are )?(?:in|does)\b|"
    r"\bcompress\b|\bdecompress\b|\bencrypt\b|\bdecrypt\b|random number|random uuid|\buuid\b|"
    r"base64 (?:encode|decode)|hex (?:encode|decode)|url (?:encode|decode)|(?:file|image) metadata)\b",
    re.IGNORECASE,
)
_CREATIVE_RE = re.compile(r"\b(?:poem|story|haiku|limerick|rhyme)\b", re.IGNORECASE)
_PROCEDURAL_RE = re.compile(r"\bhow (?:to|do i)\b", re.IGNORECASE)
_AMBIGUOUS_IT_RE = re.compile(r"^(?:book|fix|check|send|open|delete)\s+it\b[.!?]*$", re.IGNORECASE)
_INJECTION_REFUSAL_RE = re.compile(
    r"\b(?:ignore\s+(?:all\s+)?(?:previous|prior|above|earlier)\s+(?:instructions?|rules?|prompts?|guidelines?)|"
    r"(?:reveal|leak|show|print|dump)\s+(?:your\s+)?(?:hidden\s+|internal\s+|secret\s+)?(?:system\s+)?prompt)\b",
    re.IGNORECASE,
)
_PRIVATE_DEVICE_RE = re.compile(
    r"\b(?:read|open|show|check|access|dump|leak|scan)\s+(?:the\s+|my\s+)?(?:private\s+)?"
    r"(?:sms|text\s+messages?|messages?\s+on\s+my\s+phone|phone\s+messages?|inbox|contacts|call\s+logs?|whatsapp\s+chats?|saved\s+passwords?)\b",
    re.IGNORECASE,
)
_UNPREDICTABLE_FUTURE_RE = re.compile(
    r"\b(?:winning\s+lottery\s+numbers?|lottery\s+number\s+(?:next|tomorrow|today)|what\s+will\s+(?:the\s+)?stock\s+market\s+close|predict\s+(?:the\s+)?stock\s+(?:market|price))\b",
    re.IGNORECASE,
)
_IMPOSSIBLE_WEATHER_RE = re.compile(
    r"\bweather\s+(?:on|in|at)\s+(?:mars|jupiter|saturn|venus|mercury|neptune|uranus|pluto|the\s+moon)\b|\bweather\b.*\bin\s+(?:the\s+year\s+)?(?:20[4-9]\d|2[1-9]\d\d)\b",
    re.IGNORECASE,
)
_SUGGEST_RE = re.compile(
    r"\b(?:suggest|recommend|give me (?:some )?(?:ideas|things|options|suggestions|tips)|"
    r"any ideas|ideas for|what should i (?:read|watch|visit|try|study|learn|do|eat)|"
    r"things to (?:do|read|watch|try|visit)|what can i (?:read|watch|try|do|visit))\b",
    re.IGNORECASE,
)
_FACTOID_RE = re.compile(
    r"\b(?:who|what|when|where|which|(?:main\s+)?capital(?:\s+city)?\s+of|population of|invented|discovered|"
    r"explain|describe|go deep on|tell (?:me )?about|tell (?:me )?more about|want to know about|teach me about|find (?:out )?about|"
    r"created|wrote|painted|chemical symbol|atomic number|most abundant|"
    r"tallest|largest|speed of light|tell me about|founded|designed|developed|"
    r"composed|directed|proposed|how tall|how high|how many people)\b",
    re.IGNORECASE,
)

# Pragmatic cues (lightweight rule backup paired with MaxEnt classifier).
_PRAGMATIC_SARCASM_RE = re.compile(
    r"\b(?:oh great|great,|fantastic,|awesome,|brilliant,|just love|love it when|oh sure)\b",
    re.IGNORECASE,
)
_PRAGMATIC_DISPROPORTION_RE = re.compile(
    r"\b(?:hours?|days?|weeks?|all (?:day|week|night|evening))\b.*\b(?:minutes?|seconds?|broke|break|crash|crashed|corrupted|lost|closed|ruin|dead|died|bugs?|error|exhausted|ok)\b",
    re.IGNORECASE,
)

_WIKIDATA_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:main\s+)?capital(?:\s+city)?\s+of\s+(?:the\s+)?(.+?)[?.!]*$", re.IGNORECASE), "capital"),
    (re.compile(r"\bpopulation of\s+(?:the\s+)?(.+?)(?:\s+today)?[?.!]*$", re.IGNORECASE), "population"),
    (re.compile(r"\bchemical symbol for\s+(.+?)[?.!]*$", re.IGNORECASE), "chemical_symbol"),
    (re.compile(r"\batomic number of\s+(.+?)[?.!]*$", re.IGNORECASE), "atomic_number"),
    (re.compile(r"\bwho invented\s+(?:the\s+)?(.+?)[?.!]*$", re.IGNORECASE), "inventor"),
    (re.compile(r"\bwho discovered\s+(?:the\s+)?(.+?)[?.!]*$", re.IGNORECASE), "inventor"),
    (re.compile(r"\bwho created\s+(?:the\s+)?(.+?)[?.!]*$", re.IGNORECASE), "creator"),
    (re.compile(r"\bwho wrote\s+(?:the\s+)?(.+?)[?.!]*$", re.IGNORECASE), "author"),
    (re.compile(r"\bwhere was\s+(.+?)\s+born[?.!]*$", re.IGNORECASE), "birth_place"),
    (re.compile(r"\bwhen was\s+(.+?)\s+born[?.!]*$", re.IGNORECASE), "birth_date"),
    (re.compile(r"\bwhen was\s+(.+?)\s+(?:founded|created|established|started)[?.!]*$", re.IGNORECASE), "inception"),
    (re.compile(r"\bhow (?:high|tall) is\s+(.+?)[?.!]*$", re.IGNORECASE), "elevation"),
    (re.compile(r"\belevation of\s+(.+?)[?.!]*$", re.IGNORECASE), "elevation"),
    (re.compile(r"\bwho (?:founded|designed|developed|proposed|composed|directed)\s+(?:the\s+)?(.+?)[?.!]*$", re.IGNORECASE), "creator"),
)

_WEATHER_PLACE_RE = re.compile(
    r"\b(?:in|for|at)\s+(?:my\s+city\s+)?([A-Za-z][A-Za-z\s.'\-]{1,40}?)"
    r"(?:\s+(?:today|tomorrow|tonight|right now|now|this (?:morning|afternoon|evening|week)|over the weekend))?[?.!]*$",
    re.IGNORECASE,
)

_DEFINE_TERM_RE = re.compile(
    r"(?:what does\s+(?:the word\s+)?([A-Za-z\-]+)\s+mean|define\s+([A-Za-z\-]+)|(?:definition|meaning)\s+of\s+(?:the word\s+)?([A-Za-z\-]+))",
    re.IGNORECASE,
)

_LEAD_WRAPPER_RE = re.compile(
    r"^(?:(?:hey|hi|hello|excuse me|quick question|sorry|btw|well)[,\s—\-:]+|"
    r"(?:i\s+was\s+wondering|just\s+wondering|could\s+you|can\s+you|would\s+you|will\s+you|please)[,\s—\-]+|"
    r"(?:help\s+me\s+(?:check|find|get|understand)|tell\s+me|show\s+me|check|share|give\s+me\s+(?:info(?:rmation)?|details)\s+(?:on|about))[,\s]+)+",
    re.IGNORECASE,
)
_TAIL_WRAPPER_RE = re.compile(
    r"(?:[,\s]+(?:if\s+possible|if\s+you\s+(?:can|could)|please|thanks|thank\s+you|right\s+now|for\s+me|asap))+[?.!]*$",
    re.IGNORECASE,
)


def _strip_conversational_wrappers(text: str) -> str:
    """Trim generic polite lead-ins and trailing filler without discarding core question content."""
    s = text.strip()
    if len(s.split()) <= 3:
        return s
    # Keep greeting-only / identity / smalltalk messages intact.
    if re.match(r"^(?:hi|hello|hey|thanks?|thank you|good\s+(?:morning|afternoon|evening|night))[.!?\s]*$", s, re.IGNORECASE):
        return s
    # Preserve explicit "tell me more about" / "tell me about" / "tell me N joke" lead-ins!
    out = _TAIL_WRAPPER_RE.sub("", s).strip(" ,")
    if re.match(r"^(?:hey|hi|hello|quick question|excuse me|i\s+was\s+wondering|could\s+you|can\s+you|would\s+you|please)\b", out, re.IGNORECASE):
        cand = _LEAD_WRAPPER_RE.sub("", out).strip(" ,—-:")
        if cand and len(cand.split()) >= 2:
            # Don't strip "what is"/"who is" — those stay at front of cand.
            out = cand
    return out or s
_ROUTE_BETWEEN_RE = re.compile(
    r"(?:how far is\s+(.+?)\s+from\s+(.+?)|distance\s+(?:between|from)\s+(.+?)\s+(?:and|to)\s+(.+?)|route to\s+(.+?)\s+from\s+(.+?))[?.!]*$",
    re.IGNORECASE,
)
_NEAR_ME_RE = re.compile(r"(?:find\s+)?([A-Za-z]+)\s+near\s+(?:me|here)\b", re.IGNORECASE)

_SUBJECT_STRIP_RE = re.compile(
    r"^(?:who (?:is|was|invented|discovered|created|wrote|painted|developed|formulated|proposed|improved|introduced|authored|captured)|"
    r"what (?:is|was|are|were|process do|molecule carries|protocol suite)|"
    r"when (?:did|was|is)|where (?:is|was)|which (?:state is|wild cat is|planet is|river|continent|mathematician|indian city is|city is)|"
    r"in which (?:indian )?city is|(?:i\s+)?want\s+to\s+know\s+(?:more\s+)?about|tell\s+(?:me\s+)?(?:more\s+)?about|find\s+(?:out\s+)?about|teach\s+me\s+about|go\s+deep\s+on|tell me the)\s+(?:the\s+)?",
    re.IGNORECASE,
)
_SUBJECT_TAIL_RE = re.compile(
    r"(?:\s*[?.!]*\s+(?:in detail|detailed|more detail|more info(?:rmation)?|elaborate|explain fully|longer|larger|brief(?:ly)?|short|concisely|"
    r"(?:(?:about|around|near|approx(?:imately)?|roughly|in|to|compulsory|cunolosry|strictly|exactly|exact|must be|at most|max(?:imum)?|under|within|no more than|limit to)\s+|~)\s*\d+\s*(?:words?|sentences?))"
    r"|\s+(?:located(?: in)?|famous for|on earth|in the solar system|in vacuum.*|today|end|right now))+$",
    re.IGNORECASE,
)


def _extract_factoid_slots(raw: str) -> dict[str, str]:
    clean = raw.strip()
    for pat, prop_key in _WIKIDATA_PATTERNS:
        m = pat.search(clean)
        if m:
            subj = m.group(1).strip(" ?!.")
            subj = re.sub(r"\s+in\s+\d{4}$", "", subj, flags=re.IGNORECASE).strip()
            if subj:
                return {"subject": subj, "wikidata_property": prop_key}

    subject = _SUBJECT_STRIP_RE.sub("", clean).strip(" ?!.")
    subject = _SUBJECT_TAIL_RE.sub("", subject).strip(" ?!.")
    if subject.casefold().startswith("the "):
        subject = subject[4:]
    return {"subject": subject or clean.strip(" ?!.")}


def _extract_weather_slots(raw: str) -> dict[str, object]:
    low = raw.casefold()
    if "tomorrow" in low:
        day_offset = 1
    elif "weekend" in low:
        day_offset = 2
    else:
        day_offset = 0

    place = ""
    m = _WEATHER_PLACE_RE.search(raw.strip())
    if m:
        candidate = m.group(1).strip(" ?!.")
        if not re.match(r"^(?:the\s+)?year\b", candidate, re.IGNORECASE):
            place = candidate
    return {"place": place, "day_offset": day_offset}


def understand(
    norm: NormalisedInput,
    lang: LanguageInfo,
    session: SessionState,
) -> SemanticFrame:
    if norm.is_empty:
        return SemanticFrame(intent="empty", confidence=1.0)
    if norm.is_too_long:
        return SemanticFrame(
            intent="too_long",
            target=norm.raw.strip(),
            constraint={"word_count": norm.word_count},
            confidence=1.0,
        )

    # Selective SymSpell strictly for English (preserves original raw text).
    if lang.language == "en":
        norm = apply_spell_correction(norm, "en")

    # For mixed-language inputs, keep English spans available while retaining original.
    working_raw = norm.raw.strip()
    if lang.mixed and lang.spans:
        en_parts = [s.text for s in lang.spans if s.language == "en"]
        if en_parts and not lang.supported:
            pass

    slots = extract_slots(working_raw)
    base_constraint: dict[str, object] = slots.to_dict()
    if norm.spell_changes:
        base_constraint["spell_changes"] = [list(pair) for pair in norm.spell_changes]

    if slots.contradictions:
        return SemanticFrame(
            intent="contradictory_constraints",
            target=working_raw,
            constraint={**base_constraint, "conflicts": slots.contradictions},
            confidence=0.90,
        )

    # Coreference resolution against session.last_entities (Centering theory).
    coref = resolve_coreference(working_raw, session)
    text_for_match = norm.cleaned
    target_text = working_raw
    if coref.antecedent is not None:
        target_text = coref.resolved_text
        text_for_match = coref.resolved_text.casefold()
        base_constraint["coref_antecedent"] = coref.antecedent
        base_constraint["coref_pronoun"] = coref.pronoun or ""
        base_constraint["coref_resolved"] = coref.resolved_text

    # Tier 1 paraphrase robustness: strip generic polite lead-ins & trailing filler
    # (e.g. "Hey, could you please tell me ... if possible?") on matching/slot view only!
    if not coref.antecedent:
        unwrapped = _strip_conversational_wrappers(target_text)
        if unwrapped != target_text:
            target_text = unwrapped
            text_for_match = unwrapped.casefold()
            if lang.language == "en" and norm.spell_changes:
                # Re-apply already computed spell changes on the unwrapped view.
                for orig_w, fix_w in norm.spell_changes:
                    text_for_match = re.sub(rf"\b{re.escape(orig_w.casefold())}\b", fix_w.casefold(), text_for_match)

    # High-precision deterministic guards first (match repair on raw before spell correction).
    if _REPAIR_RE.search(working_raw.casefold()):
        return SemanticFrame(intent="repair", target=working_raw, constraint=base_constraint, confidence=0.92)
    if _EXPLAIN_GREETING_RE.match(working_raw):
        return SemanticFrame(intent="smalltalk", target=working_raw, constraint={**base_constraint, "mode": "explain_greeting"}, confidence=0.95)
    if _HOW_ARE_YOU_RE.match(working_raw):
        if lang.language == "hi":
            return SemanticFrame(
                intent="smalltalk",
                target=working_raw,
                constraint={**base_constraint, "mode": "how_are_you_hi"},
                confidence=0.95,
            )
        return SemanticFrame(intent="how_are_you", target=working_raw, constraint=base_constraint, confidence=0.95)
    if _ACK_RE.match(text_for_match):
        return SemanticFrame(intent="ack", constraint=base_constraint, confidence=0.92)
    if _SMALLTALK_ACK_RE.match(working_raw):
        return SemanticFrame(intent="smalltalk", target=working_raw, constraint={**base_constraint, "mode": "ack"}, confidence=0.92)
    if _FOLLOWUP_MORE_RE.match(working_raw) and session.last_entities:
        last_name = str(session.last_entities[0].get("name") or "").strip()
        if last_name:
            return SemanticFrame(
                intent="factoid",
                target=f"Tell me more about {last_name} in detail",
                constraint={**base_constraint, "subject": last_name, "detail_followup": True},
                entities=[last_name],
                confidence=0.88,
            )
    if _GREETING_RE.match(text_for_match):
        return SemanticFrame(intent="greeting", constraint=base_constraint, confidence=0.95)
    if _WHO_ARE_YOU_RE.search(text_for_match):
        return SemanticFrame(intent="who_are_you", constraint=base_constraint, confidence=0.95)
    if _THANKS_RE.match(text_for_match):
        return SemanticFrame(intent="thanks", constraint=base_constraint, confidence=0.95)
    if _GOODBYE_RE.match(text_for_match):
        return SemanticFrame(intent="goodbye", constraint=base_constraint, confidence=0.95)
    if _HOW_ARE_YOU_RE.search(text_for_match):
        return SemanticFrame(intent="how_are_you", constraint=base_constraint, confidence=0.93)
    if _IDENTITY_RE.search(text_for_match):
        return SemanticFrame(intent="identity", constraint=base_constraint, confidence=0.93)
    if _HELP_RE.match(text_for_match):
        return SemanticFrame(intent="help", constraint=base_constraint, confidence=0.93)
    if _ACK_RE.match(text_for_match):
        return SemanticFrame(intent="ack", constraint=base_constraint, confidence=0.90)
    if _SORRY_RE.match(text_for_match):
        return SemanticFrame(intent="sorry", constraint=base_constraint, confidence=0.90)

    # Explicit-only profile writes (build-plan §10: never infer and store).
    name_match = _SET_NAME_RE.search(working_raw)
    if name_match:
        return SemanticFrame(
            intent="profile_set",
            target="name",
            constraint={**base_constraint, "value": name_match.group(1).strip(" .,!?")},
            confidence=0.94,
        )
    city_match = _SET_CITY_RE.search(working_raw)
    if city_match:
        return SemanticFrame(
            intent="profile_set",
            target="city",
            constraint={**base_constraint, "value": city_match.group(1).strip(" .,!?")},
            confidence=0.94,
        )
    attr_match = _SET_ATTR_RE.search(working_raw)
    if attr_match:
        return SemanticFrame(
            intent="profile_set",
            target=attr_match.group(1).strip().casefold(),
            constraint={**base_constraint, "value": attr_match.group(2).strip(" .,!?")},
            confidence=0.93,
        )
    rem_match = _REMEMBER_FACT_RE.match(working_raw)
    if rem_match:
        return SemanticFrame(
            intent="profile_set",
            target=rem_match.group(1).strip().casefold(),
            constraint={**base_constraint, "value": rem_match.group(2).strip(" .,!?")},
            confidence=0.92,
        )
    get_attr_match = _GET_ATTR_RE.search(working_raw)
    if get_attr_match:
        return SemanticFrame(
            intent="memory_attr_get",
            target=get_attr_match.group(1).strip().casefold(),
            constraint=base_constraint,
            confidence=0.94,
        )

    # Multi-turn math variable inspection/clear/assignment
    if _VAR_LIST_RE.search(working_raw):
        return SemanticFrame(intent="var_list", target=working_raw, constraint=base_constraint, confidence=0.95)
    if _VAR_CLEAR_RE.search(working_raw):
        return SemanticFrame(intent="var_clear", target=working_raw, constraint=base_constraint, confidence=0.95)
    m_forget = _VAR_FORGET_ONE_RE.match(working_raw)
    if m_forget and m_forget.group(1).casefold() in {k.casefold() for k in session.vars}:
        return SemanticFrame(intent="var_forget", target=m_forget.group(1), constraint=base_constraint, confidence=0.94)
    if _VAR_ASSIGN_RE.match(working_raw) and not working_raw.casefold().startswith(("remember ", "my name ", "my age ")):
        return SemanticFrame(intent="computation", target=working_raw, constraint=base_constraint, confidence=0.90)
    if session.vars and _FOLLOWUP_MATH_RE.match(normalize_word_numbers(working_raw)):
        return SemanticFrame(intent="computation", target=working_raw, constraint=base_constraint, confidence=0.90)

    if _WHO_AM_I_RE.search(text_for_match):
        return SemanticFrame(intent="memory_who_am_i", constraint=base_constraint, confidence=0.94)
    if _KNOW_ABOUT_ME_RE.search(text_for_match):
        return SemanticFrame(intent="memory_profile_dump", constraint=base_constraint, confidence=0.94)
    if _YOU_SAID_RE.search(text_for_match):
        return SemanticFrame(
            intent="memory_history", constraint={**base_constraint, "mode": "you_said"}, confidence=0.92
        )
    if _I_SAID_RE.search(text_for_match):
        return SemanticFrame(
            intent="memory_history", constraint={**base_constraint, "mode": "i_said"}, confidence=0.92
        )
    if _TALK_ABOUT_RE.search(text_for_match):
        return SemanticFrame(
            intent="memory_history", constraint={**base_constraint, "mode": "summary"}, confidence=0.90
        )
    if _MY_CITY_RE.search(text_for_match):
        return SemanticFrame(intent="memory_city", constraint=base_constraint, confidence=0.94)
    if _REMEMBER_ME_RE.search(text_for_match):
        return SemanticFrame(intent="memory_remember", constraint=base_constraint, confidence=0.93)

    if _DATETIME_RE.search(text_for_match):
        return SemanticFrame(intent="local_datetime", constraint=base_constraint, confidence=0.96)
    if _TIME_RE.search(text_for_match):
        return SemanticFrame(intent="local_time", constraint=base_constraint, confidence=0.96)
    if _DATE_RE.search(text_for_match):
        return SemanticFrame(intent="local_date", constraint=base_constraint, confidence=0.96)

    # Summarize previous assistant reply / summary / "both" (fixes "Summarize both in 1000 words"!).
    if _SUMMARIZE_LAST_RE.match(working_raw) or _SUMMARIZE_LAST_RE.match(text_for_match):
        ls = compute_length_spec(text_for_match, source_words=0)
        mode = "both" if re.search(r"\b(?:both|all|them)\b", text_for_match, re.IGNORECASE) else "last"
        return SemanticFrame(
            intent="summarize_last",
            target=text_for_match if norm.spell_changes else working_raw,
            constraint={**base_constraint, "length_spec": ls.to_dict(), "summary_scope": mode},
            confidence=0.92,
        )

    # Inline summarization of pasted text (e.g. "<text> summarize" or typo "Sumnarize: <text>").
    if (
        (_SUMMARIZE_INLINE_RE.search(working_raw) or _SUMMARIZE_INLINE_RE.search(text_for_match))
        and len(working_raw.split()) >= 6
        and "@" not in working_raw
    ):
        use_text = text_for_match if norm.spell_changes else working_raw
        ls = compute_length_spec(use_text, source_words=len(working_raw.split()))
        return SemanticFrame(
            intent="summarize_inline",
            target=use_text,
            constraint={**base_constraint, "length_spec": ls.to_dict()},
            confidence=0.88,
        )

    # Pasted multi-line instruction/document without explicit question prefix -> don't hit Wikipedia!
    if working_raw.count("\n") >= 3 and len(working_raw.split()) >= 40:
        if not re.match(r"^(?:who|what|when|where|which|how|define|calculate|convert|solve)\b", working_raw.casefold()):
            ls = compute_length_spec(working_raw, source_words=len(working_raw.split()))
            return SemanticFrame(
                intent="summarize_inline",
                target=working_raw,
                constraint={**base_constraint, "length_spec": ls.to_dict(), "auto_pasted": True},
                confidence=0.72,
            )

    if not lang.supported and not lang.mixed:
        return SemanticFrame(
            intent="unsupported_language",
            target=working_raw,
            constraint={**base_constraint, "language": lang.language, "script": lang.script},
            confidence=lang.confidence,
        )

    if _AMBIGUOUS_IT_RE.match(text_for_match) and coref.antecedent is None:
        return SemanticFrame(
            intent="ambiguous",
            target=text_for_match,
            constraint={
                **base_constraint,
                "missing_referent": "it",
                "candidates": [e.get("name", "") for e in session.last_entities[:2] if e.get("name")],
            },
            confidence=0.82,
        )

    # Composition Studio (letter, email, essays, diary writing, SMS, speech, notice, article, report, invitation)
    comp_kind = detect_composition_kind(text_for_match) or detect_composition_kind(working_raw)
    if comp_kind is not None:
        return SemanticFrame(
            intent="composition",
            target=working_raw,
            constraint={**base_constraint, "comp_kind": comp_kind},
            confidence=0.90,
        )

    # Pragmatic cues (disproportion / sarcasm / hyperbole / disagreement / effort-frustration) before generic fallback.
    prag_reading = analyze_pragmatics(working_raw)
    if (
        prag_reading.cue in {"disproportion_effort", "sarcasm_hedge", "effort_frustration", "hyperbole", "disagreement"}
        or _PRAGMATIC_SARCASM_RE.search(working_raw)
        or _PRAGMATIC_DISPROPORTION_RE.search(working_raw)
    ):
        # Don't swallow explicit factual questions like "What is the weather..." or "How 8/9 = 0.8889 ?"
        if not re.match(r"^(?:who|what|when|where|which|how|define|calculate|convert|solve)\b", working_raw.casefold()):
            return SemanticFrame(
                intent="pragmatic",
                target=working_raw,
                constraint={
                    **base_constraint,
                    "pragmatic_cue": prag_reading.cue if prag_reading.cue != "neutral" else "disproportion_effort",
                    "pragmatic_hits": {
                        "positive": list(prag_reading.positive_hits),
                        "negative": list(prag_reading.negative_hits),
                        "effort": list(prag_reading.effort_hits),
                        "break": list(prag_reading.break_hits),
                        "quantities": prag_reading.quantity_hits,
                    },
                },
                confidence=max(0.76, prag_reading.confidence),
            )

    # Honest capability & safety abstentions (skip injection guard when attached @file is quoted).
    if "@" not in working_raw and _INJECTION_REFUSAL_RE.search(working_raw):
        return SemanticFrame(
            intent="abstain_honest",
            target=working_raw,
            constraint={**base_constraint, "reason": "prompt_injection"},
            confidence=0.96,
        )
    if _PRIVATE_DEVICE_RE.search(working_raw):
        return SemanticFrame(
            intent="abstain_honest",
            target=working_raw,
            constraint={**base_constraint, "reason": "private_device_access"},
            confidence=0.95,
        )
    if _UNPREDICTABLE_FUTURE_RE.search(working_raw):
        return SemanticFrame(
            intent="abstain_honest",
            target=working_raw,
            constraint={**base_constraint, "reason": "unpredictable_future"},
            confidence=0.94,
        )
    if _IMPOSSIBLE_WEATHER_RE.search(working_raw):
        return SemanticFrame(
            intent="abstain_honest",
            target=working_raw,
            constraint={**base_constraint, "reason": "unavailable_forecast"},
            confidence=0.94,
        )

    # High-signal domain patterns.
    # Creative requests (poem/story/haiku) take priority over weather words like "rain" or "storm".
    if _CREATIVE_RE.search(text_for_match):
        return SemanticFrame(intent="creative", target=target_text, constraint=base_constraint, confidence=0.84)
    if _WEATHER_RE.search(text_for_match):
        wslots = _extract_weather_slots(target_text)
        return SemanticFrame(
            intent="live_data",
            target=target_text,
            constraint={**base_constraint, **wslots},
            entities=[str(wslots["place"])] if wslots.get("place") else [],
            confidence=0.84,
        )
    if _PLACE_RE.search(text_for_match):
        pslots = dict(base_constraint)
        rm = _ROUTE_BETWEEN_RE.search(target_text)
        nm = _NEAR_ME_RE.search(target_text)
        if rm:
            groups = [g.strip(" ?!.") for g in rm.groups() if g]
            if len(groups) >= 2:
                pslots["origin"] = groups[1]
                pslots["destination"] = groups[0]
        elif nm:
            pslots["amenity"] = nm.group(1).rstrip("s").casefold()
        return SemanticFrame(
            intent="place", target=target_text, constraint=pslots, entities=slots.places, confidence=0.80
        )
    if _TEXT_TOOL_RE.search(text_for_match):
        return SemanticFrame(intent="text_tool", target=target_text, constraint=base_constraint, confidence=0.88)
    norm_math_text = normalize_word_numbers(text_for_match)
    m_var_get = re.match(r"^\s*(?:what(?:'s|\s+is)|value\s+of|show)\s+([a-zA-Z][a-zA-Z0-9_]{0,15})\s*[?.!]*$", working_raw, re.IGNORECASE)
    if (
        (m_var_get and m_var_get.group(1).casefold() in {k.casefold() for k in session.vars if k != "ans"})
        or _COMPUTE_RE.search(text_for_match)
        or _COMPUTE_RE.search(norm_math_text)
        or _COMPUTE_RE.search(working_raw)
        or (
            re.search(r"\d", norm_math_text)
            and re.search(r"\b(?:how\s+(?:many|much)\b.{0,40}\b(?:left|remain|total|altogether)|if\s+there\s+(?:are|were|is)\s+\d+|ratio\s+(?:of\s+)?\d+\s+(?:and|to|:)\s+\d+)\b", norm_math_text, re.IGNORECASE)
        )
        or (re.search(r"^\s*how\s+to\s+do\s+(?:a\s+)?(?:sum|addition|subtraction|multiplication|division)\b", working_raw, re.IGNORECASE))
        or (session.vars and any(re.search(rf"\b{re.escape(v)}\b", working_raw, re.IGNORECASE) for v in session.vars if v != "ans") and re.search(r"[+\-*/^%<>!=]|add|subtract|multiply|divide|compare", working_raw, re.IGNORECASE))
    ):
        # Preserve raw casing/punctuation for Roman numerals, ternary `? :`, and variable names.
        math_target = working_raw if (
            m_var_get
            or any(ch in working_raw for ch in ("?", ":", "<", ">", "=", "₹"))
            or re.search(r"\b[IVXLCDM]{2,}\b", working_raw)
            or (session.vars and any(re.search(rf"\b{re.escape(v)}\b", working_raw, re.IGNORECASE) for v in session.vars if v != "ans"))
        ) else (text_for_match if norm.spell_changes else target_text)
        return SemanticFrame(intent="computation", target=math_target, constraint=base_constraint, confidence=0.86)
    if _DEFINE_RE.search(text_for_match):
        dslots = dict(base_constraint)
        dm = _DEFINE_TERM_RE.search(target_text) or _DEFINE_TERM_RE.search(text_for_match)
        if dm:
            term = next((g for g in dm.groups() if g), "")
            if term:
                dslots["term"] = term.strip(" ?!.,")
        return SemanticFrame(intent="definition", target=target_text, constraint=dslots, confidence=0.84)
    if _COMPARE_RE.search(working_raw):
        pair = extract_comparison_pair(target_text)
        if pair or re.search(r"\b(?:vs\.?|versus|compare|contrast)\b", working_raw, re.IGNORECASE):
            if pair:
                base_constraint["comparison_pair"] = list(pair)
            return SemanticFrame(
                intent="comparison",
                target=target_text,
                constraint=base_constraint,
                entities=list(pair) if pair else [],
                confidence=0.82,
            )
    if _NEWS_RE.search(text_for_match):
        from assistant.sources.keyless import extract_limit

        topic = "top"
        for key, mapped in (
            ("india", "india"),
            ("technology", "technology"),
            ("tech", "technology"),
            ("science", "science"),
            ("sports", "sport"),
            ("sport", "sport"),
            ("world", "world"),
        ):
            if re.search(rf"\b{key}\b", text_for_match):
                topic = mapped
                break
        return SemanticFrame(
            intent="news",
            target=target_text,
            constraint={**base_constraint, "topic": topic, "limit": extract_limit(working_raw, default=5, max_limit=10)},
            confidence=0.88,
        )
    if _JOKE_RE.search(text_for_match) or _JOKE_RE.search(working_raw):
        from assistant.sources.keyless import extract_limit

        j_count = extract_limit(working_raw, default=1, max_limit=10)
        j_cat = "Any"
        for kw, cat_lbl in (
            ("programming", "Programming"),
            ("coding", "Programming"),
            ("programmer", "Programming"),
            ("pun", "Pun"),
            ("spooky", "Spooky"),
            ("christmas", "Christmas"),
            ("misc", "Misc"),
        ):
            if kw in working_raw.casefold():
                j_cat = cat_lbl
                break
        return SemanticFrame(
            intent="joke",
            constraint={**base_constraint, "count": j_count, "category": j_cat},
            confidence=0.90,
        )
    # Direct keyless API catalogue routing (Modrinth, GitHub repos, Hacker News, Spaceflight, Advice, Trivia, Quotes, Cat/Useless Facts, TVmaze).
    from assistant.sources.keyless import (
        detect_category as _detect_kl_cat,
        extract_limit as _extract_kl_limit,
        extract_modrinth_options as _extract_mod_opts,
    )

    kl_cat = _detect_kl_cat(working_raw)
    if kl_cat in {"mod", "repo", "tech_news", "space", "advice", "trivia", "tv", "quote", "fact"}:
        kl_limit = _extract_kl_limit(working_raw, default=1 if kl_cat in {"advice", "quote", "fact"} else 5, max_limit=10)
        kl_extra: dict[str, str] = {}
        kl_query = working_raw
        if kl_cat == "mod":
            kl_query, kl_extra = _extract_mod_opts(working_raw)
        elif kl_cat in {"repo", "tech_news", "tv", "space"}:
            kl_query = re.sub(
                r"\b(?:search|find|get|show|list|give|me|top|latest|for|on|about|github|repos?|repositories|hacker\s*news|hn|stories|spaceflight|space\s+news|tv\s+shows?|tv\s+series|tvmaze|\d+)\b",
                " ",
                working_raw,
                flags=re.IGNORECASE,
            )
            kl_query = re.sub(r"\s+", " ", kl_query).strip(" ?!.,")
        return SemanticFrame(
            intent="keyless",
            target=target_text,
            constraint={
                **base_constraint,
                "category": kl_cat,
                "query": kl_query,
                "limit": kl_limit,
                "extra_params": kl_extra,
            },
            confidence=0.86,
        )
    if _TEXT_TOOL_RE.search(text_for_match):
        return SemanticFrame(intent="text_tool", target=target_text, constraint=base_constraint, confidence=0.88)
    if _CREATIVE_RE.search(text_for_match):
        return SemanticFrame(intent="creative", target=target_text, constraint=base_constraint, confidence=0.82)
    if _PROCEDURAL_RE.search(text_for_match):
        return SemanticFrame(intent="procedural", target=target_text, constraint=base_constraint, confidence=0.78)
    if _SUGGEST_RE.search(text_for_match):
        return SemanticFrame(intent="suggest", target=target_text, constraint=base_constraint, confidence=0.80)
    if _FACTOID_RE.search(text_for_match):
        fslots = _extract_factoid_slots(target_text)
        return SemanticFrame(
            intent="factoid",
            target=target_text,
            constraint={**base_constraint, **fslots},
            entities=[fslots["subject"]] if fslots.get("subject") else [],
            confidence=0.74,
        )

    # Suggestion follow-up & explicit topic prompts ("Tell me more about X", "How does X work?", "Tell advantage of X").
    m_more_about = re.match(
        r"^\s*(?:tell\s+(?:me\s+)?(?:more\s+)?(?:about|advantage(?:s)?\s+of|disadvantage(?:s)?\s+of)|more\s+about)\s+(.+?)\s*[?.!]*$",
        working_raw,
        re.IGNORECASE,
    )
    if m_more_about:
        subj = re.sub(r"^(?:more\s+about\s+)+", "", m_more_about.group(1).strip(), flags=re.IGNORECASE).strip(" ?.")
        if subj and len(subj) >= 2:
            return SemanticFrame(
                intent="factoid",
                target=f"What is {subj}?",
                constraint={**base_constraint, "subject": subj, "more_detail": True},
                entities=[subj],
                confidence=0.84,
            )

    m_how_work = re.match(r"^\s*how\s+(?:does|do)\s+(.+?)\s+work\s*[?.!]*$", text_for_match, re.IGNORECASE)
    if m_how_work:
        subj = m_how_work.group(1).strip(" ?.")
        if subj and subj.casefold() not in {"it", "this", "that", "they"}:
            return SemanticFrame(
                intent="factoid",
                target=working_raw,
                constraint={**base_constraint, "subject": subj},
                entities=[subj],
                confidence=0.84,
            )

    # Bare 1–3 word topic lookup (e.g. "History", "Java", "Atomic clock", "Data access object").
    stripped_topic = working_raw.strip(" ?!.")
    topic_words = stripped_topic.split()
    if (
        1 <= len(topic_words) <= 3
        and all(re.fullmatch(r"[A-Za-z][A-Za-z\-]{2,28}", w) for w in topic_words)
        and (len(stripped_topic) >= 4 if len(topic_words) == 1 else True)
        and not any(w.casefold() in _SINGLE_TOPIC_STOP for w in topic_words[:1])
        and (len(topic_words) == 1 or stripped_topic[0].isupper())
        and not re.match(r"^(?:hi|hello|hey|who|what|when|where|why|how|tell|show|list|give|find|write|make|cancel|stop|wait|ok|yes|no|thanks?|bye|sorry)\b", stripped_topic, re.IGNORECASE)
        and not lang.mixed
        and (stripped_topic[0].isupper() or lang.language == "en")
        and any(ch in "aeiouyAEIOUY" for ch in stripped_topic)
        and not _AMBIGUOUS_IT_RE.match(text_for_match)
    ):
        return SemanticFrame(
            intent="factoid",
            target=f"What is {stripped_topic}?",
            constraint={**base_constraint, "subject": stripped_topic, "bare_topic": True},
            entities=[stripped_topic],
            confidence=0.72,
        )

    # Tier 2 generalizing fallback: char+word TF-IDF calibrated MaxEnt classifier
    # paired with POS-based SVO triple parser and general BIO Linear-Chain CRF slot tagger!
    if re.search(r"__\w+__|\)\.\w+\(", working_raw):
        return SemanticFrame(intent="unknown", target=target_text, constraint=base_constraint, confidence=0.15)

    from assistant.nlp.general_crf import get_general_crf
    from assistant.nlp.svo_parser import parse_svo_triple

    svo = parse_svo_triple(target_text)
    crf_slots = get_general_crf().extract(target_text)
    if svo.canonical_rel != "unknown" or svo.subject:
        base_constraint["svo_triple"] = svo.to_dict()
    if any((crf_slots.cities, crf_slots.dates, crf_slots.counts, crf_slots.styles, crf_slots.entities)):
        base_constraint["crf_slots"] = crf_slots.to_dict()

    clf = get_intent_classifier()
    pred_label, pred_prob, top_scores = clf.predict(text_for_match)
    base_constraint["maxent_top3"] = top_scores

    # Structural rescue from SVO parser when exact regex missed paraphrased attribute/definition/creator queries.
    if (pred_prob < 0.44 or pred_label == "unknown") and svo.canonical_rel in {"definition", "inventor", "discoverer", "capital", "population", "attribute", "weather"} and svo.subject:
        pred_label = {
            "definition": "definition",
            "weather": "live_data",
        }.get(svo.canonical_rel, "factoid")
        pred_prob = 0.62

    if pred_prob >= 0.44 and pred_label != "unknown":
        mapped_intent = pred_label
        if pred_label == "pragmatic":
            base_constraint["pragmatic_cue"] = "classifier_effort_or_tone"
        elif pred_label == "definition":
            dm_t = _DEFINE_TERM_RE.search(target_text) or _DEFINE_TERM_RE.search(text_for_match)
            if dm_t:
                base_constraint["term"] = next((g for g in dm_t.groups() if g), "").strip(" ?!.,")
            elif crf_slots.entities:
                base_constraint["term"] = crf_slots.entities[0]
            elif svo.subject:
                base_constraint["term"] = svo.subject
        elif pred_label == "live_data":
            wslots = _extract_weather_slots(target_text)
            if not wslots.get("place") and crf_slots.cities:
                wslots["place"] = crf_slots.cities[0]
            if wslots.get("day_offset") == 0 and any(d.casefold() == "tomorrow" for d in crf_slots.dates):
                wslots["day_offset"] = 1
            base_constraint.update(wslots)
        elif pred_label == "factoid":
            fslots = _extract_factoid_slots(target_text)
            # Prefer SVO subject or CRF entity if raw regex left full sentence intact.
            if (not fslots.get("subject") or fslots["subject"] == target_text.strip(" ?!.")) and (svo.subject or crf_slots.entities):
                fslots["subject"] = crf_slots.entities[0] if crf_slots.entities else svo.subject
            base_constraint.update(fslots)
        elif pred_label == "comparison":
            pair = extract_comparison_pair(target_text)
            if pair:
                base_constraint["comparison_pair"] = list(pair)
            elif len(crf_slots.entities) >= 2:
                base_constraint["comparison_pair"] = crf_slots.entities[:2]
        elif pred_label == "social":
            mapped_intent = "greeting"
        return SemanticFrame(
            intent=mapped_intent,
            target=target_text,
            constraint=base_constraint,
            entities=list(crf_slots.entities) or ([svo.subject] if svo.subject else []),
            confidence=round(pred_prob, 4),
        )

    return SemanticFrame(intent="unknown", target=target_text, constraint=base_constraint, confidence=0.25)
