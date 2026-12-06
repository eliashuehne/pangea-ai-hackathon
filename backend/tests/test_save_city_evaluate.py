import itertools
import os
from pathlib import Path

import numpy as np
import pytest

from twin_api.db import create_database_engine
from twin_api.grid import COMPARED, write_geotiff
from twin_api.plan.build import GREEN
from twin_api.save_city.evaluate import evaluate_step
from twin_api.save_city.spatial import ReceivingCells
from twin_api.save_city.snapshot import RevisionSource
from twin_api.sources import AssetInfo, LayerInfo


def test_receiving_cell_search_preserves_nearest_order_on_non_square_grid():
    eligible = {2, 5, 7, 9, 11, 13, 14, 18}
    tree = ReceivingCells(eligible, 5, 2, 3)
    room = dict.fromkeys(eligible, 1)
    room[7] = 0
    for origin in range(20):
        y, x = divmod(origin, 5)
        candidates = [
            (((c - x) * 2) ** 2 + ((r - y) * 3) ** 2, i)
            for r, c in itertools.product(range(4), range(5)) if (i := r * 5 + c) in eligible
        ]
        assert list(tree.ordered(origin)) == sorted(candidates)
        assert list(tree.ordered(origin, room)) == sorted(row for row in candidates if room[row[1]])


class FloodLineFixture:
    def __init__(self, path: Path):
        self.path = path

    def asset_path(self, project, key):
        assert project == "any-city"
        if key != "grid.flood":
            return None
        return AssetInfo(
            key=key, kind="grid", title="River model", media_type="image/tiff", bytes=1,
            sha256="x", meta={}, receipt_ids=["flood-source"],
        ), self.path

    def list_layers(self, project):
        assert project == "any-city"
        return [LayerInfo(key="osm.power_lines", title="Power lines", available=True, receipt_ids=["line-source"])]

    def get_layer(self, project, key):
        assert project == "any-city"
        assert key == "osm.power_lines"
        return {"type": "FeatureCollection", "features": [{
            "type": "Feature",
            "geometry": {"type": "LineString", "coordinates": [[10.0005, 20.0025], [10.0025, 20.0025]]},
            "properties": {},
        }]}


@pytest.mark.parametrize("midpoint,expected_status", [(1, "limited"), (float("nan"), "skipped"), (0, "skipped")])
def test_transmission_never_claims_reliability_from_line_geometry(tmp_path, midpoint, expected_status):
    path = tmp_path / "flood.tif"
    values = np.zeros((3, 3, 1), dtype=np.float32)
    values[0, 1, 0] = midpoint
    write_geotiff(path, values, ["flood_river:in_zone"], 10, 20.003, 0.001)
    result = evaluate_step(FloodLineFixture(path), "any-city", 1, "transmission", prior={})
    assert result["status"] == expected_status
    assert result["receipt_ids"] == ["flood-source", "line-source"]
    if expected_status == "limited":
        assert "capacity checks are unavailable" in result["reason"]
        assert result["scene"]["features"]["features"][0]["properties"]["action"] == "harden_line"
        assert result["outputs"]["exposed_length_m"] > 0
    else:
        assert "scene" not in result


class PlanFixture:
    pixel = 0.0007
    west, north = 10, 20.0021

    def __init__(self, path):
        self.path = path
        self.layers = {"boundary": [self.polygon(9.99, 19.99, 10.01, 20.01)]}

    @staticmethod
    def polygon(west, south, east, north):
        return {"type": "Feature", "properties": {}, "geometry": {
            "type": "Polygon", "coordinates": [[[west, south], [east, south], [east, north],
                                                 [west, north], [west, south]]],
        }}

    def road(self, start, end, **props):
        return {"type": "Feature", "properties": {"highway": "residential", **props}, "geometry": {
            "type": "LineString",
            "coordinates": [[self.west + (col + 0.5) * self.pixel, self.north - 1.5 * self.pixel]
                            for col in (start, end)],
        }}

    def raster(self, key, **bands):
        write_geotiff(self.path / (key + ".tif"), np.stack(list(bands.values()), axis=-1), list(bands),
                      self.west, self.north, self.pixel)

    def asset_path(self, project, key):
        path = self.path / (key + ".tif")
        if not path.is_file():
            return None
        return AssetInfo(key=key, kind="grid", title=key, media_type="image/tiff", bytes=1,
                         sha256="x", meta={}, receipt_ids=[key + "-source"]), path

    def list_layers(self, project):
        return [LayerInfo(key=key, title=key, available=True, receipt_ids=[key + "-source"]) for key in self.layers]

    def get_layer(self, project, key):
        return {"type": "FeatureCollection", "features": self.layers.get(key, [])}


