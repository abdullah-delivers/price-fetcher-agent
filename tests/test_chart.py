"""Price-history chart tests: fixture DB only, no live prices."""

import _bootstrap  # noqa: F401
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from price_agent.catalog import get_part
from price_agent.chart import (
    build_series,
    generate_chart,
    load_history,
    render_chart_html,
    seed_sample_history,
    trend_summary,
)
from price_agent.pricing import Offer
from price_agent.store import PriceStore

PART = "rx-580-8gb"
TODAY = date(2026, 12, 24)


def add(store, price, days_ago, condition="used", source="store", name="Store A"):
    day = (TODAY - timedelta(days=days_ago)).isoformat()
    store.add_offer(
        PART, Offer(name, float(price), condition), checked_at=day, source=source
    )


class ChartTests(unittest.TestCase):
    def setUp(self):
        self.store = PriceStore(":memory:")
        self.store.upsert_part(get_part(PART))

    def tearDown(self):
        self.store.close()

    def test_change_percent_math(self):
        add(self.store, 30_000, 30)
        add(self.store, 27_000, 0)  # -10% in 30 days
        series = build_series(load_history(self.store, PART))[0]
        delta, pct = series.change_since(30)
        self.assertEqual(delta, -3_000)
        self.assertAlmostEqual(pct, -10.0)
        self.assertIsNone(series.change_since(7))  # no point 7d ago: not guessed
        self.assertIn("down 10.0% in 30 days", trend_summary(series))

    def test_insufficient_history_no_fake_line(self):
        add(self.store, 25_000, 0)
        page = render_chart_html(get_part(PART), load_history(self.store, PART))
        self.assertIn("Insufficient history", page)
        self.assertNotIn("<polyline", page)

    def test_empty_history_honest_state(self):
        page = render_chart_html(get_part(PART), [])
        self.assertIn("Insufficient history", page)
        self.assertNotIn("<svg", page)

    def test_condition_and_source_series_separated(self):
        for days_ago, price in ((10, 30_000), (0, 27_000)):
            add(self.store, price, days_ago, condition="used", source="store")
            add(self.store, price - 2_000, days_ago, condition="used", source="community")
            add(self.store, price + 10_000, days_ago, condition="refurbished")
        series = build_series(load_history(self.store, PART))
        self.assertEqual(
            {(s.condition, s.source) for s in series},
            {("used", "store"), ("used", "community"), ("refurbished", "store")},
        )
        page = render_chart_html(get_part(PART), load_history(self.store, PART))
        self.assertIn("used · community", page)
        self.assertIn("stroke-dasharray", page)  # community dashed
        self.assertEqual(page.count("<polyline"), 3)

    def test_gap_breaks_line_and_is_noted(self):
        add(self.store, 30_000, 90)
        add(self.store, 29_000, 87)
        add(self.store, 25_000, 3)  # 84-day gap
        add(self.store, 24_500, 0)
        page = render_chart_html(get_part(PART), load_history(self.store, PART))
        self.assertIn("Gap in used · store history", page)
        self.assertEqual(page.count("<polyline"), 2)

    def test_store_name_html_escaped(self):
        evil = '<script>alert("x")</script>'
        add(self.store, 30_000, 30, name=evil)
        add(self.store, 27_000, 0, name=evil)
        page = render_chart_html(get_part(PART), load_history(self.store, PART))
        self.assertNotIn("<script>alert", page)
        self.assertIn("&lt;script&gt;", page)

    def test_sample_seed_banner_and_svg(self):
        seeded = seed_sample_history(self.store, PART)
        self.assertGreater(seeded, 100)
        with tempfile.TemporaryDirectory() as tmp:
            out = generate_chart(self.store, PART, Path(tmp) / "chart.html", sample=True)
            page = out.read_text(encoding="utf-8")
        self.assertIn("SAMPLE DATA — NOT REAL PRICES", page)
        # Dark theme (v12): charcoal body/card, no white chart area.
        self.assertIn("background:#17171b", page)
        self.assertIn("background:#1e1e22", page)
        self.assertNotIn("background:#f8fafc", page)
        self.assertNotIn("background:#fff", page)
        self.assertIn("<svg", page)
        self.assertIn("<polyline", page)
        self.assertIn("Price (Rs)", page)
        self.assertIn("What changed", page)
        self.assertNotIn("http://", page.replace("http://www.w3.org/2000/svg", ""))
        self.assertNotIn("https://", page)  # no CDN/external assets

    def test_source_column_migration_on_old_db(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "old.db"
            conn = sqlite3.connect(db)
            conn.executescript(
                """
                CREATE TABLE parts (id TEXT PRIMARY KEY, name TEXT, category TEXT);
                CREATE TABLE offers (id INTEGER PRIMARY KEY AUTOINCREMENT,
                    part_id TEXT, store TEXT, title TEXT DEFAULT '', url TEXT DEFAULT '',
                    price_pkr REAL, condition TEXT, in_stock INTEGER DEFAULT 1,
                    warranty TEXT DEFAULT '', checked_at TEXT);
                CREATE TABLE price_history (id INTEGER PRIMARY KEY AUTOINCREMENT,
                    part_id TEXT, store TEXT, price_pkr REAL, condition TEXT,
                    checked_at TEXT);
                CREATE TABLE verdicts (id INTEGER PRIMARY KEY AUTOINCREMENT,
                    part_id TEXT, condition TEXT, status TEXT, n_stores INTEGER,
                    median_pkr REAL, lowest_pkr REAL, lowest_store TEXT,
                    lowest_band TEXT, created_at TEXT);
                INSERT INTO price_history (part_id, store, price_pkr, condition, checked_at)
                VALUES ('rx-580-8gb', 'Old Store', 26000, 'used', '2026-12-01');
                """
            )
            conn.commit()
            conn.close()
            with PriceStore(db) as store:  # migration adds source, defaults store
                points = load_history(store, PART)
                self.assertEqual(len(points), 1)
                self.assertEqual(points[0].source, "store")
                add(store, 25_000, 0, source="community")
                self.assertEqual(len(load_history(store, PART)), 2)


if __name__ == "__main__":
    unittest.main()
