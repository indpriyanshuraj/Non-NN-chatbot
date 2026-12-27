"""Container bundling online keyless source adapters for the pipeline."""

from __future__ import annotations

from dataclasses import dataclass

from assistant.sources.open_meteo import OpenMeteoClient
from assistant.sources.wikidata import WikidataClient
from assistant.sources.wikipedia import WikipediaClient


@dataclass(frozen=True)
class SourceRegistry:
    wikipedia: WikipediaClient | None = None
    wikidata: WikidataClient | None = None
    open_meteo: OpenMeteoClient | None = None

    def status(self) -> dict[str, bool]:
        return {
            "wikipedia": self.wikipedia is not None,
            "wikidata": self.wikidata is not None,
            "open_meteo": self.open_meteo is not None,
        }
