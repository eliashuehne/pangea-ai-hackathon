"""Load a city's grids, feature layers, climate numbers, and proposal state for any revision."""

from __future__ import annotations

import csv
import json
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Connection

from ..calllog import LOG as CALLLOG_PATH, iter_calls
from ..db import blobs, projects, revision_numbers
from ..grid import read_grid
from ..history import query as history_query
from ..history.objects import Tree, get_tree
from ..paths import REPO_ROOT
from ..storage import LocalStorage, default_storage

# In-memory store for fixture-mode proposal branches (e.g. proposals/utopia in tests/local demo).
_FIXTURE_BRANCHES: dict[tuple[str, str], dict[str, Any]] = {}


def fixture_root() -> Path:
    import os

    return Path(os.environ.get("TWIN_FIXTURE_ROOT") or REPO_ROOT)


@dataclass
class GridAsset:
    key: str
    names: list[str]
    bands: dict[str, list[float]]
    meta: dict[str, Any]
    receipt_ids: list[str] = field(default_factory=list)


@dataclass
class FeatureLayer:
    key: str
    features: list[dict[str, Any]]
    receipt_ids: list[str] = field(default_factory=list)


@dataclass
class ProposalStateBlob:
    """Frozen cell-level occupancy and land-use state stored in a proposal commit."""

    res: list[float]
    built: list[float]
    green: list[float]
    biomass: list[float]
    use: list[str]
    cap_per_ha: float
    mean_move_m: float = 0.0
    max_move_m: float = 0.0
    moved_residents: float = 0.0
    unplaced_residents: float = 0.0
    new_floor_m2: float = 0.0
    solar_fields_mwp: float = 0.0
    solar_fields_gwh: float = 0.0
    shelters: list[tuple[float, float]] = field(default_factory=list)
    parks_10ha: list[list[int]] = field(default_factory=list)
    receipt_ids: list[str] = field(default_factory=list)

    def to_json(self) -> bytes:
        return json.dumps({
            "schema": 1,
            "res": [round(v, 4) for v in self.res],
            "built": [round(v, 4) for v in self.built],
            "green": [round(v, 5) for v in self.green],
            "biomass": [round(v, 4) for v in self.biomass],
            "use": self.use,
            "cap_per_ha": self.cap_per_ha,
            "mean_move_m": self.mean_move_m,
            "max_move_m": self.max_move_m,
            "moved_residents": self.moved_residents,
            "unplaced_residents": self.unplaced_residents,
            "new_floor_m2": self.new_floor_m2,
            "solar_fields_mwp": self.solar_fields_mwp,
            "solar_fields_gwh": self.solar_fields_gwh,
            "shelters": self.shelters,
            "parks_10ha": self.parks_10ha,
            "receipt_ids": self.receipt_ids,
        }, separators=(",", ":")).encode("utf-8")

    @classmethod
    def from_bytes(cls, raw: bytes) -> "ProposalStateBlob":
        d = json.loads(raw.decode("utf-8"))
        return cls(
            res=[float(x) for x in d["res"]],
            built=[float(x) for x in d["built"]],
            green=[float(x) for x in d["green"]],
            biomass=[float(x) for x in d["biomass"]],
            use=[str(x) for x in d["use"]],
            cap_per_ha=float(d["cap_per_ha"]),
            mean_move_m=float(d.get("mean_move_m", 0.0)),
            max_move_m=float(d.get("max_move_m", 0.0)),
            moved_residents=float(d.get("moved_residents", 0.0)),
            unplaced_residents=float(d.get("unplaced_residents", 0.0)),
            new_floor_m2=float(d.get("new_floor_m2", 0.0)),
            solar_fields_mwp=float(d.get("solar_fields_mwp", 0.0)),
            solar_fields_gwh=float(d.get("solar_fields_gwh", 0.0)),
            shelters=[tuple(map(float, pt)) for pt in d.get("shelters", [])],
            parks_10ha=[[int(c) for c in comp] for comp in d.get("parks_10ha", [])],
            receipt_ids=[str(r) for r in d.get("receipt_ids", [])],
        )


