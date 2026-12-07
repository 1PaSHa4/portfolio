from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(slots=True)
class ProductGroupConfig:
    id: str
    display_name: str
    category: str
    aliases: list[str]
    target_price: float | None = None
    include_regex: str | None = None
    include_all: list[str] = field(default_factory=list)
    include_any: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)


@dataclass(slots=True)
class StoreConfig:
    id: str
    name: str
    enabled: bool = True
    base_url: str = ""
    max_results: int | None = None
    delay_seconds: float | None = None
    region: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class RequestConfig:
    user_agent: str
    timeout_seconds: int = 20
    delay_seconds: float = 2.0
    retry_on_429: bool = True
    retry_429_default_seconds: int = 30
    retry_429_max_seconds: int = 90


@dataclass(slots=True)
class TrackerConfig:
    path: Path
    database_path: Path
    output_excel_path: Path
    request: RequestConfig
    region: dict[str, Any]
    stores: list[StoreConfig]
    groups: list[ProductGroupConfig]
    global_exclude: list[str]
    vendors: list[str]
    results_per_store: int
    raw: dict[str, Any]

    def enabled_stores(self) -> list[StoreConfig]:
        return [store for store in self.stores if store.enabled]

    def group_by_id(self) -> dict[str, ProductGroupConfig]:
        return {group.id: group for group in self.groups}

    def store_by_id(self) -> dict[str, StoreConfig]:
        return {store.id: store for store in self.stores}


def default_config_path() -> Path:
    cwd_config = Path.cwd() / "config.yml"
    if cwd_config.exists():
        return cwd_config
    return Path(__file__).resolve().parents[2] / "config.yml"


def load_config(path: str | Path | None = None) -> TrackerConfig:
    config_path = Path(path) if path else default_config_path()
    config_path = config_path.resolve()
    raw = _load_mapping(config_path)
    base_dir = config_path.parent

    data = raw.get("data", {})
    request = raw.get("request", {})
    limits = raw.get("limits", {})

    stores = [_store_from_dict(item, limits) for item in raw.get("stores", [])]
    groups = [_group_from_dict(item) for item in raw.get("groups", [])]

    if not groups:
        raise ValueError("config.yml must contain at least one product group")
    if not stores:
        raise ValueError("config.yml must contain at least one store")

    return TrackerConfig(
        path=config_path,
        database_path=_resolve_path(base_dir, data.get("database", "data/price_history.sqlite")),
        output_excel_path=_resolve_path(
            base_dir, data.get("output_excel", "output/pc_price_tracker_generated.xlsx")
        ),
        request=RequestConfig(
            user_agent=request.get("user_agent", "PCPriceTracker/0.1"),
            timeout_seconds=int(request.get("timeout_seconds", 20)),
            delay_seconds=float(request.get("delay_seconds", 2.0)),
            retry_on_429=bool(request.get("retry_on_429", True)),
            retry_429_default_seconds=int(request.get("retry_429_default_seconds", 30)),
            retry_429_max_seconds=int(request.get("retry_429_max_seconds", 90)),
        ),
        region=dict(raw.get("region", {})),
        stores=stores,
        groups=groups,
        global_exclude=list(raw.get("global_exclude", [])),
        vendors=list(raw.get("vendors", [])),
        results_per_store=int(limits.get("results_per_store", 8)),
        raw=raw,
    )


def _resolve_path(base_dir: Path, value: str | Path) -> Path:
    path = Path(value)
    if path.is_absolute():
        return path
    return (base_dir / path).resolve()


def _load_mapping(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    try:
        import yaml  # type: ignore

        loaded = yaml.safe_load(text)
    except ModuleNotFoundError:
        loaded = json.loads(text)

    if not isinstance(loaded, dict):
        raise ValueError(f"{path} must contain a mapping at the top level")
    return loaded


def _store_from_dict(item: dict[str, Any], limits: dict[str, Any]) -> StoreConfig:
    known = {"id", "name", "enabled", "base_url", "max_results", "delay_seconds", "region"}
    return StoreConfig(
        id=str(item["id"]),
        name=str(item.get("name", item["id"])),
        enabled=bool(item.get("enabled", True)),
        base_url=str(item.get("base_url", "")),
        max_results=int(item.get("max_results", limits.get("results_per_store", 8))),
        delay_seconds=float(item["delay_seconds"]) if item.get("delay_seconds") is not None else None,
        region=item.get("region"),
        extra={key: value for key, value in item.items() if key not in known},
    )


def _group_from_dict(item: dict[str, Any]) -> ProductGroupConfig:
    return ProductGroupConfig(
        id=str(item["id"]),
        display_name=str(item.get("display_name", item["id"])),
        category=str(item.get("category", "")),
        aliases=[str(value) for value in item.get("aliases", [])],
        target_price=float(item["target_price"]) if item.get("target_price") is not None else None,
        include_regex=item.get("include_regex"),
        include_all=[str(value) for value in item.get("include_all", [])],
        include_any=[str(value) for value in item.get("include_any", [])],
        exclude=[str(value) for value in item.get("exclude", [])],
    )
