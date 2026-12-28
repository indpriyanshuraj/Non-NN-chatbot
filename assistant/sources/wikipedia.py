"""Wikipedia adapter (REST summary, Action API search, Action API extract).

Follows Wikimedia 2026 guidelines (build-plan §6):
- Shared 200 req/min rate limit and <= 3 concurrent enforced by HttpSourceClient.
- Compliant User-Agent required (configured via ASSISTANT_USER_AGENT).
- Caches retrieved extracts lazily into SQLite FTS5 for local BM25 reuse.
"""

from __future__ import annotations

import html
import re
from typing import Any
from urllib.parse import quote

from assistant.pipeline.rag import smart_truncate
from assistant.sources.base import HttpSourceClient, SourceError
from assistant.storage.cache import CacheStore
from assistant.types import Citation

_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(text: str) -> str:
    return html.unescape(_HTML_TAG_RE.sub("", text or "")).strip()


class WikipediaClient:
    """Async keyless client for English Wikipedia REST and Action APIs."""

    def __init__(
        self,
        http: HttpSourceClient,
        cache: CacheStore,
        *,
        rest_base: str = "https://en.wikipedia.org/api/rest_v1",
        action_url: str = "https://en.wikipedia.org/w/api.php",
        locale: str = "en",
    ) -> None:
        self.http = http
        self.cache = cache
        self.rest_base = rest_base.rstrip("/")
        self.action_url = action_url
        self.locale = locale

    async def summary(self, title: str) -> dict[str, Any] | None:
        clean_title = title.strip().replace(" ", "_")
        if not clean_title:
            return None
        # MediaWiki canonicalizes the first character to uppercase; avoids 301 redirects.
        clean_title = clean_title[0].upper() + clean_title[1:]
        url = f"{self.rest_base}/page/summary/{quote(clean_title, safe='')}"
        try:
            res = await self.http.fetch_json(
                "wikipedia_summary",
                url,
                cache_query=f"summary:{clean_title}",
                locale=self.locale,
            )
        except SourceError as exc:
            if "HTTP 404" in str(exc):
                return None
            raise

        data = res.data
        if not isinstance(data, dict):
            raise SourceError("Unexpected Wikipedia summary payload")
        extract = str(data.get("extract") or "").strip()
        resolved_title = str(data.get("title") or title).strip()
        page_type = str(data.get("type") or "standard")
        content_urls = data.get("content_urls") or {}
        desktop = content_urls.get("desktop") if isinstance(content_urls, dict) else {}
        page_url = (
            str(desktop.get("page") or "")
            if isinstance(desktop, dict)
            else ""
        )
        if not page_url and resolved_title:
            page_url = f"https://en.wikipedia.org/wiki/{quote(resolved_title.replace(' ', '_'), safe='')}"

        if extract and page_type != "disambiguation":
            self.cache.index_article(resolved_title, extract)

        return {
            "title": resolved_title,
            "extract": extract,
            "description": str(data.get("description") or "").strip(),
            "type": page_type,
            "url": page_url,
            "stale": res.stale,
            "from_cache": res.from_cache,
            "citation": Citation(
                source="wikipedia_summary",
                title=resolved_title,
                url=page_url,
                snippet=smart_truncate(extract, 220),
                stale=res.stale,
            ),
        }

    async def search(self, query: str, *, limit: int = 5) -> list[dict[str, Any]]:
        clean = query.strip()
        if not clean:
            return []
        params = {
            "action": "query",
            "list": "search",
            "srsearch": clean,
            "srlimit": str(max(1, min(10, limit))),
            "format": "json",
            "utf8": "1",
        }
        res = await self.http.fetch_json(
            "wikipedia_search",
            self.action_url,
            cache_query=f"search:{limit}:{clean}",
            locale=self.locale,
            params=params,
        )
        data = res.data
        if not isinstance(data, dict):
            raise SourceError("Unexpected Wikipedia search payload")
        hits = (data.get("query") or {}).get("search") or []
        results: list[dict[str, Any]] = []
        for item in hits:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            snippet = _strip_html(str(item.get("snippet") or ""))
            if not title:
                continue
            url = f"https://en.wikipedia.org/wiki/{quote(title.replace(' ', '_'), safe='')}"
            results.append(
                {
                    "title": title,
                    "snippet": snippet,
                    "url": url,
                    "stale": res.stale,
                    "from_cache": res.from_cache,
                    "citation": Citation(
                        source="wikipedia_search",
                        title=title,
                        url=url,
                        snippet=smart_truncate(snippet, 220),
                        stale=res.stale,
                    ),
                }
            )
        return results

    async def extract(self, title: str, *, chars: int = 2000) -> dict[str, Any] | None:
        clean = title.strip()
        if not clean:
            return None
        params = {
            "action": "query",
            "prop": "extracts",
            "explaintext": "1",
            "exchars": str(max(200, min(8000, chars))),
            "redirects": "1",
            "titles": clean,
            "format": "json",
            "utf8": "1",
        }
        res = await self.http.fetch_json(
            "wikipedia_extract",
            self.action_url,
            cache_query=f"extract:{chars}:{clean}",
            locale=self.locale,
            params=params,
        )
        data = res.data
        if not isinstance(data, dict):
            raise SourceError("Unexpected Wikipedia extract payload")
        pages = (data.get("query") or {}).get("pages") or {}
        if not isinstance(pages, dict):
            return None
        for page_id, page in pages.items():
            if page_id == "-1" or not isinstance(page, dict) or "missing" in page:
                return None
            resolved_title = str(page.get("title") or clean).strip()
            body = str(page.get("extract") or "").strip()
            url = f"https://en.wikipedia.org/wiki/{quote(resolved_title.replace(' ', '_'), safe='')}"
            if body:
                self.cache.index_article(resolved_title, body)
                from assistant.pipeline.rag import split_wikipedia_sections

                secs = split_wikipedia_sections(body)
                if secs:
                    self.cache.index_article_sections(resolved_title, secs, url=url)
            return {
                "title": resolved_title,
                "extract": body,
                "url": url,
                "stale": res.stale,
                "from_cache": res.from_cache,
                "citation": Citation(
                    source="wikipedia_extract",
                    title=resolved_title,
                    url=url,
                    snippet=smart_truncate(body, 220),
                    stale=res.stale,
                ),
            }
        return None

    async def sections(self, title: str) -> list[dict[str, Any]]:
        """Fetch section table of contents via MediaWiki action=parse&prop=sections."""
        clean = title.strip()
        if not clean:
            return []
        params = {
            "action": "parse",
            "page": clean,
            "prop": "sections",
            "redirects": "1",
            "format": "json",
            "utf8": "1",
        }
        res = await self.http.fetch_json(
            "wikipedia_sections",
            self.action_url,
            cache_query=f"sections:{clean}",
            locale=self.locale,
            params=params,
        )
        data = res.data
        if not isinstance(data, dict):
            return []
        parse_obj = data.get("parse") or {}
        raw_secs = parse_obj.get("sections") or []
        out: list[dict[str, Any]] = []
        for s in raw_secs:
            if not isinstance(s, dict):
                continue
            raw_idx = s.get("index")
            if raw_idx is None:
                continue
            try:
                idx = int(raw_idx)
            except (TypeError, ValueError):
                continue
            line = _strip_html(str(s.get("line") or ""))
            if line:
                out.append({"index": idx, "line": line, "level": str(s.get("level") or "2")})
        return out

    async def fetch_section(
        self,
        title: str,
        section_index: int,
        *,
        heading: str = "",
    ) -> dict[str, Any] | None:
        """Fetch a single Wikipedia section on demand and cache it inside article_sections."""
        clean = title.strip()
        if not clean:
            return None
        params = {
            "action": "parse",
            "page": clean,
            "prop": "text",
            "section": str(int(section_index)),
            "redirects": "1",
            "format": "json",
            "utf8": "1",
        }
        res = await self.http.fetch_json(
            "wikipedia_section",
            self.action_url,
            cache_query=f"section:{section_index}:{clean}",
            locale=self.locale,
            params=params,
        )
        data = res.data
        if not isinstance(data, dict):
            return None
        parse_obj = data.get("parse") or {}
        resolved_title = str(parse_obj.get("title") or clean).strip()
        text_obj = parse_obj.get("text") or {}
        raw_html = str(text_obj.get("*") or "") if isinstance(text_obj, dict) else ""
        # Strip <style>, <script>, reference tags, and HTML tags safely.
        cleaned = re.sub(r"<(style|script)\b[^>]*>.*?</\1>", " ", raw_html, flags=re.IGNORECASE | re.DOTALL)
        cleaned = re.sub(r"<sup\b[^>]*>.*?</sup>", "", cleaned, flags=re.IGNORECASE | re.DOTALL)
        cleaned = re.sub(r"<span\s+class=\"mw-editsection\"[^>]*>.*?</span>", "", cleaned, flags=re.IGNORECASE | re.DOTALL)
        body = re.sub(r"\s+", " ", _strip_html(cleaned)).strip()
        if not body:
            return None
        url = f"https://en.wikipedia.org/wiki/{quote(resolved_title.replace(' ', '_'), safe='')}"
        sec_heading = heading or f"Section {section_index}"
        self.cache.index_article_sections(resolved_title, [(int(section_index), sec_heading, body)], url=url)
        return {
            "title": resolved_title,
            "section_idx": int(section_index),
            "heading": sec_heading,
            "body": body,
            "url": url,
            "stale": res.stale,
        }
