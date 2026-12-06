import json

from twin_api.paths import REPO_ROOT
from twin_api.systems import sites


def test_contract_example_passes_the_site_checks():
    example = json.loads((REPO_ROOT / "contracts/examples/systems-sites.json").read_text())
    seen: dict[str, str] = {}
    for feature in example["features"]:
        system = feature["properties"]["system"]
        assert sites.check_feature(feature, f"{system}.geojson", system, seen) == []


def test_bad_features_are_reported():
    seen: dict[str, str] = {}
    bad = {
        "type": "Feature",
        "properties": {"id": "x", "system": "shade"},
        "geometry": {"type": "Point", "coordinates": [500000.0, 4370000.0]},
    }
    assert sites.check_feature(bad, "shade.geojson", "shade", seen)


def test_sites_check_runs_on_the_repo():
    assert sites.main(["--check"]) == 0
