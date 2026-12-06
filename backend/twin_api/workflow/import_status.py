"""Public progress reported by a new-city import job."""

import json
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

Coordinate = tuple[float, float]
DatasetStatus = Literal["planned", "candidate", "unavailable", "downloading", "downloaded", "imported", "skipped"]


class CatalogueLink(BaseModel):
    title: str
    url: str


class Dataset(BaseModel):
    id: str
    category: str
    title: str
    status: DatasetStatus
    source: str | None = None
    url: str | None = None
    receipt_ids: list[str] = Field(default_factory=list)


class ImportProgress(BaseModel):
    phase: Literal["discovery", "download", "ingest", "complete"]
    completed: int = 0
    total: int = 0
    datasets: list[Dataset] = Field(default_factory=list)
    catalogues: list[CatalogueLink] = Field(default_factory=list)
    preview_lines: dict[str, list[list[Coordinate]]] = Field(default_factory=dict)


def read_line_preview(path: Path) -> list[list[Coordinate]]:
    """Read a small prefix of a large FeatureCollection for the setup map."""
    with path.open(encoding="utf-8", errors="ignore") as source:
        sample = source.read(256 * 1024)
    start = re.search(r'"features"\s*:\s*\[', sample)
    if start is None:
        return []
    decoder = json.JSONDecoder()
    lines = []
    pos = start.end()
    while len(lines) < 120 and pos < len(sample):
        while pos < len(sample) and (sample[pos].isspace() or sample[pos] == ","):
            pos += 1
        try:
            feature, pos = decoder.raw_decode(sample, pos)
        except ValueError:
            break
        geometry = (feature.get("geometry") or {}) if isinstance(feature, dict) else {}
        if not isinstance(geometry, dict):
            continue
        coordinates = geometry.get("coordinates")
        if not isinstance(coordinates, list):
            continue
        groups = [coordinates] if geometry.get("type") == "LineString" else (
            coordinates if geometry.get("type") == "MultiLineString" else [])
        for sequence in groups[:8]:
            if not isinstance(sequence, list) or len(sequence) < 2:
                continue
            stride = max(1, (len(sequence) + 10) // 11)
            points = []
            for point in sequence[:-1:stride] + sequence[-1:]:
                if (isinstance(point, list) and len(point) >= 2
                        and all(type(value) in (int, float) for value in point[:2])
                        and -180 <= point[0] <= 180 and -90 <= point[1] <= 90):
                    points.append((round(point[0], 5), round(point[1], 5)))
            if len(points) >= 2:
                lines.append(points)
    return lines[:120]
