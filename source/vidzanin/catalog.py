"""Build a local search index from an existing Vidzanin inventory JSON."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import unicodedata
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parent
INDEX = ROOT / "data" / "catalog.sqlite"
LETTERS = dict(zip(
    "абвгдеёжзийклмнопрстуфхцчшщъыьэюяӧіјѣѳѵ",
    "a b v g d e e zh z i y k l m n o p r s t u f kh ts ch sh shch ' y ' e yu ya o i y e f i".split(),
))
LETTERS.update({"č": "ch", "š": "sh", "ž": "zh"})
SERIES_ALIASES = {
    ("pdf_kom", "Newspapers_kom", "kom_gord_pecora_1920-1938"):
        "Гӧрд Печӧра Gord Pechora Красная Печора",
}
GROUPS = (
    "books", "press", "history", "dictionaries", "audio", "manuscripts",
    "linguistics", "images", "video", "other",
)


def search_text(text):
    cleaned = unicodedata.normalize("NFC", text).casefold()
    cleaned = "".join(LETTERS.get(letter, letter) for letter in cleaned)
    cleaned = "".join(
        letter for letter in unicodedata.normalize("NFKD", cleaned)
        if not unicodedata.combining(letter)
    )
    cleaned = cleaned.translate(str.maketrans({"'": "", "’": "", "ʼ": "", "ʹ": ""}))
    cleaned = re.sub(r"(?<![kscz])h", "kh", cleaned)
    cleaned = re.sub(r"(?:[yj]o)", "e", cleaned)
    cleaned = cleaned.replace("ju", "yu").replace("ja", "ya")
    return " ".join(re.findall(r"[^\W_]+", cleaned))


def collection_for(section, folder, extension):
    if "newspapers" in folder or "magazines" in folder:
        return "press"
    if section == "pdf_hist":
        return "history"
    if section in {"pdf_dictionaries", "dictionaries", "dictionaries_archive"}:
        return "dictionaries"
    if section == "manuscripts":
        return "manuscripts"
    if extension in {"mp3", "wav", "ogg", "wma", "m4a", "flac", "aac"}:
        return "audio"
    if extension in {"mp4", "wmv", "avi", "webm", "mkv", "mov"}:
        return "video"
    if extension in {"jpg", "jpeg", "png", "gif", "bmp", "tif", "tiff", "webp"}:
        return "images"
    if section == "linguistics":
        return "linguistics"
    if section.startswith("pdf_") and extension in {"pdf", "djvu", "fb2", "epub"}:
        return "books"
    return "other"


SCHEMA = """
create table files (
    id text not null unique, title text not null, title_key text not null,
    verified_title text, credit text, year integer, cover text, featured integer,
    url text not null unique, path text not null, listing_url text not null,
    section text not null, collection text not null, format text not null,
    modified text not null, size_display text not null, byte_size integer not null,
    size_exact integer not null, search_name text not null, search_path text not null
);
create virtual table search using fts5(
    search_name, search_path, content='files', tokenize='trigram'
);
create table metadata (value text not null);
"""

INDEXES = """
create index by_collection on files(collection);
create index by_section on files(section);
create index by_format on files(format);
create index by_title on files(title_key);
create index by_modified on files(modified desc);
"""


def archive_url(url):
    parts = urlsplit(url)
    return parts.scheme in {"http", "https"} and parts.netloc == "vidzanin.komikyv.com"


def build(source, target=INDEX):
    inventory = json.loads(source.read_text(encoding="utf-8-sig"))
    featured = json.loads((ROOT / "featured.json").read_text(encoding="utf-8"))
    by_path = {
        unicodedata.normalize("NFC", entry["path"]): (i, entry)
        for i, entry in enumerate(featured, 1)
    }
    remaining = set(by_path)
    counts = Counter()
    sections = Counter()
    formats = Counter()
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(".building")
    if temp.exists():
        raise FileExistsError(f"Another build is running or left {temp}")
    temp.touch(exist_ok=False)
    try:
        with sqlite3.connect(temp) as db:
            db.executescript(SCHEMA)
            for record in inventory["files"]:
                url, path, listing = (record[key] for key in ("url", "path", "listing_url"))
                if not archive_url(url) or not archive_url(listing) or unquote(urlsplit(url).path) != path:
                    raise ValueError(f"Unexpected source URL: {url}")
                parts = path.strip("/").split("/")
                section = parts[0] if len(parts) > 1 else "/"
                folder = parts[1].casefold() if len(parts) > 2 else ""
                file_format = record["format"] or ""
                if file_format == "(none)":
                    file_format = ""
                group = collection_for(section, folder, file_format)
                key = unicodedata.normalize("NFC", path)
                position, selection = by_path.get(key, (0, {}))
                remaining.discard(key)
                filename = record["title"]
                title = selection.get("title")
                featured_position = position if selection.get("featured", True) and position else None
                cover = selection.get("cover")
                if cover and not (ROOT / "public" / "covers" / (cover + ".jpg")).is_file():
                    cover = None
                size = record["size_bytes"]
                stable_id = hashlib.sha256(url.encode()).hexdigest()[:20]
                db.execute(
                    "insert into files values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (stable_id, filename, unicodedata.normalize("NFC", title or filename).casefold(),
                     title, selection.get("credit"), selection.get("year"), cover, featured_position,
                     url, path, listing, section, group, file_format, record["modified"],
                     record["size_display"], size if size is not None else record["size_bytes_approx"],
                     int(size is not None),
                     search_text(" ".join((filename, title or "", selection.get("credit", ""),
                                           str(selection.get("year", "")), selection.get("aliases", "")))),
                     search_text("/".join(parts[:-1]) + " " + SERIES_ALIASES.get(tuple(parts[:3]), ""))),
                )
                counts[group] += 1
                sections[section] += 1
                formats[file_format] += 1
            summary = inventory["summary"]
            if remaining or sum(counts.values()) != summary["files"]:
                raise ValueError(f"Inventory count mismatch or missing selections: {remaining}")
            db.execute("insert into search(search) values ('rebuild')")
            db.executescript(INDEXES)
            metadata = {
                "count": summary["files"],
                "date": inventory["fetched_to_utc"][:10],
                "directories": summary["directories_discovered_including_root"],
                "listed": summary["directories_listed_including_root"],
                "failed": [{"url": x["url"], "status": x["http_status"]}
                           for x in inventory["failed_directories"]],
                "collections": [{"key": key, "count": counts[key]} for key in GROUPS if counts[key]],
                "sections": [{"key": key, "count": sections[key]} for key in sorted(sections)],
                "formats": [{"key": key, "count": formats[key]} for key in sorted(formats)],
            }
            db.execute("insert into metadata values (?)", (json.dumps(metadata, ensure_ascii=False),))
        db.close()
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    print(f"{sum(counts.values()):,} files · {target} · {target.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    args = parser.parse_args()
    build(args.inventory)
