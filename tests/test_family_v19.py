"""v19: RAM family table display states + check buttons.

Muhammad's screenshot (25 Dec 02:34 PKT): family rows showed
"no saved price yet", median "—", "insufficient data (used ·
community, 2 store(s))" and hash sellers like
"olx.com.pk seller #6f35c5". Real asking prices must show:
2 offers = range + low confidence, 1 = single offer, 0 = check
button; sellers read "OLX listing", never a hash.
"""

import json
import os
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

import _bootstrap  # noqa: F401

from price_agent.fastpath import check_one_variant, run_fast_family
from price_agent.catalog import get_part
from price_agent.pricing import Offer, clean_seller_label, verdict
from price_agent.store import PriceStore
from price_agent.tools import AgentTools
from price_agent.ui import make_server

RAM_8 = "ram-ddr4-8gb-3600"
RAM_16_2666 = "ram-ddr4-16gb-2666"
RAM_16_3200 = "ram-ddr4-16gb-3200"
RAM_16_3600 = "ram-ddr4-16gb-3600"


def make_tools():
    store = PriceStore(":memory:")
    return AgentTools(store, fetch_delay=0), store


def seed(store, part_id, offers):
    store.upsert_part(get_part(part_id))
    for store_name, price, source in offers:
        store.add_offer(
            part_id,
            Offer(store_name, price, "used", source=source,
                  url="https://example.com/listing"),
            source=source)


class TestDisplayStates(unittest.TestCase):
    def test_two_offers_range_low_confidence(self):
        result = verdict("x", [
            Offer("olx.com.pk seller #6f35c5", 10_000, "used",
                  source="community-olx"),
            Offer("daraz.pk seller #c94d64", 12_500, "used",
                  source="community-daraz"),
        ], "used", "community")
        self.assertEqual(result.status, "insufficient_data")
        self.assertEqual(result.confidence, "low")
        self.assertEqual(result.range_low_pkr, 10_000)
        self.assertEqual(result.range_high_pkr, 12_500)
        self.assertEqual(result.lowest_pkr, 10_000)
        self.assertIsNone(result.median_pkr)
        self.assertIn("Only 2 offers — low confidence",
                      result.message)
        self.assertIn("Rs 10,000–Rs 12,500", result.message)
        self.assertNotIn("#6f35c5", result.message)

    def test_one_offer_single_no_verdict(self):
        result = verdict("x", [
            Offer("facebook.com seller #abc123", 37_499, "used",
                  source="community-fb"),
        ], "used", "community")
        self.assertEqual(result.confidence, "single")
        self.assertEqual(result.lowest_pkr, 37_499)
        self.assertIn("Single offer", result.message)
        self.assertIn("single offer, no verdict yet", result.message)
        self.assertIn("Facebook post", result.message)

    def test_zero_offers_none(self):
        result = verdict("x", [], "used", "community")
        self.assertEqual(result.confidence, "none")
        self.assertIsNone(result.lowest_pkr)
        self.assertIn("No saved", result.message)

    def test_three_offers_still_verdict_with_range(self):
        result = verdict("x", [
            Offer(f"seller{i}", 10_000 + i * 1000, "used",
                  source="community-olx") for i in range(3)
        ], "used", "community")
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.confidence, "verdict")
        self.assertEqual(result.range_low_pkr, 10_000)
        self.assertEqual(result.range_high_pkr, 12_000)


class TestCleanSellerLabels(unittest.TestCase):
    def test_platform_hashes_become_listings(self):
        cases = [
            ("olx.com.pk seller #6f35c5", "community-olx",
             "OLX listing"),
            ("daraz.pk seller #c94d64", "community-daraz",
             "Daraz listing"),
            ("facebook.com seller #abc123", "community-fb",
             "Facebook post"),
            ("reddit.com seller #def456", "community-reddit",
             "Reddit post"),
            ("olx.com.pk seller #6f35c5", "", "OLX listing"),
        ]
        for store_name, source, expected in cases:
            with self.subTest(store=store_name):
                self.assertEqual(
                    clean_seller_label(store_name, source), expected)

    def test_named_group_and_real_store_kept(self):
        self.assertEqual(
            clean_seller_label("PPG Buy & Sell seller #a1b2c3 (Lahore)",
                               "community-fb"),
            "PPG Buy & Sell seller (Lahore)")
        self.assertEqual(
            clean_seller_label("CZONE", "store"), "CZONE")
        self.assertNotIn(
            "#", clean_seller_label("community seller #a1b2c3",
                                    "community"))


