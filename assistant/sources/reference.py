"""Currency (Frankfurter), RSS headlines, Crossref papers, and Open Library books (§6)."""

from __future__ import annotations

import random

import asyncio
import time
import xml.etree.ElementTree as ET
from typing import Any

import aiohttp

from assistant.sources.base import HttpSourceClient, SourceError
from assistant.storage.cache import make_cache_key
from assistant.types import Citation

_MAX_RSS_BYTES = 512 * 1024  # Guard against oversized XML payloads on phone RAM.


class FrankfurterClient:
    """Frankfurter currency exchange rates (1 req/s, 12h TTL, 1d stale)."""

    def __init__(
        self,
        http: HttpSourceClient,
        *,
        base_url: str = "https://api.frankfurter.app",
    ) -> None:
        self.http = http
        self.base_url = base_url.rstrip("/")

    async def convert(self, amount: float, from_ccy: str, to_ccy: str) -> dict[str, Any] | None:
        src = from_ccy.strip().upper()
        dst = to_ccy.strip().upper()
        if len(src) != 3 or len(dst) != 3 or not src.isalpha() or not dst.isalpha():
            return None
        res = await self.http.fetch_json(
            "frankfurter",
            f"{self.base_url}/latest",
            cache_query=f"fx:{src}->{dst}",
            params={"from": src, "to": dst},
        )
        data = res.data
        if not isinstance(data, dict):
            raise SourceError("Unexpected Frankfurter payload")
        rates = data.get("rates") or {}
        if dst not in rates:
            return None
        rate = float(rates[dst])
        converted = round(amount * rate, 4)
        return {
            "from": src,
            "to": dst,
            "amount": amount,
            "rate": rate,
            "converted": converted,
            "date": str(data.get("date") or ""),
            "stale": res.stale,
            "citation": Citation(
                source="frankfurter",
                title=f"Frankfurter FX ({src}/{dst})",
                url="https://www.frankfurter.app/",
                snippet=f"1 {src} = {rate} {dst} ({data.get('date', '')})",
                stale=res.stale,
            ),
        }


class RssClient:
    """Keyless RSS/Atom headline reader (0.2 req/s, 30m TTL, 6h stale)."""

    def __init__(self, http: HttpSourceClient) -> None:
        self.http = http

    async def fetch_headlines(self, feed_url: str, *, limit: int = 5) -> list[dict[str, Any]]:
        if not feed_url.startswith(("http://", "https://")):
            raise SourceError("RSS URL must use http or https")
        policy = self.http.policies["rss"]
        key = make_cache_key("rss", f"{limit}:{feed_url}")
        fresh = self.http.cache.get(key, allow_stale=False)
        if fresh is not None:
            return list(fresh.payload)

        await self.http.start()
        assert self.http._session is not None
        bucket = self.http._buckets["rss"]
        sem = self.http._semaphores["rss"]

        async def _load() -> list[dict[str, Any]]:
            await bucket.acquire()
            session = self.http._session
            assert session is not None
            async with sem:
                try:
                    timeout = aiohttp.ClientTimeout(total=policy.timeout_seconds)
                    async with session.get(feed_url, timeout=timeout) as resp:
                        if resp.status >= 400:
                            raise SourceError(f"HTTP {resp.status} from rss")
                        raw = await resp.content.read(_MAX_RSS_BYTES)
                except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                    stale = self.http.cache.get(key, allow_stale=True)
                    if stale is not None:
                        return [dict(item, stale=True) for item in stale.payload]
                    raise SourceError(f"RSS fetch failed: {exc}") from exc

            try:
                text = raw.decode("utf-8", errors="replace")
                if "<!ENTITY" in text.upper():
                    raise SourceError("Refusing XML payload containing entity declarations")
                root = ET.fromstring(text)
            except ET.ParseError as exc:
                raise SourceError(f"Malformed RSS XML: {exc}") from exc

            items: list[dict[str, Any]] = []
            for node in root.findall(".//item")[:limit]:
                title = (node.findtext("title") or "").strip()
                link = (node.findtext("link") or "").strip()
                if title:
                    items.append({"title": title, "url": link, "stale": False})
            if not items:
                # Atom fallback
                ns = {"a": "http://www.w3.org/2005/Atom"}
                for entry in root.findall(".//a:entry", ns)[:limit]:
                    title = (entry.findtext("a:title", default="", namespaces=ns) or "").strip()
                    link_el = entry.find("a:link", ns)
                    link = link_el.attrib.get("href", "") if link_el is not None else ""
                    if title:
                        items.append({"title": title, "url": link, "stale": False})

            self.http.cache.put(
                key, "rss", items, ttl=policy.ttl_seconds, stale_ttl=policy.stale_ttl_seconds
            )
            return items

        return await self.http.cache.single_flight.run(key, _load)


