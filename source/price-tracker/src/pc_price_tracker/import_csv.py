from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import TrackerConfig
from .models import ProductCandidate, utc_now
from .normalize import extract_vendor, matches_group, stable_external_id


REQUIRED_COLUMNS = {"store", "title", "price", "url"}


def import_price_csv(path: str | Path, config: TrackerConfig) -> list[ProductCandidate]:
    csv_path = Path(path)
    if not csv_path.exists():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")

    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = set(reader.fieldnames or [])
        missing = REQUIRED_COLUMNS - fieldnames
        if missing:
            raise ValueError(f"CSV is missing required columns: {', '.join(sorted(missing))}")
        rows = list(reader)

    groups = config.group_by_id()
    candidates: list[ProductCandidate] = []
    for row in rows:
        if not any((value or "").strip() for value in row.values()):
            continue
        group = groups.get((row.get("group_id") or "").strip()) or _infer_group(row.get("title", ""), config)
        if group is None:
            continue
        title = (row.get("title") or "").strip()
        if not matches_group(title, group, config.global_exclude):
            continue

        checked_at = _parse_checked_at(row.get("checked_at"))
        url = (row.get("url") or "").strip()
        store = (row.get("store") or "Manual").strip()
        external_id = (row.get("external_id") or "").strip() or stable_external_id(store, url, title)

        candidates.append(
            ProductCandidate(
                group_id=group.id,
                store=store,
                title=title,
                vendor=(row.get("vendor") or "").strip() or extract_vendor(title, config.vendors),
                url=url,
                external_id=external_id,
                price=_to_float(row.get("price")),
                old_price=_to_float(row.get("old_price")),
                currency=str(config.region.get("currency", "RUB")),
                in_stock=_to_bool(row.get("in_stock", "true")),
                seller=(row.get("seller") or "").strip() or None,
                raw_payload={"source": "csv", "row": dict(row)},
                checked_at=checked_at,
            )
        )
    return candidates


def _infer_group(title: str, config: TrackerConfig):
    for group in config.groups:
        if matches_group(title, group, config.global_exclude):
            return group
    return None


def _to_float(value: Any) -> float | None:
    if value is None or str(value).strip() == "":
        return None
    text = str(value).replace("\u00a0", " ").replace("₽", "").replace("руб.", "")
    text = "".join(ch for ch in text if ch.isdigit() or ch in ",.")
    if not text:
        return None
    if "," in text and "." not in text:
        text = text.replace(",", ".")
    else:
        text = text.replace(",", "")
    return float(text)


def _to_bool(value: Any) -> bool:
    if value is None or str(value).strip() == "":
        return True
    return str(value).strip().casefold() not in {"0", "false", "нет", "no", "out", "out of stock"}


def _parse_checked_at(value: str | None) -> datetime:
    if not value or not value.strip():
        return utc_now()
    text = value.strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d.%m.%Y %H:%M:%S", "%d.%m.%Y"):
        try:
            parsed = datetime.strptime(text, fmt)
            return parsed.astimezone() if parsed.tzinfo else parsed
        except ValueError:
            continue
    return utc_now()
