#!/usr/bin/env python3
"""Write every score as plain playback data: camera and layer state at fixed times.

scores.json holds the camera as a map view (longitude, latitude, zoom, pitch, bearing) and
the layers as tracks with curves. A renderer with a free camera (three.js, MapLibre with a
free camera, deck.gl) can play playback.json without the code of the study: it holds, four
times per second, the camera position and the look-at target, and the value of every layer
track. The sections of the camera (shots, or the stretches between keys) are listed with
their duration and curve.

Usage:  python3 twin/motion/playback_export.py      (writes twin/motion/playback.json)

Frame of reference
  Geographic: [longitude, latitude, height in metres above the ground plane].
  Local: x east, y north, z up, in metres from ORIGIN (the home view of the twin).
  The conversion assumes the picture of the study: 16:9, 720 CSS pixels high, and the
  default perspective of a deck.gl map view (camera 1.5 picture heights from the target).
  With the vertical field of view below, the same picture results at any resolution.
"""
import json
import math
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ORIGIN = (-0.3745, 39.468)  # longitude, latitude
PICTURE_HEIGHT_PX = 720
ALTITUDE = 1.5  # deck.gl map view: distance camera to target in picture heights
FOV_DEG = math.degrees(2 * math.atan(0.5 / ALTITUDE))
FOCAL_MM = 12 / math.tan(math.radians(FOV_DEG) / 2)  # full frame, 24 mm picture height
SAMPLE_S = 0.25
M_PER_LAT = 110574.0
M_PER_LON = 111320.0 * math.cos(math.radians(ORIGIN[1]))
CHANNELS = ("longitude", "latitude", "zoom", "pitch", "bearing")
TRACKS = {"water": 0, "water_alpha": 1, "affected": 0, "origins": 0, "vacate": 0, "green": 0, "moves": 0, "moves_lines": 0, "receive": 0, "network": 0}


def clamp01(v):
    return max(0.0, min(1.0, v))


def bezier(x1, y1, x2, y2):
    def f(x):
        if x <= 0:
            return 0.0
        if x >= 1:
            return 1.0
        lo, hi, t = 0.0, 1.0, x
        for _ in range(30):
            e = ((1 - 3 * x2 + 3 * x1) * t + (3 * x2 - 6 * x1)) * t * t + 3 * x1 * t - x
            if abs(e) < 1e-7:
                break
            if e > 0:
                hi = t
            else:
                lo = t
            t = (lo + hi) / 2
        return ((1 - 3 * y2 + 3 * y1) * t + (3 * y2 - 6 * y1)) * t * t + 3 * y1 * t

    return f


def track_at(keys, t, default, curves):
    if not keys:
        return default
    if t <= keys[0]["t"]:
        return keys[0]["v"]
    for a, b in zip(keys, keys[1:]):
        if t <= b["t"]:
            u = (t - a["t"]) / max(1e-6, b["t"] - a["t"])
            return a["v"] + (b["v"] - a["v"]) * curves.get(b.get("ease", "linear"), clamp01)(u)
    return keys[-1]["v"]


def spline_at(cam, t):
    keys = cam["keys"]
    n = len(keys)
    tt = max(keys[0]["t"], min(keys[-1]["t"], t))
    i = 0
    while i < n - 2 and tt > keys[i + 1]["t"]:
        i += 1
    k0, k1 = keys[i], keys[i + 1]
    h = k1["t"] - k0["t"]
    u = (tt - k0["t"]) / h
    out = {}
    for ch in CHANNELS:
        def slope(j):
            if j == 0:
                return (keys[1][ch] - keys[0][ch]) / (keys[1]["t"] - keys[0]["t"]) * cam.get("start_speed", 1)
            if j == n - 1:
                return (keys[-1][ch] - keys[-2][ch]) / (keys[-1]["t"] - keys[-2]["t"]) * cam.get("end_speed", 1)
            return (keys[j + 1][ch] - keys[j - 1][ch]) / (keys[j + 1]["t"] - keys[j - 1]["t"])

        u2, u3 = u * u, u * u * u
        out[ch] = (2 * u3 - 3 * u2 + 1) * k0[ch] + (u3 - 2 * u2 + u) * slope(i) * h + (-2 * u3 + 3 * u2) * k1[ch] + (u3 - u2) * slope(i + 1) * h
    return out


