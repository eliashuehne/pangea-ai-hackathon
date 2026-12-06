#!/usr/bin/env python3
"""Cut the film's long shot (twin ?shot=film, web/src/twin/tour/README.md) from its takes into one clip.

Each take is one light of the same camera, recorded with `&from=<s>`. A take file starts with the page's
lead (the first frame held, default 1 s) and then plays the scene from `from`. This script maps every take
to scene time, cuts the stretch it is used for, and joins the stretches with dissolves where the README
places them, frame-exact at 60 fps.

usage: python3 cut_long_shot.py <takes.json> <out.mp4>

takes.json:
{ "fps": 60, "dissolve_s": 0.8,
  "takes": [
    {"file": "t1.mp4", "from": 0,    "use": [0, 7.0]},
    {"file": "t2.mp4", "from": 7,    "use": [7.0, 12.2], "hold_first_s": 0.8, "still_after_from_s": 0.6},
    {"file": "t3.mp4", "from": 11.4, "use": [11.4, 36.2]},
    {"file": "t4.mp4", "from": 35.4, "use": [35.4, 41.2]},
    {"file": "t5.mp4", "from": 40.4, "use": [40.4, 45.0]} ] }

- `use` is the stretch in scene seconds. The next take's stretch starts `dissolve_s` before this one ends;
  the dissolve runs over that overlap, so both pictures show the same scene second.
- `hold_first_s`: the take's first scene frame is held this long before it plays (take 2: the camera stands
  from 6 to 7.6 s). The dissolve into a take starts at its first scene second minus its hold and lasts
  `dissolve_s` (per take or global); the stretch before it must end where the dissolve ends.
- `lead_s`: seconds of lead at the head of the file. Without it the script measures it: the length of the
  still run at the head of the file, minus `still_after_from_s` (a camera that stands right after `from`).
"""
import json
import re
import subprocess
import sys


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "format=duration", "-of", "csv=p=0", path], capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


def still_head(path):
    """Seconds of unchanging picture at the head of the file (0 if the first frames already move)."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-t", "6", "-i", path, "-vf", "freezedetect=n=0.0005:d=0.2",
                        "-map", "0:v", "-f", "null", "-"], capture_output=True, text=True)
    starts = [float(x) for x in re.findall(r"freeze_start: ([\d.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"freeze_end: ([\d.]+)", r.stderr)]
    if not starts or starts[0] > 0.05:
        return 0.0
    return ends[0] if ends else 6.0


def main():
    cfg = json.load(open(sys.argv[1]))
    out = sys.argv[2]
    fps = cfg.get("fps", 60)
    d = cfg.get("dissolve_s", 0.8)
    takes = cfg["takes"]
    inputs, chains, report = [], [], []
    for i, t in enumerate(takes):
        lead = t.get("lead_s")
        measured = still_head(t["file"])
        if lead is None:
            # The lead holds the first scene frame, so the still run ends one frame after the lead does.
            lead = max(0.0, measured - 1.0 / fps - t.get("still_after_from_s", 0.0))
        a, b = t["use"]
        ss = lead + (a - t["from"])
        to = lead + (b - t["from"])
        length = probe(t["file"])
        if to > length + 1e-3:
            sys.exit(f"take {i + 1} ({t['file']}): needs {to:.2f} s, the file has {length:.2f} s")
        inputs += ["-i", t["file"]]
        # A take whose file starts a little after `from` (lead_s < 0) has no frame for the first scene
        # instants of its stretch; its first frame is held for them.
        pre = max(0.0, -ss)
        f = (f"[{i}:v]trim=start={max(0.0, ss):.4f}:end={to:.4f},setpts=PTS-STARTPTS,fps={fps},"
             f"scale=1920:1080:flags=lanczos,setsar=1,format=yuv420p")
        hold = t.get("hold_first_s", 0) + pre
        if hold:
            f += f",tpad=start_duration={hold:.4f}:start_mode=clone"
        chains.append(f + f"[s{i}]")
        report.append({"take": i + 1, "file": t["file"], "lead_s": round(lead, 3), "still_head_s": round(measured, 3),
                       "file_in": round(ss, 3), "file_out": round(to, 3), "scene": [a, b], "hold_s": hold})
    # Dissolves. Output time equals scene time. A stretch with a held first frame starts `hold` seconds
    # before its first scene second, and the dissolve runs over that hold; any other stretch starts at its
    # first scene second, which lies `d` seconds before the end of the stretch before it.
    last = "s0"
    for i in range(1, len(takes)):
        hold = takes[i].get("hold_first_s", 0)
        dur = takes[i].get("dissolve_s", d)
        offset = takes[i]["use"][0] - hold
        end_before = takes[i - 1]["use"][1]
        if abs(offset + dur - end_before) > 1e-6:
            sys.exit(f"take {i}: its stretch must end at {offset + dur:.3f} s (dissolve into take {i + 1}), not {end_before}")
        chains.append(f"[{last}][s{i}]xfade=transition=fade:duration={dur}:offset={offset:.4f}[x{i}]")
        last = f"x{i}"
    graph = ";".join(chains)
    cmd = ["ffmpeg", "-loglevel", "error", "-y", *inputs, "-filter_complex", graph, "-map", f"[{last}]",
           "-c:v", "libx264", "-crf", "16", "-preset", "medium", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", out]
    subprocess.run(cmd, check=True)
    print(json.dumps({"out": out, "duration_s": round(probe(out), 3), "takes": report}, indent=1))


if __name__ == "__main__":
    main()
