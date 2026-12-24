import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _bootstrap  # noqa: F401
from price_agent.catalog import CATALOG, catalog_counts, get_part
from price_agent.community import (
    import_inbox, load_community_sources, public_queries, source_tag_for,
)
from price_agent.match import match_against_catalog, match_title
from price_agent.pricing import Offer, source_bucket, verdict
from price_agent.store import PriceStore
from price_agent.tools import AgentTools


def make_tools() -> AgentTools:
    return AgentTools(PriceStore(":memory:"), fetch_delay=0)


def matches(title: str, part_id: str) -> bool:
    return match_title(title, get_part(part_id)).matched


class TestConsoleCatalog(unittest.TestCase):
    def test_ten_console_parts_183_total(self):
        self.assertEqual(catalog_counts()["console"], 10)
        self.assertEqual(len(CATALOG), 183)

    def test_console_exact_variants(self):
        self.assertTrue(matches("PS4 Slim 1TB used Lahore", "console-ps4-slim"))
        self.assertFalse(matches("PS4 Pro 1TB used", "console-ps4-slim"))
        self.assertTrue(matches("PlayStation 5 disc version", "console-ps5-disc"))
        self.assertFalse(matches("PS5 Digital Edition", "console-ps5-disc"))
        self.assertTrue(matches("PS5 Digital Edition sealed", "console-ps5-digital"))
        self.assertFalse(matches("PS5 Slim disc version", "console-ps5-disc"))
        self.assertTrue(matches("Xbox Series S 512GB", "console-xbox-series-s"))
        self.assertFalse(matches("Xbox Series X 1TB", "console-xbox-series-s"))
        self.assertTrue(matches("Nintendo Switch OLED white", "console-switch-oled"))
        self.assertFalse(matches("Switch Lite yellow", "console-switch-oled"))
        self.assertTrue(matches("Switch Lite yellow", "console-switch-lite"))

    def test_controllers_are_not_consoles(self):
        self.assertEqual(
            [m.part_id for m in match_against_catalog(
                "DualSense PS5 controller white")],
            ["console-ps5-controller"])
        self.assertEqual(
            [m.part_id for m in match_against_catalog(
                "Xbox Series X controller black")],
            ["console-xbox-controller"])
        self.assertFalse(matches(
            "Xbox Series X with controller", "console-xbox-series-x"))


class TestSourceRegistry(unittest.TestCase):
    def test_registry_rows_and_access_types(self):
        rows = load_community_sources()
        names = {row.name for row in rows}
        for expected in ("PPG - Pakistani PC Gamers",
                         "PPG Pakistan PC Gamers Buy & Sell",
                         "Pakistani PC Garage", "Pakistan Tech Arena",
                         "Graphics Card Buy And Sell in Pakistan",
                         "PakGamers forum", "r/PakGamers", "OLX Pakistan"):
            self.assertIn(expected, names)
        for row in rows:
            for access in row.access_type.split(";"):
                self.assertIn(access, ("public-indexed", "paste-import",
                                       "screenshot-import", "api-if-admin"),
                              row.name)
            # URLs only where verified in the 24 Dec research.
            if row.url:
                self.assertTrue(row.url.startswith("https://"), row.name)
        ppg = next(r for r in rows if "Buy & Sell" in r.name)
        self.assertIn("paste-import", ppg.access_type)
        self.assertEqual(ppg.url, "")  # not guessed; Muhammad fills it

    def test_platform_tags(self):
        self.assertEqual(source_tag_for("facebook"), "community-fb")
        self.assertEqual(source_tag_for("insta-sellers.txt"), "community-insta")
        self.assertEqual(source_tag_for("olx.com.pk"), "community-olx")
        self.assertEqual(source_bucket("community-whatsapp"), "community")
        self.assertEqual(source_bucket("store"), "store")


class TestPlatformBucketing(unittest.TestCase):
    def test_community_platforms_one_bucket(self):
        offers = [
            Offer("PPG seller #a (Lahore)", 26_500, "used",
                  source="community-fb"),
            Offer("olx seller #b (Karachi)", 25_000, "used",
                  source="community-olx"),
            Offer("reddit seller #c", 27_000, "used",
                  source="community-reddit"),
            Offer("Zestro", 28_499, "used", source="dealer"),
        ]
        result = verdict("rx-580-8gb", offers, "used", "community")
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.n_stores, 3)  # dealer never mixed in
        self.assertEqual(result.median_pkr, 26_500)
        self.assertEqual(result.source, "community")
        # Platform stays visible in the evidence offers.
        self.assertEqual({o.source for o in result.kept},
                         {"community-fb", "community-olx", "community-reddit"})

    def test_import_platform_tag_and_dedupe(self):
        tools = make_tools()
        post = ("Source: facebook\n"
                "Group: PPG Pakistan PC Gamers Buy & Sell\n"
                "WTS RX 580 8GB used Rs 26,500 Lahore deal via admin")
        first = tools.import_community_post(post)
        self.assertNotIn("error", first)
        self.assertEqual(first["offer"]["source"], "community-fb")
        self.assertEqual(first["group"], "PPG Pakistan PC Gamers Buy & Sell")
        again = tools.import_community_post(post)
        self.assertTrue(again["duplicate"])
        self.assertEqual(len(tools.get_history("rx-580-8gb")["points"]), 1)

    def test_sold_and_stale_are_evidence_only(self):
        tools = make_tools()
        sold = tools.import_community_post(
            "RX 580 8GB used SOLD Rs 24,000 Lahore", source="community-fb")
        self.assertTrue(sold["sold"])
        self.assertFalse(sold["offer"]["in_stock"])
        stale = tools.import_community_post(
            "GTX 1050 Ti 4GB used Rs 27,000 Karachi",
            source="community-olx", posted_date="2026-01-01")
        self.assertTrue(stale["stale"])
        self.assertFalse(stale["offer"]["in_stock"])

    def test_whole_pc_post_rejected(self):
        result = make_tools().import_community_post(
            "Complete gaming PC with RX 580 8GB, price Rs 85,000 Lahore",
            source="community-fb")
        self.assertIn("error", result)


