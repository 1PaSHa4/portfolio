from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from datetime import date
from pathlib import Path

from .models import ProductCandidate
from .normalize import stable_external_id


SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    group_id TEXT NOT NULL,
    store TEXT NOT NULL,
    title TEXT NOT NULL,
    vendor TEXT,
    url TEXT,
    external_id TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    UNIQUE(group_id, store, external_id)
);

CREATE TABLE IF NOT EXISTS price_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    checked_at TEXT NOT NULL,
    price REAL,
    old_price REAL,
    currency TEXT NOT NULL DEFAULT 'RUB',
    in_stock INTEGER NOT NULL DEFAULT 1,
    seller TEXT,
    raw_payload_json TEXT
);

CREATE TABLE IF NOT EXISTS daily_summary (
    date TEXT NOT NULL,
    group_id TEXT NOT NULL,
    store TEXT NOT NULL,
    min_price REAL,
    avg_price REAL,
    found_count INTEGER NOT NULL DEFAULT 0,
    best_product_id INTEGER REFERENCES products(id) ON DELETE SET NULL,
    best_url TEXT,
    PRIMARY KEY (date, group_id, store)
);

CREATE INDEX IF NOT EXISTS idx_products_group_store ON products(group_id, store);
CREATE INDEX IF NOT EXISTS idx_snapshots_product_time ON price_snapshots(product_id, checked_at);
CREATE INDEX IF NOT EXISTS idx_daily_summary_group_store ON daily_summary(group_id, store, date);
"""


def connect(db_path: str | Path) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path_or_conn: str | Path | sqlite3.Connection) -> None:
    if isinstance(db_path_or_conn, sqlite3.Connection):
        db_path_or_conn.executescript(SCHEMA)
        db_path_or_conn.commit()
        return
    with connect(db_path_or_conn) as conn:
        conn.executescript(SCHEMA)
        conn.commit()


def save_candidates(db_path: str | Path, candidates: list[ProductCandidate]) -> int:
    with connect(db_path) as conn:
        init_db(conn)
        affected_dates: set[str] = set()
        for candidate in candidates:
            product_id = upsert_product(conn, candidate)
            insert_snapshot(conn, product_id, candidate)
            affected_dates.add(candidate.checked_at.date().isoformat())
        for day in affected_dates:
            refresh_daily_summary(conn, day)
        conn.commit()
    return len(candidates)


def upsert_product(conn: sqlite3.Connection, candidate: ProductCandidate) -> int:
    checked_at = candidate.checked_at.isoformat()
    external_id = candidate.external_id or stable_external_id(candidate.store, candidate.url, candidate.title)
    row = conn.execute(
        """
        SELECT id FROM products
        WHERE group_id = ? AND store = ? AND external_id = ?
        """,
        (candidate.group_id, candidate.store, external_id),
    ).fetchone()

    if row:
        conn.execute(
            """
            UPDATE products
            SET title = ?, vendor = ?, url = ?, last_seen_at = ?, is_active = 1
            WHERE id = ?
            """,
            (candidate.title, candidate.vendor, candidate.url, checked_at, row["id"]),
        )
        return int(row["id"])

    cur = conn.execute(
        """
        INSERT INTO products (
            group_id, store, title, vendor, url, external_id,
            first_seen_at, last_seen_at, is_active
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
        """,
        (
            candidate.group_id,
            candidate.store,
            candidate.title,
            candidate.vendor,
            candidate.url,
            external_id,
            checked_at,
            checked_at,
        ),
    )
    return int(cur.lastrowid)


def insert_snapshot(conn: sqlite3.Connection, product_id: int, candidate: ProductCandidate) -> int:
    cur = conn.execute(
        """
        INSERT INTO price_snapshots (
            product_id, checked_at, price, old_price, currency,
            in_stock, seller, raw_payload_json
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            product_id,
            candidate.checked_at.isoformat(),
            candidate.price,
            candidate.old_price,
            candidate.currency,
            1 if candidate.in_stock else 0,
            candidate.seller,
            json.dumps(candidate.raw_payload, ensure_ascii=False, default=str),
        ),
    )
    return int(cur.lastrowid)


def refresh_daily_summary(conn: sqlite3.Connection, summary_date: str | date) -> None:
    day = summary_date.isoformat() if isinstance(summary_date, date) else summary_date
    rows = conn.execute(
        """
        SELECT
            p.group_id,
            p.store,
            p.id AS product_id,
            p.url,
            s.price
        FROM price_snapshots s
        JOIN products p ON p.id = s.product_id
        WHERE date(s.checked_at) = ?
          AND s.price IS NOT NULL
          AND s.in_stock = 1
        """,
        (day,),
    ).fetchall()

    conn.execute("DELETE FROM daily_summary WHERE date = ?", (day,))

    buckets: dict[tuple[str, str], list[sqlite3.Row]] = defaultdict(list)
    for row in rows:
        buckets[(row["group_id"], row["store"])].append(row)

    for (group_id, store), items in buckets.items():
        prices = [float(item["price"]) for item in items if item["price"] is not None]
        if not prices:
            continue
        best = min(items, key=lambda item: float(item["price"]))
        conn.execute(
            """
            INSERT INTO daily_summary (
                date, group_id, store, min_price, avg_price,
                found_count, best_product_id, best_url
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                day,
                group_id,
                store,
                min(prices),
                sum(prices) / len(prices),
                len(prices),
                best["product_id"],
                best["url"],
            ),
        )


def count_rows(db_path: str | Path, table: str) -> int:
    if table not in {"products", "price_snapshots", "daily_summary"}:
        raise ValueError(f"Unexpected table name: {table}")
    with connect(db_path) as conn:
        init_db(conn)
        row = conn.execute(f"SELECT COUNT(*) AS count FROM {table}").fetchone()
        return int(row["count"])
