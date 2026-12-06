#!/usr/bin/env python3
"""Write the camera of every score as position, look-at target and field of view.

scores.json holds the camera as a map view (longitude, latitude, zoom, pitch, bearing).
A renderer with a free camera (three.js, for example) needs a position and a target.
This script converts the keys and samples the path four times per second.

Usage:  python3 twin/motion/camera_export.py      (writes twin/motion/camera.json)

Frame of reference
  x east, y north, z up, in metres from ORIGIN (the home view of the twin).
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
SAMPLE_S = 0.25
M_PER_LAT = 110574.0
M_PER_LON = 111320.0 * math.cos(math.radians(ORIGIN[1]))
CHANNELS = ("longitude", "latitude", "zoom", "pitch", "bearing")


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
    e = curves.get(s.get("ease", "linear"), lambda x: x)(max(0.0, min(1.0, (t - s["from"]) / (s["to"] - s["from"]))))
    end = {**s["start"], **s.get("end", {})}
    return {ch: s["start"][ch] + (end[ch] - s["start"][ch]) * e for ch in CHANNELS}, i


def free_camera(view):
    """Map view -> position and target in metres from ORIGIN."""
    metres_per_px = 78271.51696 * math.cos(math.radians(view["latitude"])) / 2 ** view["zoom"]
    distance = ALTITUDE * PICTURE_HEIGHT_PX * metres_per_px
    tx = (view["longitude"] - ORIGIN[0]) * M_PER_LON
    ty = (view["latitude"] - ORIGIN[1]) * M_PER_LAT
    b = math.radians(view["bearing"])
    p = math.radians(view["pitch"])
    back = distance * math.sin(p)
    return {
        "position_m": [round(tx - back * math.sin(b), 1), round(ty - back * math.cos(b), 1), round(distance * math.cos(p), 1)],
        "target_m": [round(tx, 1), round(ty, 1), 0.0],
        "distance_m": round(distance, 1),
    }


def main():
    with open(os.path.join(HERE, "scores.json")) as f:
        data = json.load(f)
    curves = {name: bezier(*c) for name, c in data.get("curves", {}).items()}
    out = {
        "note": "Camera of the motion scores as position and look-at target. Written by camera_export.py from scores.json. x east, y north, z up, metres from origin.",
        "origin": {"longitude": ORIGIN[0], "latitude": ORIGIN[1]},
        "fov_vertical_deg": round(FOV_DEG, 2),
        "aspect": "16:9",
        "curves": data.get("curves", {}),
        "scores": {},
    }
    for sid, score in data["scores"].items():
        cam = score["camera"]
        entry = {"title": score["title"], "duration_s": score["duration_s"], "mode": cam["mode"]}
        if cam["mode"] == "shots":
            entry["shots"] = []
            for s in cam["shots"]:
                end = {**s["start"], **s.get("end", {})}
                entry["shots"].append({
                    "from_s": s["from"], "to_s": s["to"], "in": s.get("in", "cut"), "in_s": s.get("in_s", 0), "ease": s.get("ease", "linear"),
                    "start": free_camera(s["start"]), "end": free_camera(end),
                })
        else:
            entry["start_speed"] = cam.get("start_speed", 1)
            entry["end_speed"] = cam.get("end_speed", 1)
            entry["keys"] = [{"t": k["t"], **free_camera(k)} for k in cam["keys"]]
        samples = []
        steps = int(round(score["duration_s"] / SAMPLE_S))
        for n in range(steps + 1):
            t = n * SAMPLE_S
            if cam["mode"] == "shots":
                view, shot = shot_at(cam, min(t, score["duration_s"] - 1e-6), curves)
                samples.append({"t": t, "shot": shot, **free_camera(view)})
            else:
                samples.append({"t": t, **free_camera(spline_at(cam, t))})
        entry["samples"] = samples
        out["scores"][sid] = entry
    with open(os.path.join(HERE, "camera.json"), "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")
    for sid, entry in out["scores"].items():
        first, last = entry["samples"][0], entry["samples"][-1]
        speeds = []
        for a, b in zip(entry["samples"], entry["samples"][1:]):
            if a.get("shot") != b.get("shot"):
                continue
            speeds.append(math.dist(a["position_m"], b["position_m"]) / SAMPLE_S)
        print(f"{sid}: camera height {first['position_m'][2]:.0f} m -> {last['position_m'][2]:.0f} m, lowest {min(s['position_m'][2] for s in entry['samples']):.0f} m, speed {min(speeds):.0f} to {max(speeds):.0f} m/s")


if __name__ == "__main__":
    main()
