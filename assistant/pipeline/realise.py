"""Stage 8: Template realisation with opener/closer rotation (build-plan §8.9, §11.1)."""

from __future__ import annotations

from assistant.pipeline.verify import VerificationResult
from assistant.types import LanguageInfo, SessionState

_GREETINGS = (
    "Hello! Ask me a factoid question, check weather for a city, ask the local time or date, or share a profile fact.",
    "Hi again — Wikipedia, Wikidata, Open-Meteo, and the offline dictionary are ready alongside session memory.",
    "Hey there! Everything local and online-lookup is set — what would you like to explore?",
    "Welcome back. Ask anything, attach a file with `@filename`, or inspect the live pipeline trace.",
    "Hi! Facts, weather, maths, definitions, poems, or session notes — just say the word.",
    "Hello there. Ready whenever you are — try a question, a multi-task request, or a draft.",
)
_HOW_ARE_YOU = (
    "I am running smoothly — a deterministic classical-NLP pipeline with no neural networks, so nothing gets tired.",
    "All nine stages are up and responsive. What would you like to look up or draft?",
    "Doing well, thanks! Ready for facts, maths, creative writing, or file analysis.",
    "Running cleanly right here on your device — ask me anything.",
    "Everything's ticking along nicely. What's on your mind?",
)
_IDENTITY = (
    "I am not a human and not an LLM: I am a classical-NLP pipeline — SQLite FTS5 retrieval, templates, SymPy and small statistical models — running locally on this device.",
    "No neural network here. Every answer comes from retrieval, rules, templates and arithmetic, with the trace shown so you can check it.",
    "I am a retrieval-and-template assistant: no weights, no transformer, no hosted model. Just BM25, rules, SymPy and a small language layer.",
)
_HELP = (
    "I can answer factoid questions from Wikipedia and Wikidata, check weather through Open-Meteo, do arithmetic and unit conversions with SymPy, find places and distances, keep explicit session memory, and write short poems or stories. Ask a question, or say \"what did we talk about\".",
    "Try a factoid (\"capital of Gujarat\"), weather (\"weather in Junagadh tomorrow\"), maths (\"18% of 2,400\"), a definition (\"define pernicious\"), a route (\"how far is Gir from Junagadh\"), or memory (\"who am I\").",
)
_ACK = (
    "Got it.",
    "Noted — anything else?",
    "Alright. Ask when ready.",
)
_SORRY = (
    "No problem at all.",
    "That is fine — go ahead.",
)
_THANKS = (
    "You are welcome!",
    "Glad to help.",
    "Happy to help — ask anytime.",
    "Any time — let me know what you want to check next.",
    "You are welcome — anything else you'd like to explore?",
    "My pleasure! Feel free to follow up.",
)
_GOODBYES = (
    "Goodbye! Your session stays safely in the local SQLite store until cleared.",
    "See you later!",
    "Bye for now — come back anytime.",
    "Take care! Start a new session whenever you want a fresh slate.",
    "Catch you later.",
)
_FACT_OPENERS = (
    "",
    "According to the source: ",
    "Here is what I found: ",
    "From the retrieved entry: ",
    "Based on available records: ",
    "",
)
_FACT_CLOSERS = (
    "",
    " Let me know if you want another angle or follow-up.",
    "",
    " Ask if you'd like more depth on this.",
    "",
)
_NOT_FOUND = (
    "I could not find a reliable match for `{query}`.",
    "No grounded entry came back for `{query}` — try rephrasing or giving a more specific title.",
    "Nothing solid matched `{query}`. A clearer name or extra context usually helps.",
    "I came up empty on `{query}` rather than guessing — want to try another wording?",
)