class TestFamilyTableV19(unittest.TestCase):
    def _ram_family(self):
        tools, store = make_tools()
        # Screenshot shape: 2 offers, 0, 2 offers, 0.
        seed(store, RAM_8, [
            ("olx.com.pk seller #6f35c5", 10_000, "community-olx"),
            ("olx.com.pk seller #111aaa", 11_500, "community-olx")])
        seed(store, RAM_16_3200, [
            ("daraz.pk seller #c94d64", 37_499, "community-daraz"),
            ("daraz.pk seller #222bbb", 39_999, "community-daraz")])
        with mock.patch.dict(os.environ, {"PRICE_PROXY_URL": ""}), \
                mock.patch("price_agent.fastpath.optional_key",
                           return_value=None):
            out = run_fast_family(
                tools, store,
                [RAM_8, RAM_16_2666, RAM_16_3200, RAM_16_3600],
                "RAM")
        return out

    def test_ram_rows_show_range_not_dash(self):
        out = self._ram_family()
        answer = out["answer"]
        self.assertIn("Rs 10,000", answer)
        self.assertIn("at OLX listing", answer)
        self.assertIn("Rs 10,000–Rs 11,500 (2 offers)", answer)
        self.assertIn("only 2 offers — low confidence", answer)
        self.assertIn("Rs 37,499", answer)
        self.assertIn("at Daraz listing", answer)
        self.assertIn("no saved price yet — press Check", answer)
        self.assertIn("verdict needs 3+ offers in the same bucket",
                      answer)
        self.assertNotIn("#6f35c5", answer)
        self.assertNotIn("#c94d64", answer)
        self.assertNotIn("insufficient data (used", answer)
        rows = {r["part_id"]: r for r in out["variants"]}
        self.assertEqual(rows[RAM_8]["confidence"], "low")
        self.assertEqual(rows[RAM_8]["n_offers"], 2)
        self.assertEqual(rows[RAM_16_2666]["confidence"], "none")
        self.assertTrue(rows[RAM_16_2666]["needs_check"])
        self.assertEqual(rows[RAM_8]["lowest_store"], "OLX listing")
        # Hash survives only as internal reference.
        self.assertIn("#6f35c5", rows[RAM_8]["seller_ref"])

    def test_single_offer_family_row(self):
        tools, store = make_tools()
        seed(store, RAM_8, [
            ("reddit.com seller #abc123", 9_500, "community-reddit")])
        with mock.patch.dict(os.environ, {"PRICE_PROXY_URL": ""}), \
                mock.patch("price_agent.fastpath.optional_key",
                           return_value=None):
            out = run_fast_family(tools, store, [RAM_8], "RAM")
        self.assertIn("single offer, no verdict yet", out["answer"])
        self.assertIn("at Reddit post", out["answer"])
        self.assertEqual(out["variants"][0]["confidence"], "single")


class TestCheckVariant(unittest.TestCase):
    def test_check_one_variant_fills_row_and_bounds(self):
        tools, store = make_tools()
        calls = []

        def fake_community(part_id):
            calls.append(part_id)
            seed(store, part_id, [
                ("olx.com.pk seller #aaa111", 14_000,
                 "community-olx"),
                ("olx.com.pk seller #bbb222", 15_500,
                 "community-olx")])
            return {"diagnostics": {"per_source": {
                "Facebook": {"errors": 0, "saved": 0}}}}

        tools.check_community_posts = fake_community
        with mock.patch("price_agent.fastpath.optional_key",
                        return_value="key"), \
                mock.patch("price_agent.fastpath.proxy_configured",
                           return_value=False):
            out = check_one_variant(tools, store, RAM_16_3600)
        self.assertEqual(calls, [RAM_16_3600])  # exactly one variant
        self.assertFalse(out["upstream_error"])
        self.assertEqual(out["row"]["lowest_pkr"], 14_000)
        self.assertEqual(out["row"]["confidence"], "low")
        self.assertEqual(out["row"]["lowest_store"], "OLX listing")

    def test_check_one_variant_upstream_error_flag(self):
        tools, store = make_tools()
        tools.check_community_posts = lambda part_id: {
            "error": "upstream 401",
            "diagnostics": {"per_source": {
                "Facebook": {"errors": 3, "saved": 0}}}}
        with mock.patch("price_agent.fastpath.optional_key",
                        return_value="key"), \
                mock.patch("price_agent.fastpath.proxy_configured",
                           return_value=False):
            out = check_one_variant(tools, store, RAM_16_3600)
        self.assertTrue(out["upstream_error"])
        self.assertTrue(any("upstream error" in f
                            for f in out["failures"]))


class TestCheckVariantUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = str(Path(cls.tmp.name) / "prices.db")
        cls.server = make_server(cls.db, port=0)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(
            target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    def _post(self, path, payload):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
            method="POST")
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode())

    def test_page_has_check_all_and_note(self):
        with urllib.request.urlopen(
                f"http://127.0.0.1:{self.port}/", timeout=10) as resp:
            page = resp.read().decode()
        self.assertIn("Check all shown variants", page)
        self.assertIn("data-check-part", page)
        self.assertIn("verdict needs 3+", page)
        self.assertIn("low confidence", page)
        self.assertIn("/api/check-variant", page)
        self.assertIn("checkVariants", page)

    def test_check_variant_endpoint_keyless_honest(self):
        with mock.patch.dict(os.environ, {"PRICE_PROXY_URL": ""}):
            out = self._post("/api/check-variant",
                             {"part_id": RAM_16_3600})
        self.assertEqual(out["part_id"], RAM_16_3600)
        self.assertIn("row", out)
        self.assertIn("upstream_error", out)


if __name__ == "__main__":
    unittest.main()


REDDIT_JSON = json.dumps({"data": {"children": [
    {"data": {"title": "[WTS] RX 6600 XT 8GB - PKR 68,500 (Lahore)",
              "selftext": "Used, sealed pack opened. Demand 68.5k",
              "permalink": "/r/PakGamers/comments/abc/rx_6600_xt/",
              "subreddit": "PakGamers", "created_utc": 1766000000}},
    {"data": {"title": "[WTB] RX 6600 XT budget 60k",
              "selftext": "looking to buy",
              "permalink": "/r/PakGamers/comments/def/wtb/",
              "subreddit": "PakGamers", "created_utc": 1766000000}},
]}})

DARAZ_HTML = """<html><head><script type="application/ld+json">
{"@type":"ItemList","itemListElement":[
 {"@type":"Product","name":"AMD Radeon RX 6600 XT 8GB Graphics Card",
  "url":"https://www.daraz.pk/products/rx-6600-xt-i123.html",
  "offers":{"@type":"Offer","price":"74999","priceCurrency":"PKR"}},
 {"@type":"Product","name":"RX 6600 8GB Graphics Card",
  "url":"https://www.daraz.pk/products/rx-6600-i124.html",
  "offers":{"@type":"Offer","price":"62999","priceCurrency":"PKR"}}
]}</script></head><body>catalog</body></html>"""

OLX_HTML = """<html><body><script>
window.__DATA__ = {"ads":[
 {"title":"RX 6600 XT 8GB graphic card","price":"Rs 66,000",
  "url":"https://www.olx.com.pk/item/rx-6600-xt-iid-123"},
 {"title":"Complete gaming PC RX 6600 XT","price":"Rs 180,000",
  "url":"https://www.olx.com.pk/item/pc-iid-124"}
]};
</script></body></html>"""

WOO_HTML = """<html><body><ul class="products">
<li class="product type-product"><a href="https://zestrogaming.com/product/rx-6600-xt-8gb/">
<h2>AMD Radeon RX 6600 XT 8GB</h2></a>
<span class="price"><span class="woocommerce-Price-amount amount"><bdi>
<span class="woocommerce-Price-currencySymbol">&#8360;</span>72,499</bdi></span></span></li>
<li class="product type-product"><a href="https://zestrogaming.com/product/rx-6600-8gb/">
<h2>AMD Radeon RX 6600 8GB</h2></a>
<span class="price"><span class="woocommerce-Price-amount amount"><bdi>
<span class="woocommerce-Price-currencySymbol">&#8360;</span>61,499</bdi></span></span></li>
</ul></body></html>"""


