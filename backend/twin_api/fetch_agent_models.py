#!/usr/bin/env python3
"""Download the pinned tevy.dev CC0 agent models into web/public/agents/.

One-off tool (Python 3 stdlib only). Downloads lod GLBs for the car and person
models the twin instances, verifies each file's sha256 and byte size against the
model metadata, and writes web/public/agents/manifest.json. Re-running is
idempotent: files whose sha256 already matches are kept.

Usage: uv run --project backend python -m twin_api.fetch_agent_models
(run from the repo root or backend/)
"""

import hashlib
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
OUT = ROOT / "web" / "public" / "agents"
BASE = "https://tevy.dev"

# (slug, version, lods). Slugs are the tevy.dev catalog names for the vehicles
# decided in issue #196.
MODELS = [
    ("hatchback", 1, [1, 2]),
    ("estate-car", 1, [1, 2]),
    ("suv", 1, [1, 2]),
    ("family-sedan", 1, [1, 2]),
    ("city-taxi", 1, [1, 2]),
    ("delivery-van", 1, [1, 2]),
    ("police-car", 1, [1, 2]),
    ("pickup-truck", 1, [1, 2]),
    ("city-bus", 1, [1, 2]),
    ("casual-walker", 1, [1, 2]),
    ("dog-walker", 1, [1, 2]),
    ("hiker", 1, [1, 2]),
    ("cyclist", 1, [1, 2]),
    ("road-worker", 1, [1, 2]),
]


def get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "fetch-agent-models/1.0"})
    with urllib.request.urlopen(req, timeout=120) as res:
        return res.read()


def main() -> int:
    manifest = {"license": "CC0-1.0", "source": "https://tevy.dev", "models": []}
    total = 0
    for slug, version, lods in MODELS:
        meta_url = f"{BASE}/models/{slug}.json"
        meta = json.loads(get(meta_url))
        if meta.get("version") != version:
            print(f"{slug}: metadata version {meta.get('version')} != pinned {version}", file=sys.stderr)
            return 1
        files = {f["lod"]: f for f in meta.get("files", [])}
        entry = {
            "slug": slug,
            "title": meta.get("title", slug),
            "version": version,
            "source": f"{BASE}/models/{slug}",
            "license": "CC0-1.0",
            "dimensions": meta.get("dimensions"),
            "parts": meta.get("parts", []),
            "animations": meta.get("animations", []),
            "lods": [],
        }
        for lod in lods:
            spec = files.get(lod)
            if spec is None:
                print(f"{slug}: no lod{lod} in metadata", file=sys.stderr)
                return 1
            dest = OUT / slug / f"v{version}" / f"lod{lod}.glb"
            data = None
            if dest.exists():
                data = dest.read_bytes()
                if hashlib.sha256(data).hexdigest() != spec["sha256"]:
                    data = None
            if data is None:
                url = f"{BASE}/models/{slug}/v{version}/lod{lod}.glb"
                print(f"download {url}")
                data = get(url)
            sha = hashlib.sha256(data).hexdigest()
            if sha != spec["sha256"] or len(data) != spec["bytes"]:
                print(f"{slug} lod{lod}: checksum/size mismatch", file=sys.stderr)
                return 1
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            total += len(data)
            entry["lods"].append(
                {"lod": lod, "triangles": spec["triangles"], "bytes": spec["bytes"], "sha256": spec["sha256"]}
            )
        manifest["models"].append(entry)
        print(f"{slug}: ok ({sum(f['bytes'] for f in entry['lods']) / 1e6:.2f} MB)")
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"total {total / 1e6:.2f} MB in {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
