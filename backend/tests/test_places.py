"""City suggestions endpoint: field mapping, the population filter, caching and failures.

The Open-Meteo geocoding call is replaced; no network and no database are needed.
"""

import urllib.error
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from twin_api import places

EXAMPLES = Path(__file__).resolve().parents[2] / "contracts/examples"


def test_contract_example_matches_the_model():
    places.PlaceSuggestionList.model_validate_json(
        (EXAMPLES / "place-suggestions.json").read_text(encoding="utf-8")
    )


@pytest.fixture(autouse=True)
def clear_cache():
    places._cache.clear()
    yield
    places._cache.clear()


@pytest.fixture
def client():
    from twin_api.main import app

    with TestClient(app) as test_client:
        yield test_client


def stub(monkeypatch, results=None, error=None):
    calls = []

    def fake(q):
        calls.append(q)
        if error is not None:
            raise error
        return results or []

    monkeypatch.setattr(places, "fetch_geocoding", fake)
    return calls


RESULTS = [
    {"name": "Lisbon", "country": "Portugal", "country_code": "PT", "admin1": "Lisbon",
     "population": 545245, "latitude": 38.72, "longitude": -9.15},
    {"name": "Lisbon Falls", "country": "United States", "country_code": "US", "admin1": "Maine",
     "population": 4100, "latitude": 44.0, "longitude": -70.06},
    {"name": "Lisbon", "country": "United States", "country_code": "US",
     "latitude": 41.6, "longitude": -72.0},
    {"name": "Lisbon", "country_code": "US", "admin1": "North Dakota",
     "population": 215000, "latitude": 46.4, "longitude": -97.7},
]


def test_maps_fields_and_filters_small_and_missing_population(client, monkeypatch):
    calls = stub(monkeypatch, RESULTS)
    response = client.get("/api/v1/places/suggest", params={"q": "lisb"})
    assert response.status_code == 200
    assert calls == ["lisb"]
    suggestions = response.json()["suggestions"]
    assert [s["name"] for s in suggestions] == ["Lisbon"]
    lisbon = suggestions[0]
    assert lisbon == {"name": "Lisbon", "country": "Portugal", "country_code": "PT",
                      "region": "Lisbon", "population": 545245, "lat": 38.72, "lon": -9.15}


def test_city_center_lookup_includes_smaller_places_without_changing_search(client, monkeypatch):
    calls = stub(monkeypatch, RESULTS)
    path = "/api/v1/places/suggest"
    expanded = client.get(path, params={"q": "lisbon", "include_small": "true"}).json()["suggestions"]
    assert any(place["name"] == "Lisbon Falls" and place["population"] == 4100 for place in expanded)
    assert len(client.get(path, params={"q": "lisbon"}).json()["suggestions"]) == 1
    assert calls == ["lisbon", "lisbon"]


def test_short_query_returns_empty_without_calling_upstream(client, monkeypatch):
    calls = stub(monkeypatch, RESULTS)
    assert client.get("/api/v1/places/suggest", params={"q": " l "}).json() == {"suggestions": []}
    assert client.get("/api/v1/places/suggest", params={"q": ""}).json() == {"suggestions": []}
    assert calls == []


def test_query_longer_than_100_characters_is_rejected(client, monkeypatch):
    calls = stub(monkeypatch, RESULTS)
    assert client.get("/api/v1/places/suggest", params={"q": "x" * 101}).status_code == 422
    assert calls == []


def test_upstream_failure_is_a_503(client, monkeypatch):
    stub(monkeypatch, error=urllib.error.URLError("unreachable"))
    response = client.get("/api/v1/places/suggest", params={"q": "lisbon"})
    assert response.status_code == 503
    assert response.json() == {"detail": "Place search unavailable"}


def test_keeps_at_most_eight_suggestions(client, monkeypatch):
    results = [{"name": f"Town {i}", "country": "Spain", "country_code": "ES",
                "population": 200000, "latitude": 40.0, "longitude": -3.0} for i in range(12)]
    stub(monkeypatch, results)
    suggestions = client.get("/api/v1/places/suggest", params={"q": "town"}).json()["suggestions"]
    assert len(suggestions) == 8
    assert [s["name"] for s in suggestions] == [f"Town {i}" for i in range(8)]


def test_repeated_query_is_cached(client, monkeypatch):
    calls = stub(monkeypatch, RESULTS)
    client.get("/api/v1/places/suggest", params={"q": "Lisb"})
    again = client.get("/api/v1/places/suggest", params={"q": "LISB"})
    assert again.json()["suggestions"][0]["name"] == "Lisbon"
    assert calls == ["Lisb"]


def test_region_can_be_missing(client, monkeypatch):
    stub(monkeypatch, [{"name": "Bigcity", "country": "Spain", "country_code": "ES",
                        "population": 150000, "latitude": 40.0, "longitude": -3.0}])
    suggestion = client.get("/api/v1/places/suggest", params={"q": "big"}).json()["suggestions"][0]
    assert suggestion["region"] is None


def test_curated_title_photo_is_used_before_the_wikipedia_lookup(client, monkeypatch):
    monkeypatch.setattr(places, "fetch_summary", lambda title: pytest.fail("Wikipedia was asked"))
    places._photo_cache.clear()
    response = client.get("/api/v1/places/photo", params={"q": "Hamburg", "country": "Germany"}, follow_redirects=False)
    assert response.status_code == 302
    location = response.headers["location"]
    assert location.startswith(places.COMMONS_FILE_URL) and "Elbphilharmonie" in location
    assert location.endswith(f"?width={places.CURATED_PHOTO_WIDTH}")


def test_curated_photo_matches_city_inside_project_name_and_ignores_accents():
    assert "Valencia" in places.curated_photo_url("València flood plan")
    assert "Marin%20Headlands" in places.curated_photo_url("San Francisco")
    assert places.curated_photo_url("Karachi") is None
