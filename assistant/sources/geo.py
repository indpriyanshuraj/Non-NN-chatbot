"""Geographic adapters: Nominatim geocoding, Overpass POIs, OSRM routing (§6)."""

from __future__ import annotations

from typing import Any

from assistant.sources.base import HttpSourceClient, SourceError
from assistant.types import Citation


class NominatimClient:
    """OpenStreetMap Nominatim geocoder (1 req/s, User-Agent required, 30d TTL)."""

    def __init__(
        self,
        http: HttpSourceClient,
        *,
        search_url: str = "https://nominatim.openstreetmap.org/search",
        locale: str = "en",
    ) -> None:
        self.http = http
        self.search_url = search_url
        self.locale = locale

    async def geocode(self, place: str) -> dict[str, Any] | None:
        clean = place.strip()
        if not clean:
            return None
        res = await self.http.fetch_json(
            "nominatim",
            self.search_url,
            cache_query=f"nom:{clean}",
            locale=self.locale,
            params={"q": clean, "format": "jsonv2", "limit": "1"},
        )
        data = res.data
        if not isinstance(data, list):
            raise SourceError("Unexpected Nominatim payload")
        if not data or not isinstance(data[0], dict):
            return None
        top = data[0]
        display = str(top.get("display_name") or clean)
        return {
            "name": display,
            "lat": float(top["lat"]),
            "lon": float(top["lon"]),
            "stale": res.stale,
            "citation": Citation(
                source="nominatim",
                title=display.split(",")[0].strip(),
                url=f"https://www.openstreetmap.org/?mlat={top['lat']}&mlon={top['lon']}",
                snippet=display[:220],
                stale=res.stale,
            ),
        }


class OverpassClient:
    """Overpass API POI search (0.5 req/s, 7d TTL)."""

    def __init__(
        self,
        http: HttpSourceClient,
        *,
        api_url: str = "https://overpass-api.de/api/interpreter",
        locale: str = "en",
    ) -> None:
        self.http = http
        self.api_url = api_url
        self.locale = locale

    async def find_pois(
        self, lat: float, lon: float, amenity: str, *, radius_m: int = 2000, limit: int = 5
    ) -> list[dict[str, Any]]:
        safe_amenity = "".join(ch for ch in amenity.casefold() if ch.isalpha() or ch == "_")
        if not safe_amenity:
            return []
        query = (
            f"[out:json][timeout:10];"
            f'node["amenity"="{safe_amenity}"](around:{int(radius_m)},{lat:.4f},{lon:.4f});'
            f"out {max(1, min(10, limit))};"
        )
        res = await self.http.fetch_json(
            "overpass",
            self.api_url,
            cache_query=f"poi:{safe_amenity}:{lat:.3f},{lon:.3f}:{radius_m}",
            locale=self.locale,
            params={"data": query},
        )
        data = res.data
        if not isinstance(data, dict):
            raise SourceError("Unexpected Overpass payload")
        elements = data.get("elements") or []
        pois: list[dict[str, Any]] = []
        for el in elements[:limit]:
            if not isinstance(el, dict):
                continue
            tags = el.get("tags") or {}
            name = str(tags.get("name") or safe_amenity).strip()
            pois.append(
                {
                    "name": name,
                    "lat": el.get("lat"),
                    "lon": el.get("lon"),
                    "amenity": safe_amenity,
                    "stale": res.stale,
                }
            )
        return pois


class OsrmClient:
    """OSRM driving distance/duration routing (1 req/s, 30d TTL)."""

    def __init__(
        self,
        http: HttpSourceClient,
        *,
        base_url: str = "https://router.project-osrm.org",
        locale: str = "en",
    ) -> None:
        self.http = http
        self.base_url = base_url.rstrip("/")
        self.locale = locale

    async def driving_route(
        self, lat1: float, lon1: float, lat2: float, lon2: float
    ) -> dict[str, Any] | None:
        coords = f"{lon1:.5f},{lat1:.5f};{lon2:.5f},{lat2:.5f}"
        url = f"{self.base_url}/route/v1/driving/{coords}"
        res = await self.http.fetch_json(
            "osrm",
            url,
            cache_query=f"route:{coords}",
            locale=self.locale,
            params={"overview": "false"},
        )
        data = res.data
        if not isinstance(data, dict):
            raise SourceError("Unexpected OSRM payload")
        routes = data.get("routes") or []
        if not routes or not isinstance(routes[0], dict):
            return None
        r = routes[0]
        dist_km = round(float(r.get("distance", 0.0)) / 1000.0, 1)
        dur_min = round(float(r.get("duration", 0.0)) / 60.0, 1)
        return {
            "distance_km": dist_km,
            "duration_min": dur_min,
            "stale": res.stale,
            "citation": Citation(
                source="osrm",
                title="OSRM driving route",
                url="https://project-osrm.org/",
                snippet=f"{dist_km} km, ~{dur_min} min by road",
                stale=res.stale,
            ),
        }