def test_near_first_housing_preserves_shortage_and_serves_nearer_origin(tmp_path):
    source = PlanFixture(tmp_path)
    population = np.full((3, 7), 10.0)
    population[1, [2, 3, 6]] = [8, 5, 8]
    built = np.zeros_like(population)
    built[1, 3] = 1
    river = np.zeros_like(population)
    river[1, [2, 6]] = 1
    hazards = dict.fromkeys(COMPARED, np.zeros_like(population))
    hazards["flood_river:in_zone"] = river
    source.raster("grid.hazards", population=population, built_surface=built, **hazards)
    source.raster("grid.cover", **{"land_cover:built-up": built,
                                   **dict.fromkeys(("land_cover:" + name for name in GREEN), np.zeros_like(built))})

    balanced = evaluate_step(source, "city", 1, "housing", prior={})["outputs"]
    near = evaluate_step(source, "city", 1, "housing", prior={}, variant="near_first")["outputs"]

    assert balanced["moves"][0][:2] == [13, 10]
    assert near["moves"][0][:2] == [9, 10]
    for outputs in (balanced, near):
        assert outputs["residents_moved"] == pytest.approx(5, abs=0.001)
        assert outputs["unplaced_residents"] == pytest.approx(11, abs=0.001)
        assert outputs["population_retained"] == 201
        assert outputs["unknown_residents"] == 0
        assert outputs["fully_relocated"] is False
        assert outputs["mean_move_m"] == pytest.approx(outputs["max_move_m"])
    assert near["mean_move_m"] == pytest.approx(73, abs=1)


def test_short_crossing_trades_connected_residents_for_less_flood_exposure(tmp_path):
    source = PlanFixture(tmp_path)
    shorter = source.road(1, 3, name="Short crossing")
    longer = source.road(4, 6, name="Long crossing")
    longer["geometry"]["coordinates"].insert(1, [source.west + 5.5 * source.pixel, source.north - 0.5 * source.pixel])
    source.layers["osm.roads"] = [source.road(0, 1), source.road(3, 4), source.road(6, 7), shorter, longer]
    population = np.zeros((3, 8))
    population[1, [0, 3, 6]] = [90, 100, 100]
    river = np.zeros_like(population)
    river[:, [2, 5]] = 1
    source.raster("grid.hazards", population=population, **{"flood_river:in_zone": river})

    balanced = evaluate_step(source, "city", 1, "roads", prior={})
    short = evaluate_step(source, "city", 1, "roads", prior={}, variant="short_crossing")
    moved = evaluate_step(source, "city", 1, "roads",
                          prior={"housing": {"outputs": {"moves": [[14, 8, 15]]}}})

    assert balanced["outputs"]["largest_component_with_crossing"] == 200
    assert short["outputs"]["largest_component_with_crossing"] == 190
    assert moved["outputs"]["largest_component_with_crossing"] == 205
    assert short["outputs"]["crossing_exposed_m"] < balanced["outputs"]["crossing_exposed_m"]


@pytest.mark.parametrize("crossing_foot,expected_flood_walk", [("yes", 60), ("no", None)])
def test_park_walk_and_stress_replay_use_only_walkable_crossing(tmp_path, crossing_foot, expected_flood_walk):
    source = PlanFixture(tmp_path)
    source.layers.update({
        "osm.roads": [source.road(0, 1), source.road(1, 3, foot=crossing_foot), source.road(3, 4)],
        "osm.parks": [source.polygon(10.020, 20.0, 10.021, 20.001)],
    })
    population = np.zeros((3, 7))
    population[1, [0, 1, 3]] = [10, 20, 30]
    river = np.zeros_like(population)
    river[:, 2] = 1
    wildfire = np.zeros_like(population)
    wildfire[1, 1] = 1
    source.raster("grid.hazards", population=population,
                  **{"flood_river:in_zone": river, "wildfire:in_zone": wildfire})
    source.raster("grid.cover", **dict.fromkeys(("land_cover:water", "land_cover:wetland"),
                                                np.zeros_like(population)))
    housing = {"outputs": {"moves": [[8, 10, 20]]}, "receipt_ids": ["housing-source"]}

    roads = evaluate_step(source, "city", 1, "roads", prior={"housing": housing})
    parks = evaluate_step(source, "city", 1, "parks", prior={"housing": housing, "roads": roads})
    stress = evaluate_step(source, "city", 1, "stress_test",
                           prior={"housing": housing, "roads": roads, "parks": parks})

    assert roads["outputs"]["largest_component_before"] == 50
    assert roads["outputs"]["largest_component_with_crossing"] == 60
    assert parks["outputs"]["residents_with_modeled_walk"] == (60 if crossing_foot == "yes" else 10)
    assert parks["outputs"].get("residents_with_modeled_flood_walk") == expected_flood_walk
    if crossing_foot == "yes":
        assert parks["outputs"]["residents_with_modeled_flood_walk_without_crossing"] == 10
    assert stress["outputs"]["exposure"]["wildfire:in_zone"]["after"] == 0
    assert stress["outputs"]["roads"]["largest_component_with_crossing"] == 60
    assert stress["outputs"]["parks"].get("residents_with_modeled_flood_walk") == expected_flood_walk
    assert "housing-source" in stress["receipt_ids"]
    assert "osm.parks-source" in stress["receipt_ids"]


