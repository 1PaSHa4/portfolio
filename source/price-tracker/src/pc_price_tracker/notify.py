from __future__ import annotations

from collections.abc import Iterable


def build_price_alerts(rows: Iterable[dict]) -> list[str]:
    alerts: list[str] = []
    for row in rows:
        status = row.get("status")
        title = row.get("title") or row.get("group_id")
        price = row.get("current_price")
        store = row.get("store")
        if status == "ниже цели":
            alerts.append(f"{title}: {price:,.0f} RUB in {store}, below target")
        elif status == "подешевело":
            alerts.append(f"{title}: price dropped to {price:,.0f} RUB in {store}")
    return alerts
