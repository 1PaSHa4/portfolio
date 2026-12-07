from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

from pc_price_tracker.config import ProductGroupConfig, StoreConfig, TrackerConfig
from pc_price_tracker.models import ProductCandidate
from pc_price_tracker.normalize import price_to_float
from pc_price_tracker.scrapers.base import BaseScraper, ProtectiveFlowError, ScraperError


PROTECTION_MARKERS = [
    "captcha",
    "cloudflare",
    "access denied",
    "доступ ограничен",
    "проверка",
    "подтвердите",
    "робот",
    "robot",
    "429",
    "403",
]


class BrowserAssistedScraper:
    """Headful Playwright scraper that parses pages already rendered in a real browser.

    It does not bypass CAPTCHA, authorization, rate limits, or protective flows. When a
    protective page appears, it waits for a configured human-check window and then skips
    that store if the page is still protected.
    """

    def __init__(self, config: TrackerConfig):
        self.config = config
        self.browser_config = dict(config.raw.get("browser", {}))
        self.logger = logging.getLogger("pc_price_tracker.scrapers.browser")

    def scrape(self, stores: list[StoreConfig], groups: list[ProductGroupConfig]) -> list[ProductCandidate]:
        try:
            from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
            from playwright.sync_api import sync_playwright
        except ModuleNotFoundError as exc:
            raise ScraperError(
                "Playwright is not installed. Run: python -m pip install playwright && "
                "python -m playwright install chromium"
            ) from exc

        profile_dir = self._profile_dir()
        profile_dir.mkdir(parents=True, exist_ok=True)
        headless = bool(self.browser_config.get("headless", False))
        timeout_ms = int(float(self.browser_config.get("navigation_timeout_seconds", 45)) * 1000)

        candidates: list[ProductCandidate] = []
        try:
            with sync_playwright() as playwright:
                context = playwright.chromium.launch_persistent_context(
                    str(profile_dir),
                    headless=headless,
                    locale="ru-RU",
                    user_agent=self.config.request.user_agent,
                    viewport={"width": 1440, "height": 950},
                )
                try:
                    for store in stores:
                        page = context.new_page()
                        try:
                            candidates.extend(self._scrape_store(page, store, groups, PlaywrightTimeoutError))
                        finally:
                            if not page.is_closed():
                                page.close()
                finally:
                    context.close()
        except Exception as exc:  # noqa: BLE001 - present a setup-friendly error for missing browser binaries.
            text = str(exc)
            if "Executable doesn't exist" in text or "playwright install" in text:
                raise ScraperError(
                    "Playwright browser is not installed. Run: python -m playwright install chromium"
                ) from exc
            raise
        return candidates

    def _scrape_store(self, page, store: StoreConfig, groups: list[ProductGroupConfig], timeout_error) -> list[ProductCandidate]:
        self.logger.info("Browser scraping %s", store.name)
        adapter = BrowserStoreAdapter(self.config, store)
        candidates: dict[tuple[str, str], ProductCandidate] = {}
        max_results = store.max_results or self.config.results_per_store

        for group in groups:
            for alias in group.aliases:
                if self._group_count(candidates, group.id) >= max_results:
                    break
                url = search_url(store, alias)
                try:
                    response = page.goto(url, wait_until="domcontentloaded")
                    self._handle_bad_status(response, store)
                    self._settle_page(page)
                    self._handle_protection(page, store)
                    self._scroll(page)
                    raw_items = extract_items(page, store.id)
                except ProtectiveFlowError as exc:
                    self.logger.warning("%s stopped in browser mode: %s", store.name, exc)
                    return list(candidates.values())
                except timeout_error as exc:
                    self.logger.warning("%s timed out for %s: %s", store.name, alias, exc)
                    continue
                except Exception as exc:  # noqa: BLE001 - one search query must not abort the store.
                    self.logger.warning("%s browser search failed for %s: %s", store.name, alias, exc)
                    continue

                for item in raw_items:
                    candidate = adapter.candidate_from_raw(
                        group,
                        title=item.get("title", ""),
                        url=item.get("url", ""),
                        price=item.get("price"),
                        old_price=item.get("old_price"),
                        external_id=item.get("external_id"),
                        vendor=item.get("vendor"),
                        in_stock=item.get("in_stock", True),
                        seller=item.get("seller") or store.name,
                        raw_payload={"source": "browser", **item},
                    )
                    if not candidate:
                        continue
                    key = (candidate.group_id, candidate.external_id)
                    candidates.setdefault(key, candidate)
                    if self._group_count(candidates, group.id) >= max_results:
                        break

        self.logger.info("%s browser mode: %d matching candidates", store.name, len(candidates))
        return list(candidates.values())

    def _profile_dir(self) -> Path:
        configured = self.browser_config.get("profile_dir", "data/browser_profile")
        path = Path(configured)
        if path.is_absolute():
            return path
        return (self.config.path.parent / path).resolve()

    def _settle_page(self, page) -> None:
        wait_ms = int(float(self.browser_config.get("page_pause_seconds", 2.0)) * 1000)
        page.wait_for_timeout(wait_ms)

    def _scroll(self, page) -> None:
        steps = int(self.browser_config.get("scroll_steps", 5))
        pause_ms = int(float(self.browser_config.get("scroll_pause_seconds", 1.0)) * 1000)
        for _ in range(max(steps, 0)):
            page.mouse.wheel(0, 1600)
            page.wait_for_timeout(pause_ms)

    def _handle_protection(self, page, store: StoreConfig) -> None:
        if not is_protective_page(page):
            return
        seconds = int(self.browser_config.get("human_check_seconds", 90))
        if seconds > 0:
            self.logger.warning(
                "%s shows a protective page. If it is a normal browser check, resolve it in the opened browser; waiting %s seconds.",
                store.name,
                seconds,
            )
            page.wait_for_timeout(seconds * 1000)
        if is_protective_page(page):
            raise ProtectiveFlowError("protective page is still visible")

    @staticmethod
    def _handle_bad_status(response, store: StoreConfig) -> None:
        if response is None:
            return
        status = response.status
        if status in {401, 403, 429}:
            raise ProtectiveFlowError(f"{store.name} returned HTTP {status}")
        if status >= 500:
            raise ScraperError(f"{store.name} returned HTTP {status}")

    @staticmethod
    def _group_count(candidates: dict[tuple[str, str], ProductCandidate], group_id: str) -> int:
        return sum(1 for candidate in candidates.values() if candidate.group_id == group_id)