class TestInboxImport(unittest.TestCase):
    def test_multi_post_dedupe_unparseable_and_moves(self):
        tools = make_tools()
        with tempfile.TemporaryDirectory() as tmp:
            inbox = Path(tmp)
            (inbox / "fb-ppg.txt").write_text(
                "Group: PPG Pakistan PC Gamers Buy & Sell\n"
                "WTS RX 580 8GB used Rs 26,500 Lahore\n"
                "---\n"
                "WTS PS5 disc version used Rs 145,000 Karachi\n",
                encoding="utf-8")
            (inbox / "whatsapp-group.txt").write_text(
                "Xbox Series S used Rs 78,000 Islamabad\n", encoding="utf-8")
            (inbox / "insta-sellers.txt").write_text(
                "RX 580 8GB for sale, DM for price\n", encoding="utf-8")
            (inbox / "screenshot1.png").write_bytes(b"not-a-real-png")

            report = import_inbox(tools, inbox)
            self.assertEqual(report["imported"], 3)
            self.assertEqual(report["unparseable"], 1)
            self.assertEqual(report["pending_ocr"], ["screenshot1.png"])
            self.assertTrue((inbox / "processed" / "fb-ppg.txt").exists())
            self.assertTrue((inbox / "failed" / "insta-sellers.txt").exists())
            self.assertTrue(Path(report["report_path"]).exists())

            # Platform tags landed in history evidence.
            sources = {p["source"] for p in
                       tools.get_history("rx-580-8gb")["points"]}
            self.assertEqual(sources, {"community-fb"})
            self.assertEqual(
                tools.get_history("console-xbox-series-s")["points"][0]["source"],
                "community-whatsapp")

            # Re-dropping the same file: duplicates skipped, not re-saved.
            (inbox / "fb-ppg.txt").write_text(
                "Group: PPG Pakistan PC Gamers Buy & Sell\n"
                "WTS RX 580 8GB used Rs 26,500 Lahore\n"
                "---\n"
                "WTS PS5 disc version used Rs 145,000 Karachi\n",
                encoding="utf-8")
            second = import_inbox(tools, inbox)
            self.assertEqual(second["imported"], 0)
            self.assertEqual(second["duplicates_skipped"], 2)
            self.assertEqual(
                len(tools.get_history("rx-580-8gb")["points"]), 1)


class TestPublicSweep(unittest.TestCase):
    def test_missing_key_returns_exact_queries(self):
        tools = make_tools()
        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch("price_agent.tools.optional_key", return_value=""), \
                mock.patch("price_agent.tools.proxy_configured",
                           return_value=False):
            result = tools.check_community_posts("rx-580-8gb")
        # v19: direct Reddit/Daraz/OLX runs keyless; indexed FB
        # search off is stated in diagnostics, not a dead error.
        self.assertIn("login-walled",
                      result["diagnostics"]["facebook"]["note"])
        queries = result["queries_would_run"]
        # v17: seller-style queries, 8 bounded (3 FB + 2 Reddit
        # r/PakGamers WTS + OLX/Daraz/Insta), no quoted catalog name.
        self.assertEqual([q["domain"] for q in queries],
                         ["facebook.com"] * 3 + ["reddit.com"] * 2 +
                         ["olx.com.pk", "daraz.pk", "instagram.com"])
        self.assertIn("facebook marketplace RX580",
                      queries[0]["query"])
        self.assertIn("diagnostics", result)
        self.assertIn("paste-import", result["paste_import_always"])

    def test_snippet_saved_only_verbatim_exact_match(self):
        tools = make_tools()
        canned = {
            "olx.com.pk": {"results": [{
                "title": "RX 580 8GB used for sale",
                "url": "https://www.olx.com.pk/item/rx-580-8gb-iid-1",
                "snippet": "Sapphire RX 580 8GB used, demand Rs 25,500, Lahore",
                "published_date": "2026-12-23"}]},
            "daraz.pk": {"results": [{
                "title": "RX 580 4GB",
                "url": "https://www.daraz.pk/products/rx580-4gb",
                "snippet": "RX 580 4GB Rs 19,999",
                "published_date": "2026-12-23"}]},
            "reddit.com": {"results": [{
                "title": "WTS RX 580 8GB",
                "url": "https://www.reddit.com/r/PakGamers/comments/x",
                "snippet": "RX 580 8GB, DM for price",
                "published_date": "2026-12-23"}]},
        }
        tools.search_web = lambda q, domains=None, max_results=8: \
            canned.get(domains[0], {"results": []})
        with mock.patch("price_agent.tools.optional_key",
                        return_value="test-key"):
            result = tools.check_community_posts("rx-580-8gb")
        self.assertEqual(len(result["saved"]), 1)
        saved = result["saved"][0]
        self.assertEqual(saved["offer"]["price_pkr"], 25_500)
        self.assertEqual(saved["offer"]["source"], "community-olx")
        reasons = " ".join(r.get("reason", "") for r in result["rejected"])
        self.assertIn("no exact match", reasons)      # 4GB rejected
        self.assertIn("no verbatim price", reasons)  # DM-price rejected

    def test_public_queries_cover_platforms(self):
        queries = public_queries(get_part("console-ps5-disc"))
        self.assertEqual({q["source_tag"] for q in queries},
                         {"community-olx", "community-daraz",
                          "community-reddit", "community-fb",
                          "community-insta"})


if __name__ == "__main__":
    unittest.main()
