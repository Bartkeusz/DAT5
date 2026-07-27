"""SQLite persistence layer.

Three tables, as small as the job requires:

* ``price_history`` - every successful measurement
* ``alerts``        - deals that were detected (with the reason)
* ``push_subscriptions`` - Web Push endpoints registered by the PWA

Every call opens its own connection: SQLite connections are not shareable
between threads and the scheduler, the API and the manual check all run in
different threads.  WAL mode keeps concurrent readers/writers happy.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterator

from .config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS price_history (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    product   TEXT    NOT NULL,
    shop      TEXT    NOT NULL,
    price     REAL    NOT NULL,
    timestamp TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_history_product_time ON price_history (product, timestamp);
CREATE INDEX IF NOT EXISTS idx_history_lookup ON price_history (product, shop, timestamp);

CREATE TABLE IF NOT EXISTS alerts (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    product        TEXT    NOT NULL,
    shop           TEXT    NOT NULL,
    price          REAL    NOT NULL,
    reason         TEXT    NOT NULL,
    timestamp      TEXT    NOT NULL,
    url            TEXT,
    previous_price REAL
);
CREATE INDEX IF NOT EXISTS idx_alerts_time ON alerts (timestamp);
CREATE INDEX IF NOT EXISTS idx_alerts_dedup ON alerts (product, shop, price, timestamp);

CREATE TABLE IF NOT EXISTS push_subscriptions (
    endpoint   TEXT PRIMARY KEY,
    keys       TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def parse_iso(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


@contextmanager
def connect(path: Path | None = None) -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(path or DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=10000")
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db(path: Path | None = None) -> None:
    with connect(path) as conn:
        conn.executescript(SCHEMA)


# --------------------------------------------------------------------------
# price_history
# --------------------------------------------------------------------------
def record_price(product: str, shop: str, price: Decimal | float, when: datetime | None = None) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO price_history (product, shop, price, timestamp) VALUES (?, ?, ?, ?)",
            (product, shop, float(price), iso(when or utc_now())),
        )


def latest_price(product: str, shop: str) -> sqlite3.Row | None:
    with connect() as conn:
        return conn.execute(
            "SELECT price, timestamp FROM price_history WHERE product = ? AND shop = ?"
            " ORDER BY timestamp DESC, id DESC LIMIT 1",
            (product, shop),
        ).fetchone()


def latest_prices(product: str) -> dict[str, dict[str, Any]]:
    """Newest measurement per shop for one product."""
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT h.shop, h.price, h.timestamp
            FROM price_history h
            JOIN (
                SELECT shop, MAX(timestamp) AS ts FROM price_history
                WHERE product = ? GROUP BY shop
            ) newest ON newest.shop = h.shop AND newest.ts = h.timestamp
            WHERE h.product = ?
            GROUP BY h.shop
            """,
            (product, product),
        ).fetchall()
    return {r["shop"]: {"price": r["price"], "timestamp": r["timestamp"]} for r in rows}


def history(product: str, days: int = 30, shop: str | None = None) -> list[dict[str, Any]]:
    since = iso(utc_now() - timedelta(days=days))
    sql = "SELECT shop, price, timestamp FROM price_history WHERE product = ? AND timestamp >= ?"
    params: list[Any] = [product, since]
    if shop:
        sql += " AND shop = ?"
        params.append(shop)
    sql += " ORDER BY timestamp ASC"
    with connect() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def prices_since(product: str, shop: str, days: int) -> list[float]:
    since = iso(utc_now() - timedelta(days=days))
    with connect() as conn:
        rows = conn.execute(
            "SELECT price FROM price_history WHERE product = ? AND shop = ? AND timestamp >= ?"
            " ORDER BY timestamp ASC",
            (product, shop, since),
        ).fetchall()
    return [float(r["price"]) for r in rows]


def price_at_or_before(product: str, shop: str, when: datetime) -> float | None:
    """Price recorded closest before ``when`` - used for the 7-day trend."""
    with connect() as conn:
        row = conn.execute(
            "SELECT price FROM price_history WHERE product = ? AND shop = ? AND timestamp <= ?"
            " ORDER BY timestamp DESC LIMIT 1",
            (product, shop, iso(when)),
        ).fetchone()
    return float(row["price"]) if row else None


def rename_product(old: str, new: str) -> None:
    with connect() as conn:
        conn.execute("UPDATE price_history SET product = ? WHERE product = ?", (new, old))
        conn.execute("UPDATE alerts SET product = ? WHERE product = ?", (new, old))


def delete_product_data(product: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM price_history WHERE product = ?", (product,))
        conn.execute("DELETE FROM alerts WHERE product = ?", (product,))


# --------------------------------------------------------------------------
# alerts
# --------------------------------------------------------------------------
def recent_duplicate_alert(product: str, shop: str, price: float, hours: int = 6) -> bool:
    """True when the very same alert (product + shop + price) fired recently."""
    since = iso(utc_now() - timedelta(hours=hours))
    with connect() as conn:
        row = conn.execute(
            "SELECT 1 FROM alerts WHERE product = ? AND shop = ? AND ABS(price - ?) < 0.005"
            " AND timestamp >= ? LIMIT 1",
            (product, shop, float(price), since),
        ).fetchone()
    return row is not None


def record_alert(
    product: str,
    shop: str,
    price: float,
    reason: str,
    url: str | None = None,
    previous_price: float | None = None,
    when: datetime | None = None,
) -> int:
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO alerts (product, shop, price, reason, timestamp, url, previous_price)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (product, shop, float(price), reason, iso(when or utc_now()), url, previous_price),
        )
        return int(cur.lastrowid)


def alerts(limit: int = 50, product: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM alerts"
    params: list[Any] = []
    if product:
        sql += " WHERE product = ?"
        params.append(product)
    sql += " ORDER BY timestamp DESC, id DESC LIMIT ?"
    params.append(int(limit))
    with connect() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


# --------------------------------------------------------------------------
# push_subscriptions
# --------------------------------------------------------------------------
def save_subscription(endpoint: str, keys: dict[str, str]) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO push_subscriptions (endpoint, keys, created_at) VALUES (?, ?, ?)"
            " ON CONFLICT(endpoint) DO UPDATE SET keys = excluded.keys",
            (endpoint, json.dumps(keys), iso(utc_now())),
        )


def delete_subscription(endpoint: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM push_subscriptions WHERE endpoint = ?", (endpoint,))


def subscriptions() -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT endpoint, keys FROM push_subscriptions").fetchall()
    return [{"endpoint": r["endpoint"], "keys": json.loads(r["keys"])} for r in rows]


def stats() -> dict[str, int]:
    with connect() as conn:
        return {
            "pomiary": conn.execute("SELECT COUNT(*) c FROM price_history").fetchone()["c"],
            "alerty": conn.execute("SELECT COUNT(*) c FROM alerts").fetchone()["c"],
            "subskrypcje": conn.execute("SELECT COUNT(*) c FROM push_subscriptions").fetchone()["c"],
        }