def test_pinned_reader_rejects_unknown_revision():
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("set TEST_DATABASE_URL to a seeded, disposable PostGIS database")
    source = RevisionSource(create_database_engine(url), "valencia", 1)
    try:
        assert source.get_city("valencia", "meta") is not None
        missing = RevisionSource(source.engine, "valencia", 1_000_000)
        assert missing.get_city("valencia", "meta") is None
        assert missing.list_layers("valencia") is None
        assert missing.asset_path("valencia", "grid.hazards") is None
    finally:
        source.close()


class CityChecks(PlanFixture):
    """Grids with GridMeta so evaluators can find bands by name."""

    def __init__(self, path):
        super().__init__(path)
        self.bands = {}

    def raster(self, key, **bands):
        super().raster(key, **bands)
        self.bands[key] = list(bands)

    def point(self, col, row, **props):
        return {"type": "Feature", "properties": props, "geometry": {
            "type": "Point", "coordinates": [self.west + (col + 0.5) * self.pixel, self.north - (row + 0.5) * self.pixel]}}

    def list_assets(self, project):
        from twin_api.sources import Extent, GridBand, GridMeta
        return [AssetInfo(key=key, kind="grid", title=key, media_type="image/tiff", bytes=1, sha256="x",
                          receipt_ids=[key + "-source"],
                          meta=GridMeta(width=3, height=3, cell_m=70, extent=Extent(west=0, south=0, east=1, north=1),
                                        bands=[GridBand(layer=name) for name in names]))
                for key, names in self.bands.items()]


def test_services_flags_critical_services_in_the_flood_zone_first(tmp_path):
    city = CityChecks(tmp_path)
    flood = np.zeros((3, 3), dtype=np.float32)
    flood[1, :] = 1
    city.raster("grid.flood", **{"flood_river:in_zone": flood, "population": np.ones((3, 3), dtype=np.float32)})
    city.layers["osm.amenities"] = [city.point(0, 1, amenity="cafe"), city.point(2, 1, amenity="hospital", name="H"),
                                    city.point(1, 0, amenity="school")]
    result = evaluate_step(city, "any-city", 1, "services", prior={})
    assert result["status"] == "limited"
    assert result["outputs"]["services_modeled"] == 3
    assert result["outputs"]["services_exposed"] == 2
    assert result["outputs"]["critical_services_exposed"] == 1
    first = result["scene"]["features"]["features"][0]["properties"]
    assert first["action"] == "protect_service" and first["label"] == "H"


def test_shelters_adds_a_dry_site_that_reaches_flood_zone_residents(tmp_path):
    city = CityChecks(tmp_path)
    flood = np.zeros((3, 3), dtype=np.float32)
    flood[:, 0] = 1
    people = np.full((3, 3), 10, dtype=np.float32)
    city.raster("grid.hazards", **{"flood_river:in_zone": flood, "population": people})
    city.layers["osm.shelters"] = [city.point(0, 0)]  # in the flood zone, so it does not count
    result = evaluate_step(city, "any-city", 1, "shelters", prior={})
    assert result["status"] == "limited"
    outputs = result["outputs"]
    assert outputs["residents_in_flood_zone"] == 30
    assert outputs["residents_near_dry_shelter_today"] == 0
    assert outputs["residents_near_dry_shelter_after"] == 30
    assert outputs["shelters_flooded"] == 1 and outputs["new_sites"] == 1
    actions = [f["properties"]["action"] for f in result["scene"]["features"]["features"]]
    assert actions == ["shelter_candidate", "hazard_check"]


def test_heat_picks_hot_populated_cells_without_shade(tmp_path):
    city = CityChecks(tmp_path)
    hot = np.array([[10, 10, 10], [10, 40, 40], [10, 10, 10]], dtype=np.float32)
    trees = np.zeros((3, 3), dtype=np.float32)
    trees[1, 2] = 8  # already shaded
    people = np.full((3, 3), 5, dtype=np.float32)
    city.raster("grid.climate", hot_days=hot, tree_height=trees)
    city.raster("grid.hazards", population=people)
    result = evaluate_step(city, "any-city", 1, "heat", prior={})
    assert result["status"] == "limited"
    assert result["outputs"]["planting_sites"] == 1
    site = result["scene"]["features"]["features"][0]["properties"]
    assert site["action"] == "plant_trees" and site["hot_days"] == 40 and site["tree_height_m"] == 0


def test_new_evaluators_skip_without_their_data(tmp_path):
    city = CityChecks(tmp_path)
    for key in ("services", "shelters", "heat"):
        assert evaluate_step(city, "any-city", 1, key, prior={})["status"] == "skipped"
