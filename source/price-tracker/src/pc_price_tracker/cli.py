from __future__ import annotations

import argparse
import logging
from pathlib import Path

from .config import StoreConfig, TrackerConfig, load_config
from .db import init_db, save_candidates
from .export_excel import export_to_excel
from .import_csv import import_price_csv
from .models import ProductCandidate
from .scrapers import DnsScraper, OzonScraper, WildberriesScraper
from .scrapers.browser import BrowserAssistedScraper


SCRAPER_CLASSES = {
    "dns": DnsScraper,
    "wildberries": WildberriesScraper,
    "ozon": OzonScraper,
}


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    setup_logging(args.log_level)

    config = load_config(args.config)
    if args.db:
        config.database_path = Path(args.db).resolve()
    if args.output:
        config.output_excel_path = Path(args.output).resolve()
    if args.stores:
        selected = {value.strip().casefold() for value in args.stores.split(",") if value.strip()}
        config.stores = [
            store
            for store in config.stores
            if store.id.casefold() in selected or store.name.casefold() in selected
        ]
        if not config.stores:
            raise SystemExit(f"No stores matched --stores={args.stores!r}")

    if args.command == "scrape":
        scrape_browser(config) if args.browser else scrape(config)
    elif args.command == "import-csv":
        import_csv(config, Path(args.input_csv), export_after=args.export_after_import)
    elif args.command == "export":
        export(config)
    elif args.command == "run":
        scrape_browser(config) if args.browser else scrape(config)
        export(config)
    else:
        parser.print_help()
        return 2
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="PC parts price tracker")
    parser.add_argument("command", choices=["scrape", "import-csv", "export", "run"], help="Action to run")
    parser.add_argument("--config", default=None, help="Path to config.yml")
    parser.add_argument("--db", default=None, help="Override SQLite database path")
    parser.add_argument("--output", default=None, help="Override Excel output path")
    parser.add_argument(
        "--stores",
        default=None,
        help="Comma-separated store ids/names to run, e.g. wildberries,ozon",
    )
    parser.add_argument("--input-csv", default="data/manual_prices.csv", help="CSV file for import-csv")
    parser.add_argument(
        "--browser",
        action="store_true",
        help="Use headful Playwright browser-assisted scraping for scrape/run",
    )
    parser.add_argument(
        "--export-after-import",
        action="store_true",
        help="Export Excel immediately after import-csv",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging verbosity",
    )
    return parser


def setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def scrape(config: TrackerConfig) -> list[ProductCandidate]:
    logger = logging.getLogger("pc_price_tracker.cli")
    init_db(config.database_path)
    all_candidates: list[ProductCandidate] = []

    for store in config.enabled_stores():
        scraper_cls = SCRAPER_CLASSES.get(store.id)
        if scraper_cls is None:
            logger.warning("No scraper registered for store %s", store.id)
            continue
        logger.info("Scraping %s", store.name)
        try:
            candidates = _scrape_store(config, store)
        except Exception as exc:  # noqa: BLE001 - a single broken store must not stop the run.
            logger.exception("%s failed: %s", store.name, exc)
            continue
        logger.info("%s: %d matching candidates", store.name, len(candidates))
        all_candidates.extend(candidates)

    if all_candidates:
        save_candidates(config.database_path, all_candidates)
        logger.info("Saved %d price snapshots to %s", len(all_candidates), config.database_path)
    else:
        logger.warning("No candidates collected; database schema is ready but no snapshots were added")
    return all_candidates


def _scrape_store(config: TrackerConfig, store: StoreConfig) -> list[ProductCandidate]:
    scraper_cls = SCRAPER_CLASSES[store.id]
    scraper = scraper_cls(config, store)
    return scraper.scrape(config.groups)


def scrape_browser(config: TrackerConfig) -> list[ProductCandidate]:
    logger = logging.getLogger("pc_price_tracker.cli")
    init_db(config.database_path)
    scraper = BrowserAssistedScraper(config)
    try:
        candidates = scraper.scrape(config.enabled_stores(), config.groups)
    except Exception as exc:  # noqa: BLE001 - browser setup errors should be clear and non-mysterious.
        logger.error("Browser-assisted scraping failed: %s", exc)
        raise

    if candidates:
        save_candidates(config.database_path, candidates)
        logger.info("Saved %d browser price snapshots to %s", len(candidates), config.database_path)
    else:
        logger.warning("Browser mode collected no candidates")
    return candidates


def export(config: TrackerConfig) -> Path:
    logger = logging.getLogger("pc_price_tracker.cli")
    init_db(config.database_path)
    output = export_to_excel(config.database_path, config.output_excel_path, config)
    logger.info("Excel exported to %s", output)
    return output


def import_csv(config: TrackerConfig, input_csv: Path, *, export_after: bool = False) -> list[ProductCandidate]:
    logger = logging.getLogger("pc_price_tracker.cli")
    csv_path = input_csv if input_csv.is_absolute() else config.path.parent / input_csv
    candidates = import_price_csv(csv_path, config)
    if not candidates:
        logger.warning("No valid rows imported from %s", csv_path)
    else:
        save_candidates(config.database_path, candidates)
        logger.info("Imported %d snapshots from %s", len(candidates), csv_path)
    if export_after:
        export(config)
    return candidates
