"""Serve the design comparison alongside the existing local catalogue routes."""
import argparse
from http.server import ThreadingHTTPServer
from pathlib import Path
import sys
import threading
from urllib.parse import urlsplit
import webbrowser

EXPERIMENTS = Path(__file__).resolve().parent
sys.path.insert(0, str(EXPERIMENTS.parent))

from serve import Handler, INDEX

FILES = {
    "/experiments/": ("show.html", "text/html"),
    "/experiments/compare/": ("index.html", "text/html"),
    "/experiments/style.css": ("style.css", "text/css"),
    "/experiments/app.js": ("app.js", "text/javascript"),
    "/experiments/show.css": ("show.css", "text/css"),
    "/experiments/research.md": ("research.md", "text/plain"),
    "/experiments/directions/base.css": ("directions/base.css", "text/css"),
    "/experiments/directions/catalog.js": ("directions/catalog.js", "text/javascript"),
}

DIRECTIONS = ("press", "light-table", "inventory", "letterforms", "folders")
for direction in DIRECTIONS:
    directory = f"directions/{direction}/"
    route = f"/experiments/{directory}"
    FILES[route] = (directory + "index.html", "text/html")
    FILES[route + "style.css"] = (directory + "style.css", "text/css")
    FILES[route + "view.js"] = (directory + "view.js", "text/javascript")
    for screen in ("home", "search"):
        for device in ("desktop", "mobile"):
            shot = f"screenshots/{direction}-{screen}-{device}.jpg"
            FILES[f"/experiments/{shot}"] = (shot, "image/jpeg")


class ComparisonHandler(Handler):
    def do_GET(self):
        path = urlsplit(self.path).path
        redirect = path + "/" if path + "/" in FILES else None
        if path not in FILES and not redirect:
            super().do_GET()
            return
        if not self.local_host():
            self.send_error(403)
            return
        if redirect:
            self.send_response(302)
            query = urlsplit(self.path).query
            self.send_header("Location", redirect + ("?" + query if query else ""))
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        name, content_type = FILES[path]
        file = EXPERIMENTS / name
        if not file.is_file():
            self.send_error(404)
            return
        if content_type.startswith("text/"):
            content_type += "; charset=utf-8"
        self.reply(file.read_bytes(), content_type)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8767)
    parser.add_argument("--open", action="store_true", help="open the comparison in the default browser")
    args = parser.parse_args()
    if not INDEX.is_file():
        parser.exit(1, "Missing data/catalog.sqlite. Run catalog.py with the archive inventory JSON.\n")
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), ComparisonHandler)
    except OSError as error:
        parser.exit(1, f"Could not start the comparison server: {error}. Try another --port.\n")
    with server:
        url = f"http://127.0.0.1:{server.server_port}/experiments/"
        print(f"Vidzanin experiments: {url}\nStop with Ctrl+C.", flush=True)
        if args.open:
            threading.Timer(0.1, webbrowser.open, args=(url,)).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
