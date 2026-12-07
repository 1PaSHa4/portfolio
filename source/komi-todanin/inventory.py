import json
import time
import hashlib
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urlencode
from urllib.robotparser import RobotFileParser

API = "https://wiki.komikyv.org/api.php"
UA = "KomiLibraryInventory/1.0"
RAW = Path("raw")
RAW.mkdir(exist_ok=True)

robots = RobotFileParser()
robots.set_url("https://wiki.komikyv.org/robots.txt")
robots.read()
delay = max(1, robots.crawl_delay(UA) or robots.crawl_delay("*") or 0)

def save(name, data):
    Path(name).write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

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
            with urlopen(req, timeout=90) as response:
                raw = response.read()
            data = json.loads(raw)
            if "error" in data:
                raise RuntimeError(data["error"])
            cache.write_bytes(raw)
            return data
        except Exception as e:
            print("Retry:", e, flush=True)
            if attempt == 4:
                raise
            time.sleep(10 * (attempt + 1))

def collect(params, key, label):
    items = []
    continuation = {}
    while True:
        data = request({**params, **continuation})
        items.extend(data.get("query", {}).get(key, []))
        print(label, len(items), flush=True)
        continuation = data.get("continue")
        if not continuation:
            return items

site = request({
    "meta": "siteinfo",
    "siprop": "general|namespaces|statistics|rightsinfo"
})
save("siteinfo.json", site)

pages = []
namespaces = site["query"]["namespaces"]

for ns in [0, 4, 6, 10, 12, 14, 828]:
    if str(ns) not in namespaces:
        continue
    pages.extend(collect({
        "generator": "allpages",
        "gapnamespace": ns,
        "gaplimit": 100,
        "prop": "info",
        "inprop": "url"
    }, "pages", f"Namespace {ns}:"))

save("pages.json", pages)

files = collect({
    "list": "allimages",
    "ailimit": 100,
    "aiprop": "timestamp|url|size|sha1|mime"
}, "allimages", "Files:")

save("files.json", files)

categories = collect({
    "list": "allcategories",
    "aclimit": 100,
    "acprop": "size"
}, "allcategories", "Categories:")

save("categories.json", categories)

stats = {
    "pages": len(pages),
    "unique_page_ids": len({p["pageid"] for p in pages}),
    "main_namespace": sum(p["ns"] == 0 for p in pages),
    "redirects": sum(bool(p.get("redirect")) for p in pages),
    "files": len(files),
    "unique_file_names": len({f["name"] for f in files}),
    "file_bytes": sum(f.get("size", 0) for f in files),
    "categories": len(categories),
    "api_responses": len(list(RAW.glob("*.json")))
}

save("statistics.json", stats)
print(json.dumps(stats, indent=2))
print("DONE")
