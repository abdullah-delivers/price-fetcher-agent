"""v17: Facebook + Reddit yield fix — realistic seller fixtures.

Muhammad: agent gave NO Facebook prices and NO Reddit prices.
Root causes proven here: quoted full catalog name + site: queries,
price formats (25k/24.5k/bare 25,000/Rs:25000) rejected, bare-model
titles rejected, silent zero with no per-source diagnostics.
"""

import unittest
from unittest import mock

import _bootstrap  # noqa: F401
from price_agent.catalog import get_part
from price_agent.community import public_queries, seller_aliases
from price_agent.store import PriceStore
from price_agent.tools import AgentTools, community_match, find_price
from price_agent.ui import PAGE_HTML


def make_tools(canned):
    tools = AgentTools(PriceStore(":memory:"), fetch_delay=0)
    tools.search_web = lambda q, domains=None, max_results=8: \
        canned.get(domains[0], {"results": []})
    return tools


FB_RESULTS = {"results": [
    {"title": "RX580 8GB graphic card for sale",
     "url": "https://www.facebook.com/marketplace/item/111",
     "snippet": "Sapphire RX580 8GB used, demand 25k, Lahore. "
                "Hand to hand deal.",
     "published_date": "2026-12-24"},
    {"title": "580 8gb graphic card",
     "url": "https://www.facebook.com/groups/ppg/posts/222",
     "snippet": "WTS 580 8gb graphic card, 24,500, Karachi, "
                "condition 9/10",
     "published_date": "2026-12-24"},
    {"title": "RX 580 8GB",
     "url": "https://www.facebook.com/marketplace/item/333",
     "snippet": "RX 580 8GB Rs:24000 Islamabad, final price",
     "published_date": "2026-12-24"},
    {"title": "Gaming PC complete system RX 580 8GB",
     "url": "https://www.facebook.com/marketplace/item/444",
     "snippet": "Full gaming pc with RX 580 8GB, Rs 85,000",
     "published_date": "2026-12-24"},
    {"title": "RX 580 8GB for sale",
     "url": "https://www.facebook.com/marketplace/item/555",
     "snippet": "RX 580 8GB available, DM for price, Lahore",
     "published_date": "2026-12-24"},
]}

REDDIT_RESULTS = {"results": [
    {"title": "[WTS] RX580 8GB - PKR 24,500 (Lahore)",
     "url": "https://www.reddit.com/r/PakGamers/comments/aaa",
     "snippet": "Selling my Sapphire RX580 8GB, used 1 year, "
                "demand PKR 24,500, Lahore H2H preferred",
     "published_date": "2026-12-24"},
    {"title": "[WTS] RX 580 8GB graphic card 23.5k Karachi",
     "url": "https://www.reddit.com/r/PakGamers/comments/bbb",
     "snippet": "WTS RX 580 8GB, final 23.5k, Karachi, "
                "box available",
     "published_date": "2026-12-24"},
    {"title": "[WTB] RX 580 8GB",
     "url": "https://www.reddit.com/r/PakGamers/comments/ccc",
     "snippet": "Looking to buy RX 580 8GB, budget 20k, Lahore",
     "published_date": "2026-12-24"},
]}


class TestSellerQueries(unittest.TestCase):
    def test_aliases_and_no_quoted_catalog_name(self):
        aliases = seller_aliases(get_part("rx-580-8gb"))
        self.assertIn("RX580 8GB", aliases)
        self.assertIn("580 8GB graphic card", aliases)
        queries = public_queries(get_part("rx-580-8gb"))
        text = " ".join(q["query"] for q in queries)
        self.assertNotIn('"AMD Radeon RX 580 8GB"', text)
        self.assertNotIn("site:facebook.com", text)
        self.assertIn("facebook marketplace RX580", text)
        self.assertIn("site:reddit.com/r/PakGamers WTS", text)
        self.assertIn("r/PakGamers selling RX580", text)
        fb = [q for q in queries if q["source_label"] == "Facebook"]
        rd = [q for q in queries if q["source_label"] == "Reddit"]
        self.assertEqual(len(fb), 3)
        self.assertEqual(len(rd), 2)
        self.assertTrue(all(q["max_results"] == 10 for q in fb + rd))
        self.assertLessEqual(len(queries), 8)


