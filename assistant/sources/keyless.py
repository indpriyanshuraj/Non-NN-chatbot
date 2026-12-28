"""Declarative catalogue of free, keyless JSON APIs with per-category fallback.

Each entry is one API: a URL template, optional params, and a small parser that
turns the payload into a uniform dict. A category holds an ordered list of
entries; `KeylessClient.lookup()` walks them and returns the first answer,
remembering which entry worked so later calls start there.

Adding an API is one `ApiEntry(...)` line — the MCP `lookup` tool, the skill
list and the RAG fallback all read this catalogue, so nothing else is wired by
hand.
"""

from __future__ import annotations

import datetime as dt
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from assistant.sources.base import HttpSourceClient, SourceError


@dataclass(frozen=True)
class ApiEntry:
    """One keyless API endpoint and how to read its payload."""

    name: str
    category: str
    url: str  # may contain {query} and {placeholders}
    parse: Callable[[Any], list[dict[str, Any]]]
    params: Mapping[str, str] = field(default_factory=dict)
    headers: Mapping[str, str] = field(default_factory=dict)
    description: str = ""
    sunset: dt.date | None = None


def _q(**kw: str) -> dict[str, str]:
    return {k: str(v) for k, v in kw.items()}


# ---------------------------------------------------------------- parsers


def _parse_ss(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, dict):
        return []
    out = []
    for hit in (data.get("data") or [])[:5]:
        if not isinstance(hit, dict):
            continue
        authors = ", ".join(str(a.get("name") or "") for a in (hit.get("authors") or [])[:4] if isinstance(a, dict))
        out.append(
            {
                "title": str(hit.get("title") or ""),
                "text": str(hit.get("abstract") or hit.get("title") or ""),
                "url": str(hit.get("url") or ""),
                "extra": {"year": hit.get("year"), "authors": authors},
            }
        )
    return out


def _parse_openalex(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, dict):
        return []
    out = []
    for hit in (data.get("results") or [])[:5]:
        if not isinstance(hit, dict):
            continue
        authors = ", ".join(
            str((a.get("author") or {}).get("display_name") or "") for a in (hit.get("authorships") or [])[:4]
        )
        abstract = ""
        inv = hit.get("abstract_inverted_index")
        if isinstance(inv, dict):
            words: list[tuple[int, str]] = []
            for word, positions in inv.items():
                for pos in positions or []:
                    words.append((int(pos), str(word)))
            words.sort()
            abstract = " ".join(w for _, w in words)[:1200]
        out.append(
            {
                "title": str(hit.get("display_name") or ""),
                "text": abstract or str(hit.get("display_name") or ""),
                "url": str(hit.get("doi") or hit.get("id") or ""),
                "extra": {"year": hit.get("publication_year"), "authors": authors},
            }
        )
    return out


def _parse_crossref(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, dict):
        return []
    items = ((data.get("message") or {}).get("items") or [])[:5]
    out = []
    for hit in items:
        if not isinstance(hit, dict):
            continue
        title = " ".join(hit.get("title") or []) if isinstance(hit.get("title"), list) else str(hit.get("title") or "")
        out.append(
            {
                "title": title,
                "text": title,
                "url": str(hit.get("URL") or ""),
                "extra": {"year": (hit.get("issued") or {}).get("date-parts")},
            }
        )
    return out


def _parse_modrinth(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, dict):
        return []
    out = []
    for hit in data.get("hits") or []:
        if not isinstance(hit, dict):
            continue
        out.append(
            {
                "title": str(hit.get("title") or ""),
                "text": str(hit.get("description") or ""),
                "url": "https://modrinth.com/project/" + str(hit.get("slug") or hit.get("project_id") or ""),
                "extra": {
                    "downloads": hit.get("downloads"),
                    "author": hit.get("author"),
                    "project_type": hit.get("project_type"),
                    "categories": hit.get("categories"),
                },
            }
        )
    return out