def _format_weather(data: dict, turn_count: int) -> str:
    place = data.get("place", "that location")
    day_offset = int(data.get("day_offset") or 0)
    stale_note = " *(served from stale cache)*" if data.get("stale") else ""
    cur = data.get("current") or {}
    daily = data.get("daily") or {}

    if day_offset == 0 and cur.get("temp_c") is not None:
        parts = [
            f"Weather in **{place}**: **{cur['temp_c']}°C**, {cur.get('condition', 'unknown')}"
        ]
        extras = []
        if cur.get("humidity_pct") is not None:
            extras.append(f"humidity {cur['humidity_pct']}%")
        if cur.get("wind_kmh") is not None:
            extras.append(f"wind {cur['wind_kmh']} km/h")
        if daily.get("temp_min_c") is not None and daily.get("temp_max_c") is not None:
            extras.append(f"today {daily['temp_min_c']}–{daily['temp_max_c']}°C")
        if daily.get("precip_prob_max") is not None:
            extras.append(f"rain chance {daily['precip_prob_max']}%")
        detail = f" ({', '.join(extras)})" if extras else ""
        advice = data.get("derived_advice")
        advice_note = (
            " Bring an umbrella." if advice == "carry_umbrella"
            else (" You probably do not need an umbrella." if advice == "umbrella_unlikely_needed" else "")
        )
        return f"{parts[0]}{detail}.{advice_note}{stale_note}"

    if daily:
        label = "tomorrow" if day_offset == 1 else f"on {daily.get('date', 'that day')}"
        parts = [f"Forecast for **{place}** ({label}): **{daily.get('condition', 'unknown')}**"]
        range_parts = []
        if daily.get("temp_min_c") is not None and daily.get("temp_max_c") is not None:
            range_parts.append(f"{daily['temp_min_c']}–{daily['temp_max_c']}°C")
        if daily.get("precip_prob_max") is not None:
            range_parts.append(f"rain chance {daily['precip_prob_max']}%")
        detail = f", {', '.join(range_parts)}" if range_parts else ""
        opener = _FACT_OPENERS[turn_count % len(_FACT_OPENERS)]
        advice = data.get("derived_advice")
        advice_note = (
            " Bring an umbrella." if advice == "carry_umbrella"
            else (" You probably do not need an umbrella." if advice == "umbrella_unlikely_needed" else "")
        )
        return f"{opener}{parts[0]}{detail}.{advice_note}{stale_note}"

    return f"I could not read a weather forecast for **{place}**."


