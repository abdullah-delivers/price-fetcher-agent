"""SQLite storage: parts, offers, append-only price history, verdicts.

The database file lives under data/ and is gitignored. History is
append-only — price-drop detection later depends on never rewriting it.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .catalog import CATALOG, Part
from .pricing import (
    MAX_PLAUSIBLE_PKR, MIN_PLAUSIBLE_PKR, SOURCES, Offer, Verdict,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS parts (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS offers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    part_id TEXT NOT NULL REFERENCES parts(id),
    store TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    price_pkr REAL NOT NULL,
    condition TEXT NOT NULL,
    in_stock INTEGER NOT NULL DEFAULT 1,
    warranty TEXT NOT NULL DEFAULT '',
    checked_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS price_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    part_id TEXT NOT NULL,
    store TEXT NOT NULL,
    price_pkr REAL NOT NULL,
    condition TEXT NOT NULL,
    checked_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    part_id TEXT NOT NULL,
    target_pkr REAL NOT NULL,
    condition TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    last_triggered_at TEXT
);
CREATE TABLE IF NOT EXISTS watchlist (
    part_id TEXT PRIMARY KEY,
    added_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS imported_posts (
    content_hash TEXT PRIMARY KEY,
    part_id TEXT NOT NULL,
    price_pkr REAL NOT NULL,
    source TEXT NOT NULL,
    origin TEXT NOT NULL DEFAULT '',
    imported_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sweep_cache (
    part_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    day TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (part_id, kind, day)
);
CREATE TABLE IF NOT EXISTS custom_parts (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    phrase TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS verdicts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    part_id TEXT NOT NULL,
    condition TEXT NOT NULL,
    status TEXT NOT NULL,
    n_stores INTEGER NOT NULL,
    median_pkr REAL,
    lowest_pkr REAL,
    lowest_store TEXT,
    lowest_band TEXT,
    created_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class PriceStore:
    def __init__(self, db_path: str | Path = "data/prices.db") -> None:
        self.db_path = Path(db_path)
        if self.db_path.parent != Path("."):
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self._migrate()
        self.conn.commit()

    def _migrate(self) -> None:
        """Additive migrations for older databases (safe to re-run).

        `source` distinguishes retailer/store prices from community
        (e.g. PPG / social-media) prices; they are charted as separate
        series and never merged into one median.
        """
        for table in ("offers", "price_history"):
            columns = {
                row["name"]
                for row in self.conn.execute(f"PRAGMA table_info({table})")
            }
            if "source" not in columns:
                self.conn.execute(
                    f"ALTER TABLE {table} ADD COLUMN source TEXT NOT NULL DEFAULT 'store'"
                )

    # ---- sweep cache (v19): one direct/store search per part
    # per day, so repeated questions never hammer stores/Reddit.
    def cache_get(self, part_id: str, kind: str, day: str):
        row = self.conn.execute(
            "SELECT payload FROM sweep_cache WHERE part_id=? "
            "AND kind=? AND day=?", (part_id, kind, day)).fetchone()
        if row is None:
            return None
        try:
            import json
            return json.loads(row["payload"])
        except ValueError:
            return None

    def cache_put(self, part_id: str, kind: str, day: str,
                  payload) -> None:
        import json
        self.conn.execute(
            "INSERT OR REPLACE INTO sweep_cache "
            "(part_id, kind, day, payload, created_at) "
            "VALUES (?,?,?,?,?)",
            (part_id, kind, day, json.dumps(payload), _now()))
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "PriceStore":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- parts ---------------------------------------------------------
    def upsert_part(self, part: Part) -> None:
        self.conn.execute(
            "INSERT INTO parts (id, name, category) VALUES (?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET name=excluded.name, category=excluded.category",
            (part.id, part.name, part.category),
        )
        self.conn.commit()

    def upsert_custom_part(self, part_id: str, phrase: str) -> None:
        """Open-world custom part (v20): repeat questions fast,
        history builds, picker shows it under Custom."""
        self.conn.execute(
            "INSERT INTO custom_parts (id, name, phrase, created_at) "
            "VALUES (?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
            "name=excluded.name, phrase=excluded.phrase",
            (part_id, phrase, phrase, _now()))
        self.conn.execute(
            "INSERT INTO parts (id, name, category) VALUES (?, ?, 'custom') "
            "ON CONFLICT(id) DO UPDATE SET name=excluded.name, "
            "category='custom'", (part_id, phrase))
        self.conn.commit()

    def custom_parts(self) -> list[dict]:
        try:
            rows = self.conn.execute(
                "SELECT id, name, phrase FROM custom_parts "
                "ORDER BY created_at").fetchall()
        except Exception:
            return []
        return [{"id": r["id"], "name": r["name"],
                 "category": "custom",
                 "expected_conditions": ["used", "new"]}
                for r in rows]

    def seed_catalog(self) -> int:
        for part in CATALOG:
            self.upsert_part(part)
        return len(CATALOG)

    # -- offers + history ----------------------------------------------
    def add_offer(
        self,
        part_id: str,
        offer: Offer,
        checked_at: str | None = None,
        source: str = "store",
    ) -> int:
        ts = checked_at or _now()
        cursor = self.conn.execute(
            "INSERT INTO offers (part_id, store, title, url, price_pkr, condition,"
            " in_stock, warranty, checked_at, source) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                part_id,
                offer.store,
                offer.title,
                offer.url,
                offer.price_pkr,
                offer.condition,
                int(offer.in_stock),
                offer.warranty,
                ts,
                source,
            ),
        )
        self.conn.execute(
            "INSERT INTO price_history (part_id, store, price_pkr, condition, checked_at, source)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (part_id, offer.store, offer.price_pkr, offer.condition, ts, source),
        )
        self.conn.commit()
        return int(cursor.lastrowid)

    def offers_for(self, part_id: str, condition: str | None = None) -> list[Offer]:
        query = "SELECT * FROM offers WHERE part_id = ?"
        params: list[object] = [part_id]
        if condition is not None:
            query += " AND condition = ?"
            params.append(condition)
        query += " ORDER BY price_pkr ASC"
        rows = self.conn.execute(query, params).fetchall()
        return [
            Offer(
                store=row["store"],
                price_pkr=row["price_pkr"],
                condition=row["condition"],
                title=row["title"],
                url=row["url"],
                in_stock=bool(row["in_stock"]),
                warranty=row["warranty"],
                source=row["source"] if row["source"] in SOURCES else "store",
            )
            for row in rows
        ]

    def delete_implausible_prices(self) -> dict:
        """Delete absurd price rows (data errors) from offers+history.

        Only rows outside Rs MIN–MAX_PLAUSIBLE_PKR are removed — the
        Rs 1.1-billion phone/ad-id rows — real prices are untouched.
        """
        removed = {}
        for table in ("offers", "price_history"):
            cursor = self.conn.execute(
                f"DELETE FROM {table} WHERE price_pkr > ? "
                "OR price_pkr < ?",
                (MAX_PLAUSIBLE_PKR, MIN_PLAUSIBLE_PKR))
            removed[table] = cursor.rowcount
        self.conn.commit()
        return {
            "removed_offers": removed["offers"],
            "removed_history": removed["price_history"],
            "removed_total": removed["offers"] + removed["price_history"],
            "min_plausible_pkr": MIN_PLAUSIBLE_PKR,
            "max_plausible_pkr": MAX_PLAUSIBLE_PKR,
        }

    def history_for(self, part_id: str) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM price_history WHERE part_id = ? ORDER BY checked_at ASC, id ASC",
            (part_id,),
        ).fetchall()

    # -- community import dedupe ----------------------------------------
    def seen_post(self, content_hash: str) -> bool:
        return self.conn.execute(
            "SELECT 1 FROM imported_posts WHERE content_hash = ?",
            (content_hash,)).fetchone() is not None

    def record_post(self, content_hash: str, part_id: str, price_pkr: float,
                    source: str, origin: str = "") -> None:
        self.conn.execute(
            "INSERT OR IGNORE INTO imported_posts "
            "(content_hash, part_id, price_pkr, source, origin, imported_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (content_hash, part_id, price_pkr, source, origin, _now()))
        self.conn.commit()

    # -- verdicts --------------------------------------------------------
    def save_verdict(self, result: Verdict) -> int:
        cursor = self.conn.execute(
            "INSERT INTO verdicts (part_id, condition, status, n_stores, median_pkr,"
            " lowest_pkr, lowest_store, lowest_band, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                result.part_id,
                result.condition,
                result.status,
                result.n_stores,
                result.median_pkr,
                result.lowest_pkr,
                result.lowest_store,
                result.lowest_band,
                _now(),
            ),
        )
        self.conn.commit()
        return int(cursor.lastrowid)

    def latest_verdicts(self, part_id: str) -> list[sqlite3.Row]:
        """Most recent verdict row per condition bucket for a part."""
        return self.conn.execute(
            "SELECT v.* FROM verdicts v WHERE v.part_id = ? AND v.id = ("
            "  SELECT MAX(id) FROM verdicts WHERE part_id = v.part_id"
            "  AND condition = v.condition) ORDER BY v.condition",
            (part_id,),
        ).fetchall()

    def latest_offers(self, part_id: str) -> list[Offer]:
        """Latest offer per (store, condition, source) — current market."""
        rows = self.conn.execute(
            "SELECT o.* FROM offers o WHERE o.part_id = ? AND o.id = ("
            "  SELECT MAX(id) FROM offers WHERE part_id = o.part_id"
            "  AND store = o.store AND condition = o.condition"
            "  AND source = o.source) ORDER BY o.price_pkr ASC",
            (part_id,),
        ).fetchall()
        return [
            Offer(
                store=row["store"], price_pkr=row["price_pkr"],
                condition=row["condition"], title=row["title"], url=row["url"],
                in_stock=bool(row["in_stock"]), warranty=row["warranty"],
                source=row["source"] if row["source"] in SOURCES else "store",
            )
            for row in rows
        ]

    # -- alerts + watchlist (agent memory) ------------------------------
    def add_alert(self, part_id: str, target_pkr: float, condition: str = "") -> int:
        if target_pkr <= 0:
            raise ValueError("target_pkr must be positive")
        cursor = self.conn.execute(
            "INSERT INTO alerts (part_id, target_pkr, condition, created_at)"
            " VALUES (?, ?, ?, ?)",
            (part_id, target_pkr, condition, _now()),
        )
        self.conn.commit()
        return int(cursor.lastrowid)

    def alerts_for(self, part_id: str | None = None) -> list[sqlite3.Row]:
        if part_id is None:
            return self.conn.execute(
                "SELECT * FROM alerts WHERE active = 1 ORDER BY id").fetchall()
        return self.conn.execute(
            "SELECT * FROM alerts WHERE active = 1 AND part_id = ? ORDER BY id",
            (part_id,)).fetchall()

    def mark_alert_triggered(self, alert_id: int) -> None:
        self.conn.execute(
            "UPDATE alerts SET last_triggered_at = ? WHERE id = ?",
            (_now(), alert_id))
        self.conn.commit()

    def watch(self, part_id: str) -> None:
        self.conn.execute(
            "INSERT INTO watchlist (part_id, added_at) VALUES (?, ?)"
            " ON CONFLICT(part_id) DO NOTHING", (part_id, _now()))
        self.conn.commit()

    def watchlist(self) -> list[str]:
        return [row["part_id"] for row in self.conn.execute(
            "SELECT part_id FROM watchlist ORDER BY added_at, part_id")]

    def latest_verdict(self, part_id: str, condition: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM verdicts WHERE part_id = ? AND condition = ?"
            " ORDER BY id DESC LIMIT 1",
            (part_id, condition),
        ).fetchone()
