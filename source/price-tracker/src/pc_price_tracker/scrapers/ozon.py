from __future__ import annotations

import html
import json
import re
from typing import Any
from urllib.parse import quote_plus

from pc_price_tracker.config import ProductGroupConfig
from pc_price_tracker.models import ProductCandidate

from .base import BaseScraper, ProtectiveFlowError, ScraperError


class OzonScraper(BaseScraper):
    store_id = "ozon"

    def scrape(self, groups: list[ProductGroupConfig]) -> list[ProductCandidate]:
        candidates: dict[tuple[str, str], ProductCandidate] = {}

        for group in groups:
            for alias in group.aliases:
                try:
                    html_text = self.get_text(f"{self.store.base_url}/search/?text={quote_plus(alias)}")
                    if self.is_protective_page(html_text):
                        raise ProtectiveFlowError("protective page was returned")
                    products = self._extract_jsonld_products(html_text)
                except ProtectiveFlowError as exc:
                    self.logger.warning("Ozon stopped: %s", exc)
                    return list(candidates.values())
                except ScraperError as exc:
                    self.logger.warning("Ozon search failed for %s: %s", alias, exc)
                    break

                for item in products:
                    candidate = self._candidate_from_jsonld(group, item)
                    if not candidate:
                        continue
                    key = (candidate.group_id, candidate.external_id)
                    candidates.setdefault(key, candidate)
                    if self._group_count(candidates, group.id) >= self.max_results:
                        break
                if self._group_count(candidates, group.id) >= self.max_results:
                    break

        return list(candidates.values())

    def _extract_jsonld_products(self, html_text: str) -> list[dict[str, Any]]:
        products: list[dict[str, Any]] = []
        scripts = re.findall(
            r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
            html_text,
            flags=re.IGNORECASE | re.DOTALL,
        )
        for script in scripts:
            try:
                payload = json.loads(html.unescape(script.strip()))
            except json.JSONDecodeError:
                continue
            products.extend(self._walk_products(payload))
        return products

    def _walk_products(self, payload: Any) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        if isinstance(payload, dict):
            item_type = payload.get("@type")
            if item_type == "Product" or (isinstance(item_type, list) and "Product" in item_type):
                found.append(payload)
            for value in payload.values():
                found.extend(self._walk_products(value))
        elif isinstance(payload, list):
            for value in payload:
                found.extend(self._walk_products(value))
        return found

    def _candidate_from_jsonld(
        self, group: ProductGroupConfig, item: dict[str, Any]
    ) -> ProductCandidate | None:
        offers = item.get("offers") or {}
        if isinstance(offers, list):
            offers = offers[0] if offers else {}
        url = item.get("url") or offers.get("url") or ""
        price = offers.get("price") or offers.get("lowPrice")
        availability = str(offers.get("availability", "")).casefold()
        in_stock = "instock" in availability or availability == ""
        title = str(item.get("name") or "")

        return self.candidate_from_raw(
            group,
            title=title,
            url=url,
            price=price,
            old_price=None,
            external_id=str(item.get("sku") or item.get("productID") or ""),
            vendor=item.get("brand") if isinstance(item.get("brand"), str) else None,
            in_stock=in_stock,
            seller="Ozon",
            raw_payload=item,
        )

    @staticmethod
    def _group_count(candidates: dict[tuple[str, str], ProductCandidate], group_id: str) -> int:
        return sum(1 for candidate in candidates.values() if candidate.group_id == group_id)