def _parse_hackernews(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, dict):
        return []
    out = []
    for hit in data.get("hits") or []:
        if not isinstance(hit, dict):
            continue
        title = str(hit.get("title") or hit.get("story_title") or "").strip()
        if not title:
            continue
        url = str(hit.get("url") or f"https://news.ycombinator.com/item?id={hit.get('objectID', '')}")
        pts = hit.get("points")
        auth = hit.get("author") or ""
        out.append(
            {
                "title": title,
                "text": f"points: {pts}, author: {auth}" if pts is not None else "",
                "url": url,
                "extra": {"points": pts, "author": auth, "comments": hit.get("num_comments")},
            }
        )
    return out


def _parse_github_repos(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, dict):
        return []
    out = []
    for item in data.get("items") or []:
        if not isinstance(item, dict):
            continue
        stars = item.get("stargazers_count")
        lang = item.get("language") or ""
        desc = str(item.get("description") or "").strip()
        meta = f"⭐ {stars}" + (f" · {lang}" if lang else "")
        out.append(
            {
                "title": str(item.get("full_name") or item.get("name") or ""),
                "text": f"{desc} ({meta})" if desc else meta,
                "url": str(item.get("html_url") or ""),
                "extra": {"stars": stars, "language": lang},
            }
        )
    return out


def _parse_spaceflight(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, dict):
        return []
    out = []
    for item in data.get("results") or []:
        if not isinstance(item, dict):
            continue
        out.append(
            {
                "title": str(item.get("title") or ""),
                "text": str(item.get("summary") or "")[:220],
                "url": str(item.get("url") or ""),
                "extra": {"site": item.get("news_site"), "published_at": item.get("published_at")},
            }
        )
    return out


def _parse_advice(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, dict):
        return []
    slip = data.get("slip")
    if not isinstance(slip, dict) or not slip.get("advice"):
        return []
    return [{"title": "Advice", "text": str(slip["advice"]).strip(), "url": "https://api.adviceslip.com/", "extra": {"id": slip.get("id")}}]


def _parse_trivia(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, dict):
        return []
    import html as _html

    out = []
    for item in data.get("results") or []:
        if not isinstance(item, dict):
            continue
        q = _html.unescape(str(item.get("question") or "")).strip()
        ans = _html.unescape(str(item.get("correct_answer") or "")).strip()
        cat = _html.unescape(str(item.get("category") or "")).strip()
        if q:
            out.append(
                {
                    "title": f"{cat}: {q}" if cat else q,
                    "text": f"Answer: **{ans}**" if ans else "",
                    "url": "https://opentdb.com/",
                    "extra": {"difficulty": item.get("difficulty"), "answer": ans},
                }
            )
    return out


def _parse_tvmaze(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, list):
        return []
    import re as _re

    out = []
    for item in data:
        if not isinstance(item, dict) or not isinstance(item.get("show"), dict):
            continue
        sh = item["show"]
        summary = _re.sub(r"<[^>]+>", "", str(sh.get("summary") or "")).strip()
        rating = (sh.get("rating") or {}).get("average")
        text = (f"Rating {rating}/10 · " if rating else "") + summary[:180]
        out.append(
            {
                "title": str(sh.get("name") or ""),
                "text": text,
                "url": str(sh.get("url") or ""),
                "extra": {"rating": rating, "premiered": sh.get("premiered"), "genres": sh.get("genres")},
            }
        )
    return out


def _parse_curseforge_skip(_data: Any) -> list[dict[str, Any]]:
    return []


def _parse_jsph(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, dict) or not data.get("text"):
        return []
    return [{"title": "Fact", "text": str(data["text"]), "url": str(data.get("permalink") or ""), "extra": {}}]


def _parse_catfact(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, dict) or not data.get("fact"):
        return []
    return [{"title": "Cat fact", "text": str(data["fact"]), "url": "", "extra": {}}]


def _parse_zenquotes(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, list):
        return []
    out = []
    for hit in data[:3]:
        if isinstance(hit, dict) and hit.get("q"):
            out.append({"title": str(hit.get("a") or "Quote"), "text": str(hit["q"]), "url": "", "extra": {}})
    return out


