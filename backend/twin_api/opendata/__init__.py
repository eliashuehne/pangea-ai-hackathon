"""Free open-data sources of a project import, next to the PangeAI toolkit.

Each source is an ``Adapter`` that fetches data for a project's boundary from a free
API (OpenStreetMap through Overpass, Copernicus DEM, Open-Meteo, Sentinel-2
cloudless imagery) and returns layers, grid files and numbers for the revision.

Every HTTP request goes through a ``Fetcher``, which records a source receipt, the
equivalent of a PangeAI call-log entry: the request (URL, method, parameters or
body), the response's SHA-256 and size, the licence and attribution of the source,
and the time. Receipts are appended to ``<root>/data/sourcelog.jsonl`` and the
response bodies kept in ``<root>/data/sources/``. A receipt's ``call_id`` starts
with ``src_`` so it never collides with a PangeAI call id, and numbers derived from
a source list it in ``source.receipt_ids`` like any other receipt (Elias decided on
2026-12-06 that numbers from free APIs may be shown, marked as non-PangeAI).

``OPENDATA_MODE`` picks ``live``, ``replay`` or ``auto`` (the default: live with
replay of an identical logged request first). Replay answers from the repo's
``data/sourcelog.jsonl``, so tests and the cloud container run without network.

Standard library only.
"""

from __future__ import annotations

from .fetch import Fetcher, FetchError, SourceReceipt, open_fetcher
from .base import Adapter, AdapterResult, Context, LayerOut, AssetOut

__all__ = [
    "Adapter",
    "AdapterResult",
    "AssetOut",
    "Context",
    "FetchError",
    "Fetcher",
    "LayerOut",
    "SourceReceipt",
    "open_fetcher",
]