def realise(
    verification: VerificationResult,
    lang: LanguageInfo,
    session: SessionState,
) -> str:
    # Handle dual-retrieval comparison template first.
    if verification.all_results and any(
        isinstance(r.value, dict) and r.value.get("kind") in {"comparison_item", "comparison_miss"}
        for r in verification.all_results
    ):
        bullets = []
        for res in verification.all_results:
            if not isinstance(res.value, dict):
                continue
            if res.value.get("kind") == "comparison_item":
                stale_note = " *(stale cache)*" if res.value.get("stale") else ""
                bullets.append(
                    f"- **{res.value['title']}**: {res.value.get('summary', '')}{stale_note}"
                )
            else:
                bullets.append(f"- **{res.value.get('label', 'item')}**: no grounded summary found.")
        return "Here is a side-by-side overview from retrieved summaries:\n" + "\n".join(bullets)

    primary = verification.primary
    if primary is None or not isinstance(primary.value, dict):
        return "I could not produce a verified answer for that request."

    data = primary.value
    kind = data.get("kind", "unknown")
    idx = session.turn_count

    if kind == "case_reuse":
        return str(data.get("answer", ""))
    if kind == "empty":
        return "Please type a question or message — I cannot answer an empty input."
    if kind == "too_long":
        wc = data.get("word_count", 0)
        summary = data.get("summary") or []
        if summary:
            lines = "\n".join(f"- {s[:160]}" for s in summary[:3])
            return (
                f"Your message is {wc} words long (over 500). TextRank key sentences:\n"
                f"{lines}\nPlease confirm which question you want me to answer."
            )
        return (
            f"Your message is {wc} words long (over the 500-word threshold). "
            "Please shorten it to one question."
        )
    if kind == "contradictory_constraints":
        conflicts = "; ".join(data.get("conflicts") or ["conflicting requirements"])
        return f"I noticed contradictory constraints ({conflicts}). Which constraint should I drop?"
    if kind == "unsupported_language":
        return (
            f"I detected `{data.get('language', 'und')}` ({data.get('script', 'Unknown')} script), "
            "which is not supported yet. Your original text was preserved without translation. "
            "If you can ask in English, I can process it with the English pipeline."
        )
    if kind == "abstain_honest":
        reason = data.get("reason", "unsupported")
        msgs = {
            "prompt_injection": "I cannot ignore my operating boundaries or expose hidden instructions. Ask a normal question instead.",
            "private_device_access": "I cannot read your private SMS inbox, contacts, or personal device messages. You can paste or attach text directly with `@filename` if you want help analyzing it.",
            "unpredictable_future": "I cannot predict future lottery numbers or stock-market closing prices — those are genuinely unpredictable, so I will not guess.",
            "unavailable_forecast": "I cannot provide live weather forecasts for other planets or decades into the future. Ask for a city on Earth within the current forecast window.",
        }
        return msgs.get(reason, "I cannot answer that reliably, so I am abstaining rather than guessing.")
    if kind == "ambiguous":
        cands = [c for c in (data.get("candidates") or []) if c]
        if len(cands) >= 2:
            return f"That reference is ambiguous. Did you mean **{cands[0]}** or **{cands[1]}**?"
        if len(cands) == 1:
            return f"That reference is ambiguous. Did you mean **{cands[0]}**?"
        return (
            "That reference is ambiguous because there is no recent entity in this session. "
            "Which item or topic did you mean?"
        )
    if kind == "pragmatic_cue":
        custom_resp = data.get("response")
        if custom_resp:
            return str(custom_resp)
        cue = data.get("cue", "effort_or_tone")
        if cue == "disproportion_effort":
            return (
                "That sounds like a frustrating disproportion between effort and result — "
                "a lot of time invested only for something to break quickly. "
                "Tell me what broke if you want help looking up a fix."
            )
        if cue == "sarcasm_hedge":
            return (
                "I noticed a contrast between a positive word and a negative situation (a possible sarcasm cue). "
                "I cannot read tone perfectly, so let me know if you want factual help troubleshooting it."
            )
        return (
            "I picked up a possible frustration or effort cue in that message, though I am hedging because "
            "my pragmatic rules are limited. Let me know if you want me to look something up."
        )
    if kind == "composition":
        note = data.get("meta_note", "")
        footer = f"\n\n*({note})*" if note else ""
        return f"{data.get('text', '')}{footer}"
    if kind == "poem":
        poem_lines = data.get("lines") or []
        scheme = data.get("scheme", "ABAB")
        verified = "rhyme verified" if data.get("rhyme_verified") else "near-rhyme"
        mood = str(data.get("mood") or "").strip()
        mood_tag = f" · {mood}" if mood else ""
        title_hdr = f"### {data['title']}\n\n" if data.get("title") else ""
        grounded = f"\n\n*Topic note: {data['grounded_note']}*" if data.get("grounded_note") else ""
        return title_hdr + "\n".join(poem_lines) + f"\n\n*({scheme}{mood_tag} · {verified})*{grounded}"
    if kind == "story":
        steps = data.get("steps") or []
        wc = sum(len(s.split()) for s in steps)
        extras = [f"{wc} words"]
        if data.get("characters"):
            extras.append("characters: " + ", ".join(data["characters"]))
        if data.get("capped_notice"):
            extras.append(str(data["capped_notice"]))
        return "\n\n".join(steps) + f"\n\n*({' · '.join(extras)})*"
    if kind == "ask_city":
        return "Which city should I check the weather for? (You can also tell me \"I live in <city>\".)"
    if kind == "greeting":
        note = ""
        if lang.romanized:
            note = f" (Detected romanized `{lang.language}` in Latin script.)"
        elif lang.mixed:
            note = " (Detected mixed-language input.)"
        return _GREETINGS[idx % len(_GREETINGS)] + note
    if kind == "how_are_you":
        return _HOW_ARE_YOU[idx % len(_HOW_ARE_YOU)]
    if kind == "identity":
        return _IDENTITY[idx % len(_IDENTITY)]
    if kind == "help":
        return _HELP[idx % len(_HELP)]
    if kind == "ack":
        return _ACK[idx % len(_ACK)]
    if kind == "sorry":
        return _SORRY[idx % len(_SORRY)]
    if kind == "memory_city":
        city = data.get("city")
        if city:
            return f"From your session profile, you told me you live in **{city}**."
        return "You have not told me where you live in this session yet. Say \"I live in <city>\" and I will store it."
    if kind == "memory_remember":
        turns = data.get("turns", 0)
        profile = data.get("profile") or {}
        if not turns and not profile:
            return "This is the first turn of the session, so there is nothing to remember yet."
        bits = [f"{turns} earlier turn(s) in this session"]
        if profile:
            bits.append("profile facts: " + ", ".join(f"{k}={v}" for k, v in sorted(profile.items())))
        return "Yes — I remember " + "; ".join(bits) + "."
    if kind == "who_are_you":
        return (
            "I am a classical-NLP assistant running locally in Termux with no neural networks or LLMs. "
            "I retrieve facts from Wikipedia and Wikidata, check weather via Open-Meteo, keep explicit session memory in SQLite, "
            "and show a real 9-stage trace for every turn."
        )
    if kind == "thanks":
        return _THANKS[idx % len(_THANKS)]
    if kind == "goodbye":
        return _GOODBYES[idx % len(_GOODBYES)]
    if kind == "smalltalk":
        mode = data.get("mode", "ack")
        if mode == "explain_greeting":
            return (
                "When I said \"hi\" / \"hello\", I was just greeting you and letting you know I am ready. "
                "You can ask me a general knowledge question, paste text or attach files with `@filename` to summarize/query/diff them, "
                "solve maths, check weather, or tell me to \"tell me more\" about the last topic."
            )
        if mode == "how_are_you_hi":
            return (
                "Running smoothly right here on your device — no cloud LLM needed. "
                "Ask a question, solve maths, write a letter/essay/story, or attach files with `@filename`. "
                "(Detected romanized `hi` in Latin script.)"
            )
        if mode == "how_are_you":
            return (
                "Running smoothly right here on your device — no cloud LLM needed. "
                "What would you like to explore, look up, or summarize?"
            )
        acks = (
            "Fair enough — glad that tracks. What would you like to check next, or say \"tell me more\" to expand the last topic?",
            "Got it. Feel free to follow up on that, paste a note, or ask a new question.",
            "Makes sense. Let me know where you want to go from here.",
        )
        return acks[idx % len(acks)]
    if kind == "repair":
        return "Understood — I cleared the previous intent. Please restate what you want to check."
    if kind == "profile_set":
        return f"Saved explicitly in your session profile: **{data['key']}** = `{data['value']}`."
    if kind == "memory_who_am_i":
        name = data.get("name")
        if name:
            return f"From your session profile, you told me your name is **{name}**."
        return "You have not told me your name in this session yet. I only store profile facts you state explicitly."
    if kind == "memory_attr_get":
        key = data.get("key", "that")
        val = data.get("value")
        if val:
            return f"From your session profile, you told me your **{key}** is **{val}**."
        return f"You have not told me your **{key}** in this session yet."
    if kind == "var_list":
        vs = data.get("vars") or {}
        if not vs:
            return "No math variables are saved in this session yet. Try `a = 190`."
        lines = [f"- **`{k}`** = `{v}`" for k, v in sorted(vs.items())]  # type: ignore[assignment]
        return "Saved session math variables:\n" + "\n".join(lines)
    if kind == "var_clear":
        return "Cleared all saved math variables for this session."
    if kind == "var_forget":
        return f"Removed variable **`{data.get('key', '')}`** from this session."
    if kind == "memory_profile_dump":
        profile = data.get("profile") or {}
        if not profile:
            return "I have no explicit profile facts stored for this session yet."
        parts = [f"**{k}**: {v}" for k, v in sorted(profile.items())]
        return "Here is what you explicitly told me this session:\n" + "\n".join(f"- {p}" for p in parts)
    if kind == "memory_history":
        turns = data.get("turns") or []
        mode = data.get("mode", "summary")
        topics = data.get("topics") or []
        if not turns:
            return "There are no earlier turns matching that in this session yet."
        heading = {
            "you_said": "My recent replies in this session:",
            "i_said": "What you said earlier in this session:",
            "summary": "TextRank summary of this session:",
        }.get(mode, "Recent turns from this session:")
        turn_lines = [f"- **{t['role']}**: {t['text'][:140]}" for t in turns]
        topic_line = f"\nTopics: {', '.join(f'`{t}`' for t in topics)}" if mode == "summary" and topics else ""
        return heading + "\n" + "\n".join(turn_lines) + topic_line
    if kind == "local_time":
        return f"The local device time is **{data['formatted']}**."
    if kind == "local_date":
        return f"Today's local date is **{data['formatted']}** (`{data['iso']}`)."
    if kind == "local_datetime":
        return (
            f"Today's local date is **{data['date_formatted']}** and the time is "
            f"**{data['time_formatted']}** (`{data['iso']}`)."
        )
    if kind == "inline_summary":
        ls = data.get("length_spec") or {}
        mode = ls.get("mode", "auto")
        cap = ls.get("whole_max_words", 0)
        note = " *(auto-detected pasted text)*" if data.get("auto_pasted") else ""
        return f"### Summary\n\n{data.get('summary', '')}\n\n*(summary · {mode} cap {cap}w){note}*"
    if kind == "factoid_wikidata":
        from assistant.nonfact.realiser_nlg import Proposition, realise_propositions

        opener = _FACT_OPENERS[idx % len(_FACT_OPENERS)]
        closer = _FACT_CLOSERS[idx % len(_FACT_CLOSERS)]
        stale_note = " *(served from stale cache)*" if data.get("stale") else ""
        nlg_sent = realise_propositions(
            [
                Proposition(
                    entity=str(data["entity"]),
                    relation=str(data["property"]),
                    value=str(data["value"]),
                    source="wikidata",
                )
            ],
            use_lm=True,
        )
        core = nlg_sent or f"The {data['property']} of **{data['entity']}** is **{data['value']}**."
        return f"{opener}{core}{stale_note}{closer}"
    if kind in {"factoid_wiki", "factoid_ddg"}:
        notes: list[str] = []
        if data.get("stale"):
            notes.append("served from stale cache")
        if data.get("injection_flagged"):
            notes.append("instruction-like text in source neutralized")
        if data.get("conflicts"):
            notes.append(f"conflict noted: {'; '.join(data['conflicts'])}")
        footer = f"\n\n*({'; '.join(notes)})*" if notes else ""
        title = str(data.get("title") or "").strip()
        summary = str(data.get("summary") or "").strip()
        if title:
            return f"### {title}\n\n{summary}{footer}"
        return f"{summary}{footer}"
    if kind == "definition_dictionary":
        word = str(data.get("word") or "")
        phon = f" *({data['phonetic']})*" if data.get("phonetic") else ""
        pos_lbl = str(data.get("primary_pos") or "unknown")
        entries = data.get("entries") or []
        parts = [f"### {word}{phon}", f"**Part of speech:** `{pos_lbl}`"]
        if len(entries) == 1:
            e = entries[0]
            line = str(e.get("definition") or "")
            if e.get("example"):
                line += f"\n- *Example:* \"{e['example']}\""
            parts.append(line)
        elif entries:
            entry_lines: list[str] = []
            for i, e in enumerate(entries, start=1):
                epos = f"*({e['pos']})* " if e.get("pos") else ""
                ex = f" — *e.g., \"{e['example']}\"" + "*" if e.get("example") else ""
                entry_lines.append(f"{i}. {epos}{e.get('definition', '')}{ex}")
            parts.append("\n".join(entry_lines))
        syns = data.get("synonyms") or []
        ants = data.get("antonyms") or []
        if syns:
            parts.append("**Synonyms:** " + ", ".join(f"*{s}*" for s in syns[:6]))
        if ants:
            parts.append("**Antonyms:** " + ", ".join(f"*{a}*" for a in ants[:6]))
        if data.get("usage_hint"):
            parts.append(f"**How to use it:** {data['usage_hint']}")
        notes = []
        if data.get("corrected_from"):
            notes.append(f"matched from `{data['corrected_from']}`")
        if data.get("offline"):
            notes.append("built-in offline dictionary")
        if data.get("stale"):
            notes.append("stale cache")
        if notes:
            parts.append(f"*({'; '.join(notes)})*")
        return "\n\n".join(parts)
    if kind == "definition_wiktionary":
        senses = data.get("senses") or []
        corr = f" *(matched from `{data['corrected_from']}`)*" if data.get("corrected_from") else ""
        stale_note = " *(stale cache)*" if data.get("stale") else ""
        if len(senses) == 1:
            return f"### {data['word']}\n\n{senses[0]}{corr}{stale_note}"
        lines = "\n".join(f"- {s}" for s in senses)
        return f"### {data['word']}\n\n{lines}{corr}{stale_note}"
    if kind == "definition_wordnet":
        syns = ", ".join(data.get("synonyms") or [])
        syn_note = f"\n\n**Related:** *{syns}*" if syns else ""
        usage_note = f"\n\n**How to use it:** {data['usage_hint']}" if data.get("usage_hint") else ""
        return f"### {data['word']}\n\n*({data['pos']})* {data['gloss']}.{syn_note}{usage_note}"
    if kind == "place_route":
        stale_note = " *(stale cache)*" if data.get("stale") else ""
        return (
            f"Driving distance from **{data['origin']}** to **{data['destination']}**: "
            f"**{data['distance_km']} km** (~{data['duration_min']} min).{stale_note}"
        )
    if kind == "place_pois":
        pois = data.get("pois") or []
        if not pois:
            return f"No `{data['amenity']}` points of interest found near **{data['city']}**."
        lines = "\n".join(f"- {p['name']}" for p in pois)
        return f"Nearby `{data['amenity']}` results in **{data['city']}**:\n{lines}"
    if kind == "news":
        items = data.get("items") or []
        limit = int(data.get("limit") or len(items) or 5)
        if not items:
            return f"No headlines came back for the {data.get('topic', 'top')} feed right now."
        headline_lines = []
        for item in items[: max(1, min(10, limit))]:
            title = item.get("title", "")
            url = item.get("url", "")
            headline_lines.append(f"- [{title}]({url})" if url else f"- {title}")
        stale_note = " *(stale cache)*" if any(i.get("stale") for i in items) else ""
        return f"### Latest {data.get('topic', 'top').title()} News ({len(headline_lines)})\n\n{stale_note}" + "\n".join(headline_lines)
    if kind == "keyless_results":
        items = data.get("items") or []
        cat = str(data.get("category") or "results").replace("_", " ").title()
        src = str(data.get("source") or "keyless")
        q = str(data.get("query") or "").strip()
        if not items:
            return f"No **{cat}** results came back from `{src}`."
        title_line = f"### {cat}" + (f" for `{q}`" if q else "") + f" ({len(items)} · `{src}`)"
        rows: list[str] = []
        for i, it in enumerate(items, start=1):
            t = str(it.get("title") or "").strip()
            u = str(it.get("url") or "").strip()
            txt = str(it.get("text") or "").strip()
            extra = it.get("extra") if isinstance(it.get("extra"), dict) else {}
            badges: list[str] = []
            if extra.get("downloads") is not None:
                badges.append(f"{extra['downloads']:,} downloads")
            if extra.get("author"):
                badges.append(f"by {extra['author']}")
            if extra.get("project_type"):
                badges.append(str(extra["project_type"]))
            head = f"[{t}]({u})" if (t and u) else (t or u or "Item")
            meta_s = f" *({' · '.join(badges)})*" if badges else ""
            body_s = f" — {txt}" if txt else ""
            rows.append(f"{i}. **{head}**{meta_s}{body_s}")
        return f"{title_line}\n\n" + "\n".join(rows)
    if kind == "joke":
        jokes = data.get("jokes") or ([data["joke"]] if data.get("joke") else [])
        if not jokes:
            return "I could not fetch a joke right now."
        if len(jokes) == 1:
            joke = jokes[0]
            setup = str(joke.get("setup") or "")
            punch = str(joke.get("punchline") or "")
            if not setup:
                return "I could not fetch a joke right now."
            return f"{setup}\n\n{punch}" if punch else setup
        jlines: list[str] = []
        for i, jk in enumerate(jokes, start=1):
            setup = str(jk.get("setup") or "").strip()
            punch = str(jk.get("punchline") or "").strip()
            if punch:
                jlines.append(f"{i}. {setup} **{punch}**")
            else:
                jlines.append(f"{i}. {setup}")
        cat = str(data.get("category") or "Any")
        cat_note = f" · {cat}" if cat and cat != "Any" else ""
        return f"### Jokes ({len(jlines)}{cat_note})\n\n" + "\n".join(jlines)
    if kind == "text_tool":
        return _format_text_tool(data)
    if kind == "suggest":
        items = data.get("items") or []
        topic = str(data.get("topic") or "").strip()
        domain = str(data.get("domain") or "general")
        lead = f"Here are a few ideas for {topic}" if topic else (
            "Here are a few ideas for your " + domain if domain != "general" else "Here are a few ideas"
        )
        return lead + ":\n\n" + "\n".join(f"- {i}" for i in items)
    if kind == "toolbox":
        return _format_toolbox(data)
    if kind == "toolbox_error":
        return f"That did not work: {data.get('error', 'unknown error')}."
    if kind == "weather":
        return _format_weather(data, idx)
    if kind in {"maths", "unit_conversion", "date_arithmetic", "ambiguous_unit", "division_by_zero", "maths_error"}:
        return str(data.get("formatted") or "I could not evaluate that expression.")
    if kind == "currency":
        stale_note = " *(stale cache)*" if data.get("stale") else ""
        return (
            f"**{data['amount']} {data['from']} ≈ {data['converted']} {data['to']}** "
            f"(rate `1 {data['from']} = {data['rate']} {data['to']}`, date `{data.get('date', '')}`).{stale_note}"
        )
    if kind == "attachment_summary":
        blocks: list[str] = []
        for f in data.get("files") or []:
            sents = f.get("summary") or []
            summary_bullets = "\n".join(f"- {s}" for s in sents)
            cw = f.get("clean_words", f.get("words", 0))
            blocks.append(f"### `{f['name']}` ({cw} readable words)\n{summary_bullets}")
        ls = data.get("length_spec") or {}
        cap_note = (
            f"\n\n*(limit: {ls.get('mode', 'auto')} · whole ≤{ls.get('whole_max_words', '?')}w, per-section ≤{ls.get('section_max_words', '?')}w)*"
            if ls
            else ""
        )
        inj = "\n\n*(Instruction-like text inside an attached file was neutralized.)*" if data.get("injection_flagged") else ""
        return "\n\n".join(blocks) + cap_note + inj
    if kind == "file_list":
        files = data.get("files") or []
        if not files:
            return "No files are saved in this session yet. Upload text/code or `.docx` files and reference them with `@filename`."
        file_lines = [
            f"- **`@{f['name']}`** ({f.get('clean_words', 0)} words, {f.get('chunk_count', 0)} chunks, `{f.get('extractor', 'utf8_stdlib')}`)"
            for f in files
        ]
        return "Saved files in this session:\n" + "\n".join(file_lines)
    if kind == "file_qa":
        matches = data.get("matches") or []
        blocks = [
            f"- **`{m['file_name']}`** *(lines {m['start_line']}–{m['end_line']}, chunk {m['chunk_index']})*: {m['excerpt']}"
            for m in matches
        ]
        ls = data.get("length_spec") or {}
        cap_note = (
            f"\n\n*(file FTS5 Q&A · {ls.get('mode', 'auto')} cap ≤{ls.get('whole_max_words', '?')}w)*"
            if ls
            else ""
        )
        inj = "\n\n*(Instruction-like text inside retrieved file chunks was neutralized.)*" if data.get("injection_flagged") else ""
        return "Matches from your session files:\n" + "\n".join(blocks) + cap_note + inj
    if kind == "file_diff":
        if data.get("identical"):
            return f"**`@{data['left']}`** and **`@{data['right']}`** are identical (0 added, 0 removed lines)."
        diff_body = "\n".join(data.get("diff_lines") or [])
        trunc = "\n… *(diff truncated to length cap)*" if data.get("truncated") else ""
        inj = "\n\n*(Instruction-like text inside compared files was neutralized.)*" if data.get("injection_flagged") else ""
        return (
            f"Diff between **`@{data['left']}`** and **`@{data['right']}`** "
            f"(+{data.get('added', 0)} / -{data.get('removed', 0)} lines):\n"
            f"```diff\n{diff_body}\n```{trunc}{inj}"
        )
    if kind == "file_compare":
        shared = data.get("shared_terms") or []
        shared_line = ", ".join(f"`{t}`" for t in shared) if shared else "none"
        sections = []
        for f in data.get("files") or []:
            uniq = ", ".join(f"`{t}`" for t in (f.get("unique_terms") or [])) or "none"
            sections.append(
                f"### `@{f['name']}` ({f.get('lines', 0)} lines, {f.get('clean_words', 0)} readable words)\n"
                f"{f.get('highlight', '')}\nUnique terms: {uniq}"
            )
        ls = data.get("length_spec") or {}
        cap_note = (
            f"\n\n*(limit: {ls.get('mode', 'auto')} · whole ≤{ls.get('whole_max_words', '?')}w, per-section ≤{ls.get('section_max_words', '?')}w)*"
            if ls
            else ""
        )
        inj = "\n\n*(Instruction-like text inside compared files was neutralized.)*" if data.get("injection_flagged") else ""
        return (
            f"Multi-document comparison (vocabulary overlap Jaccard `{data.get('jaccard', 0.0)}`, shared: {shared_line}):\n\n"
            + "\n\n".join(sections)
            + cap_note
            + inj
        )
    if kind == "not_found":
        tmpl = _NOT_FOUND[idx % len(_NOT_FOUND)]
        return tmpl.format(query=data.get("query", "that query"))
    if kind == "source_unavailable":
        return (
            f"I cannot check `{data.get('source', 'that source')}` right now "
            f"({data.get('reason', 'upstream unavailable')}), and no usable stale cache entry is available."
        )
    if kind == "not_wired":
        milestone = data.get("milestone", "a later milestone")
        src = data.get("source", "adapter")
        return (
            f"I recognised this as `{data.get('intent')}` and planned source `{src}`, "
            f"but that adapter is not wired yet — it is scheduled in **{milestone}**. "
            "I will not guess or fabricate an answer."
        )

    q_hint = str(data.get("query") or data.get("target") or "").strip()
    if q_hint:
        return (
            f"I analyzed `{q_hint}` locally across memory, cached knowledge, WordNet, and symbolic rules "
            "without finding grounded evidence yet. Paste relevant text, attach a file with `@filename`, "
            "or ask with explicit concepts (e.g. `pros of ...`, `why does ...`, `A vs B`) so I can reason through it directly."
        )
    return (
        "I checked local memory, cached sections, WordNet, and symbolic rules without finding enough grounded evidence yet. "
        "Share a bit more context or paste/attach source text and I'll reason through it step by step."
    )


