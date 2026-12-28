"""Container bundling online keyless source adapters for the pipeline."""

from __future__ import annotations

from dataclasses import dataclass

from assistant.sources.dictionary import FreeDictionaryClient
from assistant.sources.geo import NominatimClient, OsrmClient, OverpassClient
from assistant.sources.open_meteo import OpenMeteoClient
from assistant.sources.keyless import KeylessClient
from assistant.sources.reference import (
    CrossrefClient,
    DuckDuckGoClient,
    FrankfurterClient,
    JokeClient,
    OpenLibraryClient,
    RssClient,
)
from assistant.sources.wikidata import WikidataClient
from assistant.sources.wikipedia import WikipediaClient
from assistant.sources.wiktionary import WiktionaryClient


@dataclass(frozen=True)
class SourceRegistry:
    wikipedia: WikipediaClient | None = None
    wikidata: WikidataClient | None = None
    open_meteo: OpenMeteoClient | None = None
    wiktionary: WiktionaryClient | None = None
    dictionary: FreeDictionaryClient | None = None
    nominatim: NominatimClient | None = None
    overpass: OverpassClient | None = None
    osrm: OsrmClient | None = None
    frankfurter: FrankfurterClient | None = None
    rss: RssClient | None = None
    joke: JokeClient | None = None
    crossref: CrossrefClient | None = None
    open_library: OpenLibraryClient | None = None
    duckduckgo: DuckDuckGoClient | None = None
    keyless: KeylessClient | None = None

    def status(self) -> dict[str, bool]:
        return {
            "wikipedia": self.wikipedia is not None,
            "wikidata": self.wikidata is not None,
            "open_meteo": self.open_meteo is not None,
            "wiktionary": self.wiktionary is not None,
            "dictionary": self.dictionary is not None,
            "nominatim": self.nominatim is not None,
            "overpass": self.overpass is not None,
            "osrm": self.osrm is not None,
            "frankfurter": self.frankfurter is not None,
            "rss": self.rss is not None,
            "joke": self.joke is not None,
            "crossref": self.crossref is not None,
            "open_library": self.open_library is not None,
            "duckduckgo": self.duckduckgo is not None,
            "keyless": self.keyless is not None,
        }
