from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from typing import Any

from pc_price_tracker.config import ProductGroupConfig, RequestConfig, StoreConfig, TrackerConfig
from pc_price_tracker.models import ProductCandidate, utc_now
from pc_price_tracker.normalize import extract_vendor, matches_group, price_to_float, stable_external_id

try:
    import requests
except ModuleNotFoundError:  # pragma: no cover - exercised in minimal environments.
    requests = None  # type: ignore


class ScraperError(RuntimeError):
    pass


class ProtectiveFlowError(ScraperError):
    """Raised when a store returns CAPTCHA, anti-bot, auth, or rate-limit responses."""


class BaseScraper(ABC):
    store_id: str

    def __init__(self, config: TrackerConfig, store: StoreConfig):
        self.config = config
        self.store = store
        self.request = config.request
        self.logger = logging.getLogger(f"pc_price_tracker.scrapers.{store.id}")
        self.max_results = store.max_results or config.results_per_store
        self.delay_seconds = store.delay_seconds or config.request.delay_seconds

    @abstractmethod
    def scrape(self, groups: list[ProductGroupConfig]) -> list[ProductCandidate]:
        raise NotImplementedError

    def headers(self) -> dict[str, str]:
        return {
            "User-Agent": self.request.user_agent,
            "Accept": "text/html,application/json;q=0.9,*/*;q=0.8",
            "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.7",
            "Connection": "keep-alive",
        }

    def get_text(self, url: str, **kwargs: Any) -> str:
        response = self._get(url, **kwargs)
        return response.text

    def get_json(self, url: str, **kwargs: Any) -> dict[str, Any]:
        response = self._get(url, **kwargs)
        try:
            return response.json()
        except ValueError as exc:
            raise ScraperError(f"Non-JSON response from {url}") from exc

    def _get(self, url: str, **kwargs: Any):
        if requests is None:
            raise ScraperError("requests is not installed; run pip install -r requirements.txt")

        headers = {**self.headers(), **kwargs.pop("headers", {})}
        attempts = 2 if self.request.retry_on_429 else 1
        response = None

        for attempt in range(attempts):
            time.sleep(max(self.delay_seconds, 0))
            try:
                response = requests.get(
                    url,
                    headers=headers,
                    timeout=self.request.timeout_seconds,
                    **kwargs,
                )
            except requests.RequestException as exc:  # type: ignore[union-attr]
                raise ScraperError(str(exc)) from exc

            if response.status_code != 429 or attempt + 1 >= attempts:
                break

            retry_after = self._retry_after_seconds(response)
            self.logger.warning(
                "%s returned HTTP 429; waiting %s seconds before one retry",
                self.store.name,
                retry_after,
            )
            time.sleep(retry_after)

        if response is None:
            raise ScraperError(f"{self.store.name} returned no response")

        if response.status_code in {401, 403, 429}:
            raise ProtectiveFlowError(
                f"{self.store.name} returned HTTP {response.status_code}; protective flow is not bypassed"
            )
        if response.status_code >= 400:
            raise ScraperError(f"{self.store.name} returned HTTP {response.status_code}")
        return response

    def _retry_after_seconds(self, response) -> int:
        raw = (
            response.headers.get("Retry-After")
            or response.headers.get("X-Ratelimit-Retry")
            or response.headers.get("X-RateLimit-Retry")
            or response.headers.get("X-Ratelimit-Reset")
        )
        try:
            seconds = int(float(raw)) if raw is not None else self.request.retry_429_default_seconds
        except ValueError:
            seconds = self.request.retry_429_default_seconds
        return max(1, min(seconds, self.request.retry_429_max_seconds))

    def candidate_from_raw(
        self,
        group: ProductGroupConfig,
        title: str,
        url: str,
        price: object,
        *,
        old_price: object = None,
        external_id: str | None = None,
        vendor: str | None = None,
        in_stock: bool = True,
        seller: str | None = None,
        raw_payload: dict[str, Any] | None = None,
    ) -> ProductCandidate | None:
        if not title or not matches_group(title, group, self.config.global_exclude):
            return None

        parsed_price = price_to_float(price)
        parsed_old_price = price_to_float(old_price)
        product_url = self.absolute_url(url)
        product_id = external_id or stable_external_id(self.store.id, product_url, title)

        return ProductCandidate(
            group_id=group.id,
            store=self.store.name,
            title=title.strip(),
            vendor=vendor or extract_vendor(title, self.config.vendors),
            url=product_url,
            external_id=str(product_id),
            price=parsed_price,
            old_price=parsed_old_price,
            currency=str(self.config.region.get("currency", "RUB")),
            in_stock=in_stock and parsed_price is not None,
            seller=seller,
            raw_payload=raw_payload or {},
            checked_at=utc_now(),
        )

    def absolute_url(self, url: str) -> str:
        if url.startswith("http://") or url.startswith("https://"):
            return url
        base = self.store.base_url.rstrip("/")
        if not url.startswith("/"):
            url = "/" + url
        return base + url

    @staticmethod
    def is_protective_page(text: str) -> bool:
        lowered = text.casefold()
        return any(token in lowered for token in ["captcha", "robot check", "доступ ограничен", "проверка"])
