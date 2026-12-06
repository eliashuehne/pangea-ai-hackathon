#!/usr/bin/env python3
"""Record a list of takes frame-exact (rec/steprec-film.mjs), one after the other, each with a contact sheet.

usage: python3 rec/batch.py <takes.json> <out dir>
takes.json: {"base": "http://localhost:5194", "view": {"twin-view:2:valencia": {"trafficDensity": "off"}},
             "takes": [{"id": "f1", "path": "/projects/valencia?shot=film&ui=0&look=model&time=night",
                        "seconds": 9.5, "start": "<js, optional>", "view": {...optional, merged}}]}
A take waits for the flight's start event unless "start" is given ("" starts once the page is ready).
Progress goes to <out dir>/batch.log, one JSON line per take.
"""
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
FLIGHT = 'window.twin && window.twin.shared.tour && window.twin.shared.tour.log.some((e) => e.type === "start")'


def sheet(mp4, out_jpg, seconds):
    step = max(0.25, seconds / 16)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", mp4, "-vf",
                    f"fps=1/{step},scale=480:-1,tile=4x4:padding=4:color=white", "-frames:v", "1", out_jpg], check=False)


def main():
    cfg = json.load(open(sys.argv[1]))
    out = sys.argv[2]
    os.makedirs(out, exist_ok=True)
    log = open(os.path.join(out, "batch.log"), "a")
    for t in cfg["takes"]:
        view = dict(cfg.get("view", {}))
        view.update(t.get("view", {}))
        env = dict(os.environ, TWIN_VIEW=json.dumps(view))
        mp4 = os.path.join(out, t["id"] + ".mp4")
        t0 = time.time()
        r = subprocess.run(["node", os.path.join(HERE, "steprec-film.mjs"), cfg["base"] + t["path"], mp4,
                            str(t["seconds"]), "1920x1080", t.get("start", FLIGHT)] + ([os.path.join(HERE, t["script"])] if t.get("script") else []), env=env, capture_output=True, text=True)
        ok = r.returncode == 0 and os.path.exists(mp4)
        if ok:
            sheet(mp4, os.path.join(out, t["id"] + "_sheet.jpg"), t["seconds"])
            shutil.rmtree(os.path.join(out, t["id"] + "_frames"), ignore_errors=True)
        rec = {"id": t["id"], "ok": ok, "wall_s": round(time.time() - t0), "url": t["path"],
               "tail": (r.stdout + r.stderr).strip().splitlines()[-1:]}
        log.write(json.dumps(rec) + "\n")
        log.flush()
        print(json.dumps(rec), flush=True)


if __name__ == "__main__":
    main()