def _parse_gutendex(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, dict):
        return []
    out = []
    for hit in (data.get("results") or [])[:5]:
        if not isinstance(hit, dict):
            continue
        authors = ", ".join(str(a.get("name") or "") for a in (hit.get("authors") or [])[:3])
        out.append(
            {
                "title": str(hit.get("title") or ""),
                "text": f"{hit.get('title', '')} — {authors}".strip(" —"),
                "url": str(hit.get("formats", {}).get("text/html") or ""),
                "extra": {"authors": authors, "downloads": hit.get("download_count")},
            }
        )
    return out


def _parse_dictionaryapi(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, list):
        return []
    out = []
    for entry in data[:2]:
        if not isinstance(entry, dict):
            continue
        for meaning in (entry.get("meanings") or [])[:3]:
            for d in (meaning.get("definitions") or [])[:2]:
                if isinstance(d, dict) and d.get("definition"):
                    out.append(
                        {
                            "title": str(entry.get("word") or ""),
                            "text": f"({meaning.get('partOfSpeech', '')}) {d['definition']}".strip(),
                            "url": "",
                            "extra": {"example": d.get("example")},
                        }
                    )
    return out


def _parse_jikan(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, dict):
        return []
    out = []
    for hit in (data.get("data") or [])[:5]:
        if not isinstance(hit, dict):
            continue
        out.append(
            {
                "title": str(hit.get("title") or ""),
                "text": str(hit.get("synopsis") or "")[:600],
                "url": str(hit.get("url") or ""),
                "extra": {"score": hit.get("score"), "episodes": hit.get("episodes")},
            }
        )
    return out


def _parse_npm(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, dict) or not data.get("name"):
        return []
    latest = (data.get("dist-tags") or {}).get("latest") or ""
    desc = (data.get("description") or "") if isinstance(data.get("description"), str) else ""
    return [
        {
            "title": str(data["name"]),
            "text": desc or str(data["name"]),
            "url": "https://www.npmjs.com/package/" + str(data["name"]),
            "extra": {"version": latest},
        }
    ]


def _parse_pypi(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, dict):
        return []
    info = data.get("info") or {}
    if not info.get("name"):
        return []
    return [
        {
            "title": str(info["name"]),
            "text": str(info.get("summary") or ""),
            "url": str(info.get("package_url") or ""),
            "extra": {"version": info.get("version")},
        }
    ]


def _parse_restcountries(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, list):
        return []
    out = []
    for hit in data[:2]:
        if not isinstance(hit, dict):
            continue
        capital = ", ".join(hit.get("capital") or [])
        pop = hit.get("population")
        out.append(
            {
                "title": str(hit.get("name", {}).get("common") or ""),
                "text": f"Capital: {capital or '—'}; population: {pop:,}" if isinstance(pop, int) else str(capital),
                "url": str((hit.get("maps") or {}).get("googleMaps") or ""),
                "extra": {"region": hit.get("region"), "currencies": list((hit.get("currencies") or {}).keys())},
            }
        )
    return out


def _parse_pubchem(data: Any) -> list[dict[str, Any]]:
    props = (((data or {}).get("PropertyTable") or {}).get("Properties") or []) if isinstance(data, dict) else []
    out = []
    for hit in props[:2]:
        if isinstance(hit, dict) and hit.get("CID"):
            out.append(
                {
                    "title": str(hit.get("MolecularFormula") or f"CID {hit['CID']}"),
                    "text": f"Molecular formula {hit.get('MolecularFormula', '')}, molecular weight {hit.get('MolecularWeight', '')} g/mol",
                    "url": f"https://pubchem.ncbi.nlm.nih.gov/compound/{hit['CID']}",
                    "extra": {"cid": hit["CID"]},
                }
            )
    return out


# ---------------------------------------------------------------- catalogue


