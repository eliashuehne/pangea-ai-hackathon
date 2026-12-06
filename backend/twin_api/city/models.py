"""Pydantic models of the city parts served at /api/v1/projects/{id}/city/{part}.

Examples: contracts/examples/city-*.json.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

CITY_PARTS = ("meta", "buildings", "roads", "trees", "grids")


class FrameOrigin(BaseModel):
    lon: float
    lat: float
    m_per_deg_lon: float
    m_per_deg_lat: float


class Frame(BaseModel):
    kind: Literal["local_equirectangular"]
    axes: str
    origin: FrameOrigin


class PartInfo(BaseModel):
    count: int
    receipt_ids: list[str]


class CityMeta(BaseModel):
    schema_: int = Field(alias="schema")
    project: str
    boundary_ref: str
    frame: Frame
    extent: list[float] = Field(min_length=4, max_length=4, description="x0, y0, x1, y1 in metres")
    parts: dict[str, PartInfo]


class CityBuildings(BaseModel):
    schema_: int = Field(alias="schema")
    receipt_ids: list[str]
    height_sources: dict[str, int]
    floor_height_m: float
    note: str
    count: int
    buildings: list[list[float]] = Field(description="[height_m, x0, y0, x1, y1, ...] per footprint")


class RoadClass(BaseModel):
    name: str
    width_m: float
    drivable: bool
    walkable: bool


class CityRoads(BaseModel):
    schema_: int = Field(alias="schema")
    receipt_ids: list[str]
    classes: list[RoadClass]
    note: str
    count: int
    roads: list[list[float]] = Field(description="[class_index, x0, y0, x1, y1, ...] per line")
    waterways: list[list[float]] = Field(description="[x0, y0, x1, y1, ...] per line")


class CityTrees(BaseModel):
    schema_: int = Field(alias="schema")
    receipt_ids: list[str]
    per_source: dict[str, int]
    note: str
    count: int
    trees: list[list[float]] = Field(description="[x, y, height_m] per tree")


class Grid(BaseModel):
    key: str
    width: int
    height: int
    extent: list[float] = Field(min_length=4, max_length=4)
    unit: str
    encoding: dict[str, Any]
    receipt_ids: list[str]
    note: str
    data: str = Field(description="base64, one byte per cell, rows north to south")


class CityGrids(BaseModel):
    schema_: int = Field(alias="schema")
    rows: str
    grids: list[Grid]


MODELS: dict[str, type[BaseModel]] = {
    "meta": CityMeta,
    "buildings": CityBuildings,
    "roads": CityRoads,
    "trees": CityTrees,
    "grids": CityGrids,
}
