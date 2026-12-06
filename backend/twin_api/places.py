"""City suggestions for the new project search.

Wraps the free Open-Meteo geocoding API, which does prefix search and reports
population and ISO country codes. Keeps only places with at least
``MIN_POPULATION`` residents by default. City-center lookups may include smaller places.
Example: contracts/examples/place-suggestions.json.
"""

from __future__ import annotations

import json
import re
import unicodedata
import urllib.parse
import urllib.request
from collections import OrderedDict
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

router = APIRouter(prefix="/api/v1")

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
MIN_POPULATION = 100_000
MAX_SUGGESTIONS = 8
_CACHE_CAP = 512

_cache: OrderedDict[tuple[str, bool], list[PlaceSuggestion]] = OrderedDict()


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


def _keep(result: dict[str, Any], include_small: bool) -> PlaceSuggestion | None:
    population = result.get("population") or 0
    country_code = result.get("country_code")
    name = result.get("name")
    country = result.get("country")
    if (not include_small and population < MIN_POPULATION) or not country_code or not name or not country:
        return None
    if result.get("latitude") is None or result.get("longitude") is None:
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
    include_small: bool = False,
) -> PlaceSuggestionList:
    q = q.strip()
    if len(q) < 2:
        return PlaceSuggestionList(suggestions=[])
    key = (q.lower(), include_small)
    if key in _cache:
        _cache.move_to_end(key)
        return PlaceSuggestionList(suggestions=_cache[key])
    try:
        results = fetch_geocoding(q)
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=503, detail="Place search unavailable") from exc
    suggestions = [s for s in (_keep(r, include_small) for r in results) if s is not None][:MAX_SUGGESTIONS]
    _cache[key] = suggestions
    _cache.move_to_end(key)
    while len(_cache) > _CACHE_CAP:
        _cache.popitem(last=False)
    return PlaceSuggestionList(suggestions=suggestions)


# The gallery's city photo: the lead image of the city's English Wikipedia article (Wikimedia Commons).
WIKI_SUMMARY_URL = "https://en.wikipedia.org/api/rest_v1/page/summary/"
PHOTO_WIDTH = 960
_photo_cache: OrderedDict[str, str | None] = OrderedDict()


def fetch_summary(title: str) -> dict[str, Any] | None:
    """The Wikipedia page summary of ``title``, or None. Tests replace this."""
    url = WIKI_SUMMARY_URL + urllib.parse.quote(title.replace(" ", "_"), safe="")
    request = urllib.request.Request(url, headers={"User-Agent": "savethecity-twin/1.0", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=5.0) as response:
            body = json.load(response)
    except (ValueError, OSError):
        return None
    return body if isinstance(body, dict) else None


# Hand-picked title photos for cities the team shows: a landmark view per city, each a featured or
# quality image on Wikimedia Commons (CC BY-SA, FAL or CC0; author and licence on the file page).
# Keys are lower-case city names without accents; a project name that contains one gets its photo.
CURATED_PHOTO_WIDTH = 1920
CURATED_PHOTOS: dict[str, str] = {
    "hamburg": "Hamburg, Hafen, Elbphilharmonie -- 2016 -- 3129.jpg",
    "san francisco": "Golden Gate Bridge and San Francisco skyline from Hawk Hill at Blue Hour dllu.jpg",
    "valencia": "Hemispheric Twilight - Valencia, Spain - Jan 2007.jpg",
    "new york": "Lower Manhattan from Jersey City September 2020 panorama.jpg",
    "venice": "Canal Grande Chiesa della Salute e Dogana dal ponte dell Accademia.jpg",
    "venezia": "Canal Grande Chiesa della Salute e Dogana dal ponte dell Accademia.jpg",
    "berlin": "Brandenburger Tor morgens.jpg",
    "munich": "Stadtbild München.jpg",
    "munchen": "Stadtbild München.jpg",
    "mumbai": "Mumbai 03-2016 10 skyline of Lotus Colony.jpg",
    "london": "Tower Bridge from London City Hall 2015.jpg",
}
COMMONS_FILE_URL = "https://commons.wikimedia.org/wiki/Special:FilePath/"


def _plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)).lower()


def curated_photo_url(name: str) -> str | None:
    """Commons URL of the hand-picked photo for the city in ``name``, CURATED_PHOTO_WIDTH wide, or None."""
    plain = _plain(name)
    for city, file in CURATED_PHOTOS.items():
        if re.search(rf"\b{re.escape(city)}\b", plain):
            return f"{COMMONS_FILE_URL}{urllib.parse.quote(file)}?width={CURATED_PHOTO_WIDTH}"
    return None


def city_photo_url(name: str, country: str | None) -> str | None:
    """URL of the city's title photo: the hand-picked one, else the lead photo of its article."""
    curated = curated_photo_url(name)
    if curated:
        return curated
    titles = [f"{name}, {country}", name] if country else [name]
    for title in titles:
        summary = fetch_summary(title)
        if not summary or summary.get("type") == "disambiguation":
            continue
        thumb = (summary.get("thumbnail") or {}).get("source")
        original = summary.get("originalimage") or {}
        if not thumb:
            continue
        if (original.get("width") or 0) > PHOTO_WIDTH:
            parts = thumb.rsplit("/", 1)
            if len(parts) == 2 and "px-" in parts[1]:
                return f"{parts[0]}/{PHOTO_WIDTH}px-{parts[1].split('px-', 1)[1]}"
        return original.get("source") or thumb
    return None


@router.get("/places/photo")
def place_photo(q: str = Query(max_length=100), country: str | None = Query(default=None, max_length=100)):
    """Redirects to a photo of the city ``q``; 404 when its article has none."""
    key = f"{q.strip().lower()}|{(country or '').strip().lower()}"
    if key not in _photo_cache:
        _photo_cache[key] = city_photo_url(q.strip(), (country or "").strip() or None)
        while len(_photo_cache) > _CACHE_CAP:
            _photo_cache.popitem(last=False)
    url = _photo_cache[key]
    if not url:
        _photo_cache.pop(key, None)  # try again next time
        raise HTTPException(status_code=404, detail="No photo found for this city")
    return RedirectResponse(url, status_code=302, headers={"Cache-Control": "public, max-age=86400"})