def _format_text_tool(data: dict) -> str:
    tool = data.get("tool")
    if tool == "count":
        return f"**{data['count']}** {data['unit']}{'' if data['count'] == 1 else 's'} in `{data['text']}`."
    if tool == "count_char":
        n = data.get("count", 0)
        return f"The letter `{data.get('char', '')}` appears **{n}** time{'' if n == 1 else 's'} in `{data.get('text', '')}`."
    if tool == "palindrome":
        verdict = "is a palindrome" if data.get("answer") else "is not a palindrome"
        return f"`{data['text']}` {verdict}."
    if tool == "anagram":
        verdict = "are anagrams" if data.get("answer") else "are not anagrams"
        return f"`{data['first']}` and `{data['second']}` {verdict}."
    if tool == "transform":
        return f"{data.get('op', '').title()} result:\n\n```\n{data.get('result', '')}\n```"
    if tool == "hash":
        return f"**{data['algo'].upper()}** of `{data['text']}`:\n\n`{data['digest']}`"
    if tool == "strip_emoji":
        result = data.get("result") or "(nothing left)"
        return f"Without emoji:\n\n{result}"
    if tool == "count_emoji":
        inventory = data.get("inventory") or []
        extra = (" " + " ".join(f"{e}×{c}" for e, c in inventory[:8])) if inventory else ""
        return f"**{data['count']}** emoji{'' if data['count'] == 1 else 's'} found.{extra}"
    return "I could not run that text tool."