class TestDirectFetchers(unittest.TestCase):
    def test_parse_reddit_json(self):
        from price_agent.direct import parse_reddit_json
        listings = parse_reddit_json(REDDIT_JSON)
        self.assertEqual(len(listings), 2)
        self.assertIn("68,500", listings[0]["text"])
        self.assertTrue(listings[0]["url"].startswith(
            "https://www.reddit.com/r/PakGamers/"))

    def test_parse_daraz_and_olx_html(self):
        from price_agent.direct import parse_catalog_html
        daraz = parse_catalog_html(DARAZ_HTML, "https://www.daraz.pk/")
        self.assertEqual(len(daraz), 2)
        self.assertEqual(daraz[0]["price_pkr"], 74999)
        olx = parse_catalog_html(OLX_HTML, "https://www.olx.com.pk/")
        self.assertEqual(len(olx), 2)
        self.assertEqual(olx[0]["price_pkr"], 66000)

    def test_parse_woo_store_search(self):
        from price_agent.direct import parse_catalog_html
        listings = parse_catalog_html(WOO_HTML, "https://zestrogaming.com/")
        self.assertEqual(len(listings), 2)
        self.assertEqual(listings[0]["price_pkr"], 72499)

    def _opener(self, routes):
        def opener(url, headers):
            for needle, response in routes:
                if needle in url:
                    return response
            return 404, ""
        return opener

    def test_direct_community_saves_reddit_daraz_olx(self):
        store = PriceStore(":memory:")
        opener = self._opener([
            ("reddit.com", (200, REDDIT_JSON)),
            ("daraz.pk", (200, DARAZ_HTML)),
            ("olx.com.pk", (200, OLX_HTML)),
        ])
        tools = AgentTools(store, fetch_delay=0, opener=opener)
        with mock.patch.dict(os.environ, {"PRICE_PROXY_URL": ""}), \
                mock.patch("price_agent.tools.optional_key",
                           return_value=None), \
                mock.patch("price_agent.tools.proxy_configured",
                           return_value=False):
            out = tools.check_community_posts("rx-6600-xt-8gb")
        sources = {e["offer"]["source"] for e in out["saved"]}
        self.assertIn("community-reddit", sources)
        self.assertIn("community-daraz", sources)
        self.assertIn("community-olx", sources)
        # WTB + whole-PC rejected, RX 6600 (non-XT) not saved as XT.
        prices = sorted(e["offer"]["price_pkr"] for e in out["saved"])
        self.assertEqual(prices, [66000, 68500, 74999])
        diag = out["diagnostics"]
        self.assertGreaterEqual(diag["per_source"]["Reddit"]["saved"], 1)
        self.assertIn("login-walled", diag["facebook"]["note"])
        # Second run same day: direct cache hit, no re-fetch needed.
        tools2 = AgentTools(store, fetch_delay=0,
                            opener=lambda u, h: (500, ""))
        with mock.patch.dict(os.environ, {"PRICE_PROXY_URL": ""}), \
                mock.patch("price_agent.tools.optional_key",
                           return_value=None), \
                mock.patch("price_agent.tools.proxy_configured",
                           return_value=False):
            out2 = tools2.check_community_posts("rx-6600-xt-8gb")
        self.assertTrue(out2["diagnostics"]["direct_cached"])

    def test_direct_blocked_diagnostics_honest(self):
        store = PriceStore(":memory:")
        opener = self._opener([
            ("reddit.com", (403, "blocked")),
            ("daraz.pk", (200, "<html>js catalog, no prices</html>")),
            ("olx.com.pk", (401, "")),
        ])
        tools = AgentTools(store, fetch_delay=0, opener=opener)
        with mock.patch.dict(os.environ, {"PRICE_PROXY_URL": ""}), \
                mock.patch("price_agent.tools.optional_key",
                           return_value=None), \
                mock.patch("price_agent.tools.proxy_configured",
                           return_value=False):
            out = tools.check_community_posts("rx-6600-xt-8gb")
        self.assertEqual(out["saved"], [])
        diag = out["diagnostics"]
        self.assertIn("blocked", diag["per_source"]["Reddit"]["note"])
        self.assertIn("blocked", diag["per_source"]["OLX"]["note"])
        self.assertIn("JS-rendered", diag["per_source"]["Daraz"]["note"])
        self.assertIn("login-walled", diag["facebook"]["note"])


