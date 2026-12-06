#!/usr/bin/env python3
"""Serve the repo so the twin can read data/ and plan/ next to twin/.

Usage:  python3 twin/serve.py [port]
Then open http://localhost:8000/twin/ (or the port you gave).

Standard library only. The server sends no-store headers so that edits show
up on reload. Any static host works as well, for example GitHub Pages.
"""
import functools
import http.server
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8000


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


if __name__ == "__main__":
    handler = functools.partial(Handler, directory=ROOT)
    with http.server.ThreadingHTTPServer(("127.0.0.1", PORT), handler) as httpd:
        print(f"Twin: http://localhost:{PORT}/twin/   (serving {ROOT})")
        httpd.serve_forever()
