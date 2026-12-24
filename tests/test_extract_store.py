import tempfile
import unittest
from pathlib import Path

import _bootstrap  # noqa: F401
from price_agent.catalog import CATALOG, get_part
from price_agent.extract import extract_price
from price_agent.pricing import Offer, verdict
from price_agent.store import PriceStore

JSON_LD_HTML = """
<html><head>
<script type="application/ld+json">
{"@context": "https://schema.org", "@type": "Product",
 "name": "Sapphire RX 580 8GB",
 "offers": {"@type": "Offer", "priceCurrency": "PKR", "price": "25500",
            "availability": "https://schema.org/InStock"}}
</script></head>
<body><h1>Sapphire RX 580 8GB</h1><p>Rs 25,500</p></body></html>
"""

META_HTML = """
<html><head>
<meta property="product:price:amount" content="149999">
<meta property="product:price:currency" content="PKR">
</head><body><p>RTX 5060 Ti 16GB — Rs 149,999</p></body></html>
"""

NO_PRICE_HTML = "<html><body><p>Call for price</p></body></html>"


class TestExtract(unittest.TestCase):
    def test_json_ld_price(self):
        found = extract_price(JSON_LD_HTML)
        self.assertIsNotNone(found)
        self.assertEqual(found.price, 25_500)
        self.assertEqual(found.currency, "PKR")
        self.assertEqual(found.source, "json-ld")
        self.assertTrue(found.in_stock)

    def test_meta_price(self):
        found = extract_price(META_HTML)
        self.assertIsNotNone(found)
        self.assertEqual(found.price, 149_999)
        self.assertEqual(found.source, "meta")

    def test_no_price_returns_none(self):
        self.assertIsNone(extract_price(NO_PRICE_HTML))
        self.assertIsNone(extract_price(""))


class TestStoreRoundtrip(unittest.TestCase):
    def test_offer_history_and_verdict_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "prices.db"
            with PriceStore(db) as store:
                self.assertEqual(store.seed_catalog(), len(CATALOG))
                part = get_part("rx-580-8gb")
                for i, price in enumerate([24_500, 25_000, 26_000]):
                    store.add_offer(
                        part.id,
                        Offer(f"Store {i}", price, "used", title="RX 580 8GB"),
                        checked_at="2026-12-24T00:00:00+00:00",
                    )
                loaded = store.offers_for(part.id, condition="used")
                self.assertEqual([o.price_pkr for o in loaded], [24_500, 25_000, 26_000])
                self.assertEqual(len(store.history_for(part.id)), 3)

                result = verdict(part.id, loaded, "used")
                store.save_verdict(result)
                saved = store.latest_verdict(part.id, "used")
                self.assertEqual(saved["status"], "ok")
                self.assertEqual(saved["median_pkr"], 25_000)
                self.assertEqual(saved["n_stores"], 3)


class TestStubsRaiseClearly(unittest.TestCase):
    def test_missing_keys_raise_clear_errors(self):
        import os
        from unittest.mock import patch

        from price_agent.config import MissingKeyError
        from price_agent.discovery import DiscoveryClient
        from price_agent.llm import LlmClient

        with patch.dict(os.environ, {}, clear=True), \
                patch("price_agent.config.load_env", lambda *a: None):
            with self.assertRaises(MissingKeyError):
                DiscoveryClient("exa").search("RX 580 8GB")
            with self.assertRaises(MissingKeyError):
                LlmClient().explain_verdict(
                    verdict("rx-580-8gb", [], "used")
                )


if __name__ == "__main__":
    unittest.main()