class TestFbPriceFormats(unittest.TestCase):
    def test_seller_formats(self):
        cases = {
            "demand 25k": 25_000, "final 24.5k": 24_500,
            "Rs 24.5k": 24_500, "25k only": 25_000,
            "Rs:25000": 25_000, "@ 25000": 25_000,
            "selling for 25000": 25_000, "PKR25,000": 25_000,
            "25000/-": 25_000, "2.58 lakh": 258_000,
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                price, _ = find_price(text, allow_bare=True)
                self.assertEqual(price, expected)
        price, _ = find_price("580 8gb graphic card, 24,500, Karachi",
                              allow_bare=True)
        self.assertEqual(price, 24_500)

    def test_absurd_still_rejected_and_4k_not_price(self):
        for text in ("Rs 1,116,201,158", "call 03001234567",
                     "Rs 1000k"):
            price, _ = find_price(text, allow_bare=True)
            self.assertIsNone(price, text)
        price, _ = find_price("27 inch 4K monitor, DM for price",
                              allow_bare=True)
        self.assertIsNone(price)


class TestCommunityMatch(unittest.TestCase):
    def test_bare_and_inferred_and_rejects(self):
        part = get_part("rx-580-8gb")
        self.assertTrue(community_match(
            "580 8gb graphic card 25,000 Lahore", part)[0])
        self.assertFalse(community_match(
            "RX 580 4GB Rs 19,999", part)[0])
        self.assertFalse(community_match(
            "RX 580 graphic card demand 25k", part)[0])  # VRAM ambiguous
        self.assertTrue(community_match(
            "RX 6800 XT for sale Rs 145,000",
            get_part("rx-6800-xt-16gb"))[0])  # single variant


class TestFbRedditSweep(unittest.TestCase):
    def test_fb_and_reddit_saved_with_diagnostics(self):
        tools = make_tools({"facebook.com": FB_RESULTS,
                            "reddit.com": REDDIT_RESULTS})
        with mock.patch("price_agent.tools.optional_key",
                        return_value="test-key"):
            result = tools.check_community_posts("rx-580-8gb")
        saved = result["saved"]
        fb_saved = [s for s in saved
                    if s["offer"]["source"] == "community-fb"]
        rd_saved = [s for s in saved
                    if s["offer"]["source"] == "community-reddit"]
        self.assertEqual(sorted(s["offer"]["price_pkr"]
                                for s in fb_saved),
                         [24_000, 24_500, 25_000])
        self.assertTrue(all(s["offer"]["condition"] == "used"
                            for s in fb_saved + rd_saved))
        # WTB budget post must NOT save as a selling offer.
        self.assertEqual(sorted(s["offer"]["price_pkr"]
                                for s in rd_saved),
                         [23_500, 24_500])
        diag = result["diagnostics"]
        self.assertEqual(diag["per_source"]["Facebook"]["found"], 5)
        self.assertEqual(diag["per_source"]["Facebook"]["saved"], 3)
        self.assertEqual(diag["per_source"]["Reddit"]["found"], 3)
        self.assertEqual(diag["per_source"]["Reddit"]["saved"], 2)
        self.assertEqual(diag["rejection_reasons"].get("wanted_post"), 1)
        self.assertEqual(diag["rejection_reasons"].get("whole_pc"), 1)
        self.assertEqual(diag["rejection_reasons"].get("no_price"), 1)
        self.assertIn("Facebook: 3 price(s) saved",
                      diag["facebook"]["note"])
        self.assertIn("Reddit:", diag["reddit"]["note"])
        # Community cheapest comes from FB/Reddit saves.
        verdicts = tools.compare_prices("rx-580-8gb")["verdicts"]
        community = [v for v in verdicts if v["source"] == "community"]
        self.assertTrue(community)
        self.assertLessEqual(community[0]["lowest_pkr"], 24_000)

    def test_zero_indexed_says_plainly(self):
        tools = make_tools({})
        with mock.patch("price_agent.tools.optional_key",
                        return_value="test-key"):
            result = tools.check_community_posts("rx-580-8gb")
        diag = result["diagnostics"]
        self.assertEqual(diag["totals"]["found"], 0)
        self.assertIn("not indexed", diag["facebook"]["note"])
        self.assertIn("Import Post", diag["facebook"]["note"])
        self.assertIn("no indexed r/PakGamers",
                      diag["reddit"]["note"])

    def test_search_error_diagnostics_not_silent(self):
        tools = make_tools({})
        tools.search_web = lambda q, domains=None, max_results=8: {
            "error": "hosted proxy unavailable (HTTP 502)",
            "results": [], "skipped": True}
        with mock.patch("price_agent.tools.optional_key",
                        return_value=""), \
                mock.patch("price_agent.tools.proxy_configured",
                           return_value=True):
            result = tools.check_community_posts("rx-580-8gb")
        self.assertTrue(result["skipped"])
        diag = result["diagnostics"]
        self.assertEqual(diag["totals"]["search_errors"], 8)
        self.assertEqual(diag["rejection_reasons"]["search_error"], 8)
        self.assertIn("errored", diag["facebook"]["note"])
        self.assertIn("errored", diag["reddit"]["note"])


class TestDiagnosticsUI(unittest.TestCase):
    def test_panel_and_button(self):
        for marker in ('id="communityDiag"', "renderCommunityDiag",
                       "Community search — per source",
                       "Paste a Facebook/Reddit post instead",
                       "Check Community (Facebook/Reddit/OLX/Daraz)",
                       "per_source", "rejection_reasons"):
            self.assertIn(marker, PAGE_HTML)


if __name__ == "__main__":
    unittest.main()