class BrowserStoreAdapter(BaseScraper):
    store_id = "browser"

    def scrape(self, groups: list[ProductGroupConfig]) -> list[ProductCandidate]:
        raise NotImplementedError("BrowserStoreAdapter only converts rendered card payloads")


def search_url(store: StoreConfig, query: str) -> str:
    encoded = quote_plus(query)
    if store.id == "wildberries":
        return f"https://www.wildberries.ru/catalog/0/search.aspx?search={encoded}"
    if store.id == "ozon":
        return f"https://www.ozon.ru/search/?text={encoded}&from_global=true"
    if store.id == "dns":
        return f"https://www.dns-shop.ru/search/?q={encoded}"
    return f"{store.base_url.rstrip('/')}/search/?q={encoded}"


def is_protective_page(page) -> bool:
    try:
        title = page.title()
    except Exception:  # noqa: BLE001
        title = ""
    try:
        text = page.locator("body").inner_text(timeout=3000)
    except Exception:  # noqa: BLE001
        text = ""
    lowered = f"{title}\n{text[:4000]}".casefold()
    return any(marker in lowered for marker in PROTECTION_MARKERS)


def extract_items(page, store_id: str) -> list[dict[str, Any]]:
    if store_id == "dns":
        return _extract_dns(page)
    if store_id == "wildberries":
        return _extract_wildberries(page)
    if store_id == "ozon":
        return _extract_ozon(page)
    return _extract_generic(page)


def _extract_dns(page) -> list[dict[str, Any]]:
    return page.evaluate(
        """
        () => {
          function clean(value) { return String(value || '').replace(/\\s+/g, ' ').trim(); }
          function extractPrices(value) {
            const matches = Array.from(String(value || '').matchAll(/(\\d[\\d\\s]{2,})(?:\\s*(?:₽|руб|р\\b))/gi));
            return matches.map((m) => Number(m[1].replace(/\\s+/g, ''))).filter((n) => n > 1000);
          }
          return Array.from(document.querySelectorAll('.catalog-product')).map((card) => {
            const link = card.querySelector('a.catalog-product__name, a[href*="/product/"]');
            const title = clean(link?.innerText || link?.textContent || '');
            const priceText = clean(card.querySelector('.product-buy__price, .catalog-product__price, [class*="price"]')?.innerText || '');
            const prices = extractPrices(priceText || card.innerText || '');
            return {
              title,
              url: link?.href || '',
              price: prices[0] || null,
              old_price: prices[1] || null,
              external_id: card.getAttribute('data-code') || link?.href || '',
              in_stock: Boolean(prices[0])
            };
          }).filter((item) => item.title && item.url);
        }
        """
    )