class TestStoreSearchSweep(unittest.TestCase):
    def test_all_stores_checked_saved_blocked_and_cache(self):
        store = PriceStore(":memory:")
        calls = []

        def opener(url, headers):
            calls.append(url)
            if "zestrogaming.com" in url:
                return 200, WOO_HTML
            if "czone.com.pk" in url:
                return 403, "cloudflare"
            return 200, "<html>no listings</html>"

        tools = AgentTools(store, fetch_delay=0, opener=opener)
        out = tools.store_search_sweep("rx-6600-xt-8gb")
        self.assertGreaterEqual(out["stores_checked"], 19)
        self.assertEqual(out["offers_saved"], 1)  # XT only, not 6600
        self.assertEqual(out["offers"][0]["price_pkr"], 72499)
        self.assertEqual(out["offers"][0]["source"], "store")
        by_name = {e["name"]: e for e in out["per_store"]}
        self.assertTrue(by_name["CZONE (Computer Zone)"]["blocked"])
        self.assertEqual(by_name["Zestro Gaming"]["saved"], 1)
        self.assertEqual(out["excluded_stores"][0]["name"],
                         "ZahComputers")
        self.assertIn("ToS", out["excluded_stores"][0]["reason"])
        # Cache hit: second sweep same day makes no new requests.
        before = len(calls)
        out2 = tools.store_search_sweep("rx-6600-xt-8gb")
        self.assertTrue(out2["cached"])
        self.assertEqual(len(calls), before)


class TestTwoPartCompare(unittest.TestCase):
    def test_6600_and_6600xt_fast_side_by_side(self):
        from price_agent.fastpath import classify_goal
        for goal in ("what the price for the 6600 and 6600xt",
                     "6600 vs 6600xt price",
                     "price of rx 6600 and rx 6600 xt"):
            route = classify_goal(goal)
            self.assertEqual(route["route"], "fast", goal)
            self.assertEqual(route["candidates"],
                             ["rx-6600-8gb", "rx-6600-xt-8gb"], goal)
        tools, store = make_tools()
        seed(store, "rx-6600-8gb", [
            ("olx.com.pk seller #aaa111", 58_000, "community-olx")])
        seed(store, "rx-6600-xt-8gb", [
            ("olx.com.pk seller #bbb222", 66_000, "community-olx"),
            ("daraz.pk seller #ccc333", 74_999, "community-daraz")])
        with mock.patch.dict(os.environ, {"PRICE_PROXY_URL": ""}), \
                mock.patch("price_agent.fastpath.optional_key",
                           return_value=None):
            out = run_fast_family(
                tools, store, ["rx-6600-8gb", "rx-6600-xt-8gb"],
                "RX 6600 vs RX 6600 XT")
        self.assertIn("RX 6600 8GB", out["answer"])
        self.assertIn("RX 6600 XT 8GB", out["answer"])
        self.assertIn("Rs 58,000", out["answer"])
        self.assertIn("Rs 66,000", out["answer"])
        self.assertEqual(len(out["variants"]), 2)


class TestEfficiencyV19(unittest.TestCase):
    def test_store_sweep_parallel_bounded(self):
        import time as _t
        def slow_opener(url, headers):
            _t.sleep(0.3)
            return 0, ""
        tools = AgentTools(PriceStore(":memory:"), fetch_delay=0,
                           opener=slow_opener)
        started = _t.perf_counter()
        result = tools.store_search_sweep("rx-6600-xt-8gb")
        elapsed = _t.perf_counter() - started
        self.assertEqual(result["stores_checked"], 19)
        # sequential would be 19*0.3=5.7s; 6 workers ~1.2s
        self.assertLess(elapsed, 3.5)

    def test_proxy_circuit_breaker_skips(self):
        from price_agent import proxy as proxy_mod
        proxy_mod._trip_breaker("upstream 401 test")
        try:
            self.assertIn("401", proxy_mod.proxy_breaker_open())
        finally:
            proxy_mod._BREAKER.update(until=0.0, reason="")
        self.assertEqual(proxy_mod.proxy_breaker_open(), "")

    def test_force_refresh_bypasses_cache(self):
        calls = []
        def opener(url, headers):
            calls.append(url)
            return 0, ""
        tools = AgentTools(PriceStore(":memory:"), fetch_delay=0,
                           opener=opener)
        tools.store_search_sweep("rx-6600-xt-8gb")
        n = len(calls)
        again = tools.store_search_sweep("rx-6600-xt-8gb")
        self.assertTrue(again["cached"])
        self.assertEqual(len(calls), n)
        tools.store_search_sweep("rx-6600-xt-8gb", force=True)
        self.assertGreater(len(calls), n)
