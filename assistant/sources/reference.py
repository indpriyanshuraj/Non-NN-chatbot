"""Currency (Frankfurter), RSS headlines, Crossref papers, and Open Library books (§6)."""

from __future__ import annotations

import random

import asyncio
import datetime as dt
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
    "world-alt": "https://www.theguardian.com/world/rss",
    "technology-alt": "https://feeds.arstechnica.com/arstechnica/index",
}


JOKEAPI_SUNSET = dt.date(2027, 3, 1)  # JokeAPI v2 announced it stops working on this date


class JokeClient:
    """Keyless joke reader with a fallback chain.

    1. icanhazdadjoke.com  (keyless, needs Accept: application/json)
    2. chucknorris.io      (keyless, 16 categories)
    3. JokeAPI v2          (keyless; announced to stop on 2027-03-01, skipped after that)

    Every source is cached through its own policy key so one outage never takes
    the joke command down.
    """

    def __init__(self, http: HttpSourceClient, *, include_jokeapi: bool | None = None) -> None:
        self.http = http
        self.include_jokeapi = include_jokeapi

    def _jokeapi_enabled(self) -> bool:
        if self.include_jokeapi is not None:
            return self.include_jokeapi
        return dt.date.today() < JOKEAPI_SUNSET

    async def random_joke(self) -> dict[str, Any] | None:
        jokes = await self.random_jokes(count=1)
        return jokes[0] if jokes else None

    async def random_jokes(
        self,
        count: int = 1,
        *,
        category: str | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch 1..10 unique jokes using single-request batch APIs first (rate-limit safe)."""
        want = max(1, min(10, int(count)))
        cat = (category or "Any").strip().title()
        if cat not in {"Any", "Programming", "Misc", "Pun", "Spooky", "Christmas"}:
            cat = "Any"
        collected: list[dict[str, Any]] = []
        seen_text: set[str] = set()
        errors: list[str] = []

        def _add_unique(items: list[dict[str, Any]]) -> None:
            for j in items:
                sig = str(j.get("setup") or "").strip().casefold()[:120]
                if sig and sig not in seen_text:
                    seen_text.add(sig)
                    collected.append(j)
                    if len(collected) >= want:
                        break

        # For multi-joke requests, prefer single-request batch endpoints (JokeAPI v2 + icanhazdadjoke /search).
        chain: list[tuple[str, Any]] = []
        if want > 1:
            if self._jokeapi_enabled():
                chain.append(("jokeapi_batch", lambda: self._jokeapi_batch(amount=min(10, max(want, 2)), category=cat)))
            chain.append(("icanhazdadjoke_search", lambda: self._icanhazdadjoke_search(limit=min(15, max(want, 5)))))
            chain.append(("chucknorris", lambda: self._chucknorris_list()))
        else:
            chain.append(("icanhazdadjoke", self._icanhazdadjoke_list))
            chain.append(("chucknorris", self._chucknorris_list))
            if self._jokeapi_enabled():
                chain.append(("jokeapi", lambda: self._jokeapi_batch(amount=10, category=cat)))

        for name, fn in chain:
            if len(collected) >= want:
                break
            try:
                batch = await fn()
                if batch:
                    _add_unique(batch)
            except SourceError as exc:
                errors.append(f"{name}: {exc}")

        if not collected and errors:
            raise SourceError("No joke source answered (" + "; ".join(errors) + ")")
        return collected[:want]

    async def _icanhazdadjoke_list(self) -> list[dict[str, Any]]:
        j = await self._icanhazdadjoke()
        return [j] if j else []

    async def _chucknorris_list(self) -> list[dict[str, Any]]:
        j = await self._chucknorris()
        return [j] if j else []

    async def _icanhazdadjoke_search(self, *, limit: int = 10) -> list[dict[str, Any]]:
        page = random.randint(1, 5)
        res = await self.http.fetch_json(
            "joke",
            "https://icanhazdadjoke.com/search",
            cache_query=f"joke:icanhazdadjoke:search:p{page}:l{limit}",
            params={"limit": limit, "page": page},
            headers={"Accept": "application/json"},
        )
        data = res.data
        results = data.get("results") if isinstance(data, dict) else None
        if not isinstance(results, list) or not results:
            raise SourceError("Unexpected icanhazdadjoke search payload")
        out: list[dict[str, Any]] = []
        for item in results:
            if isinstance(item, dict) and item.get("joke"):
                out.append(
                    {
                        "setup": str(item["joke"]).strip(),
                        "punchline": "",
                        "category": "dad",
                        "stale": res.stale,
                        "source": "icanhazdadjoke",
                    }
                )
        random.shuffle(out)
        return out

    async def _icanhazdadjoke(self) -> dict[str, Any] | None:
        res = await self.http.fetch_json(
            "joke",
            "https://icanhazdadjoke.com/",
            cache_query="joke:icanhazdadjoke",
            headers={"Accept": "application/json"},
        )
        data = res.data
        if not isinstance(data, dict) or not data.get("joke"):
            raise SourceError("Unexpected icanhazdadjoke payload")
        return {
            "setup": str(data["joke"]).strip(),
            "punchline": "",
            "category": "dad",
            "stale": res.stale,
            "source": "icanhazdadjoke",
        }

    async def _chucknorris(self) -> dict[str, Any] | None:
        res = await self.http.fetch_json(
            "joke",
            "https://api.chucknorris.io/jokes/random",
            cache_query="joke:chucknorris",
        )
        data = res.data
        if not isinstance(data, dict) or not data.get("value"):
            raise SourceError("Unexpected chucknorris payload")
        return {
            "setup": str(data["value"]).strip(),
            "punchline": "",
            "category": "chuck-norris",
            "stale": res.stale,
            "source": "chucknorris",
        }

    async def _jokeapi_batch(self, *, amount: int = 10, category: str = "Any") -> list[dict[str, Any]]:
        safe_cat = category if category in {"Any", "Programming", "Misc", "Pun", "Spooky", "Christmas"} else "Any"
        res = await self.http.fetch_json(
            "joke",
            f"https://v2.jokeapi.dev/joke/{safe_cat}",
            cache_query=f"joke:jokeapi:{safe_cat}:batch:{amount}",
            params={
                "amount": max(2, min(10, amount)),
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
        out: list[dict[str, Any]] = []
        for pick in jokes:
            if pick.get("type") == "twopart":
                out.append(
                    {
                        "setup": str(pick.get("setup") or "").strip(),
                        "punchline": str(pick.get("delivery") or "").strip(),
                        "category": str(pick.get("category") or ""),
                        "stale": res.stale,
                        "source": "jokeapi",
                    }
                )
            elif pick.get("joke"):
                out.append(
                    {
                        "setup": str(pick.get("joke") or "").strip(),
                        "punchline": "",
                        "category": str(pick.get("category") or ""),
                        "stale": res.stale,
                        "source": "jokeapi",
                    }
                )
        random.shuffle(out)
        return out

    async def _jokeapi(self) -> dict[str, Any] | None:
        batch = await self._jokeapi_batch(amount=10, category="Any")
        return random.choice(batch) if batch else None


class DuckDuckGoClient:
    """Keyless DuckDuckGo Instant Answer reader (no key, no signup)."""

    def __init__(self, http: HttpSourceClient) -> None:
        self.http = http

    async def instant_answer(self, query: str) -> dict[str, Any] | None:
        q = query.strip()
        if not q:
            return None
        res = await self.http.fetch_json(
            "duckduckgo",
            "https://api.duckduckgo.com/",
            cache_query=f"ddg:{q}",
            params={"q": q, "format": "json", "no_html": "1", "skip_disambig": "1"},
        )
        data = res.data
        if not isinstance(data, dict):
            return None
        abstract = str(data.get("AbstractText") or "").strip()
        related = []
        for item in (data.get("RelatedTopics") or [])[:5]:
            if isinstance(item, dict) and item.get("Text"):
                related.append({"text": str(item["Text"]), "url": str(item.get("FirstURL") or "")})
        if not abstract and not related:
            return None
        return {
            "heading": str(data.get("Heading") or ""),
            "abstract": abstract,
            "url": str(data.get("AbstractURL") or ""),
            "related": related,
            "stale": res.stale,
        }
