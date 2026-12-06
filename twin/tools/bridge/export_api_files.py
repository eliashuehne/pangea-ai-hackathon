"""Write every API response the twin page reads to files, so a plain file server can answer them.
usage: python3 export_static.py <api base> <out dir> <project>"""
import json, pathlib, sys, urllib.request
api, out, project = sys.argv[1], pathlib.Path(sys.argv[2]), sys.argv[3]
P = f"/api/v1/projects/{project}"
def get(path):
    with urllib.request.urlopen(api + path, timeout=60) as r:
        return r.read()
total = 0
for path in [f"{P}/city/meta", f"{P}/city/buildings", f"{P}/city/roads", f"{P}/city/trees", f"{P}/city/grids",
             f"{P}/numbers?verified_only=true", f"{P}/layers/plan.districts", f"{P}/layers/plan.freed_land"]:
    data = get(path)
    target = out / path.split("?")[0].lstrip("/")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    total += len(data)
    print(f"{len(data):>10} {path}")
ortho = get(f"{P}/city/ortho")
d = out / f"{P}/city/ortho".lstrip("/")
d.mkdir(parents=True, exist_ok=True)
(d / "index.json").write_bytes(ortho)
for img in json.loads(ortho)["images"]:
    data = get(f"{P}/city/ortho/{img['file']}")
    (d / img["file"]).write_bytes(data)
    total += len(data)
    print(f"{len(data):>10} {P}/city/ortho/{img['file']}")
print("total bytes", total)