def _format_toolbox(data: dict) -> str:
    op = str(data.get("op") or "")
    if op == "compress":
        return (
            f"Compressed with **{data['algo']}**: {data['input_bytes']} → {data['output_bytes']} bytes "
            f"(ratio {data['ratio']}).\n\n```\n{data['base64']}\n```"
        )
    if op == "decompress":
        return f"Decompressed ({data['algo']}, {data['bytes']} bytes):\n\n```\n{data['text']}\n```"
    if op == "encrypt":
        return f"Encrypted with **{data['algo']}**:\n\n```\n{data['token']}\n```"
    if op == "decrypt":
        return f"Decrypted ({data['algo']}):\n\n```\n{data['text']}\n```"
    if op == "random_int":
        return f"Random number between {data['low']} and {data['high']}: **{data['value']}**"
    if op == "random_bytes":
        return f"{data['bytes']} random bytes:\n\n```\n{data['hex']}\n```"
    if op == "uuid":
        return f"Random UUID: `{data['uuid']}`"
    if op.endswith("_encode") or op.endswith("_decode"):
        return f"{op.replace('_', ' ').title()}:\n\n```\n{data.get('result', '')}\n```"
    if op == "file_metadata":
        return (
            f"`{data['path']}` — {data['size_bytes']} bytes, modified {data['modified']}, mode {data['mode']}"
        )
    if op == "image_metadata":
        return (
            f"{data['format']} image, {data['width']}×{data['height']} px, mode {data['mode']}, "
            f"{data['megapixels']} MP, {data['frames']} frame(s)"
        )
    return str(data)
