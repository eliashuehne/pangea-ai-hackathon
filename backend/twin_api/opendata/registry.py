"""The open-data adapters of a project import, and the rule that PangeAI goes first."""

from __future__ import annotations

from .base import Adapter
from .catastro import CatastroAdapter
from .openmeteo import AirQualityAdapter, OpenMeteoAdapter
from .osm import OsmAdapter
from .osm_catalog import OsmCatalogAdapter
from .pnoa import PnoaOrthoAdapter

ADAPTERS: list[Adapter] = [OsmAdapter(), OsmCatalogAdapter(), OpenMeteoAdapter(), AirQualityAdapter(), CatastroAdapter(),
                           PnoaOrthoAdapter()]


def select(adapters: list[Adapter], pangeai_available: set[str]) -> tuple[list[Adapter], list[str]]:
    """Adapters to run, and a note for each one skipped because PangeAI list_layers
    reports a layer it would replace as available."""
    run: list[Adapter] = []
    notes: list[str] = []
    for adapter in adapters:
        covered = [layer for layer in adapter.replaces if layer in pangeai_available]
        if covered:
            notes.append(f"{adapter.title}: PangeAI has {', '.join(covered)}")
        else:
            run.append(adapter)
    return run, notes
