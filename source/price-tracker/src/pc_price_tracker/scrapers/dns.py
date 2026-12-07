from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote_plus

from pc_price_tracker.config import ProductGroupConfig
from pc_price_tracker.models import ProductCandidate
from pc_price_tracker.normalize import price_to_float

from .base import BaseScraper, ProtectiveFlowError, ScraperError

try:
    from bs4 import BeautifulSoup
except ModuleNotFoundError:  # pragma: no cover - optional dependency path.
    BeautifulSoup = None  # type: ignore


class DnsScraper(BaseScraper):
    store_id = "dns"

    def scrape(self, groups: list[ProductGroupConfig]) -> list[ProductCandidate]:
        candidates: dict[tuple[str, str], ProductCandidate] = {}

        for group in groups:
            for alias in group.aliases:
                try:
                    html_text = self.get_text(f"{self.store.base_url}/search/?q={quote_plus(alias)}")
                    if self.is_protective_page(html_text):
                        raise ProtectiveFlowError("protective page was returned")
                    products = self._parse_products(html_text)
                except ProtectiveFlowError as exc:
                    self.logger.warning("DNS stopped: %s", exc)
                    return list(candidates.values())
                except ScraperError as exc:
                    self.logger.warning("DNS search failed for %s: %s", alias, exc)
                    break

                for item in products:
                    candidate = self.candidate_from_raw(
                        group,
                        title=item["title"],
                        url=item["url"],
                        price=item.get("price"),
                        old_price=item.get("old_price"),
                        external_id=item.get("external_id"),
                        in_stock=item.get("in_stock", True),
                        seller="DNS",
                        raw_payload=item,
                    )
                    if not candidate:
                        continue
                    key = (candidate.group_id, candidate.external_id)
                    candidates.setdefault(key, candidate)
                    if self._group_count(candidates, group.id) >= self.max_results:
                        break
                if self._group_count(candidates, group.id) >= self.max_results:
                    break

        return list(candidates.values())

    def _parse_products(self, html_text: str) -> list[dict[str, Any]]:
        if BeautifulSoup is not None:
            products = self._parse_with_bs4(html_text)
            if products:
                return products
        return self._parse_with_regex(html_text)

    def _parse_with_bs4(self, html_text: str) -> list[dict[str, Any]]:
        soup = BeautifulSoup(html_text, "html.parser")
        result: list[dict[str, Any]] = []
        cards = soup.select(".catalog-product, [data-code][class*=catalog-product]")
        for card in cards:
            title_el = card.select_one(
                ".catalog-product__name, .catalog-product__name span, a.catalog-product__name"
            )
            link_el = card.select_one("a.catalog-product__name, a[href*='/product/']")
            price_el = card.select_one(".product-buy__price, .catalog-product__price, [class*=price]")
            if not title_el or not link_el:
                continue
            title = title_el.get_text(" ", strip=True)
            price = price_to_float(price_el.get_text(" ", strip=True) if price_el else None)
            result.append(
                {
                    "title": title,
                    "url": link_el.get("href", ""),
                    "price": price,
                    "old_price": None,
                    "external_id": card.get("data-code") or link_el.get("href", ""),
                    "in_stock": price is not None,
                }
            )
        return result

    def _parse_with_regex(self, html_text: str) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        pattern = re.compile(
            r'<a[^>]+href=["\'](?P<href>[^"\']+)["\'][^>]*class=["\'][^"\']*catalog-product__name[^"\']*["\'][^>]*>'
            r"(?P<title>.*?)</a>.*?"
            r'(?:product-buy__price|catalog-product__price)[^>]*>(?P<price>.*?)<',
            flags=re.IGNORECASE | re.DOTALL,
        )
        for match in pattern.finditer(html_text):
            title = re.sub(r"<[^>]+>", " ", match.group("title"))
            title = re.sub(r"\s+", " ", title).strip()
            price = price_to_float(match.group("price"))
            result.append(
                {
                    "title": title,
                    "url": match.group("href"),
                    "price": price,
                    "old_price": None,
                    "external_id": match.group("href"),
                    "in_stock": price is not None,
                }
            )
        return result

    @staticmethod
    def _group_count(candidates: dict[tuple[str, str], ProductCandidate], group_id: str) -> int:
        return sum(1 for candidate in candidates.values() if candidate.group_id == group_id)
