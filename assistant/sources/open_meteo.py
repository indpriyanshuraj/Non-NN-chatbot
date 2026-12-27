"""Open-Meteo weather and geocoding adapter (build-plan §6).

Terms note (build-plan §6): Open-Meteo's free tier is for non-commercial use.
Verify licensing/terms before shipping commercially.
"""

from __future__ import annotations

from typing import Any

from assistant.sources.base import HttpSourceClient, SourceError
from assistant.types import Citation

_WMO_CODES: dict[int, str] = {
    0: "clear sky",
    1: "mainly clear",
    2: "partly cloudy",
    3: "overcast",
    45: "fog",
    48: "depositing rime fog",
    51: "light drizzle",
    53: "moderate drizzle",
    55: "dense drizzle",
    61: "slight rain",
    63: "moderate rain",
    65: "heavy rain",
    71: "slight snow",
    73: "moderate snow",
    75: "heavy snow",
    80: "slight rain showers",
    81: "moderate rain showers",
    82: "violent rain showers",
    95: "thunderstorm",
    96: "thunderstorm with slight hail",
    99: "thunderstorm with heavy hail",
}


def describe_wmo_code(code: int | float | None) -> str:
    if code is None:
        return "unknown conditions"
    return _WMO_CODES.get(int(code), f"WMO weather code {int(code)}")


class OpenMeteoClient:
    """Async keyless weather client with 20-minute TTL and 30-minute stale window."""

    def __init__(
        self,
        http: HttpSourceClient,
        *,
        geocoding_url: str = "https://geocoding-api.open-meteo.com/v1/search",
        forecast_url: str = "https://api.open-meteo.com/v1/forecast",
        locale: str = "en",
    ) -> None:
        self.http = http
        self.geocoding_url = geocoding_url
        self.forecast_url = forecast_url
        self.locale = locale

    async def geocode(self, place: str) -> dict[str, Any] | None:
        clean = place.strip()
        if not clean:
            return None
        params = {
            "name": clean,
            "count": "1",
            "language": self.locale,
            "format": "json",
        }
        res = await self.http.fetch_json(
            "open_meteo_geocoding",
            self.geocoding_url,
            cache_query=f"geo:{clean}",
            locale=self.locale,
            params=params,
        )
        data = res.data
        if not isinstance(data, dict):
            raise SourceError("Unexpected Open-Meteo geocoding payload")
        results = data.get("results") or []
        if not results or not isinstance(results[0], dict):
            return None
        top = results[0]
        return {
            "name": str(top.get("name") or clean),
            "admin1": str(top.get("admin1") or ""),
            "country": str(top.get("country") or ""),
            "latitude": float(top["latitude"]),
            "longitude": float(top["longitude"]),
            "timezone": str(top.get("timezone") or "auto"),
            "stale": res.stale,
        }

    async def forecast(self, place: str, *, day_offset: int = 0) -> dict[str, Any] | None:
        geo = await self.geocode(place)
        if geo is None:
            return None
        lat = geo["latitude"]
        lon = geo["longitude"]
        params = {
            "latitude": f"{lat:.4f}",
            "longitude": f"{lon:.4f}",
            "current": "temperature_2m,relative_humidity_2m,precipitation,weather_code,wind_speed_10m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "forecast_days": str(max(1, min(7, day_offset + 1))),
            "timezone": geo["timezone"],
        }
        res = await self.http.fetch_json(
            "open_meteo",
            self.forecast_url,
            cache_query=f"forecast:{lat:.3f},{lon:.3f}:d{day_offset}",
            locale=self.locale,
            params=params,
        )
        data = res.data
        if not isinstance(data, dict):
            raise SourceError("Unexpected Open-Meteo forecast payload")

        current = data.get("current") or {}
        daily = data.get("daily") or {}
        times = daily.get("time") or []
        idx = min(max(0, day_offset), len(times) - 1) if times else 0
        location_parts = [geo["name"]]
        if geo["admin1"]:
            location_parts.append(geo["admin1"])
        if geo["country"]:
            location_parts.append(geo["country"])
        display_place = ", ".join(location_parts)

        daily_entry: dict[str, Any] = {}
        if times:
            wcode = (daily.get("weather_code") or [None])[idx]
            daily_entry = {
                "date": times[idx],
                "condition": describe_wmo_code(wcode),
                "temp_max_c": (daily.get("temperature_2m_max") or [None])[idx],
                "temp_min_c": (daily.get("temperature_2m_min") or [None])[idx],
                "precip_prob_max": (daily.get("precipitation_probability_max") or [None])[idx],
            }

        cur_entry = {
            "temp_c": current.get("temperature_2m"),
            "humidity_pct": current.get("relative_humidity_2m"),
            "precipitation_mm": current.get("precipitation"),
            "wind_kmh": current.get("wind_speed_10m"),
            "condition": describe_wmo_code(current.get("weather_code")),
        }

        is_stale = bool(res.stale or geo["stale"])
        return {
            "place": display_place,
            "day_offset": day_offset,
            "current": cur_entry,
            "daily": daily_entry,
            "stale": is_stale,
            "from_cache": res.from_cache,
            "citation": Citation(
                source="open_meteo",
                title=f"Open-Meteo forecast — {display_place}",
                url="https://open-meteo.com/",
                snippet=daily_entry.get("condition") or cur_entry.get("condition") or "",
                stale=is_stale,
            ),
        }