def shot_at(cam, t, curves):
    shots = cam["shots"]
    i = 0
    while i < len(shots) - 1 and t >= shots[i]["to"]:
        i += 1
    s = shots[i]
    if s.get("keys"):  # a shot that is a path of its own
        return spline_at(s, min(t, s["to"])), i
    e = curves.get(s.get("ease", "linear"), clamp01)(clamp01((t - s["from"]) / (s["to"] - s["from"])))
    end = {**s["start"], **s.get("end", {})}
    return {ch: s["start"][ch] + (end[ch] - s["start"][ch]) * e for ch in CHANNELS}, i


def free_camera(view, lens_mm=None):
    """Map view -> camera position and look-at target, geographic and in metres from ORIGIN.

    With lens_mm the camera stands further back (or closer) so that the target keeps its size in the
    picture, as a lens of that focal length on full frame would need. A map view cannot show this.
    """
    metres_per_px = 78271.51696 * math.cos(math.radians(view["latitude"])) / 2 ** view["zoom"]
    distance = ALTITUDE * PICTURE_HEIGHT_PX * metres_per_px * ((lens_mm / FOCAL_MM) if lens_mm else 1)
    tx = (view["longitude"] - ORIGIN[0]) * M_PER_LON
    ty = (view["latitude"] - ORIGIN[1]) * M_PER_LAT
    b = math.radians(view["bearing"])
    p = math.radians(view["pitch"])
    back = distance * math.sin(p)
    px, py, pz = tx - back * math.sin(b), ty - back * math.cos(b), distance * math.cos(p)
    return {
        "position": [round(ORIGIN[0] + px / M_PER_LON, 6), round(ORIGIN[1] + py / M_PER_LAT, 6), round(pz, 1)],
        "target": [round(view["longitude"], 6), round(view["latitude"], 6), 0.0],
        "position_m": [round(px, 1), round(py, 1), round(pz, 1)],
        "target_m": [round(tx, 1), round(ty, 1), 0.0],
        "distance_m": round(distance, 1),
    }


def caption_at(score, t, curves):
    for c in score.get("captions", []):
        if t < c["from"] or t > c["to"]:
            continue
        share = 1.0
        if c.get("count", "none") != "none" and c.get("follow"):
            share = clamp01(track_at(score["tracks"].get(c["follow"]), t, 0, curves))
            if c["count"] == "steps":
                n = c.get("steps", 10)
                share = math.floor(share * n + 1e-9) / n
        out = {"scene": c["scene"], "number_share": round(share, 4)}
        if "step" in c:
            out["step"] = c["step"]
        return out
    return None