@dataclass
class CitySnapshot:
    project_id: str
    project_name: str
    ref: str
    commit_hash: str | None
    tree_hash: str | None
    grids: dict[str, GridAsset]
    layers: dict[str, FeatureLayer]
    numbers: dict[str, float]
    number_receipts: dict[str, list[str]]
    proposal_state: ProposalStateBlob | None = None
    receipt_ids: list[str] = field(default_factory=list)


def _load_grid_file(key: str, path: Path, receipt_ids: list[str]) -> GridAsset:
    names, bands, meta = read_grid(str(path))
    band_map = {name: band for name, band in zip(names, bands) if name and band is not None}
    return GridAsset(key=key, names=[n for n in names if n], bands=band_map, meta=meta,
                     receipt_ids=list(receipt_ids))


def _blob_bytes(connection: Connection, project_id: str, blob_hash: bytes, storage: LocalStorage) -> bytes | None:
    row = connection.execute(
        select(blobs.c.body, blobs.c.storage_key).where(
            blobs.c.project_id == project_id, blobs.c.hash == blob_hash
        )
    ).mappings().first()
    if row is None:
        return None
    if row["body"] is not None:
        return bytes(row["body"])
    if row["storage_key"]:
        p = storage.path(row["storage_key"])
        if p.is_file():
            return p.read_bytes()
    return None


def _blob_path_or_bytes(connection: Connection, project_id: str, blob_hash: bytes,
                        storage: LocalStorage) -> tuple[Path | None, bytes | None]:
    row = connection.execute(
        select(blobs.c.body, blobs.c.storage_key).where(
            blobs.c.project_id == project_id, blobs.c.hash == blob_hash
        )
    ).mappings().first()
    if row is None:
        return None, None
    if row["storage_key"]:
        p = storage.path(row["storage_key"])
        if p.is_file():
            return p, None
    if row["body"] is not None:
        return None, bytes(row["body"])
    return None, None


def _read_asset_tree(connection: Connection, project_id: str, key: str, asset_tree: Tree,
                     storage: LocalStorage) -> GridAsset | None:
    entry = asset_tree.entries.get("data")
    if entry is None:
        return None
    path, raw = _blob_path_or_bytes(connection, project_id, entry[1], storage)
    receipts = list(asset_tree.meta.get("receipt_ids") or [])
    if path is not None:
        return _load_grid_file(key, path, receipts)
    if raw is not None:
        with tempfile.NamedTemporaryFile(suffix=".tif") as tmp:
            tmp.write(raw)
            tmp.flush()
            return _load_grid_file(key, Path(tmp.name), receipts)
    return None


