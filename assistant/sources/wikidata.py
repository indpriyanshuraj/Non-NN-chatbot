"""Wikidata entity adapter for exact structured facts (build-plan §6).

Uses `wbsearchentities` and `wbgetentities` through HttpSourceClient (2 req/s,
30-day TTL and stale window).
"""

from __future__ import annotations

from typing import Any

from assistant.sources.base import HttpSourceClient, SourceError
from assistant.types import Citation

# High-value property IDs for exact fact lookups.
WIKIDATA_PROPERTIES: dict[str, tuple[str, str]] = {
    "capital": ("P36", "capital"),
    "population": ("P1082", "population"),
    "inventor": ("P61", "discoverer or inventor"),
    "chemical_symbol": ("P246", "chemical symbol"),
    "atomic_number": ("P1086", "atomic number"),
    "country": ("P17", "country"),
    "located_in": ("P131", "located in"),
    "creator": ("P170", "creator"),
    "author": ("P50", "author"),
    "birth_date": ("P569", "date of birth"),
    "birth_place": ("P19", "place of birth"),
    "inception": ("P571", "inception"),
    "elevation": ("P2044", "elevation above sea level"),
}


class WikidataClient:
    """Async keyless client for Wikidata entity search and claim extraction."""

    def __init__(
        self,
        http: HttpSourceClient,
        *,
        api_url: str = "https://www.wikidata.org/w/api.php",
        locale: str = "en",
    ) -> None:
        self.http = http
        self.api_url = api_url
        self.locale = locale

    async def search_entities(self, query: str, *, limit: int = 3) -> list[dict[str, Any]]:
        clean = query.strip()
        if not clean:
            return []
        params = {
            "action": "wbsearchentities",
            "search": clean,
            "language": self.locale,
            "format": "json",
            "limit": str(max(1, min(10, limit))),
        }
        res = await self.http.fetch_json(
            "wikidata",
            self.api_url,
            cache_query=f"wbsearch:{limit}:{clean}",
            locale=self.locale,
            params=params,
        )
        data = res.data
        if not isinstance(data, dict):
            raise SourceError("Unexpected Wikidata search payload")
        items = data.get("search") or []
        return [
            {
                "id": str(item.get("id") or ""),
                "label": str(item.get("label") or ""),
                "description": str(item.get("description") or ""),
                "stale": res.stale,
            }
            for item in items
            if isinstance(item, dict) and item.get("id")
        ]

    async def get_entities(
        self, entity_ids: list[str], *, props: str = "labels|descriptions|claims"
    ) -> tuple[dict[str, Any], bool]:
        ids = [eid.strip() for eid in entity_ids if eid.strip()]
        if not ids:
            return {}, False
        joined = "|".join(ids[:20])
        params = {
            "action": "wbgetentities",
            "ids": joined,
            "props": props,
            "languages": self.locale,
            "format": "json",
        }
        res = await self.http.fetch_json(
            "wikidata",
            self.api_url,
            cache_query=f"wbget:{props}:{joined}",
            locale=self.locale,
            params=params,
        )
        data = res.data
        if not isinstance(data, dict):
            raise SourceError("Unexpected Wikidata wbgetentities payload")
        entities = data.get("entities")
        if not isinstance(entities, dict):
            return {}, res.stale
        return entities, res.stale

    def _extract_datavalue(self, claim: dict[str, Any]) -> tuple[str | None, str | None]:
        """Return (display_value_or_None, linked_entity_id_or_None)."""
        mainsnak = claim.get("mainsnak")
        if not isinstance(mainsnak, dict):
            return None, None
        dv = mainsnak.get("datavalue")
        if not isinstance(dv, dict):
            return None, None
        dtype = dv.get("type")
        val = dv.get("value")
        if dtype == "wikibase-entityid" and isinstance(val, dict):
            qid = val.get("id")
            return None, str(qid) if qid else None
        if dtype == "string":
            return str(val), None
        if dtype == "monolingualtext" and isinstance(val, dict):
            return str(val.get("text") or ""), None
        if dtype == "quantity" and isinstance(val, dict):
            raw_amt = str(val.get("amount") or "").lstrip("+")
            try:
                num = float(raw_amt)
                formatted = f"{int(num):,}" if num.is_integer() else f"{num:,.2f}"
            except ValueError:
                formatted = raw_amt
            return formatted, None
        if dtype == "time" and isinstance(val, dict):
            raw_time = str(val.get("time") or "").lstrip("+")
            date_part = raw_time.split("T", 1)[0]
            # Remove trailing -00-00 for year-only precision.
            if date_part.endswith("-00-00"):
                date_part = date_part[:-6]
            return date_part, None
        return None, None

    async def lookup_fact(self, subject_query: str, property_key: str) -> dict[str, Any] | None:
        """Look up a structured property (e.g. 'capital', 'population', 'atomic_number')."""
        spec = WIKIDATA_PROPERTIES.get(property_key)
        if spec is None:
            return None
        prop_id, prop_label = spec
        hits = await self.search_entities(subject_query, limit=3)
        if not hits:
            return None

        best = hits[0]
        entities, stale = await self.get_entities([best["id"]])
        entity = entities.get(best["id"])
        if not isinstance(entity, dict):
            return None
        claims = entity.get("claims") or {}
        prop_claims = claims.get(prop_id) or []
        if not prop_claims:
            return None

        # Prefer preferred rank claims over normal claims.
        ordered = sorted(
            prop_claims,
            key=lambda c: 0 if isinstance(c, dict) and c.get("rank") == "preferred" else 1,
        )
        direct_val, linked_qid = self._extract_datavalue(ordered[0])
        resolved_val = direct_val
        if linked_qid:
            linked_map, linked_stale = await self.get_entities([linked_qid], props="labels")
            stale = stale or linked_stale
            linked_ent = linked_map.get(linked_qid) or {}
            labels = linked_ent.get("labels") or {}
            lang_label = labels.get(self.locale) or next(iter(labels.values()), None)
            if isinstance(lang_label, dict):
                resolved_val = str(lang_label.get("value") or linked_qid)
            else:
                resolved_val = linked_qid

        if not resolved_val:
            return None

        label = best["label"] or subject_query
        url = f"https://www.wikidata.org/wiki/{best['id']}"
        return {
            "entity_id": best["id"],
            "entity_label": label,
            "entity_description": best["description"],
            "property_id": prop_id,
            "property_label": prop_label,
            "value": resolved_val,
            "url": url,
            "stale": stale or best["stale"],
            "citation": Citation(
                source="wikidata",
                title=label,
                url=url,
                snippet=f"{best['id']} · {prop_label}: {resolved_val}",
                stale=stale or best["stale"],
            ),
        }
