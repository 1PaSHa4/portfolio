import json
import time
import hashlib
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urlencode
from urllib.robotparser import RobotFileParser

API = "https://wiki.komikyv.org/api.php"
UA = "KomiLibraryInventory/1.0"
OUT = Path("stage2")
RAW = OUT / "raw"
RAW.mkdir(parents=True, exist_ok=True)

robots = RobotFileParser()
robots.set_url("https://wiki.komikyv.org/robots.txt")
robots.read()
delay = max(1, robots.crawl_delay(UA) or robots.crawl_delay("*") or 0)

def save(path, data):
    temp = path.with_suffix(".part")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                    encoding="utf-8")
    temp.replace(path)

def request(params):
    url = API + "?" + urlencode({
        "action": "query",
        "format": "json",
        "formatversion": 2,
        "maxlag": 5,
        **params
    })

    cache = RAW / (hashlib.sha256(url.encode()).hexdigest() + ".json")

    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))

    if not robots.can_fetch(UA, url):
        raise RuntimeError("Blocked by robots.txt")

    for attempt in range(5):
        try:
            time.sleep(delay)
            req = Request(url, headers={"User-Agent": UA})

            with urlopen(req, timeout=120) as response:
                raw = response.read()

            data = json.loads(raw)

            if "error" in data:
                raise RuntimeError(data["error"])

            if "warnings" in data:
                print("API warning:", data["warnings"], flush=True)

            temp = cache.with_suffix(".part")
            temp.write_bytes(raw)
            temp.replace(cache)
            return data

        except Exception as e:
            print("Retry:", e, flush=True)
            if attempt == 4:
                raise
            time.sleep(15 * (attempt + 1))

pages = json.loads(Path("pages.json").read_text(encoding="utf-8"))
index = {p["pageid"]: p for p in pages}
ids = sorted(index)

FIELDS = [
    "revisions", "categories", "links",
    "extlinks", "images", "templates"
]

def merge(target, source):
    for key, value in source.items():
        if key in FIELDS and isinstance(value, list):
            items = target.setdefault(key, [])
            seen = {json.dumps(x, sort_keys=True) for x in items}
            for item in value:
                marker = json.dumps(item, sort_keys=True)
                if marker not in seen:
                    items.append(item)
                    seen.add(marker)
        else:
            target[key] = value

records = {}

for offset in range(0, len(ids), 50):
    batch = ids[offset:offset + 50]
    continuation = {}

    while True:
        data = request({
            "pageids": "|".join(map(str, batch)),
            "prop": "|".join(FIELDS),
            "rvprop": "ids|timestamp|sha1|content|contentmodel",
            "cllimit": "max",
            "pllimit": "max",
            "ellimit": "max",
            "imlimit": "max",
            "tllimit": "max",
            **continuation
        })

        for page in data.get("query", {}).get("pages", []):
            pid = page.get("pageid")
            if pid in index:
                record = records.setdefault(pid, dict(index[pid]))
                merge(record, page)

        continuation = data.get("continue")
        if not continuation:
            break

    print(f"Pages: {min(offset + 50, len(ids))}/{len(ids)}",
          flush=True)

def source_text(record):
    revisions = record.get("revisions", [])
    if not revisions:
        return None
    rev = revisions[0]
    return rev.get("content", rev.get("*"))

ordered = [records[pid] for pid in sorted(records)]

save(OUT / "pages_full.json", ordered)

with (OUT / "pages_full.jsonl").open("w", encoding="utf-8") as f:
    for record in ordered:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")

stats = {
    "expected_pages": len(ids),
    "received_pages": len(records),
    "missing_page_ids": sorted(set(ids) - set(records)),
    "pages_with_source_text": sum(
        isinstance(source_text(r), str) for r in ordered
    ),
    "pages_without_source_text": [
        r["pageid"] for r in ordered
        if not isinstance(source_text(r), str)
    ],
    "pages_with_multiple_revisions": [
        r["pageid"] for r in ordered
        if len(r.get("revisions", [])) > 1
    ],
    "source_characters": sum(
        len(source_text(r) or "") for r in ordered
    ),
    "internal_links": sum(len(r.get("links", [])) for r in ordered),
    "external_links": sum(len(r.get("extlinks", [])) for r in ordered),
    "category_assignments": sum(
        len(r.get("categories", [])) for r in ordered
    ),
    "image_references": sum(len(r.get("images", [])) for r in ordered),
    "template_references": sum(
        len(r.get("templates", [])) for r in ordered
    ),
    "api_responses": len(list(RAW.glob("*.json")))
}

save(OUT / "statistics.json", stats)
print(json.dumps(stats, indent=2))
print("DONE")