def load_from_postgis(connection: Connection, project_id: str, ref: str = "baseline",
                      storage: LocalStorage | None = None) -> CitySnapshot:
    storage = storage or default_storage()
    proj = connection.execute(
        select(projects.c.name, projects.c.current_revision).where(projects.c.id == project_id)
    ).mappings().first()
    if proj is None:
        raise LookupError(f"Unknown project {project_id}")

    commit_bytes = history_query.resolve(connection, project_id, ref)
    commit_info = history_query.commit_row(connection, project_id, commit_bytes)
    root = history_query.root_of(connection, project_id, commit_bytes)

    wanted_grids = ("grid.hazards", "grid.cover", "grid.flood", "grid.building_height")
    grids: dict[str, GridAsset] = {}
    for gkey in wanted_grids:
        entry = root.entries.get(f"{history_query.GRID_PREFIX}{gkey}")
        if entry is None:
            continue
        asset_tree = get_tree(connection, project_id, entry[1])
        if asset_tree is not None:
            asset = _read_asset_tree(connection, project_id, gkey, asset_tree, storage)
            if asset is not None:
                grids[gkey] = asset

    wanted_layers = (
        "osm.buildings", "osm.roads", "osm.railways", "osm.substations", "osm.power_lines",
        "osm.amenities", "osm.parks", "osm.trees", "proposal.interventions",
    )
    layers: dict[str, FeatureLayer] = {}
    for lkey in wanted_layers:
        entry = root.entries.get(f"{history_query.LAYER_PREFIX}{lkey}")
        if entry is None:
            continue
        layer_tree = get_tree(connection, project_id, entry[1])
        geojson = history_query.layer_geojson(connection, project_id, commit_bytes, lkey)
        if geojson is not None:
            layers[lkey] = FeatureLayer(
                key=lkey,
                features=geojson.get("features") or [],
                receipt_ids=list((layer_tree.meta if layer_tree else {}).get("receipt_ids") or []),
            )

    proposal_state: ProposalStateBlob | None = None
    state_entry = root.entries.get("blobs/proposal.state") or root.entries.get("proposal.state")
    if state_entry is not None and state_entry[0] == "blob":
        raw_state = _blob_bytes(connection, project_id, state_entry[1], storage)
        if raw_state is not None:
            proposal_state = ProposalStateBlob.from_bytes(raw_state)

    numbers: dict[str, float] = {}
    number_receipts: dict[str, list[str]] = {}
    rev_num = commit_info.get("revision") if commit_info else proj["current_revision"]
    if rev_num is None:
        rev_num = proj["current_revision"]
    if rev_num is not None:
        rows = connection.execute(
            select(revision_numbers.c.id, revision_numbers.c.entry).where(
                revision_numbers.c.project_id == project_id,
                revision_numbers.c.revision == rev_num,
            )
        ).mappings()
        for row in rows:
            entry = row["entry"] or {}
            val = entry.get("value")
            if isinstance(val, (int, float)):
                numbers[row["id"]] = float(val)
                src = entry.get("source") or {}
                rids = list(src.get("receipt_ids") or [])
                if entry.get("call_id") and entry["call_id"] not in rids:
                    rids.insert(0, entry["call_id"])
                number_receipts[row["id"]] = rids

    all_receipts = sorted({
        *(commit_info.get("receipt_ids") or [] if commit_info else []),
        *(r for g in grids.values() for r in g.receipt_ids),
        *(r for layer in layers.values() for r in layer.receipt_ids),
        *(proposal_state.receipt_ids if proposal_state else []),
    })
    return CitySnapshot(
        project_id=project_id,
        project_name=proj["name"],
        ref=ref,
        commit_hash=commit_bytes.hex(),
        tree_hash=root.hash.hex(),
        grids=grids,
        layers=layers,
        numbers=numbers,
        number_receipts=number_receipts,
        proposal_state=proposal_state,
        receipt_ids=all_receipts,
    )


def set_fixture_branch(project_id: str, branch: str, state: ProposalStateBlob,
                       interventions: list[dict[str, Any]] | None = None,
                       commit_hash: str | None = None) -> str:
    import hashlib

    raw = state.to_json()
    ch = commit_hash or hashlib.sha256(raw).hexdigest()
    _FIXTURE_BRANCHES[(project_id, branch)] = {
        "commit_hash": ch,
        "tree_hash": ch,
        "state": state,
        "interventions": interventions or [],
    }
    return ch


def list_fixture_branches(project_id: str) -> list[dict[str, str]]:
    out = [{"name": "baseline", "kind": "branch", "title": "Today (baseline)",
            "commit": f"fixture-{project_id}-baseline"}]
    if project_id == "valencia" and (fixture_root() / "plan/cells.csv").is_file():
        out.append({"name": "proposals/utopia", "kind": "branch",
                    "title": "Housing plan v0e", "commit": "fixture-valencia-plan-v0e"})
    by_name = {r["name"]: r for r in out}
    for (pid, branch), rec in sorted(_FIXTURE_BRANCHES.items()):
        if pid != project_id or branch == "baseline":
            continue
        if branch in by_name:
            by_name[branch]["commit"] = rec["commit_hash"]
        else:
            out.append({"name": branch, "kind": "branch", "title": branch, "commit": rec["commit_hash"]})
    return out