def catalogue() -> list[ApiEntry]:
    """Every keyless API this build knows, grouped by category."""
    return [
        # --- academic papers ---
        ApiEntry(
            name="semantic_scholar",
            category="paper",
            url="https://api.semanticscholar.org/graph/v1/paper/search",
            params=_q(fields="title,abstract,year,authors,url", limit="5"),
            parse=_parse_ss,
            description="Semantic Scholar paper search (keyless, rate-limited)",
        ),
        ApiEntry(
            name="openalex",
            category="paper",
            url="https://api.openalex.org/works",
            params=_q(per_page="5"),
            parse=_parse_openalex,
            description="OpenAlex works search (keyless)",
        ),
        ApiEntry(
            name="crossref",
            category="paper",
            url="https://api.crossref.org/works",
            params=_q(rows="5"),
            parse=_parse_crossref,
            description="Crossref works search (keyless)",
        ),
        # --- mods ---
        ApiEntry(
            name="modrinth",
            category="mod",
            url="https://api.modrinth.com/v2/search",
            params=_q(limit="5"),
            parse=_parse_modrinth,
            description="Modrinth project search (keyless)",
        ),
        # --- facts and quotes ---
        ApiEntry(
            name="uselessfacts",
            category="fact",
            url="https://uselessfacts.jsph.pl/api/v2/facts/random",
            params=_q(language="en"),
            parse=_parse_jsph,
            description="Random useless fact (keyless)",
        ),
        ApiEntry(
            name="catfact",
            category="fact",
            url="https://catfact.ninja/fact",
            parse=_parse_catfact,
            description="Random cat fact (keyless)",
        ),
        ApiEntry(
            name="zenquotes",
            category="quote",
            url="https://zenquotes.io/api/random",
            parse=_parse_zenquotes,
            description="Random quote (keyless)",
        ),
        # --- books, dictionary ---
        ApiEntry(
            name="gutendex",
            category="book",
            url="https://gutendex.com/books",
            parse=_parse_gutendex,
            description="Project Gutenberg book search (keyless)",
        ),
        ApiEntry(
            name="dictionaryapi",
            category="dictionary",
            url="https://api.dictionaryapi.dev/api/v2/entries/en/{query}",
            parse=_parse_dictionaryapi,
            description="Free Dictionary API (keyless)",
        ),
        # --- packages ---
        ApiEntry(
            name="npm",
            category="package",
            url="https://registry.npmjs.org/{query}",
            parse=_parse_npm,
            description="npm registry package lookup (keyless)",
        ),
        ApiEntry(
            name="pypi",
            category="package",
            url="https://pypi.org/pypi/{query}/json",
            parse=_parse_pypi,
            description="PyPI package lookup (keyless)",
        ),
        # --- misc ---
        ApiEntry(
            name="hackernews",
            category="tech_news",
            url="https://hn.algolia.com/api/v1/search",
            params=_q(hitsPerPage="10"),
            parse=_parse_hackernews,
            description="Hacker News Algolia story search (keyless)",
        ),
        ApiEntry(
            name="github",
            category="repo",
            url="https://api.github.com/search/repositories",
            params=_q(per_page="10", sort="stars"),
            headers={"Accept": "application/vnd.github+json"},
            parse=_parse_github_repos,
            description="GitHub repository search (keyless, rate-limited)",
        ),
        ApiEntry(
            name="spaceflight_news",
            category="space",
            url="https://api.spaceflightnewsapi.net/v4/articles/",
            params=_q(limit="10"),
            parse=_parse_spaceflight,
            description="Spaceflight News v4 articles (keyless)",
        ),
        ApiEntry(
            name="adviceslip",
            category="advice",
            url="https://api.adviceslip.com/advice",
            parse=_parse_advice,
            description="Advice Slip random advice (keyless)",
        ),
        ApiEntry(
            name="opentdb",
            category="trivia",
            url="https://opentdb.com/api.php",
            params=_q(amount="5", type="multiple"),
            parse=_parse_trivia,
            description="Open Trivia DB quiz questions (keyless)",
        ),
        ApiEntry(
            name="tvmaze",
            category="tv",
            url="https://api.tvmaze.com/search/shows",
            parse=_parse_tvmaze,
            description="TVmaze show search (keyless)",
        ),
        ApiEntry(
            name="jikan",
            category="anime",
            url="https://api.jikan.moe/v4/anime",
            parse=_parse_jikan,
            description="Jikan / MyAnimeList anime search (keyless)",
        ),
        ApiEntry(
            name="restcountries",
            category="country",
            url="https://restcountries.com/v3.1/name/{query}",
            params=_q(fields="name,capital,population,region,currencies,maps"),
            parse=_parse_restcountries,
            description="REST Countries lookup (keyless)",
        ),
        ApiEntry(
            name="pubchem",
            category="chemical",
            url="https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/{query}/property/MolecularFormula,MolecularWeight/JSON",
            parse=_parse_pubchem,
            description="PubChem compound properties (keyless)",
        ),
    ]


