from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


@dataclass(slots=True)
class ProductCandidate:
    group_id: str
    store: str
    title: str
    vendor: str | None
    url: str
    external_id: str
    price: float | None
    old_price: float | None = None
    currency: str = "RUB"
    in_stock: bool = True
    seller: str | None = None
    raw_payload: dict[str, Any] = field(default_factory=dict)
    checked_at: datetime = field(default_factory=utc_now)


@dataclass(slots=True)
class ScrapeResult:
    store: str
    candidates: list[ProductCandidate]
    errors: list[str] = field(default_factory=list)