def _calllog_for_boundary(root: Path, boundary_ref: str | None) -> tuple[dict[str, tuple[Path, str]], dict[str, tuple[Path, str]]]:
    """Match export_grid and export_features in data/calllog.jsonl by boundary_ref."""
    grids: dict[str, tuple[Path, str]] = {}
    feats: dict[str, tuple[Path, str]] = {}
    log_path = root / "data/calllog.jsonl" if (root / "data/calllog.jsonl").is_file() else CALLLOG_PATH
    if not boundary_ref or not log_path.is_file():
        return grids, feats

    for entry in iter_calls(log_path):
        if entry.get("status") != "finished":
            continue
        files = entry.get("files") or []
        if not files:
            continue
        rel = files[0].get("path")
        if not rel or not (root / rel).is_file():
            continue
        args = entry.get("args") or {}
        area = args.get("area") or {}
        if area.get("shapes_ref") != boundary_ref:
            continue
        tool = entry.get("tool")
        cid = entry.get("call_id")
        if tool == "export_grid":
            layers = set(args.get("layers") or [])
            cell_m = args.get("cell_m")
            if "population" in layers and "flood_river" in layers:
                grids["grid.hazards"] = (root / rel, cid)
            elif "land_cover" in layers and "solar_pvout" in layers:
                grids["grid.cover"] = (root / rel, cid)
            elif "flood_coast" in layers and "flood_river" in layers and cell_m == 50:
                grids["grid.flood"] = (root / rel, cid)
            elif layers == {"building_height_100m"}:
                grids["grid.building_height"] = (root / rel, cid)
        elif tool == "export_features":
            kind = args.get("kind")
            if kind:
                feats[f"osm.{kind}"] = (root / rel, cid)
    return grids, feats


