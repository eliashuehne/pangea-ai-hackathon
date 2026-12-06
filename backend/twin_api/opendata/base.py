"""The adapter interface of the open-data sources."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from .fetch import Fetcher, SourceReceipt


@dataclass
class Context:
    """What an adapter knows about the project it imports for."""

    project_id: str
    name: str
    bbox: list[float]  # west, south, east, north (EPSG:4326)
    boundary: dict[str, Any] | None  # GeoJSON geometry of the city boundary, if known
    fetcher: Fetcher
    workdir: Path  # scratch folder of this import job
    # Centre of the densest built-up area (lon, lat), from the PangeAI buildings export
    # (workflow.pipeline.built_focus); adapters that fetch detail for one area use it.
    focus: tuple[float, float] | None = None


@dataclass
class LayerOut:
    """A vector layer for revision_layers/features: one GeoJSON FeatureCollection file."""

    key: str  # e.g. "osm.trees"
    title: str
    receipt_ids: list[str]
    path: Path


@dataclass
class AssetOut:
    """A file for revision_assets (stored content-addressed by the pipeline)."""

    key: str  # e.g. "dem.copernicus30"
    kind: str  # grid, image, json
    title: str
    path: Path
    media_type: str
    receipt_ids: list[str]
    meta: dict[str, Any] = field(default_factory=dict)  # grids: width, height, extent, bands[]


@dataclass
class AdapterResult:
    layers: list[LayerOut] = field(default_factory=list)
    assets: list[AssetOut] = field(default_factory=list)
    numbers: list[dict[str, Any]] = field(default_factory=list)  # NumberEntry dicts
    receipts: list[SourceReceipt] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)  # reasons, shown on the job
    # City parts for the revision, e.g. {"ortho": ortho.json bytes, "ortho/far.jpg": JPEG bytes}.
    city_parts: dict[str, bytes] = field(default_factory=dict)


class Adapter(Protocol):
    """A free source that fills a gap in the PangeAI data.

    PangeAI is the preferred source (Elias, 2026-12-06): an adapter only fetches what
    the toolkit does not have. ``replaces`` names the PangeAI list_layers layers whose
    data the adapter stands in for; when list_layers reports any of them available,
    the pipeline skips the adapter. An adapter for data PangeAI never has leaves it empty.
    """

    key: str  # e.g. "osm"
    title: str
    replaces: tuple[str, ...]

    def run(self, ctx: Context) -> AdapterResult:
        """Fetch through ctx.fetcher and return what the revision gets. May raise FetchError."""
        ...


def source_number(project_id: str, number_id: str, value: Any, unit: str, text: str,
                  receipts: list[SourceReceipt], method: str) -> dict[str, Any]:
    """A NumberEntry for a number derived from open-data sources (not from PangeAI)."""
    first = receipts[0] if receipts else None
    return {
        "id": f"{project_id}.{number_id}",
        "value": value,
        "unit": unit,
        "text": text,
        "verified": True,
        "call_id": first.call_id if first else None,
        "data_version": None,
        "source": {
            "kind": "open_data",
            "provider": first.source if first else None,
            "license": first.license if first else None,
            "attribution": first.attribution if first else None,
            "receipt_ids": [r.call_id for r in receipts],
            "method": method,
        },
    }
