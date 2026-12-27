"""Wiktionary adapter for word definitions and senses (build-plan §6)."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

from assistant.sources.base import HttpSourceClient, SourceError
from assistant.types import Citation

_SECTION_RE = re.compile(r"(={2,})\s*([^=]+?)\s*\1")


def _extract_english_glosses(plain_extract: str, *, limit: int = 5) -> list[str]:
    """Extract concise English definition lines from a Wiktionary plain-text extract."""
    if not plain_extract:
        return []
    # Restrict to the English section if multiple languages appear.
    sections = list(_SECTION_RE.finditer(plain_extract))
    body = plain_extract
    for idx, match in enumerate(sections):
        if match.group(1) == "==" and match.group(2).strip().casefold() == "english":
            start = match.end()
            end = len(plain_extract)
            for later in sections[idx + 1 :]:
                if later.group(1) == "==":
                    end = later.start()
                    break
            body = plain_extract[start:end]
            break

    skip_sections = {
        "etymology", "pronunciation", "synonyms", "antonyms", "derived terms",
        "related terms", "translations", "references", "further reading",
        "anagrams", "see also", "usage notes", "alternative forms", "hypernyms",
        "hyponyms", "coordinate terms", "descendants", "statistics",
    }
    in_skipped = False
    glosses: list[str] = []
    for raw_line in body.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        heading = _SECTION_RE.fullmatch(line)
        if heading:
            sec_name = re.sub(r"\s+\d+$", "", heading.group(2).strip().casefold())
            in_skipped = sec_name in skip_sections
            continue
        if in_skipped or line.startswith("="):
            continue
        if line.casefold().startswith(("from middle english", "from old ", "borrowed from ", "ipa(")):
            continue
        if len(line) < 10:
            continue
        glosses.append(line[:240])
        if len(glosses) >= limit:
            break
    return glosses


class WiktionaryClient:
    """Async keyless client for English Wiktionary definitions (2 req/s, 30d TTL)."""

    def __init__(
        self,
        http: HttpSourceClient,
        *,
        action_url: str = "https://en.wiktionary.org/w/api.php",
        locale: str = "en",
    ) -> None:
        self.http = http
        self.action_url = action_url
        self.locale = locale

    async def define(self, word: str) -> dict[str, Any] | None:
        clean = word.strip()
        if not clean:
            return None
        params = {
            "action": "query",
            "prop": "extracts",
            "explaintext": "1",
            "redirects": "1",
            "titles": clean,
            "format": "json",
            "utf8": "1",
        }
        res = await self.http.fetch_json(
            "wiktionary",
            self.action_url,
            cache_query=f"define:{clean}",
            locale=self.locale,
            params=params,
        )
        data = res.data
        if not isinstance(data, dict):
            raise SourceError("Unexpected Wiktionary payload")
        pages = (data.get("query") or {}).get("pages") or {}
        if not isinstance(pages, dict):
            return None
        for page_id, page in pages.items():
            if page_id == "-1" or not isinstance(page, dict) or "missing" in page:
                return None
            title = str(page.get("title") or clean).strip()
            extract = str(page.get("extract") or "")
            glosses = _extract_english_glosses(extract)
            if not glosses:
                return None
            url = f"https://en.wiktionary.org/wiki/{quote(title.replace(' ', '_'), safe='')}"
            return {
                "word": title,
                "senses": glosses,
                "stale": res.stale,
                "citation": Citation(
                    source="wiktionary",
                    title=f"Wiktionary:{title}",
                    url=url,
                    snippet=glosses[0][:220],
                    stale=res.stale,
                ),
            }
        return None