def _valencia_plan_state(root: Path, hazards: GridAsset, cover: GridAsset) -> ProposalStateBlob | None:
    cells_csv = root / "plan/cells.csv"
    if not cells_csv.is_file():
        return None
    n = hazards.meta["width"] * hazards.meta["height"]
    w = hazards.meta["width"]
    res = [0.0] * n
    built = list(hazards.bands.get("built_surface") or [0.0] * n)
    built = [0.0 if (v != v) else float(v) for v in built]
    green = [0.0] * n
    biomass = [0.0] * n
    use = ["other"] * n
    green_bands = [
        cover.bands["land_cover:" + g]
        for g in ("tree cover", "shrubland", "grassland", "cropland", "wetland", "mangroves", "moss and lichen")
        if "land_cover:" + g in cover.bands
    ]
    bio_band = cover.bands.get("biomass")
    for i in range(n):
        green[i] = sum(0.0 if b[i] != b[i] else float(b[i]) for b in green_bands)
        biomass[i] = 0.0 if (bio_band is None or bio_band[i] != bio_band[i]) else float(bio_band[i])

    moved = 0.0
    with open(cells_csv, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            i = int(r["y"]) * w + int(r["x"])
            res[i] = float(r["residents_plan"])
            moved += float(r.get("moved_in") or 0.0)
            if r.get("freed") == "1":
                green[i] = 1.0
                built[i] = 0.0
                use[i] = "floodable_park" if r.get("flood_river") == "1" else "park"
            elif res[i] > 0:
                use[i] = "residential"

    meta_path = root / "plan/plan_meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
    shelters: list[tuple[float, float]] = []
    sh_path = root / "systems/shelters.geojson"
    if sh_path.is_file():
        for feat in json.loads(sh_path.read_text(encoding="utf-8")).get("features") or []:
            g = feat.get("geometry") or {}
            if g.get("type") == "Point" and len(g.get("coordinates") or []) >= 2:
                shelters.append((float(g["coordinates"][0]), float(g["coordinates"][1])))
    return ProposalStateBlob(
        res=res,
        built=built,
        green=green,
        biomass=biomass,
        use=use,
        cap_per_ha=float(meta.get("density_cap_per_ha", 313.5)),
        moved_residents=moved,
        shelters=shelters,
        receipt_ids=["6b9539797ece4388", "28b471bd4bc88dc6", "9924905561477caa"],
    )


def load_from_fixture(root: Path | None, project_id: str, ref: str = "baseline") -> CitySnapshot:
    root = root or fixture_root()
    manifest = json.loads((root / "data/fixtures.json").read_text(encoding="utf-8"))
    entry = next((p for p in manifest["projects"] if p["project"]["id"] == project_id), None)
    if entry is None:
        raise LookupError(f"Unknown project {project_id}")

    proj = entry["project"]
    grid_paths, feat_paths = _calllog_for_boundary(root, proj.get("boundary_ref"))

    grids: dict[str, GridAsset] = {}
    for gkey, (path, cid) in grid_paths.items():
        grids[gkey] = _load_grid_file(gkey, path, [cid])

    layers: dict[str, FeatureLayer] = {}
    for lkey, (path, cid) in feat_paths.items():
        data = json.loads(path.read_text(encoding="utf-8"))
        layers[lkey] = FeatureLayer(key=lkey, features=data.get("features") or [], receipt_ids=[cid])

    if project_id == "valencia" and (root / "data/impact/services.geojson").is_file():
        svc = json.loads((root / "data/impact/services.geojson").read_text(encoding="utf-8"))
        feats = []
        for f in svc.get("features") or []:
            props = dict(f.get("properties") or {})
            kind = props.get("kind")
            if kind and "category" not in props:
                props["category"] = "hospital" if kind == "health" else kind
            feats.append({**f, "properties": props})
        layers["osm.amenities"] = FeatureLayer(key="osm.amenities", features=feats, receipt_ids=["src_osm_services"])

    numbers: dict[str, float] = {}
    number_receipts: dict[str, list[str]] = {}
    num_file = entry.get("numbers")
    if num_file and (root / num_file).is_file():
        reg = json.loads((root / num_file).read_text(encoding="utf-8"))
        for n in reg.get("numbers") or []:
            nid = n.get("id")
            val = n.get("value")
            if nid and nid.startswith(f"{project_id}.") and isinstance(val, (int, float)):
                numbers[nid] = float(val)
                src = n.get("source") or {}
                rids = list(src.get("receipt_ids") or [])
                if n.get("call_id") and n["call_id"] not in rids:
                    rids.insert(0, n["call_id"])
                number_receipts[nid] = rids

    proposal_state: ProposalStateBlob | None = None
    commit_hash: str | None = f"fixture-{project_id}-baseline"
    if (project_id, ref) in _FIXTURE_BRANCHES:
        rec = _FIXTURE_BRANCHES[(project_id, ref)]
        proposal_state = rec["state"]
        commit_hash = rec["commit_hash"]
        if rec.get("interventions"):
            layers["proposal.interventions"] = FeatureLayer(
                key="proposal.interventions",
                features=rec["interventions"],
                receipt_ids=proposal_state.receipt_ids,
            )
    elif ref in ("proposals/utopia", "plan") and project_id == "valencia":
        if "grid.hazards" in grids and "grid.cover" in grids:
            proposal_state = _valencia_plan_state(root, grids["grid.hazards"], grids["grid.cover"])
            commit_hash = "fixture-valencia-plan-v0e"

    all_receipts = sorted({
        *(r for g in grids.values() for r in g.receipt_ids),
        *(r for layer in layers.values() for r in layer.receipt_ids),
        *(proposal_state.receipt_ids if proposal_state else []),
    })
    return CitySnapshot(
        project_id=project_id,
        project_name=proj["name"],
        ref=ref,
        commit_hash=commit_hash,
        tree_hash=commit_hash,
        grids=grids,
        layers=layers,
        numbers=numbers,
        number_receipts=number_receipts,
        proposal_state=proposal_state,
        receipt_ids=all_receipts,
    )
