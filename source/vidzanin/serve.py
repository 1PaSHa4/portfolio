"""Serve the local Vidzanin interface and query its read-only catalog."""
import argparse
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import re
import sqlite3
import threading
from urllib.parse import parse_qs, urlsplit
import webbrowser

from catalog import INDEX, ROOT, search_text
import previews

PUBLIC = ROOT / "public"
PAGE_SIZE = 24
STATIC_FILES = {"/": "index.html", "/style.css": "style.css", "/app.js": "app.js",
                "/strings.js": "strings.js", "/icons.svg": "icons.svg"}
ORDERS = {
    "title": "files.title_key, files.rowid",
    "recent": "files.modified desc, files.rowid",
    "default": """case when files.featured is not null then 0
                       when files.collection in ('books','press','history','dictionaries') then 1
                       else 2 end, files.featured, files.rowid""",
}


def connection():
    db = sqlite3.connect(INDEX.as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def items(db, query):
    conditions, params = [], []
    ordering = ORDERS.get(query.get("sort"), ORDERS["default"])
    tables = "files"
    words = list(dict.fromkeys(search_text(query.get("q", "")[:160]).split()))
    if words and query.get("sort", "default") == "default":
        ordering = """case when files.search_name like ? then 0 else 1 end,
                      case when files.featured is null then 1 else 0 end, files.rowid"""
    long_words = [word for word in words if len(word) >= 3]
    if long_words:
        tables = "search cross join files on files.rowid = search.rowid"
        conditions.append("search match ?")
        params.append(" AND ".join('"' + word + '"' for word in long_words))
    for word in words:
        if len(word) < 3:
            conditions.append("(files.search_name like ? or files.search_path like ?)")
            params.extend((f"%{word}%", f"%{word}%"))
    columns = {"collection": "collection", "section": "section", "format": "format"}
    for key, column in columns.items():
        if query.get(key):
            conditions.append(f"files.{column} = ?")
            value = query[key]
            params.append("" if key == "format" and value == "(none)" else value)
    clause = f"from {tables}"
    if conditions:
        clause += " where " + " and ".join(conditions)
    total = db.execute(f"select count(*) {clause}", params).fetchone()[0]
    try:
        page = int(query.get("page", 1))
    except ValueError:
        page = 1
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(pages, max(1, page))
    order_params = [f"%{' '.join(words)}%"] if "like ?" in ordering else []
    rows = db.execute(
        f"""select files.id, files.title, files.verified_title, files.credit, files.year,
                   files.cover, files.collection, files.section, files.format, files.size_display,
                   files.url, files.modified {clause}
            order by {ordering} limit ? offset ?""",
        [*params, *order_params, PAGE_SIZE, (page - 1) * PAGE_SIZE],
    )
    return {"results": [previews.with_cached_preview(row) for row in rows],
            "total": total, "page": page, "pages": pages}


class Handler(BaseHTTPRequestHandler):
    def reply(self, body, content_type, status=200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        try:
            self.wfile.write(body)
        except ConnectionError:
            pass

    def json(self, data, status=200):
        self.reply(json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8", status)

    def local_host(self):
        port = self.server.server_port
        return self.headers.get("Host") in {f"127.0.0.1:{port}", f"localhost:{port}"}

    def do_GET(self):
        if not self.local_host():
            self.send_error(403)
            return
        parsed = urlsplit(self.path)
        path = parsed.path
        if path.startswith("/api/"):
            self.api(path, parsed.query)
            return
        if (match := re.fullmatch(r"/previews/(" + previews.CACHE_NAME + ")", path)):
            file = previews.CACHE / match[1]
            if file.is_file():
                self.reply(file.read_bytes(), "image/jpeg")
            else:
                self.send_error(404)
            return
        relative = STATIC_FILES.get(path)
        if re.fullmatch(r"/covers/[a-z]+\.jpg", path):
            relative = path[1:]
        if relative and (file := PUBLIC / relative).is_file():
            content_type = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
            if file.suffix in {".html", ".js", ".css"}:
                content_type += "; charset=utf-8"
            self.reply(file.read_bytes(), content_type)
        else:
            self.send_error(404)

    def do_POST(self):
        if not self.local_host() or self.headers.get("Origin") != f"http://{self.headers.get('Host')}":
            self.send_error(403)
            return
        if not (match := re.fullmatch(r"/api/preview/([a-f0-9]{20})", self.path)):
            self.send_error(404)
            return
        with closing(connection()) as db:
            row = db.execute("select id, url, format, cover, modified from files where id = ?",
                             (match[1],)).fetchone()
        if row is None:
            self.json({"preview": None}, 404)
            return
        url, status = previews.generate(row)
        self.json({"preview": url}, status)

    def api(self, path, raw_query):
        with closing(connection()) as db:
            if path == "/api/info":
                info = json.loads(db.execute("select value from metadata").fetchone()[0])
                info["auto_preview"] = previews.enabled()
                info["featured"] = [dict(row) for row in db.execute(
                    "select * from files where featured is not null order by featured")]
                self.json(info)
            elif path == "/api/items":
                query = {key: values[-1] for key, values in parse_qs(raw_query).items()}
                self.json(items(db, query))
            elif re.fullmatch(r"/api/item/[a-f0-9]{20}", path):
                row = db.execute("select * from files where id = ?", (path.split("/")[-1],)).fetchone()
                self.json(previews.with_cached_preview(row) if row else {"error": "Entry not found"},
                          200 if row else 404)
            else:
                self.json({"error": "Unknown API path"}, 404)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="open the site in the default browser")
    args = parser.parse_args()
    if not INDEX.is_file():
        parser.exit(1, "Missing data/catalog.sqlite. Run catalog.py with the archive inventory JSON.\n")
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"Vidzanin: {url}\nStop with Ctrl+C.", flush=True)
        if args.open:
            threading.Timer(0.1, webbrowser.open, args=(url,)).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
