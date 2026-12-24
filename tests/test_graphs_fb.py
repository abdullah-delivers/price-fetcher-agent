"""v13: Facebook coverage queries, graph SVGs, import chips."""

import _bootstrap  # noqa: F401
import unittest

from price_agent.catalog import get_part
from price_agent.community import MAX_PUBLIC_QUERIES, public_queries, source_tag_for
from price_agent.graphs import (
    bucket_bars_svg, distribution_svg, starter_bars_svg)
from price_agent.ui import PAGE_HTML

VERDICTS = [
    {"condition": "used", "source": "community", "status": "ok",
     "median_pkr": 26500, "lowest_pkr": 24000, "lowest_band": "Good",
     "offers": [{"price_pkr": 24000, "store": "fb seller"},
                {"price_pkr": 26500, "store": "olx seller"},
                {"price_pkr": 28000, "store": "daraz seller"}]},
    {"condition": "new", "source": "store", "status": "ok",
     "median_pkr": 40999, "lowest_pkr": 39999, "lowest_band": "Fair",
     "offers": [{"price_pkr": 39999, "store": "Store A"}]},
    {"condition": "used", "source": "dealer",
     "status": "insufficient_data", "median_pkr": None,
     "lowest_pkr": None, "offers": []},
]


class TestFacebookQueries(unittest.TestCase):
    def test_facebook_marketplace_and_groups_queries(self):
        queries = public_queries(get_part("rx-580-8gb"))
        self.assertLessEqual(len(queries), MAX_PUBLIC_QUERIES)
        text = " ".join(q["query"] for q in queries)
        self.assertIn("facebook marketplace RX580", text)
        self.assertIn("site:reddit.com/r/PakGamers WTS", text)
        self.assertNotIn('"AMD Radeon RX 580 8GB"', text)
        self.assertIn("Lahore", text)
        self.assertIn("Karachi", text)
        fb = [q for q in queries if q["domain"] == "facebook.com"]
        self.assertTrue(all(q["source_tag"] == "community-fb" for q in fb))
        self.assertEqual(len(fb), 3)

    def test_source_tagging(self):
        self.assertEqual(source_tag_for("facebook.com"), "community-fb")
        self.assertEqual(
            source_tag_for("https://www.facebook.com/marketplace/item/1"),
            "community-fb")


class TestGraphs(unittest.TestCase):
    def test_bucket_bars(self):
        svg = bucket_bars_svg(VERDICTS)
        self.assertEqual(svg.count('class="graph-bar"'), 2)
        self.assertEqual(svg.count('class="graph-lowest"'), 2)
        self.assertIn("Rs 26,500", svg)
        self.assertIn("used · community", svg)

    def test_bucket_bars_empty_honest(self):
        svg = bucket_bars_svg([VERDICTS[2]])
        self.assertIn("insufficient", svg)
        self.assertNotIn("graph-bar", svg)

    def test_distribution_dots_and_median(self):
        svg = distribution_svg(VERDICTS)
        self.assertEqual(svg.count('class="graph-dot"'), 4)
        self.assertIn("graph-median", svg)
        self.assertIn("fb seller", svg)

    def test_starter_bars_log(self):
        parts = [
            {"name": "H81", "lowest_store_dealer": {"price_pkr": 6000},
             "lowest_community": None},
            {"name": "RTX 5060 Ti 16GB",
             "lowest_store_dealer": {"price_pkr": 258000},
             "lowest_community": {"price_pkr": 240000}},
            {"name": "No data", "lowest_store_dealer": None,
             "lowest_community": None},
        ]
        svg = starter_bars_svg(parts)
        self.assertEqual(svg.count('class="graph-bar"'), 2)
        self.assertIn("log scale", svg)
        self.assertIn("Rs 240,000", svg)


class TestImportChipsMarkup(unittest.TestCase):
    def test_chips_and_hint(self):
        for label in ("Facebook Marketplace", "FB Group", "PPG",
                      "OLX", "WhatsApp"):
            self.assertIn(label, PAGE_HTML)
        self.assertIn("import-chip", PAGE_HTML)
        self.assertIn("copy the post text in the Facebook app", PAGE_HTML)
        self.assertIn("Community cheapest", PAGE_HTML)
        self.assertIn("detailGraph", PAGE_HTML)
        self.assertIn("cc-graph", PAGE_HTML)


if __name__ == "__main__":
    unittest.main()
