"""Analyze stage of a project import: numbers and derived layers for any city.

``analyze(inp, workdir)`` runs every analysis module on the files of one revision
(PangeAI export_grid GeoTIFFs keyed by import step, PangeAI export_features layers,
open-data layers, check_city numbers). Each module is independent: a missing input or
a failure lands in ``skipped`` with the reason and the other modules still run.

Number ids follow ``<project>.analysis.<module>.<metric>``; every number carries the
receipt ids of all its inputs (PangeAI call ids and open-data src_ ids) in
``source.receipt_ids`` and the first one as ``call_id``. Standard library only.

Modules: exposure, buildings, services, green, heat.
"""

from __future__ import annotations

import logging
from pathlib import Path

from . import buildings, exposure, green, heat, services
from .common import Context, Missing
from .inputs import AnalyzeInput, AnalyzeResult, Input

__all__ = ["AnalyzeInput", "AnalyzeResult", "Input", "analyze", "MODULES"]

log = logging.getLogger(__name__)

MODULES = {
    "exposure": exposure.run,
    "buildings": buildings.run,
    "services": services.run,
    "green": green.run,
    "heat": heat.run,
}


def analyze(inp: AnalyzeInput, workdir: Path) -> AnalyzeResult:
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    ctx = Context(inp, workdir)
    result = AnalyzeResult()
    for name, run in MODULES.items():
        try:
            out = run(ctx)
        except Missing as exc:
            result.skipped.append(f"{name}: {exc}")
            continue
        except Exception as exc:  # noqa: BLE001 - one failed analysis must not stop the others
            log.exception("analysis %s failed", name)
            result.skipped.append(f"{name}: failed: {type(exc).__name__}: {exc}")
            continue
        result.numbers += out.numbers
        result.layers += out.layers
        result.skipped += out.skipped
    return result
