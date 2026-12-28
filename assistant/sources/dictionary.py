"""Free Dictionary API adapter (`https://api.dictionaryapi.dev`, keyless).

Returns structured definitions, parts of speech (`noun`, `verb`, `adjective`,
`pronoun`, `adverb`, `phrase`, etc.), phonetics, example sentences, synonyms,
and antonyms — cached 30 days in SQLite via `HttpSourceClient`.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from assistant.sources.base import HttpSourceClient, SourceError
from assistant.types import Citation


class FreeDictionaryClient:
    """Async keyless client for api.dictionaryapi.dev (1 req/s, 30d TTL)."""

    def __init__(
        self,
        http: HttpSourceClient,
        *,
        base_url: str = "https://api.dictionaryapi.dev/api/v2/entries/en",
        locale: str = "en",
    ) -> None:
        self.http = http
        self.base_url = base_url.rstrip("/")
        self.locale = locale

    async def define(self, word: str) -> dict[str, Any] | None:
        clean = word.strip().casefold()
        if not clean or len(clean) > 48:
            return None
        url = f"{self.base_url}/{quote(clean, safe='')}"
        try:
            res = await self.http.fetch_json(
                "dictionary_api",
                url,
                cache_query=f"dict:{clean}",
                locale=self.locale,
            )
        except SourceError as exc:
            # 404 simply means word not found in the free dictionary API.
            if "404" in str(exc):
                return None
            raise

        data = res.data
        if not isinstance(data, list) or not data or not isinstance(data[0], dict):
            return None

        head = data[0]
        resolved_word = str(head.get("word") or clean).strip()
        phonetic = str(head.get("phonetic") or "").strip()
        if not phonetic:
            for ph in head.get("phonetics") or []:
                if isinstance(ph, dict) and ph.get("text"):
                    phonetic = str(ph["text"]).strip()
                    break

        entries: list[dict[str, Any]] = []
        senses_flat: list[str] = []
        syns: list[str] = []
        ants: list[str] = []
        for meaning in head.get("meanings") or []:
            if not isinstance(meaning, dict):
                continue
            pos = str(meaning.get("partOfSpeech") or "unknown").strip().casefold()
            for s in meaning.get("synonyms") or []:
                if isinstance(s, str) and s not in syns:
                    syns.append(s)
            for a in meaning.get("antonyms") or []:
                if isinstance(a, str) and a not in ants:
                    ants.append(a)
            for d in (meaning.get("definitions") or [])[:2]:
                if not isinstance(d, dict):
                    continue
                def_txt = str(d.get("definition") or "").strip()
                ex_txt = str(d.get("example") or "").strip()
                if not def_txt:
                    continue
                entries.append({"pos": pos, "definition": def_txt[:240], "example": ex_txt[:180]})
                senses_flat.append(f"({pos}) {def_txt[:220]}")
                if len(entries) >= 4:
                    break
            if len(entries) >= 4:
                break

        if not entries:
            return None
        return {
            "word": resolved_word,
            "phonetic": phonetic,
            "primary_pos": entries[0]["pos"],
            "entries": entries,
            "senses": senses_flat,
            "synonyms": syns[:6],
            "antonyms": ants[:6],
            "stale": res.stale,
            "citation": Citation(
                source="dictionary_api",
                title=f"Dictionary:{resolved_word}",
                url=url,
                snippet=senses_flat[0][:220],
                stale=res.stale,
            ),
        }
