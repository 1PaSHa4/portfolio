"""Inventory the public FU-Lab catalog. Requires Python 3.10+ and lxml."""

import argparse
from collections import Counter, defaultdict
import csv
from datetime import date, datetime, timezone
import gzip
import hashlib
from html import escape
from http.client import HTTPException
import json
from pathlib import Path
import re
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, quote, unquote, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.robotparser import RobotFileParser

from lxml import etree, html


BASE = "https://komikyv.org"
RIGHTS_URL = BASE + "/kpv/helps"
USER_AGENT = "KomiLibraryInventory/1.0"
SEARCH = "/kpv/allsearchhud"
NONFICTION = "/kpv/searchnehud"
CATALOG = "/kpv/library"
TRANSLATED = CATALOG + "?" + urlencode({"field_perevodl_tid": "Да"})
HISTORICAL_INDEX = "/kpv/library?field_tema_tid_selective=22116"
CACHE_RE = re.compile(r"^[a-f0-9]{32}\.json$")
NODE_RE = re.compile(r"/(?:[^/]+/)?node/(\d+)/?$")
TERM_RE = re.compile(r"/(?:[^/]+/)?taxonomy/term/(\d+)/?$")
ATTACHMENT_RE = re.compile(r"\.(pdf|djvu|epub|fb2|txt|docx?|odt|rtf|zip|mp3|ogg|html?)(?:$|[?#])", re.I)
HISTORY_WIKI = "https://wiki.komikyv.org/index.php/Коми_(зыряналӧн)_небӧг_1918–1938"
HISTORY_KOI = "https://wiki.komikyv.org/index.php/Коми_(пермяккезлӧн)_небӧг_1921–1937"
HISTORY_EARLY = "https://wiki.komikyv.org/index.php/Коми_гижӧд_1920ʼ_воясӧдз"
PARALLEL_LANGUAGES = {"rus": "ru", "german": "de", "english": "en", "french": "fr"}


def normalized_url(url, base=BASE, *, sort_query=True):
    parts = urlsplit(urljoin(base, url))
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        return None
    path = quote(unquote(parts.path), safe="/:@!$&'()*+,;=-._~")
    query = parse_qsl(parts.query, keep_blank_values=True)
    if ("rezhim", "parralel") in query:
        sort_query = False
    return urlunsplit((parts.scheme, parts.netloc.lower(), path,
                       urlencode(sorted(query) if sort_query else query), ""))


def row_id(url, pattern):
    match = pattern.fullmatch(urlsplit(url or "").path)
    return int(match[1]) if match else None


def with_params(route, **params):
    parsed = urlsplit(route)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query.update(params)
    return urlunsplit(parsed._replace(query=urlencode(query)))


def as_text(node):
    if node is None:
        return ""
    return " ".join(" ".join(node.itertext()).split())