def _extract_wildberries(page) -> list[dict[str, Any]]:
    return page.evaluate(
        """
        () => {
          function clean(value) { return String(value || '').replace(/^\\/\\s*/, '').replace(/\\s+/g, ' ').trim(); }
          function extractPrices(value) {
            const matches = Array.from(String(value || '').matchAll(/(\\d[\\d\\s]{2,})(?:\\s*(?:₽|руб|р\\b))/gi));
            return matches.map((m) => Number(m[1].replace(/\\s+/g, ''))).filter((n) => n > 1000);
          }
          return Array.from(document.querySelectorAll('article.product-card, .product-card, [data-nm-id]')).map((card) => {
            const link = card.querySelector('a.product-card__link, a[href*="/catalog/"][href*="/detail"]');
            const brand = clean(card.querySelector('.product-card__brand')?.innerText || '');
            const name = clean(card.querySelector('.product-card__name')?.innerText || link?.innerText || '');
            const title = clean(`${brand} ${name}`) || clean(card.innerText.split('\\n').slice(0, 3).join(' '));
            const priceText = clean(card.querySelector('.price__lower-price, .price__wrap, [class*="price"]')?.innerText || '');
            const prices = extractPrices(priceText || card.innerText || '');
            return {
              title,
              vendor: brand || null,
              url: link?.href || '',
              price: prices[0] || null,
              old_price: prices[1] || null,
              external_id: card.getAttribute('data-nm-id') || (link?.href || '').match(/catalog\\/(\\d+)/)?.[1] || link?.href || '',
              in_stock: Boolean(prices[0])
            };
          }).filter((item) => item.title && item.url);
        }
        """
    )


def _extract_ozon(page) -> list[dict[str, Any]]:
    items = page.evaluate(
        """
        () => {
          function closestCard(node) {
            let current = node;
            for (let i = 0; i < 6 && current; i += 1) {
              const text = current.innerText || '';
              if (text.length > 40 && text.length < 1600 && /(?:₽|руб|р\\b)/i.test(text)) return current;
              current = current.parentElement;
            }
            return node.parentElement;
          }
          function titleFrom(link, card) {
            const candidates = [
              link.getAttribute('title'),
              link.getAttribute('aria-label'),
              link.innerText,
              card?.querySelector('img[alt]')?.getAttribute('alt'),
              card?.innerText?.split('\\n').find((line) => line.length > 15 && !/(?:₽|руб|р\\b|скид|балл)/i.test(line))
            ];
            return clean(candidates.find(Boolean) || '');
          }
          function clean(value) { return String(value || '').replace(/\\s+/g, ' ').trim(); }
          function extractPrices(value) {
            const matches = Array.from(String(value || '').matchAll(/(\\d[\\d\\s]{2,})(?:\\s*(?:₽|руб|р\\b))/gi));
            const prices = matches.map((m) => Number(m[1].replace(/\\s+/g, ''))).filter((n) => n > 1000);
            return Array.from(new Set(prices));
          }

          const anchors = Array.from(document.querySelectorAll('a[href*="/product/"]'));
          const seen = new Set();
          const out = [];
          for (const link of anchors) {
            const href = link.href.split('?')[0];
            if (!href || seen.has(href)) continue;
            seen.add(href);
            const card = closestCard(link);
            const title = titleFrom(link, card);
            const prices = extractPrices((card?.innerText || link.innerText || ''));
            if (!title || !prices.length) continue;
            out.push({
              title,
              url: href,
              price: prices[0] || null,
              old_price: prices[1] || null,
              external_id: href.match(/-(\\d+)\\/?$/)?.[1] || href,
              in_stock: true,
              seller: 'Ozon'
            });
          }
          return out;
        }
        """
    )
    return _dedupe_ozon_items(items)


def _extract_generic(page) -> list[dict[str, Any]]:
    items = page.evaluate(
        """
        () => {
          function clean(value) { return String(value || '').replace(/\\s+/g, ' ').trim(); }
          function extractPrices(value) {
            const matches = Array.from(String(value || '').matchAll(/(\\d[\\d\\s]{2,})(?:\\s*(?:₽|руб|р\\b))/gi));
            return matches.map((m) => Number(m[1].replace(/\\s+/g, ''))).filter((n) => n > 1000);
          }
          return Array.from(document.querySelectorAll('a[href]')).map((link) => {
            const card = link.closest('article, li, [data-card], [class*="card"], [class*="product"]') || link.parentElement;
            const title = clean(link.innerText || link.textContent || link.getAttribute('title') || '');
            const prices = extractPrices(card?.innerText || link.innerText || '');
            return { title, url: link.href, price: prices[0] || null, old_price: prices[1] || null, external_id: link.href, in_stock: Boolean(prices[0]) };
          }).filter((item) => item.title && item.url && item.price);
        }
        """
    )
    return items


def _dedupe_ozon_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in items:
        url = str(item.get("url") or "")
        if url in seen:
            continue
        seen.add(url)
        item["price"] = price_to_float(item.get("price"))
        item["old_price"] = price_to_float(item.get("old_price"))
        result.append(item)
    return result