def main():
    with open(os.path.join(HERE, "scores.json")) as f:
        data = json.load(f)
    curves = {name: bezier(*c) for name, c in data.get("curves", {}).items()}
    out = {
        "note": "Playback data of the motion scores, written by playback_export.py from scores.json. position and target are [longitude, latitude, height in metres]; position_m and target_m are x east, y north, z up in metres from origin. runs are the stretches of the camera without a cut, each with its own samples including both ends; a run may name a lens (lens_mm, fov_vertical_deg), then its positions are those of that lens. samples hold, on a fixed grid, the camera of a map view and the value of every layer track from 0 to 1 (meaning: twin/motion/README.md). caption names the scene of twin/tour/tour.json whose text is shown and the share of its first number.",
        "origin": {"longitude": ORIGIN[0], "latitude": ORIGIN[1]},
        "fov_vertical_deg": round(FOV_DEG, 2),
        "focal_length_mm_full_frame": round(FOCAL_MM, 1),
        "aspect": "16:9",
        "sample_s": SAMPLE_S,
        "curves": data.get("curves", {}),
        "scores": {},
    }
    for sid, score in data["scores"].items():
        cam = score["camera"]
        entry = {"title": score["title"], "duration_s": score["duration_s"], "mode": cam["mode"], "wave": score.get("wave"), "moves_style": score.get("moves_style"), "flows": score.get("flows")}
        if cam["mode"] == "shots":
            entry["sections"] = []
            for s in cam["shots"]:
                if s.get("keys"):
                    entry["sections"].append({"from_s": s["from"], "to_s": s["to"], "duration_s": round(s["to"] - s["from"], 3), "curve": "spline", "in": s.get("in", "cut"), "in_s": s.get("in_s", 0), "start": free_camera(s["keys"][0]), "end": free_camera(s["keys"][-1])})
                    continue
                end = {**s["start"], **s.get("end", {})}
                entry["sections"].append({
                    "from_s": s["from"], "to_s": s["to"], "duration_s": round(s["to"] - s["from"], 3),
                    "curve": s.get("ease", "linear"), "in": s.get("in", "cut"), "in_s": s.get("in_s", 0),
                    "start": free_camera(s["start"]), "end": free_camera(end),
                })
        else:
            entry["interpolation"] = "Hermite spline through the keys; the tangent at a key is the slope between its neighbours; start_speed and end_speed scale the tangent at the first and the last key"
            entry["start_speed"] = cam.get("start_speed", 1)
            entry["end_speed"] = cam.get("end_speed", 1)
            keys = cam["keys"]
            entry["sections"] = [
                {"from_s": a["t"], "to_s": b["t"], "duration_s": round(b["t"] - a["t"], 3), "curve": "spline", "start": free_camera(a), "end": free_camera(b)}
                for a, b in zip(keys, keys[1:])
            ]
        # runs: the stretches in which the camera moves without a cut. Each run carries its own samples,
        # including both ends exactly, so a player never interpolates across a cut.
        runs = []
        if cam["mode"] == "shots":
            for i, s in enumerate(cam["shots"]):
                lens = s.get("lens_mm")
                times = [s["from"]] + [n * SAMPLE_S for n in range(int(s["from"] / SAMPLE_S) + 1, int(math.ceil(s["to"] / SAMPLE_S))) if s["from"] < n * SAMPLE_S < s["to"]] + [s["to"]]
                end = {**s["start"], **s.get("end", {})} if not s.get("keys") else None
                rows = []
                for t in times:
                    if s.get("keys"):
                        view = spline_at(s, t)
                    else:
                        e = curves.get(s.get("ease", "linear"), clamp01)(clamp01((t - s["from"]) / (s["to"] - s["from"])))
                        view = {ch: s["start"][ch] + (end[ch] - s["start"][ch]) * e for ch in CHANNELS}
                    c = free_camera(view, lens)
                    rows.append({"t": round(t, 4), "position": c["position"], "target": c["target"]})
                run = {"from_s": s["from"], "to_s": s["to"], "in": s.get("in", "cut"), "in_s": s.get("in_s", 0), "samples": rows}
                if lens:
                    run["lens_mm"] = lens
                    run["fov_vertical_deg"] = round(math.degrees(2 * math.atan(12 / lens)), 2)
                if s.get("focus"):
                    run["focus"] = s["focus"]
                runs.append(run)
        else:
            n_steps = int(round(score["duration_s"] / SAMPLE_S))
            rows = []
            for n in range(n_steps + 1):
                t = min(n * SAMPLE_S, score["duration_s"])
                c = free_camera(spline_at(cam, t))
                rows.append({"t": round(t, 4), "position": c["position"], "target": c["target"]})
            runs.append({"from_s": 0, "to_s": score["duration_s"], "in": "cut", "in_s": 0, "samples": rows})
        entry["runs"] = runs
        samples = []
        steps = int(round(score["duration_s"] / SAMPLE_S))
        for n in range(steps + 1):
            t = n * SAMPLE_S
            if cam["mode"] == "shots":
                view, shot = shot_at(cam, min(t, score["duration_s"] - 1e-6), curves)
                row = {"t": t, "section": shot, **free_camera(view)}
            else:
                row = {"t": t, **free_camera(spline_at(cam, t))}
            row["layers"] = {name: round(clamp01(track_at(score["tracks"].get(name), t, default, curves)), 4) for name, default in TRACKS.items()}
            row["caption"] = caption_at(score, t, curves)
            samples.append(row)
        entry["samples"] = samples
        out["scores"][sid] = entry
    with open(os.path.join(HERE, "playback.json"), "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")
    for sid, entry in out["scores"].items():
        heights = [s["position"][2] for s in entry["samples"]]
        print(f"{sid}: {len(entry['samples'])} samples, {len(entry['sections'])} sections, camera height {heights[0]:.0f} m -> {heights[-1]:.0f} m, lowest {min(heights):.0f} m")


if __name__ == "__main__":
    main()