class CrossrefClient:
    """Crossref scholarly works metadata adapter (1 req/s, 30d TTL)."""

    def __init__(
        self,
        http: HttpSourceClient,
        *,
        works_url: str = "https://api.crossref.org/works",
    ) -> None:
        self.http = http
        self.works_url = works_url

    async def search_works(self, query: str, *, limit: int = 3) -> list[dict[str, Any]]:
        clean = query.strip()
        if not clean:
            return []
        res = await self.http.fetch_json(
            "crossref",
            self.works_url,
            cache_query=f"cr:{limit}:{clean}",
            params={"query": clean, "rows": str(max(1, min(5, limit)))},
        )
        data = res.data
        if not isinstance(data, dict):
            raise SourceError("Unexpected Crossref payload")
        items = (data.get("message") or {}).get("items") or []
        out: list[dict[str, Any]] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            titles = it.get("title") or []
            title = str(titles[0]) if titles else "Untitled work"
            doi = str(it.get("DOI") or "")
            url = f"https://doi.org/{doi}" if doi else str(it.get("URL") or "")
            out.append(
                {
                    "title": title,
                    "doi": doi,
                    "url": url,
                    "stale": res.stale,
                    "citation": Citation(
                        source="crossref",
                        title=title,
                        url=url,
                        snippet=f"DOI: {doi}" if doi else "",
                        stale=res.stale,
                    ),
                }
            )
        return out


class OpenLibraryClient:
    """Open Library books search adapter (1 req/s, 30d TTL)."""

    def __init__(
        self,
        http: HttpSourceClient,
        *,
        search_url: str = "https://openlibrary.org/search.json",
    ) -> None:
        self.http = http
        self.search_url = search_url

    async def search_books(self, query: str, *, limit: int = 3) -> list[dict[str, Any]]:
        clean = query.strip()
        if not clean:
            return []
        res = await self.http.fetch_json(
            "open_library",
            self.search_url,
            cache_query=f"ol:{limit}:{clean}",
            params={"q": clean, "limit": str(max(1, min(5, limit)))},
        )
        data = res.data
        if not isinstance(data, dict):
            raise SourceError("Unexpected Open Library payload")
        docs = data.get("docs") or []
        out: list[dict[str, Any]] = []
        for doc in docs:
            if not isinstance(doc, dict):
                continue
            title = str(doc.get("title") or "Untitled book")
            authors = doc.get("author_name") or []
            year = doc.get("first_publish_year")
            key = str(doc.get("key") or "")
            url = f"https://openlibrary.org{key}" if key else "https://openlibrary.org/"
            snippet = f"{', '.join(authors[:2])}" + (f" ({year})" if year else "")
            out.append(
                {
                    "title": title,
                    "authors": list(authors[:3]),
                    "year": year,
                    "url": url,
                    "stale": res.stale,
                    "citation": Citation(
                        source="open_library",
                        title=title,
                        url=url,
                        snippet=snippet[:220],
                        stale=res.stale,
                    ),
                }
            )
        return out


NEWS_FEEDS: dict[str, str] = {
    "top": "https://feeds.bbci.co.uk/news/rss.xml",
    "world": "https://feeds.bbci.co.uk/news/world/rss.xml",
    "india": "https://www.thehindu.com/news/national/feeder/default.rss",
    "technology": "https://feeds.bbci.co.uk/news/technology/rss.xml",
    "science": "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml",
    "sport": "https://feeds.bbci.co.uk/sport/rss.xml",
}


class JokeClient:
    """Keyless joke API reader (JokeAPI v2, cached in batches of 10)."""

    def __init__(
        self,
        http: HttpSourceClient,
        *,
        api_url: str = "https://v2.jokeapi.dev/joke/Any",
        batch_size: int = 10,
    ) -> None:
        self.http = http
        self.api_url = api_url
        self.batch_size = max(1, min(10, batch_size))

    async def random_joke(self) -> dict[str, Any] | None:
        res = await self.http.fetch_json(
            "joke",
            self.api_url,
            cache_query=f"joke:batch:{self.batch_size}",
            params={
                "amount": self.batch_size,
                "type": "twopart,single",
                "blacklistFlags": "nsfw,religious,political,racist,sexist,explicit",
                "safe-mode": "",
            },
        )
        data = res.data
        if not isinstance(data, dict):
            raise SourceError("Unexpected joke payload")
        raw_jokes: list[Any] = data["jokes"] if isinstance(data.get("jokes"), list) else [data]
        jokes: list[dict[str, Any]] = [j for j in raw_jokes if isinstance(j, dict) and not j.get("error")]
        if not jokes:
            raise SourceError("No jokes returned")
        pick = random.choice(jokes)
        if pick.get("type") == "twopart":
            return {
                "setup": str(pick.get("setup") or "").strip(),
                "punchline": str(pick.get("delivery") or "").strip(),
                "category": str(pick.get("category") or ""),
                "stale": res.stale,
                "source": "jokeapi",
            }
        return {
            "setup": str(pick.get("joke") or "").strip(),
            "punchline": "",
            "category": str(pick.get("category") or ""),
            "stale": res.stale,
            "source": "jokeapi",
        }