def dump_json(path, data):
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def parse_html(body):
    return html.fromstring(body, parser=html.HTMLParser(encoding="utf-8"))


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class SiteRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parts = urlsplit(newurl)
        if parts.scheme != "https" or parts.netloc != "komikyv.org":
            raise RuntimeError(f"Unexpected redirect from {req.full_url} to {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Cache:
    def __init__(self, directory, timeout):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.timeout = timeout
        self.next_request = 0.0
        self.rules = None
        self.delay = 10

    def paths(self, url):
        key = hashlib.sha256(url.encode()).hexdigest()[:32]
        return self.directory / (key + ".json"), self.directory / (key + ".body.gz")

    def write(self, url, body, metadata):
        url = normalized_url(url)
        meta_path, body_path = self.paths(url)
        metadata = {
            **metadata, "requested_url": url, "decoded_bytes": len(body),
            "sha256": hashlib.sha256(body).hexdigest(), "body_file": body_path.name,
        }
        tmp = body_path.with_suffix(".part")
        tmp.write_bytes(gzip.compress(body, compresslevel=6, mtime=0))
        tmp.replace(body_path)
        dump_json(meta_path, metadata)
        return metadata, body

    def read(self, url):
        meta_path, body_path = self.paths(normalized_url(url))
        if not meta_path.is_file() or not body_path.is_file():
            return None
        metadata = json.loads(meta_path.read_text(encoding="utf-8"))
        return metadata, gzip.decompress(body_path.read_bytes())

    def entries(self):
        for path in sorted(self.directory.glob("*.json")):
            if CACHE_RE.fullmatch(path.name):
                metadata = json.loads(path.read_text(encoding="utf-8"))
                yield self.read(metadata["requested_url"])

    def request(self, url):
        time.sleep(max(0.0, self.next_request - time.monotonic()))
        self.next_request = time.monotonic() + self.delay
        print("GET", url, file=sys.stderr, flush=True)
        request = Request(url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"})
        try:
            response = build_opener(SiteRedirect()).open(request, timeout=self.timeout)
        except HTTPError as error:
            response = error
        except (URLError, TimeoutError, OSError, HTTPException) as error:
            self.log_failure(url, str(error))
            raise
        try:
            with response:
                body = response.read()
                if response.headers.get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
                metadata = {
                    "status": response.status, "wire_url": url, "final_url": response.url,
                    "fetched_at_utc": utc_now(), "headers": dict(response.headers.items()),
                }
        except (TimeoutError, OSError, HTTPException) as error:
            self.log_failure(url, str(error))
            raise
        if metadata["status"] in {408, 425, 429} or metadata["status"] >= 500:
            self.log_failure(url, "HTTP " + str(metadata["status"]))
            retry_after = metadata["headers"].get("Retry-After", "")
            if retry_after.isdigit():
                self.next_request = max(self.next_request, time.monotonic() + int(retry_after))
            raise RuntimeError(f"{url}: HTTP {metadata['status']}")
        return self.write(url, body, metadata)

    def log_failure(self, url, error):
        with (self.directory / "failures.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"url": url, "error": error, "at_utc": utc_now()},
                                    ensure_ascii=False) + "\n")

    def get(self, route, refresh=False):
        url = normalized_url(route)
        if urlsplit(url).netloc != "komikyv.org" or urlsplit(url).scheme != "https":
            raise ValueError("Network retrieval is limited to https://komikyv.org")
        cached = self.read(url)
        if cached is not None and not refresh:
            return cached
        robots_url = BASE + "/robots.txt"
        if url == robots_url:
            return self.request(url)
        if self.rules is None:
            meta, body = self.read(robots_url) or self.request(robots_url)
            if meta["status"] != 200:
                raise RuntimeError("Cannot verify robots.txt")
            self.rules = RobotFileParser(robots_url)
            self.rules.parse(body.decode("utf-8").splitlines())
            self.delay = max(10, self.rules.crawl_delay(USER_AGENT) or 0)
        if not self.rules.can_fetch(USER_AGENT, url):
            raise RuntimeError(f"robots.txt disallows {url}")
        return self.request(normalized_url(route, sort_query=False))


def catalog_table(doc):
    full = doc.xpath('//td[@id="tht1"]/..')
    if full:
        return "catalog", full
    quick = doc.xpath(
        '//div[contains(concat(" ",normalize-space(@class)," ")," view-content ")]'
        '//table[contains(@class,"views-table")]/tbody/tr'
    )
    return "search", quick


def pager(doc):
    links = doc.xpath(
        '//ul[contains(@class,"pagination") or contains(@class,"pager")]//a/@href'
    )
    pages = [
        int(as_text(label)) - 1
        for label in doc.xpath('//ul[contains(@class,"pagination") or contains(@class,"pager")]'
                              '//li[contains(@class,"active") or contains(@class,"pager-current")]')
        if as_text(label).isdecimal()
    ]
    for href in links:
        value = dict(parse_qsl(urlsplit(href).query)).get("page", "")
        if value.isdecimal():
            pages.append(int(value))
    return max(pages, default=0)


def has_class(name):
    return f'contains(concat(" ",normalize-space(@class)," ")," {name} ")'


def class_elements(node, name):
    return node.xpath(f".//*[{has_class(name)}]")


def anchor_values(node, base):
    result = []
    for anchor in node.xpath(".//a[@href]"):
        label = as_text(anchor)
        href = anchor.get("href")
        if not label and not anchor.xpath(".//img"):
            continue
        url = normalized_url(href, base)
        internal = url and urlsplit(url).netloc == "komikyv.org"
        result.append({
            "label": label, "href": href, "url": url,
            "node_id": row_id(url, NODE_RE) if internal else None,
            "term_id": row_id(url, TERM_RE) if internal else None,
        })
    return result


def cell(node, base):
    hidden = node.xpath('.//*[contains(translate(@style," ",""),"display:none")]')
    public = html.fromstring(html.tostring(node))
    for element in public.xpath('.//*[contains(translate(@style," ",""),"display:none")]'):
        element.drop_tree()
    return {
        "text": as_text(node), "displayed": as_text(public),
        "hidden": [as_text(element) for element in hidden],
        "links": anchor_values(node, base),
    }


FULL_COLUMNS = ("title", "genres", "topics", "author_index", "authors", "translators",
                "original_author_terms", "original_authors", "sources")
SEARCH_COLUMNS = ("title", "genres", "author_index", "sources")


def get_list_rows(doc, url):
    kind, rows = catalog_table(doc)
    columns = FULL_COLUMNS if kind == "catalog" else SEARCH_COLUMNS
    for ordinal, row in enumerate(rows, 1):
        cells = row.xpath("./td")
        if len(cells) != len(columns):
            continue
        values = {name: cell(value, url) for name, value in zip(columns, cells)}
        title = values["title"]
        if title["displayed"] and title["links"] and title["links"][0]["url"]:
            yield {"list_url": url, "row": ordinal, "columns": values}


def get_options(doc):
    return {
        select.get("name"): [{"value": option.get("value"), "label": as_text(option),
                              "selected": "selected" in option.attrib}
                             for option in select.xpath("./option")]
        for select in doc.xpath('//form[@id="views-exposed-form-hudl-page"]//select[@name]')
    }


def refs(value):
    links = value["links"]
    if links:
        return [{k: lk[k] for k in ("label", "url", "node_id", "term_id")} for lk in links]
    return [{"label": value["displayed"], "url": None, "node_id": None, "term_id": None}
            ] if value["displayed"] else []


def collect_refs(record, field, values):
    for value in values:
        existing = next((item for item in record[field] if item["label"] == value["label"]
                         and (not item["url"] or not value["url"] or item["url"] == value["url"]
                              or (value["node_id"] and value["node_id"] == item["node_id"])
                              or (value["term_id"] and value["term_id"] == item["term_id"]))), None)
        if existing is None:
            record[field].append(value)
        elif value["url"] and not existing["url"]:
            existing.update(value)


def add_unique(items, value):
    if value and value not in items:
        items.append(value)


def publication_from_source(source):
    text = source["label"]
    tokens = set(re.findall(r"\(((?:1[0-9]{3}|20[0-9]{2})(?:-[0-9]{2}-[0-9]{2})?)(?=\s*[,.)№])", text))
    if len(tokens) != 1:
        return None
    value = tokens.pop()
    if len(value) > 4:
        try:
            date.fromisoformat(value)
        except ValueError:
            return None
    return {
        "value": value, "precision": "day" if len(value) > 4 else "year",
        "qualifier": "source_publication", "evidence": text, "source_url": source["url"],
    }


REF_FIELDS = ("authors", "genres", "topics", "sources", "translators",
              "original_authors", "original_author_terms")


def new_record(title, url, node_id, section):
    return {
        "id": f"komikyv.org:node:{node_id}" if node_id else f"komikyv.org:path:{urlsplit(url).path}",
        "drupal_node_id": node_id, "title": title, "title_variants": [],
        "url": url, "urls_observed": [], "sections": [],
        "language": section, "language_basis": "library_section" if section else None,
        **{field: [] for field in REF_FIELDS}, "author_aliases": [],
        "creation_dates": [], "publications": [], "original_titles": [], "original_languages": [],
        "relations": [], "translation_evidence": [], "parallel_views": [],
        "list_urls": [], "detail_urls": [],
        "detail_fields": {}, "text_variants": [], "attachments": [],
        "rights": {"access": "public_free", "reuse_license": None,
                   "terms_url": RIGHTS_URL, "item_statement": []},
    }


def section_for(url, fallback=None):
    section = urlsplit(url).path.split("/")[1:2]
    return section[0] if section and section[0] in {"kpv", "koi"} else fallback


def variant_description(element, role, url):
    structures = Counter(el.tag for el in element.iter() if isinstance(el.tag, str))
    languages = sorted(set(element.xpath(".//@lang | .//@xml:lang",
                                        namespaces={"xml": "http://www.w3.org/XML/1998/namespace"})))
    if element.get("lang"):
        add_unique(languages, element.get("lang"))
    return {
        "role": role, "explicit_html_languages": languages, "elements": dict(structures),
        "text_characters_normalized": len(as_text(element)), "page_url": url,
        "container_class": element.get("class"), "container_id": element.get("id"),
    }


def field_values(field, url):
    items = field.xpath(f'./*[{has_class("field-items")}]/*[{has_class("field-item")}]')
    label = field.xpath(f'./*[{has_class("field-label")}]')
    return {"label": as_text(label[0]).rstrip(":") if label else None,
            "items": [cell(item, url) for item in (items or [field])]}


def first_value(items, fallback=None):
    return next((value for value in items if value), fallback)


def parse_work(doc, url):
    nodes = doc.xpath('//*[@id and starts-with(@id,"node-") and ' + has_class("node") + ']')
    nodes = [node for node in nodes if class_elements(node, "polny-text")
             and re.fullmatch(r"node-[0-9]+", node.get("id"))]
    if not nodes:
        return None
    node = nodes[0]
    node_id = int(node.get("id").split("-")[-1])
    canonical = first_value(doc.xpath('//link[@rel="canonical"]/@href'), url)
    shortlink = first_value(doc.xpath('//link[@rel="shortlink"]/@href'))
    title = first_value(node.xpath('.//*[@property="dc:title"]/@content'),
                       first_value([as_text(item) for item in doc.xpath("//h1")]))
    fields = defaultdict(list)
    for field in class_elements(doc, "field"):
        names = [name for name in field.get("class", "").split() if name.startswith("field-name-")]
        if not names:
            continue
        name = names[0].removeprefix("field-name-")
        if name == "body":
            continue
        data = field_values(field, url)
        if data not in fields[name]:
            fields[name].append(data)
    for block in class_elements(doc, "bloknot-v"):
        for header in block.xpath("./div"):
            label = as_text(header).casefold().rstrip(":")
            if label not in {"оригинал гижысь", "оригинал автор", "оригинал гижӧд"}:
                continue
            following = header.getnext()
            if following is None or following.tag not in {"a", "span"}:
                continue
            item = cell(following, url)
            if following.tag == "a":
                wrapped = html.Element("div")
                wrapped.append(html.fromstring(html.tostring(following)))
                item = cell(wrapped, url)
            if item["displayed"]:
                fields["custom-" + label].append({"label": as_text(header), "items": [item]})
    variants = text_nodes(node)
    attachments = []
    for anchor in anchor_values(doc, url):
        if ATTACHMENT_RE.search(anchor["url"] or "") and (
                "/sites/default/files/" in (anchor["url"] or "") or
                not ATTACHMENT_RE.search(anchor["url"] or "").group(1).lower().startswith("htm")):
            add_unique(attachments, anchor)
    for media in node.xpath(".//audio/@src | .//audio/source/@src"):
        add_unique(attachments, {"href": media, "url": normalized_url(media, url), "label": ""})
    return {
        "url": url, "canonical_url": normalized_url(canonical, url),
        "shortlink": normalized_url(shortlink, url) if shortlink else None,
        "node_id": node_id, "title": title, "fields": dict(fields),
        "variants": [variant_description(el, role, url) for role, el in variants],
        "attachments": attachments, "_variants": variants,
        "parallel_links": parallel_links(doc, url),
    }


def parallel_links(doc, url):
    result = []
    for anchor in doc.xpath("//a[contains(@href,'rezhim=parralel')]"):
        href = anchor.get("href")
        absolute = normalized_url(href, url, sort_query=False)
        params = dict(parse_qsl(urlsplit(absolute or "").query))
        if not absolute or urlsplit(absolute).netloc != "komikyv.org":
            continue
        language = params.get("lang")
        add_unique(result, {"url": absolute, "href": href, "language_token": language,
                            "language": PARALLEL_LANGUAGES.get(language)})
    return result


def parse_parallel(doc, url):
    table = doc.xpath('//table[@id="table-p"]')
    if not table:
        return None
    rows = []
    for row in table[0].xpath("./tr | ./tbody/tr"):
        left = row.xpath(f'./td[{has_class("td-p1")}]')
        right = row.xpath(f'./td[{has_class("td-p2")}]')
        if left and right:
            rows.append((left[0], right[0]))
    if not rows:
        return None
    nonempty = [sum(bool(as_text(row[i])) or bool(row[i].xpath(".//img | .//svg"))
                    for row in rows) for i in range(2)]
    token = dict(parse_qsl(urlsplit(url).query)).get("lang")
    metadata = {
        "view_url": url, "node_id": row_id(url, NODE_RE), "language_token": token,
        "language": PARALLEL_LANGUAGES.get(token), "rows_with_cells": len(rows),
        "left_populated": nonempty[0], "right_populated": nonempty[1],
        "both_populated": sum(bool(as_text(left) and as_text(right)) for left, right in rows),
        "right_status": "text_present" if nonempty[1] else "empty_in_http_response",
    }
    return metadata, table[0], rows


def text_nodes(node):
    main = class_elements(node, "polny-text")
    body = class_elements(main[0], "field-name-body") if main else []
    result = []
    for field in body[:1]:
        for el in class_elements(field, "field-item")[:1]:
            if as_text(el):
                result.append(("catalogue_text", el))
    return result


def write_fragment(path, title, url, element):
    fragment = html.tostring(element, encoding="unicode", with_tail=False)
    path.write_text(
        '<!doctype html>\n<html><head><meta charset="utf-8">\n'
        f'<base href="{escape(url, quote=True)}"><title>{escape(title or "")}</title>\n'
        '</head><body>\n' + fragment + '\n</body></html>\n',
        encoding="utf-8",
    )


def extract_detail(cache, route, text_dir, fetch_parallel):
    meta, body = cache.get(route)
    if meta["status"] != 200:
        raise RuntimeError(f"HTTP {meta['status']} at {route}")
    url = meta["requested_url"]
    detail = parse_work(parse_html(body), url)
    if not detail:
        raise RuntimeError(f"Work structure not found at {route}")
    if text_dir:
        text_dir.mkdir(parents=True, exist_ok=True)
        stem = str(detail["node_id"])
        for role, variant in detail["_variants"]:
            write_fragment(text_dir / f"{stem}.{role}.html", detail["title"], url, variant)
    if fetch_parallel:
        for candidate in detail["parallel_links"]:
            url = candidate["url"]
            meta, body = cache.get(url)
            result = parse_parallel(parse_html(body), meta["requested_url"]) if meta["status"] == 200 else None
            if not result:
                print(f"Unexpected parallel response at {url}", file=sys.stderr, flush=True)
                continue
            manifest, table, rows = result
            if text_dir:
                token = manifest["language_token"] or "unknown"
                filename_token = re.sub(r"[^a-zA-Z0-9_-]", "_", token)
                stem = f'{detail["node_id"]}.parallel.{filename_token}'
                write_fragment(text_dir / (stem + ".html"), detail["title"], url, table)
                write_jsonl(text_dir / (stem + ".jsonl"), (
                    {"row": index, "left_html": html.tostring(left, encoding="unicode", with_tail=False),
                     "right_html": html.tostring(right, encoding="unicode", with_tail=False),
                     "left_text": left.text_content(), "right_text": right.text_content()}
                    for index, (left, right) in enumerate(rows, 1)
                ))
                dump_json(text_dir / (stem + ".metadata.json"), manifest)
    return detail["node_id"]


def merge_list_row(record, row):
    values = row["columns"]
    title = values["title"]
    add_unique(record["title_variants"], title["displayed"])
    add_unique(record["urls_observed"], title["links"][0]["url"])
    add_unique(record["list_urls"], row["list_url"])
    section = section_for(row["list_url"], "kpv")
    add_unique(record["sections"], section)
    for field in REF_FIELDS:
        if field in values:
            collect_refs(record, field, refs(values[field]))
    if "author_index" in values:
        value = values["author_index"]
        collect_refs(record, "authors", refs(value))
        for group in value["hidden"]:
            for alias in group.split("|"):
                add_unique(record["author_aliases"], alias.strip())
    filter_values = dict(parse_qsl(urlsplit(row["list_url"]).query))
    if filter_values.get("field_perevodl_tid") in {"Да", "Нет"}:
        add_unique(record["translation_evidence"],
                   {"kind": "catalog_filter", "value": filter_values["field_perevodl_tid"],
                    "url": row["list_url"]})
    if values.get("translators", {}).get("displayed"):
        add_unique(record["translation_evidence"], {"kind": "translator_listed", "value": True})


DETAIL_MAPPING = {
    "field-autor": "authors", "field-janr": "genres", "field-tema": "topics",
    "field-istochnik": "sources", "field-perevodchik": "translators",
    "field-autororig": "original_author_terms",
    "field-originalgijyssearch": "original_authors",
}


def merge_work(record, detail):
    url = detail["url"]
    add_unique(record["detail_urls"], url)
    add_unique(record["urls_observed"], detail["canonical_url"])
    add_unique(record["urls_observed"], url)
    add_unique(record["sections"], section_for(url))
    if detail["title"]:
        add_unique(record["title_variants"], detail["title"])
        record["title"] = detail["title"]
    if detail["canonical_url"]:
        record["url"] = detail["canonical_url"]
    for field, entries in detail["fields"].items():
        record["detail_fields"].setdefault(field, [])
        for entry in entries:
            add_unique(record["detail_fields"][field], entry)
            label = (entry["label"] or "").casefold()
            items = entry["items"]
            values = [ref for item in items for ref in refs(item)]
            if field in DETAIL_MAPPING:
                collect_refs(record, DETAIL_MAPPING[field], values)
            elif re.search(r"гижан кад|дата создания|год написания", label):
                for value in values:
                    year = re.match(r"^([12][0-9]{3})(?:[ʼ’']? во)?$", value["label"])
                    add_unique(record["creation_dates"],
                               {"value": value["label"], "source_url": value["url"] or url,
                                "basis": "card_field", "normalized_year": year[1] if year else None})
            elif re.search(r"дата публикац|год издания|йӧзӧдан кад|йӧзӧдан во|godperpubl", field + " " + label):
                for value in values:
                    precision = "year" if re.fullmatch(r"[12][0-9]{3}", value["label"]) else None
                    add_unique(record["publications"], {"value": value["label"], "precision": precision,
                               "qualifier": "card_publication_field", "evidence": value["label"],
                               "source_url": value["url"] or url})
            elif re.search(r"оригинал|original|origgizh", field + " " + label):
                if re.search(r"язык|кыв|lang", field + " " + label):
                    key = "original_languages"
                elif re.search(r"автор|гижысь|author", label):
                    key = "original_authors"
                else:
                    key = "original_titles"
                for value in values:
                    if key == "original_authors":
                        collect_refs(record, key, [value])
                    else:
                        add_unique(record[key], value)
                    if key == "original_titles" and value["node_id"]:
                        add_unique(record["relations"],
                                   {"type": "original_link_from_card", "target_url": value["url"],
                                    "target_drupal_node_id": value["node_id"], "evidence": field})
            elif re.search(r"лицензи|авторск.*прав|license|rights", label):
                for value in values:
                    add_unique(record["rights"]["item_statement"], value)
    for value in detail["variants"]:
        add_unique(record["text_variants"], value)
    for link in detail["parallel_links"]:
        add_unique(record["parallel_views"], link)
        add_unique(record["translation_evidence"], {"kind": "parallel_mode_advertised", "url": link["url"]})
    for attachment in detail["attachments"]:
        add_unique(record["attachments"], attachment)


def historical_rows(doc, url):
    rows = []
    is_koi = url == normalized_url(HISTORY_KOI)
    if is_koi:
        meaning = ("year", "topic_code", "author_or_compiler", "translator_or_editor",
                   "title_modern", "publication_place", "pages", "circulation",
                   "holding", "pdf", "text_copy")
    for table in doc.xpath("//div[@id='mw-content-text']//table"):
        first = table.xpath(".//tr[1]/th")
        headers = [as_text(th) for th in first]
        if len(headers) != 11:
            continue
        if is_koi and headers != [str(i) for i in range(1, 12)]:
            continue
        if not is_koi and ("txt" not in headers or "pdf" not in headers):
            continue
        for row in table.xpath(".//tr[td]"):
            values = row.xpath("./td")
            if len(values) != len(headers) or not re.fullmatch(r"19[0-9]{2}", as_text(values[0])):
                continue
            raw = [cell(el, url) for el in values]
            record = {"source_url": url, "year": int(raw[0]["displayed"])}
            if is_koi:
                record.update(language="koi", title_modern=raw[4]["displayed"],
                              title_original=None, pdf=raw[9], text_copy=raw[10])
                record["columns"] = [
                    {"heading": key, "meaning": tag, **value}
                    for key, tag, value in zip(headers, meaning, raw)
                ]
            else:
                record.update(language="kpv", title_modern=raw[3]["displayed"],
                              title_original=raw[4]["displayed"], pdf=raw[8], text_copy=raw[9])
                record["columns"] = [{"heading": key, **value} for key, value in zip(headers, raw)]
            rows.append(record)
    return rows


def early_bibliography(doc, url):
    wrapper = doc.xpath(f'//*[@id="mw-content-text"]/*[{has_class("mw-parser-output")}]')
    if not wrapper:
        return []
    sections, headings = [], {}
    for item in wrapper[0].xpath("./h2 | ./h3 | ./h4 | ./ul/li | ./ol/li"):
        if item.tag.startswith("h"):
            level = int(item.tag[1])
            headings = {rank: value for rank, value in headings.items() if rank < level}
            labels = class_elements(item, "mw-headline")
            headings[level] = as_text(labels[0] if labels else item)
        elif as_text(item):
            sections.append({"source_url": url, "headings": list(headings.values()), **cell(item, url)})
    return sections


def view_name(url):
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    num = query.pop("page", "0")
    return (urlunsplit(parts._replace(query=urlencode(sorted(query.items())))),
            int(num) if num.isdecimal() else 0)


def write_jsonl(path, values):
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for value in values:
            handle.write(json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n")


def csv_text(data):
    if isinstance(data, (dict, list)):
        return json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if isinstance(data, str) and data.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + data
    return data


CSV_FIELDS = (
    "id", "drupal_node_id", "title", "url", "language", "language_basis", "sections",
    "authors", "author_aliases", "genres", "topics", "creation_dates", "publications", "sources",
    "translators", "original_titles", "original_authors", "original_author_terms",
    "original_languages", "translation_evidence", "relations", "parallel_views", "text_variants", "attachments",
    "rights_access", "rights_license", "rights_terms_url", "rights_item_statement",
    "list_urls", "detail_urls", "title_variants", "urls_observed",
)


def write_csv(path, records):
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for record in records:
            extra = {"rights_" + key: value for key, value in record["rights"].items()}
            extra["rights_license"] = record["rights"]["reuse_license"]
            writer.writerow({field: csv_text(extra.get(field, record.get(field))) for field in CSV_FIELDS})


def coverage_data(profiles):
    result = {}
    for view, pages in sorted(profiles.items()):
        first = pages.get(0)
        total = first["last_page_shown"] + 1 if first else None
        valid = sorted(page for page, data in pages.items() if data["rows"])
        pager_totals = sorted({data["last_page_shown"] + 1 for data in pages.values() if data["rows"]})
        result[view] = {
            "pages_reported": total, "pages_captured": valid,
            "pager_totals_observed": pager_totals,
            "pages_missing": sorted(set(range(total)) - set(valid)) if total else None,
            "source_rows_captured": sum(pages[page]["rows"] for page in valid),
            "distinct_title_urls_captured": len(set().union(*(set(pages[p]["links"]) for p in valid))),
            "page_observations": {
                str(page): {key: value for key, value in data.items() if key != "links"}
                for page, data in sorted(pages.items())
            },
        }
    return result


def summarize(records, profiles, historical, captures, parallel):
    fields = ("drupal_node_id", "authors", "genres", "topics", "sources", "creation_dates",
              "publications", "translators", "original_authors", "original_author_terms",
              "original_titles", "original_languages", "detail_urls", "relations",
              "text_variants", "attachments", "parallel_views")
    by_decade = Counter()
    for record in records:
        for decade in {int(p["value"][:3]) * 10 for p in record["publications"]
                       if re.match(r"^[12][0-9]{3}", p["value"])}:
            by_decade[decade] += 1
    catalog_only = search_only = both = 0
    for record in records:
        observed = {urlsplit(url).path for url in record["list_urls"]}
        rich = bool(observed & {"/kpv/library", "/library", "/koi/library"})
        quick = bool(observed & {SEARCH, NONFICTION, "/koi/allsearchhud", "/koi/searchnehud"})
        both += int(rich and quick)
        catalog_only += int(rich and not quick)
        search_only += int(quick and not rich)
    return {
        "catalog_records": len(records), "raw_list_rows": sum(
            data["rows"] for entries in profiles.values() for data in entries.values()),
        "by_language": dict(Counter(record["language"] or "unknown" for record in records)),
        "field_coverage": {field: sum(bool(record[field]) for record in records) for field in fields},
        "records_by_observed_index_overlap": {
            "both_rich_catalog_and_search": both, "rich_catalog_only": catalog_only,
            "search_only": search_only, "work_card_only": len(records) - both - catalog_only - search_only,
        },
        "translations_marked_yes": sum(
            any(e.get("kind") == "catalog_filter" and e["value"] == "Да"
                for e in record["translation_evidence"]) for record in records),
        "parallel_views_tested": len(parallel),
        "parallel_views_with_both_sides_populated": sum(p["both_populated"] > 0 for p in parallel),
        "parallel_view_observations": parallel,
        "by_source_publication_decade": dict(sorted(by_decade.items())),
        "historical_bibliography_rows": len(historical),
        "historical_bibliography_by_language": dict(Counter(r["language"] for r in historical)),
        "historical_bibliography_pdf_column_links": sum(bool(record["pdf"]["links"]) for record in historical),
        "historical_bibliography_text_column_links": sum(bool(record["text_copy"]["links"]) for record in historical),
        "historical_bibliography_text_links_to_site": sum(
            any(link["url"] and urlsplit(link["url"]).netloc == "komikyv.org"
                for link in record["text_copy"]["links"]) for record in historical),
        "historical_bibliography_rows_matched_to_catalog": sum(bool(r["library_matches"]) for r in historical),
        "captured_at_utc_range": sorted(capture["fetched_at_utc"] for capture in captures)[::max(1, len(captures) - 1)],
        "coverage": coverage_data(profiles),
    }


def export(cache, output):
    output.mkdir(parents=True, exist_ok=True)
    records, aliases, captures, details, raw = {}, {}, [], [], []
    profiles, options = defaultdict(dict), {}
    historical = []
    early = []
    parallel = []
    for meta, body in cache.entries():
        captures.append(meta)
        url = meta["requested_url"]
        path = urlsplit(url).path
        if meta["status"] != 200 or not body:
            continue
        if url in {normalized_url(HISTORY_WIKI), normalized_url(HISTORY_KOI)}:
            historical.extend(historical_rows(parse_html(body), url))
        elif url == normalized_url(HISTORY_EARLY):
            early = early_bibliography(parse_html(body), url)
        elif path.endswith(("/library", "/allsearchhud", "/searchnehud")):
            doc = parse_html(body)
            rows = list(get_list_rows(doc, url))
            raw.extend(rows)
            view, index = view_name(url)
            profiles[view][index] = {"rows": len(rows), "last_page_shown": pager(doc),
                                     "html_table_rows": len(catalog_table(doc)[1]),
                                     "links": [r["columns"]["title"]["links"][0]["url"] for r in rows]}
            if index == 0 and path.endswith("/library"):
                options[view] = get_options(doc)
        elif "/node/" in path or "/content" in path or "/knig" in path:
            doc = parse_html(body)
            if dict(parse_qsl(urlsplit(url).query)).get("rezhim") == "parralel":
                result = parse_parallel(doc, meta.get("wire_url", url))
                if result:
                    parallel.append(result[0])
                continue
            detail = parse_work(doc, url)
            if detail:
                detail.pop("_variants")
                details.append(detail)
                for alias in (url, detail["canonical_url"], detail["shortlink"], meta["final_url"]):
                    if alias:
                        aliases[normalized_url(alias)] = detail["node_id"]
    raw.sort(key=lambda row: (row["list_url"], row["row"]))
    for row in raw:
        title = row["columns"]["title"]
        url = title["links"][0]["url"]
        nid = title["links"][0]["node_id"] or aliases.get(url)
        section = section_for(url, section_for(row["list_url"], "kpv"))
        candidate = new_record(title["displayed"], url, nid, section)
        record = records.setdefault(candidate["id"], candidate)
        merge_list_row(record, row)
    for detail in sorted(details, key=lambda item: item["url"]):
        url = detail["canonical_url"] or detail["url"]
        candidate = new_record(detail["title"], url, detail["node_id"], section_for(url))
        record = records.setdefault(candidate["id"], candidate)
        merge_work(record, detail)
    for observation in parallel:
        url = observation["view_url"]
        candidate = records.get(f'komikyv.org:node:{observation["node_id"]}')
        normal_page = urlunsplit(urlsplit(url)._replace(query=""))
        if candidate is None and aliases.get(normal_page):
            candidate = records.get(f'komikyv.org:node:{aliases[normal_page]}')
        if not candidate:
            continue
        for link in candidate["parallel_views"]:
            if normalized_url(link["url"]) == normalized_url(url):
                link["observation"] = observation
        add_unique(candidate["relations"], {
            "type": "parallel_view_of_catalogue_card", "target_url": url,
            "counterpart_language": observation["language"], "status": observation["right_status"],
        })
        if observation["right_populated"]:
            add_unique(candidate["text_variants"], {
                "role": "parallel_counterpart", "page_url": url,
                "language": observation["language"], "populated_rows": observation["right_populated"],
            })
    for record in records.values():
        if len(record["sections"]) > 1:
            record["language"], record["language_basis"] = None, "conflicting_section_routes"
        for source in record["sources"]:
            add_unique(record["publications"], publication_from_source(source))
    records = sorted(records.values(), key=lambda item: (
        item["drupal_node_id"] is None, item["drupal_node_id"] or 0, item["id"]))
    id_by_path = {unquote(urlsplit(url).path): r["id"] for r in records for url in r["urls_observed"]}
    known_ids = {r["id"] for r in records}
    for archival in historical:
        archival["library_matches"] = []
        for link in archival["text_copy"]["links"]:
            if not link["url"] or urlsplit(link["url"]).netloc != "komikyv.org" or link["term_id"]:
                continue
            match = id_by_path.get(unquote(urlsplit(link["url"]).path))
            if not match and link["node_id"]:
                candidate = f'komikyv.org:node:{link["node_id"]}'
                match = candidate if candidate in known_ids else None
            if match:
                add_unique(archival["library_matches"], {"id": match, "source_href": link["href"]})
    dump_json(output / "catalog.json", records)
    write_csv(output / "catalog.csv", records)
    write_jsonl(output / "raw-list-rows.jsonl", raw)
    write_jsonl(output / "raw-work-fields.jsonl", details)
    dump_json(output / "source-filter-options.json", options)
    dump_json(output / "historical-bibliography.json", historical)
    dump_json(output / "historical-before-1920.json", early)
    dump_json(output / "captures.json", sorted(captures, key=lambda item: item["requested_url"]))
    write_jsonl(output / "raw-parallel-views.jsonl", sorted(parallel, key=lambda item: item["view_url"]))
    stats = summarize(records, profiles, historical, captures, parallel)
    stats["historical_before_1920_index_entries"] = len(early)
    title_options = options.get(normalized_url(CATALOG), {}).get("title_selective", [])
    title_labels = {item["label"] for item in title_options if item["value"] != "All"}
    titles_seen = {title for record in records for title in [record["title"], *record["title_variants"]]}
    if title_labels:
        stats["unfiltered_catalog_select_titles"] = {
            "distinct_option_labels": len(title_labels),
            "labels_matched_exactly_to_export_title": len(title_labels & titles_seen),
        }
        dump_json(output / "title-reconciliation.json", {
            "source_url": normalized_url(CATALOG), "matched_labels": len(title_labels & titles_seen),
            "catalog_filter_labels_without_exact_match": sorted(title_labels - titles_seen),
            "export_labels_without_exact_filter_match": sorted(titles_seen - title_labels),
        })
    dump_json(output / "statistics.json", stats)
    print(f"{len(records)} catalog records; {len(historical)} archival bibliography rows", flush=True)


def crawl(cache, route, max_pages):
    crawl_routes(cache, [route], max_pages)


def crawl_spec(cache, route, max_pages):
    meta, first = cache.get(route)
    if meta["status"] != 200:
        raise RuntimeError(f"{route}: HTTP {meta['status']}")
    doc = parse_html(first)
    _, rows = catalog_table(doc)
    if not rows:
        raise RuntimeError(f"No catalog rows at {route}")
    total = pager(doc) + 1
    page_count = min(total, max_pages) if max_pages else total
    print(f"{route}: {total} pages reported; retrieving up to {page_count}", flush=True)
    return page_count


def crawl_routes(cache, routes, max_pages):
    failed = []
    page_counts = {}
    for route in routes:
        try:
            page_counts[route] = crawl_spec(cache, route, max_pages)
        except (RuntimeError, URLError, OSError, HTTPException, etree.ParserError) as error:
            print(f"Cannot start {route}: {error}", file=sys.stderr, flush=True)
            failed.append(route)
    failure_streaks = Counter()
    for page in range(1, max(page_counts.values(), default=1)):
        for route, count in page_counts.items():
            if page >= count or failure_streaks[route] >= 3:
                continue
            url = with_params(route, page=str(page))
            try:
                meta, body = cache.get(url)
                if meta["status"] == 200 and not catalog_table(parse_html(body))[1]:
                    meta, body = cache.get(url, refresh=True)
                if meta["status"] != 200 or not catalog_table(parse_html(body))[1]:
                    raise RuntimeError(f"HTTP {meta['status']} or unexpected HTML")
                failure_streaks[route] = 0
            except (RuntimeError, URLError, OSError, HTTPException, etree.ParserError) as error:
                print(f"Missing page {page}: {error}", file=sys.stderr, flush=True)
                failed.append(url)
                failure_streaks[route] += 1
    if failed:
        raise RuntimeError(f"{len(failed)} failed pages. Rerun to resume.")


def collect_cli(cache, args):
    if args.command == "fetch":
        failures = []
        for route in args.routes:
            try:
                meta, _ = cache.get(route, refresh=args.refresh)
                print(meta["status"], meta["requested_url"], flush=True)
            except (OSError, RuntimeError, ValueError, HTTPException) as error:
                print(str(error), file=sys.stderr, flush=True)
                failures.append(route)
        if failures:
            raise RuntimeError(f"{len(failures)} requested URLs failed")
    elif args.command == "crawl":
        try:
            if args.view == "indexes" and not args.route:
                crawl_routes(cache, [TRANSLATED, SEARCH, NONFICTION,
                                     "/koi/allsearchhud", "/koi/searchnehud"], args.max_pages)
            else:
                route = args.route or {
                    "search": SEARCH, "nonfiction": NONFICTION, "catalog": CATALOG,
                    "translated": TRANSLATED,
                }[args.view]
                crawl(cache, route, args.max_pages)
        finally:
            if args.out:
                export(cache, Path(args.out))
    elif args.command == "details":
        routes = list(args.routes)
        if args.from_catalog:
            records = json.loads(Path(args.from_catalog).read_text(encoding="utf-8"))
            if args.translations:
                records = [r for r in records if any(e.get("value") == "Да" for e in r["translation_evidence"])]
            routes.extend(r["url"] for r in records if not r["detail_urls"])
        routes = list(dict.fromkeys(routes))
        if not routes:
            raise ValueError("Supply a work URL or --from-catalog with records that still need details")
        misses = []
        for route in routes[:args.limit]:
            try:
                print(extract_detail(cache, route, Path(args.text_out) if args.text_out else None,
                                     args.parallel), route, flush=True)
            except (OSError, RuntimeError, ValueError, HTTPException, etree.ParserError) as error:
                print(f"{route}: {error}", file=sys.stderr, flush=True)
                misses.append(route)
        if misses:
            raise RuntimeError(f"{len(misses)} work cards could not be processed")
    elif args.command == "export":
        export(cache, Path(args.out))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", default="komikyv-cache")
    parser.add_argument("--timeout", type=int, default=65)
    commands = parser.add_subparsers(dest="command", required=True)
    fetch = commands.add_parser("fetch", help="Capture public pages by their advertised URLs")
    fetch.add_argument("routes", nargs="+")
    fetch.add_argument("--refresh", action="store_true", help="Fetch even when a URL is cached")
    crawl_args = commands.add_parser("crawl", help="Resume a paginated index crawl")
    crawl_args.add_argument("--view", choices=["indexes", "search", "nonfiction", "catalog", "translated"],
                            default="indexes")
    crawl_args.add_argument("--route", help="Use a specific public index including filters")
    crawl_args.add_argument("--max-pages", type=int)
    crawl_args.add_argument("--out", help="Export the captured snapshot, including after an incomplete crawl")
    details = commands.add_parser("details", help="Enrich identified work records using their public cards")
    details.add_argument("routes", nargs="*")
    details.add_argument("--from-catalog", help="Read candidate card URLs from a previously exported catalog.json")
    details.add_argument("--limit", type=int)
    details.add_argument("--translations", action="store_true", help="Select items marked Да from --from-catalog")
    details.add_argument("--parallel", action="store_true", help="Follow the parallel views linked from the cards")
    details.add_argument("--text-out", help="Save full HTML and parallel cell markup to this directory")
    export_args = commands.add_parser("export", help="Build CSV/JSON and evidence from the cache")
    export_args.add_argument("--out", default="komikyv-export")
    args = parser.parse_args()
    for name in ("timeout", "max_pages", "limit"):
        value = getattr(args, name, None)
        if value is not None and value < 1:
            parser.error(f"--{name.replace('_', '-')} must be positive")
    try:
        collect_cli(Cache(args.cache, args.timeout), args)
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(1, str(error) + "\n")


if __name__ == "__main__":
    main()
