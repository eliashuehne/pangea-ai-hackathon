#!/usr/bin/env python3
"""Server for the layer-language study (design session "hazards and plan").

Serves the repo like twin/serve.py and adds three routes that only the study page uses:

  POST /__shot?name=<file.png>      writes the request body (a PNG) into the shot folder
  GET  /__pnoa?bbox=<minx,miny,maxx,maxy>&size=<px>
                                     one PNOA orthophoto tile in EPSG:3857 from the IGN WMS, cached on disk
  GET  /__log?msg=<text>             prints a progress line
  POST /__e1?name=<file>             writes the request body (png, json, geojson) into twin/e1/
                                     (the twin posts there when opened with ?look=day&e1export=1)

Usage:  python3 twin/study/layers/serve.py <port> <shot folder> <cache folder>

PNOA: orthophotos of the Instituto Geografico Nacional, CC BY 4.0. Every picture that uses them
carries the line "Obra derivada de PNOA 2024 CC-BY 4.0 scne.es". Standard library only.
"""
import functools
import hashlib
import http.server
import os
import re
import sys
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8822
SHOTS = sys.argv[2] if len(sys.argv) > 2 else os.path.join(ROOT, "twin", "study", "layers", "shots")
CACHE = sys.argv[3] if len(sys.argv) > 3 else os.path.join(ROOT, "twin", "study", "layers", ".cache")
WMS = "https://www.ign.es/wms-inspire/pnoa-ma"
SAFE_NAME = re.compile(r"^[A-Za-z0-9._-]+\.png$")
E1_NAME = re.compile(r"^[A-Za-z0-9._-]+\.(png|json|geojson)$")
E1_DATA = os.path.join(ROOT, "twin", "e1")  # layers/e1/export.js posts the geometry of the look E1 here


def pnoa(bbox, size):
    """One orthophoto tile as JPEG bytes. bbox is minx,miny,maxx,maxy in EPSG:3857."""
    os.makedirs(CACHE, exist_ok=True)
    key = hashlib.sha1(f"{bbox}|{size}".encode()).hexdigest()
    path = os.path.join(CACHE, key + ".jpg")
    if os.path.exists(path):
        with open(path, "rb") as fh:
            return fh.read()
    query = urllib.parse.urlencode({
        "SERVICE": "WMS", "VERSION": "1.3.0", "REQUEST": "GetMap", "LAYERS": "OI.OrthoimageCoverage",
        "STYLES": "", "CRS": "EPSG:3857", "BBOX": bbox, "WIDTH": size, "HEIGHT": size, "FORMAT": "image/jpeg",
    })
    last = None
    for _ in range(3):
        try:
            req = urllib.request.Request(f"{WMS}?{query}", headers={"User-Agent": "twin-design-study/1.0"})
            with urllib.request.urlopen(req, timeout=40) as res:
                body = res.read()
                if not res.headers.get("Content-Type", "").startswith("image/"):
                    raise RuntimeError(body[:200].decode("utf-8", "replace"))
            with open(path + ".part", "wb") as fh:
                fh.write(body)
            os.replace(path + ".part", path)
            return body
        except Exception as err:  # the service answers 502 now and then: try again
            last = err
    raise RuntimeError(f"PNOA request failed: {last}")


class Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        ".js": "text/javascript",
        ".geojson": "application/geo+json",
        ".jsonl": "application/x-ndjson",
        ".tif": "image/tiff",
    }

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, fmt, *args):
        if args and str(args[1]).startswith(("4", "5")):
            sys.stderr.write("%s\n" % (fmt % args))

    def _answer(self, code, body=b"", ctype="text/plain"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(url.query)
        if url.path == "/__pnoa":
            try:
                bbox = q["bbox"][0]
                if not re.match(r"^-?[\d.]+(,-?[\d.]+){3}$", bbox):
                    raise ValueError("bbox")
                size = max(64, min(2048, int(q.get("size", ["512"])[0])))
                body = pnoa(bbox, size)
                # the service answers a plain white tile where it has no photo (open sea): send nothing instead
                if len(body) < 6000:
                    self._answer(204)
                else:
                    self._answer(200, body, "image/jpeg")
            except Exception as err:
                sys.stderr.write(f"pnoa: {err}\n")
                self._answer(502, str(err).encode())
            return
        if url.path == "/__log":
            print(q.get("msg", [""])[0], flush=True)
            self._answer(200, b"ok")
            return
        super().do_GET()

    def do_POST(self):
        url = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(url.query)
        name = q.get("name", [""])[0]
        if url.path == "/__e1" and E1_NAME.match(name):
            folder = E1_DATA
        elif url.path == "/__shot" and SAFE_NAME.match(name):
            folder = SHOTS
        else:
            self._answer(400, b"bad request")
            return
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, name), "wb") as fh:
            fh.write(body)
        print(f"shot {name} {len(body)} bytes", flush=True)
        self._answer(200, b"ok")


if __name__ == "__main__":
    handler = functools.partial(Handler, directory=ROOT)
    with http.server.ThreadingHTTPServer(("127.0.0.1", PORT), handler) as httpd:
        print(f"Study: http://localhost:{PORT}/twin/study/layers/   shots -> {SHOTS}", flush=True)
        httpd.serve_forever()
