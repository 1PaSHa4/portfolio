from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from pc_price_tracker.config import ProductGroupConfig
from pc_price_tracker.models import ProductCandidate

from .base import BaseScraper, ProtectiveFlowError, ScraperError


class WildberriesScraper(BaseScraper):
    store_id = "wildberries"

    SEARCH_ENDPOINTS = [
        "https://u-search.wb.ru/exactmatch/ru/common/v18/search",
        "https://search.wb.ru/exactmatch/ru/common/v18/search",
        "https://search.wb.ru/exactmatch/ru/common/v13/search",
    ]

    def scrape(self, groups: list[ProductGroupConfig]) -> list[ProductCandidate]:
        candidates: dict[tuple[str, str], ProductCandidate] = {}

        for group in groups:
            for alias in group.aliases:
                try:
                    for item in self._search(alias):
                        candidate = self._candidate_from_product(group, item)
                        if not candidate:
                            continue
                        key = (candidate.group_id, candidate.external_id)
                        candidates.setdefault(key, candidate)
                        if self._group_count(candidates, group.id) >= self.max_results:
                            break
                except ProtectiveFlowError as exc:
                    self.logger.warning("Wildberries stopped: %s", exc)
                    return list(candidates.values())
                except ScraperError as exc:
                    self.logger.warning("Wildberries search failed for %s: %s", alias, exc)
                    break
                if self._group_count(candidates, group.id) >= self.max_results:
                    break

        return list(candidates.values())

    def _search(self, query: str) -> list[dict[str, Any]]:
        params = {
            "ab_testing": "false",
            "appType": 1,
            "curr": "rub",
            "dest": self.store.extra.get("dest") or self.config.region.get("wildberries_dest", "-1257786"),
            "lang": "ru",
            "locale": "ru",
            "query": query,
            "resultset": "catalog",
            "sort": "popular",
            "spp": 30,
            "page": 1,
            "suppressSpellcheck": "false",
        }
        last_error: ScraperError | None = None
        for endpoint in self.SEARCH_ENDPOINTS:
            url = f"{endpoint}?{urlencode(params)}"
            try:
                payload = self.get_json(url)
                products = payload.get("data", {}).get("products", [])
                if isinstance(products, list):
                    return products
            except ScraperError as exc:
                last_error = exc
        raise last_error or ScraperError("Wildberries returned no product list")

    def _candidate_from_product(
        self, group: ProductGroupConfig, item: dict[str, Any]
    ) -> ProductCandidate | None:
        product_id = item.get("id") or item.get("root")
        title = " ".join(
            str(part)
            for part in [item.get("brand"), item.get("name")]
            if part not in (None, "")
        ).strip()
        if item.get("salePriceU") is not None:
            sale_price = item.get("salePriceU") / 100
        else:
            sale_price = item.get("salePrice") or item.get("price")

        if item.get("priceU") is not None:
            old_price = item.get("priceU") / 100
        else:
            old_price = item.get("price")
        url = f"https://www.wildberries.ru/catalog/{product_id}/detail.aspx"
        qty = item.get("totalQuantity")
        in_stock = qty is None or int(qty or 0) > 0

        return self.candidate_from_raw(
            group,
            title=title,
            url=url,
            price=sale_price,
            old_price=old_price,
            external_id=str(product_id),
            vendor=item.get("brand"),
            in_stock=in_stock,
            seller=item.get("supplier"),
            raw_payload=item,
        )

    @staticmethod
    def _group_count(candidates: dict[tuple[str, str], ProductCandidate], group_id: str) -> int:
        return sum(1 for candidate in candidates.values() if candidate.group_id == group_id)
