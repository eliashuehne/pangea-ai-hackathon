"""City suggestions for the new project search.

Wraps the free Open-Meteo geocoding API, which does prefix search and reports
population and ISO country codes. Keeps only places with at least
``MIN_POPULATION`` residents. No database and no data source involved.
Example: contracts/examples/place-suggestions.json.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from collections import OrderedDict
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

router = APIRouter(prefix="/api/v1")

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
MIN_POPULATION = 100_000
MAX_SUGGESTIONS = 8
_CACHE_CAP = 512

_cache: OrderedDict[str, list[PlaceSuggestion]] = OrderedDict()


class PlaceSuggestion(BaseModel):
    name: str
    country: str
    country_code: str
    region: str | None
    population: int
    lat: float
    lon: float


class PlaceSuggestionList(BaseModel):
    suggestions: list[PlaceSuggestion]


def fetch_geocoding(q: str) -> list[dict[str, Any]]:
    """Raw ``results`` of the Open-Meteo geocoding API. Tests replace this."""
    params = urllib.parse.urlencode({"name": q, "count": 50, "language": "en", "format": "json"})
    with urllib.request.urlopen(f"{GEOCODING_URL}?{params}", timeout=5.0) as response:
        results = json.load(response).get("results") or []
    return [r for r in results if isinstance(r, dict)]


def _keep(result: dict[str, Any]) -> PlaceSuggestion | None:
    population = result.get("population")
    country_code = result.get("country_code")
    name = result.get("name")
    country = result.get("country")
    if not population or population < MIN_POPULATION or not country_code or not name or not country:
        return None
    return PlaceSuggestion(
        name=name,
        country=country,
        country_code=country_code,
        region=result.get("admin1"),
        population=int(population),
        lat=result.get("latitude", 0.0),
        lon=result.get("longitude", 0.0),
    )


@router.get("/places/suggest")
def suggest_places(
    q: str = Query(max_length=100),
) -> PlaceSuggestionList:
    q = q.strip()
    if len(q) < 2:
        return PlaceSuggestionList(suggestions=[])
    key = q.lower()
    if key in _cache:
        _cache.move_to_end(key)
        return PlaceSuggestionList(suggestions=_cache[key])
    try:
        results = fetch_geocoding(q)
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=503, detail="Place search unavailable") from exc
    suggestions = [s for s in (_keep(r) for r in results) if s is not None][:MAX_SUGGESTIONS]
    _cache[key] = suggestions
    _cache.move_to_end(key)
    while len(_cache) > _CACHE_CAP:
        _cache.popitem(last=False)
    return PlaceSuggestionList(suggestions=suggestions)
