"""One file server for both pages: the deck.gl twin with the repo files it reads, and the built
three.js app with its API responses as files. No backend, no database, one address.

usage: python3 serve_both.py <checkout with twin/ and data/> <built app with api/ files> <port>
Then open http://127.0.0.1:<port>/twin/?world=w3&look=day&under=<url-encoded /projects/valencia/twin?look=model&follow=1&ui=0&tilt=0>
"""
import http.server
import pathlib
import sys
import urllib.parse

REPO = pathlib.Path(sys.argv[1]).resolve()
APP = pathlib.Path(sys.argv[2]).resolve()
PORT = int(sys.argv[3])


class Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        ".js": "text/javascript",
        ".geojson": "application/geo+json",
        ".jsonl": "application/x-ndjson",
        ".tif": "image/tiff",
    }

    def translate_path(self, path):
        p = urllib.parse.unquote(path.split("?")[0].split("#")[0])
        if p.startswith("/api/") or p.startswith("/assets/"):
            f = APP / p.lstrip("/")
            if f.is_dir() and (f / "index.json").exists():
                return str(f / "index.json")
            return str(f)
        if p in ("/", "/index.html", "/new") or p.startswith("/projects"):
            return str(APP / "index.html")  # routes of the single-page app
        return str(REPO / p.lstrip("/"))

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, fmt, *args):
        if args and str(args[1]).startswith(("4", "5")):
            sys.stderr.write("%s\n" % (fmt % args))


if __name__ == "__main__":
    with http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Handler) as httpd:
        print(f"Both twins: http://127.0.0.1:{PORT}/twin/ and http://127.0.0.1:{PORT}/projects/valencia/twin")
        httpd.serve_forever()