def categories() -> dict[str, list[ApiEntry]]:
    """The catalogue grouped by category, in fallback order."""
    out: dict[str, list[ApiEntry]] = {}
    for entry in catalogue():
        out.setdefault(entry.category, []).append(entry)
    return out


def category_names() -> list[str]:
    return sorted(categories())


class KeylessClient:
    """Category → fallback chain over the keyless catalogue."""

    def __init__(self, http: HttpSourceClient) -> None:
        self.http = http
        self._preferred: dict[str, str] = {}

    def _ordered(self, category: str) -> list[ApiEntry]:
        entries = categories().get(category, [])
        today = dt.date.today()
        live = [e for e in entries if e.sunset is None or today < e.sunset]
        pref = self._preferred.get(category)
        if pref:
            live.sort(key=lambda e: 0 if e.name == pref else 1)
        return live

    async def lookup(
        self,
        category: str,
        query: str = "",
        *,
        limit: int = 5,
        extra_params: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Return {"category", "source", "items"} or raise SourceError."""
        entries = self._ordered(category)
        if not entries:
            raise SourceError(f"Unknown category: {category}. Try one of: {', '.join(category_names())}")
        want = max(1, min(15, int(limit)))
        errors: list[str] = []
        for entry in entries:
            try:
                items = await self._call(entry, query, limit=want, extra_params=extra_params)
                if items:
                    self._preferred[category] = entry.name
                    return {"category": category, "source": entry.name, "items": items[:want]}
                errors.append(f"{entry.name}: no results")
            except SourceError as exc:
                errors.append(f"{entry.name}: {exc}")
        raise SourceError("No keyless API answered (" + "; ".join(errors) + ")")

    async def _call(
        self,
        entry: ApiEntry,
        query: str,
        *,
        limit: int = 5,
        extra_params: dict[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        clean_q = query.strip()
        quoted = urllib.parse.quote(clean_q)
        url = entry.url.replace("{query}", quoted)
        params = dict(entry.params)
        if extra_params:
            params.update(extra_params)
        if entry.name == "modrinth":
            params["limit"] = str(max(1, min(15, limit)))
            if clean_q:
                params["query"] = clean_q
        elif entry.name == "github":
            params["per_page"] = str(max(1, min(15, limit)))
            params["q"] = clean_q or "python"
        elif entry.name == "hackernews":
            params["hitsPerPage"] = str(max(1, min(15, limit)))
            if clean_q:
                params["query"] = clean_q
        elif entry.name == "spaceflight_news":
            params["limit"] = str(max(1, min(15, limit)))
            if clean_q:
                params["search"] = clean_q
        elif entry.name == "opentdb":
            params["amount"] = str(max(1, min(10, limit)))
        elif entry.name == "tvmaze":
            if clean_q:
                params["q"] = clean_q
        elif clean_q and "{query}" not in entry.url and "query" not in params:
            params["query"] = clean_q
        cq_extra = ",".join(f"{k}={v}" for k, v in sorted((extra_params or {}).items()))
        res = await self.http.fetch_json(
            "keyless",
            url,
            cache_query=f"keyless:{entry.name}:{clean_q}:l{limit}:{cq_extra}",
            params=params or None,
            headers=dict(entry.headers) or None,
        )
        return entry.parse(res.data)


_CATEGORY_HINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("mod", ("modrinth", "modrint", "modrith", "minecraft mod", "fabric mod", "forge mod", "neoforge", "quilt mod", "modpack", "shader pack", "resource pack", "datapack")),
    ("repo", ("github repo", "github repos", "github repository", "github repositories", "open source repo")),
    ("tech_news", ("hacker news", "hackernews", "hn stories")),
    ("space", ("spaceflight", "space news", "rocket launch")),
    ("advice", ("give me advice", "piece of advice", "some advice", "random advice", "advice")),
    ("trivia", ("trivia", "quiz question", "quiz me")),
    ("tv", ("tv show", "tv series", "tvmaze")),
    ("paper", ("paper", "papers", "research paper", "study", "preprint", "journal article")),
    ("book", ("book", "novel", "gutenberg", "ebook")),
    ("anime", ("anime", "manga")),
    ("package", ("npm package", "pypi package", "python package", "node package")),
    ("chemical", ("molecular formula", "molecular weight", "chemical formula", "pubchem")),
    ("country", ("country info", "restcountries")),
    ("quote", ("quote", "quotation", "quotes")),
    ("fact", ("random fact", "fun fact", "useless fact", "cat fact", "cat facts")),
)


def extract_limit(text: str, *, default: int = 5, max_limit: int = 10) -> int:
    """Extract requested item count ('return 5 jokes', 'top 7 news', '3 mods')."""
    import re as _re

    m = _re.search(
        r"\b(?:return|give\s+me|tell\s+me|show\s+me|list|fetch|get|top|first|find|search)\s+(?:the\s+)?(?:top\s+)?(\d{1,2})\b",
        text,
        _re.IGNORECASE,
    )
    if not m:
        m = _re.search(
            r"\b(\d{1,2})\s+(?:jokes?|mods?|modpacks?|shaders?|news|headlines?|stories|quotes?|facts?|trivia|questions?|papers?|books?|repos?|repositories|packages?|shows?)\b",
            text,
            _re.IGNORECASE,
        )
    if m:
        return max(1, min(max_limit, int(m.group(1))))
    return default


def extract_modrinth_options(text: str) -> tuple[str, dict[str, str]]:
    """Parse Modrinth search query & project_type/loader facets cleanly."""
    import re as _re

    low = text.casefold()
    facets: list[list[str]] = []
    for kw, ptype in (
        ("modpack", "modpack"),
        ("shader", "shader"),
        ("resource pack", "resourcepack"),
        ("resourcepack", "resourcepack"),
        ("datapack", "datapack"),
        ("plugin", "plugin"),
        ("mod", "mod"),
    ):
        if kw in low:
            facets.append([f"project_type:{ptype}"])
            break
    for loader in ("fabric", "forge", "neoforge", "quilt", "paper", "spigot"):
        if _re.search(rf"\b{loader}\b", low):
            facets.append([f"categories:{loader}"])
            break
    extra: dict[str, str] = {}
    if facets:
        import json as _json

        extra["facets"] = _json.dumps(facets, separators=(",", ":"))
    cleaned = _re.sub(
        r"\b(?:search|find|get|show|list|give|me|top|on|in|for|from|modrinth|modrint|modrith|minecraft|fabric|forge|neoforge|quilt|"
        r"modpacks?|mods?|shaders?|resource\s*packs?|datapacks?|plugins?|\d+)\b",
        " ",
        text,
        flags=_re.IGNORECASE,
    )
    cleaned = _re.sub(r"\s+", " ", cleaned).strip(" ?!.,")
    return cleaned, extra


def detect_category(text: str) -> str | None:
    """Pick a keyless category from the words of a question, or None."""
    import re as _re

    low = text.casefold()
    for category, hints in _CATEGORY_HINTS:
        for hint in hints:
            if hint in low:
                return category
    if _re.search(r"\bmods?\b", low):
        return "mod"
    return None
