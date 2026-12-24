"""v6 speed + absurd-price tests.

Simple price questions must answer deterministically (no LLM, no
OpenRouter key), and absurd prices (phone/ad-id digits captured as
Rs 1.1 billion) must be rejected at parse, verdict, and clean-up.
No network: Exa/OpenRouter are absent or mocked.
"""

import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import _bootstrap  # noqa: F401

from price_agent.fastpath import classify_goal
from price_agent.pricing import Offer, verdict
from price_agent.store import PriceStore
from price_agent.tools import AgentTools, find_price
from price_agent.ui import make_server, starter_pack_summary


class TestRouter(unittest.TestCase):
    def test_muhammads_exact_question_is_fast(self):
        route = classify_goal("what the price of the 2600 x amd")
        self.assertEqual(route["route"], "fast")
        self.assertEqual(route["part_id"], "ryzen-5-2600x")

    def test_tolerant_aliases(self):
        cases = {
            "2600x": "ryzen-5-2600x",
            "ryzen 2600x price": "ryzen-5-2600x",
            "rx580 8gb": "rx-580-8gb",
            "rx 580 8gb price": "rx-580-8gb",
            "1050 ti": "gtx-1050-ti-4gb",
            "h81 price": "h81-motherboard",
            "5060 ti 16": "rtx-5060-ti-16gb",
            "5060 ti 8gb price": "rtx-5060-ti-8gb",
            "i5 4570 kitna hai": "i5-4570",
        }
        for goal, part_id in cases.items():
            with self.subTest(goal=goal):
                route = classify_goal(goal)
                self.assertEqual(route["route"], "fast", route)
                self.assertEqual(route["part_id"], part_id)

    def test_complex_and_ambiguous_go_to_llm(self):
        for goal in (
            "compare 2600 vs 2600x",
            "which is better, rx 580 8gb or 1050 ti?",
            "recommend a build with ryzen 2600x",
            "why is the 2600x price rising? show trend chart",
            "hello there",
            "price of a good pc",
        ):
            with self.subTest(goal=goal):
                self.assertEqual(classify_goal(goal)["route"], "llm")

    def test_v9_any_catalog_part_fast_routes(self):
        # Muhammad's screenshot bug (24 Dec 23:39): "please let me
        # know the price of RX 6800xt" fell through to the LLM route
        # and errored on his missing OpenRouter key. Simple price
        # questions for ANY catalog part must fast-route: glued
        # suffixes, brand prefix optional, VRAM optional only for
        # single-VRAM-variant families.
        cases = {
            "please let me know the price of RX 6800xt":
                "rx-6800-xt-16gb",
            "price of RX 6800 XT": "rx-6800-xt-16gb",
            "6700 xt price": "rx-6700-xt-12gb",
            "3060 ti price": "rtx-3060-ti-8gb",   # single variant
            "3070 price": "rtx-3070-8gb",
            "price of 2600 x amd": "ryzen-5-2600x",
            "2060super price": "rtx-2060-super-8gb",
            "7900xtx price": "rx-7900-xtx-24gb",
            "7900 gre price": "rx-7900-gre-16gb",
            "580 8gb price": "rx-580-8gb",
            "g502 hero price": "mouse-logitech-g502-hero",
            "arctis nova 7 price":
                "headset-steelseries-arctis-nova-7",
            "ddr4 16gb 3200 price": "ram-ddr4-16gb-3200",
            "ddr4 16gb kit 3200 price": "ram-ddr4-16gb-kit-2x8-3200",
            "650w gold price": "psu-650w-gold",
            "24in 1080p 144hz price": "monitor-24in-1080p-144hz",
            "ps5 digital price": "console-ps5-digital",
            "i5 4590 price": "i5-4590",
            "mechanical 60 keyboard price":
                "keyboard-mechanical-wired-60",
        }
        for goal, part_id in cases.items():
            with self.subTest(goal=goal):
                route = classify_goal(goal)
                self.assertEqual(route["route"], "fast", route)
                self.assertEqual(route["part_id"], part_id)

    def test_v9_ambiguous_variants_still_never_guessed(self):
        # v18: ambiguous variant price questions list EVERY variant
        # deterministically (family table) — still never guessed,
        # and never the slow LLM loop ("xbox prices" 80.3s bug).
        for goal in (
            "rx 580 price",       # 4GB or 8GB?
            "5060 ti price",      # 8GB or 16GB?
            "3060 price",         # 8GB or 12GB?
            "rx 570 price",       # 4GB or 8GB?
            "ps5 price",          # disc or digital?
            "g pro x price",      # mouse or headset?
        ):
            with self.subTest(goal=goal):
                route = classify_goal(goal)
                self.assertEqual(route["route"], "fast", route)
                self.assertEqual(route["kind"], "family", route)
                self.assertGreaterEqual(len(route["candidates"]), 2)
        for goal in (
            "6800 xt 8gb price",  # wrong VRAM stated
            "compare 6800 xt vs 3070",
            "rx 580 8gb and 6800 xt price",  # two parts named
            "6800 xt 3070 price",            # two parts named
        ):
            with self.subTest(goal=goal):
                self.assertEqual(classify_goal(goal)["route"], "llm")

    def test_v10_about_questions_route_fast_profile(self):
        # Muhammad's screenshot bug (24 Dec 23:49): "tell me about
        # RX 6800xt" waited 27.5s on the free LLM, got empty answer.
        cases = {
            "tell me about RX 6800xt": "rx-6800-xt-16gb",
            "what is rx 6800 xt": "rx-6800-xt-16gb",
            "tell me about rx 580 8gb": "rx-580-8gb",
            "details of 3070": "rtx-3070-8gb",
            "info about ryzen 2600x": "ryzen-5-2600x",
        }
        for goal, part_id in cases.items():
            with self.subTest(goal=goal):
                route = classify_goal(goal)
                self.assertEqual(route["route"], "fast", route)
                self.assertEqual(route["kind"], "profile")
                self.assertEqual(route["part_id"], part_id)
        # Price wording still wins over about wording.
        route = classify_goal("what is the price of rx 6800 xt")
        self.assertEqual(route["kind"], "price")
        # Complex about-questions still use the agent brain.
        self.assertEqual(
            classify_goal(
                "tell me about rx 6800 xt vs rtx 3070")["route"],
            "llm")

    def test_v10_ambiguous_family_asks_variant_never_guesses(self):
        route = classify_goal("tell me about rx 580")
        self.assertEqual(route["route"], "fast")
        self.assertEqual(route["kind"], "variant")
        self.assertIsNone(route["part_id"])
        self.assertEqual(route["candidates"],
                         ["rx-580-4gb", "rx-580-8gb"])
        route = classify_goal("tell me about 5060 ti")
        self.assertEqual(route["kind"], "variant")
        self.assertEqual(route["candidates"],
                         ["rtx-5060-ti-8gb", "rtx-5060-ti-16gb"])

    def test_v9_every_catalog_name_fast_routes_to_itself(self):
        from price_agent.catalog import CATALOG
        for part in CATALOG:
            with self.subTest(part=part.id):
                route = classify_goal(f"{part.name} price")
                self.assertEqual(route["route"], "fast", route)
                self.assertEqual(route["part_id"], part.id)


class TestAbsurdPriceParsing(unittest.TestCase):
    def test_billion_digit_snippets_rejected(self):
        for text in ("Price: 1116201158",
                     "Rs 1,116,201,158",
                     "OLX ad Rs 1116201158 Lahore",
                     "call me Rs 03001234567",
                     "Rs 1000k",
                     "Rs 1,000,001",
                     "Rs 50"):
            with self.subTest(text=text):
                price, saw_absurd = find_price(text)
                self.assertIsNone(price)
                self.assertTrue(saw_absurd)

    def test_real_prices_accepted(self):
        cases = {
            "Rs 26,500": 26_500,
            "RX 580 8GB demand Rs 25500": 25_500,
            "2600X price: 13,000": 13_000,
            "Rs 26k": 26_000,
            "Rs 999k": 999_000,
            "Rs 1,000,000": 1_000_000,
            "price 1116201158 or Rs 13,000": 13_000,
            "GTX 1050 Ti 4GB used Rs 27,000 Karachi": 27_000,
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                price, _ = find_price(text)
                self.assertEqual(price, expected)

    def test_verdict_bogus_billions_do_not_poison(self):
        offers = [
            Offer(f"olx seller {i}", 1_116_201_158 + i * 1_000_000,
                  "used", source="community-olx")
            for i in range(4)
        ] + [Offer("real seller", 13_000, "used",
                   source="community-olx")]
        result = verdict("ryzen-5-2600x", offers, "used", "community")
        self.assertEqual(result.status, "insufficient_data")
        self.assertIsNone(result.median_pkr)
        self.assertEqual([o.price_pkr for o in result.kept], [13_000])
        self.assertEqual(len(result.rejected_outliers), 4)
        self.assertIn("absurd", result.message)

    def test_starter_summary_lowest_ignores_absurd(self):
        store = PriceStore(":memory:")
        tools = AgentTools(store, fetch_delay=0)
        from price_agent.catalog import get_part
        store.upsert_part(get_part("ryzen-5-2600x"))
        store.add_offer("ryzen-5-2600x", Offer(
            "olx seller", 1_116_201_158, "used",
            source="community-olx"), source="community-olx")
        store.add_offer("ryzen-5-2600x", Offer(
            "real seller", 13_000, "used",
            source="community-olx"), source="community-olx")
        summary = starter_pack_summary(tools, store)
        row = next(p for p in summary["parts"]
                   if p["id"] == "ryzen-5-2600x")
        self.assertEqual(row["lowest_community"]["price_pkr"], 13_000)

    def test_whole_pc_community_snippet_rejected(self):
        tools = AgentTools(PriceStore(":memory:"), fetch_delay=0)
        canned = {"olx.com.pk": {"results": [{
            "title": "Gaming PC RX 580 8GB complete system",
            "url": "https://www.olx.com.pk/item/gaming-pc-iid-9",
            "snippet": "Full gaming pc with RX 580 8GB, Rs 85,000, Lahore",
            "published_date": "2026-12-23"}]}}
        tools.search_web = lambda q, domains=None, max_results=8: \
            canned.get(domains[0], {"results": []})
        with mock.patch("price_agent.tools.optional_key",
                        return_value="test-key"):
            result = tools.check_community_posts("rx-580-8gb")
        self.assertEqual(result["saved"], [])
        reasons = " ".join(r.get("reason", "")
                           for r in result["rejected"])
        self.assertIn("whole-PC", reasons)


class TestFastEndpoint(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = str(Path(cls.tmp.name) / "prices.db")
        cls.server = make_server(cls.db, port=0)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(
            target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.old_env = {k: os.environ.pop(k, None) for k in
                       ("OPENROUTER_API_KEY", "EXA_API_KEY",
                        "PRICE_PROXY_URL")}
        # v16 ships live proxy; these tests are keyless/offline.
        os.environ["PRICE_PROXY_URL"] = ""

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()
        os.environ.pop("PRICE_PROXY_URL", None)
        for key, value in cls.old_env.items():
            if value is not None:
                os.environ[key] = value

    def _get(self, path):
        with urllib.request.urlopen(
                f"http://127.0.0.1:{self.port}{path}", timeout=10) as r:
            return r.status, r.read().decode("utf-8")

    def _post(self, path, payload):
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=30) as resp:
                return resp.status, json.loads(resp.read().decode())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode())

    def test_page_has_fast_hint_chip_table_and_clean_button(self):
        status, page = self._get("/")
        self.assertEqual(status, 200)
        for marker in ("Fast price lookup", "price of 2600x",
                       "Fast answer", "answer-table", "renderAnswer",
                       "btnCleanBad", "Clean bad prices", "offer-title",
                       "Checking saved data"):
            self.assertIn(marker, page)

    def test_header_engaging_line_and_quick_chips(self):
        status, page = self._get("/")
        self.assertEqual(status, 200)
        header = page.split("</header>")[0]
        # Key/parts pills are gone from the header.
        self.assertNotIn("pillOpenRouter", header)
        self.assertNotIn("pillExa", header)
        self.assertNotIn("pillParts", header)
        self.assertNotIn("OpenRouter key:", header)
        # Engaging client line + quick chips with part ids.
        self.assertIn("Don't overpay for your next upgrade", header)
        self.assertIn("check the market first", header)
        for part_id in ("rx-580-8gb", "ryzen-5-2600x",
                        "rtx-5060-ti-8gb", "gtx-1050-ti-4gb"):
            self.assertIn(f'data-part-id="{part_id}"', header)
        # Parts count moved to the picker; key status discreet in
        # the footer, boolean-only.
        self.assertIn('id="partsCount"', page)
        self.assertIn("Components", page)
        self.assertIn('id="keyStatus"', page)

    def test_footer_profile_links(self):
        status, page = self._get("/")
        self.assertEqual(status, 200)
        for href in (
            "https://www.linkedin.com/in/"
            "muhammad-abdullah-khan-deliverability",
            "https://contra.com/muhammad_abdullah_khan_oiadqqse/about",
            "https://www.fiverr.com/abdullah_inbox/"
            "fix-spf-dkim-dmarc-and-set-up-instantly-or-smartlead-"
            "deliverability",
            "https://github.com/abdullah-delivers",
        ):
            self.assertIn(f'href="{href}"', page)
        self.assertIn("© 2026 <b>Muhammad Abdullah Khan</b>", page)
        self.assertIn("footer-links", page)
        self.assertIn('rel="noopener noreferrer"', page)
        for href in (
            "https://abdullah-delivers.github.io/email-auth-checker/",
            "https://abdullah-delivers.github.io/gov-jobs-pk/",
            "https://abdullah-delivers.github.io/pc-parts-fps-model/",
            "https://www.youtube.com/@HowItActuallyOperates",
            "https://github.com/abdullah-delivers/"
            "cold-email-infrastructure-checklist",
        ):
            self.assertIn(f'href="{href}"', page)
        for name in ("Email Auth Checker", "GOVJOBS PK",
                     "FrameForge PC Builder",
                     "How It Actually Operates (YouTube)",
                     "Cold Email Checklist"):
            self.assertIn(name, page)
        # v11: Instagram pill removed at Muhammad's word.
        self.assertNotIn("instagram.com/emailauthchecker", page)

    def test_fast_saved_answer_without_openrouter_key(self):
        # Seed saved data via paste-import (no keys needed).
        status, imported = self._post("/api/import-post", {
            "text": "WTS Ryzen 5 2600X used Rs 13,000 Lahore",
            "source": "community-fb", "group": "PPG"})
        self.assertEqual(status, 200)
        self.assertNotIn("error", imported)
        # His exact question: instant, deterministic, no LLM key set.
        with mock.patch("price_agent.fastpath.optional_key",
                        return_value=""):
            status, data = self._post("/api/agent", {
                "goal": "what the price of the 2600 x amd"})
        self.assertEqual(status, 200)
        self.assertEqual(data["mode"], "fast-saved")
        self.assertEqual(data["part_id"], "ryzen-5-2600x")
        self.assertIn("13,000", data["answer"])
        self.assertIn("Fast answer from saved data", data["answer"])
        self.assertIn("elapsed_ms", data)
        self.assertLess(data["elapsed_ms"], 5_000)

    def test_fast_live_no_seed_no_keys_is_honest(self):
        with mock.patch("price_agent.fastpath.optional_key",
                        return_value=""):
            status, data = self._post("/api/agent", {
                "goal": "rx 6600 xt 8gb price"})
        self.assertEqual(status, 200)
        self.assertEqual(data["mode"], "fast-live")
        self.assertIn("No saved prices", data["answer"])
        self.assertTrue(any("Exa" in f for f in data["failures"]))
        self.assertIn("elapsed_ms", data)

    def test_v9_6800xt_question_fast_without_any_keys(self):
        # Muhammad's exact screenshot question, no keys set: must
        # answer fast-live honestly, never the OpenRouter-key error.
        with mock.patch("price_agent.fastpath.optional_key",
                        return_value=""):
            status, data = self._post("/api/agent", {
                "goal": "please let me know the price of RX 6800xt"})
        self.assertEqual(status, 200)
        self.assertEqual(data["mode"], "fast-live")
        self.assertEqual(data["part_id"], "rx-6800-xt-16gb")
        self.assertNotIn("error", data)
        self.assertIn("No saved prices", data["answer"])
        self.assertIn("EXA_API_KEY", data["answer"])
        self.assertIn("Free mode", data["answer"])
        self.assertIn("Unlock AI brain + Facebook search",
                      data["answer"])
        self.assertIn("Components picker", data["answer"])
        self.assertIn("Import Post", data["answer"])
        self.assertTrue(any("Exa" in f for f in data["failures"]))

    def test_v10_about_6800xt_fast_profile_without_keys(self):
        with mock.patch("price_agent.fastpath.optional_key",
                        return_value=""):
            status, data = self._post("/api/agent", {
                "goal": "tell me about RX 6800xt"})
        self.assertEqual(status, 200)
        self.assertTrue(data["mode"].startswith("fast-profile"),
                        data)
        self.assertEqual(data["kind"], "profile")
        self.assertEqual(data["part_id"], "rx-6800-xt-16gb")
        self.assertTrue(data["answer"].strip())
        self.assertIn("AMD Radeon RX 6800 XT 16GB", data["answer"])
        self.assertIn("Graphics card (GPU)", data["answer"])
        self.assertIn("**VRAM:** 16GB", data["answer"])
        self.assertIn("price of AMD Radeon RX 6800 XT 16GB",
                      data["answer"])
        self.assertNotIn("agent returned no answer", data["answer"])
        self.assertLess(data["elapsed_ms"], 5_000)

    def test_v10_about_ambiguous_family_variant_answer(self):
        status, data = self._post("/api/agent", {
            "goal": "tell me about rx 580"})
        self.assertEqual(status, 200)
        self.assertEqual(data["mode"], "fast-variant")
        self.assertIn("Which variant?", data["answer"])
        self.assertIn("RX 580 4GB", data["answer"])
        self.assertIn("RX 580 8GB", data["answer"])

    def test_v10_page_never_shows_raw_empty_answer(self):
        status, page = self._get("/")
        self.assertEqual(status, 200)
        self.assertNotIn("(agent returned no answer)", page)
        self.assertIn("Fallback answer", page)
        self.assertIn("free model returned an empty answer", page)

    def test_v15_llm_keyless_complex_goal_fallback_not_dead_error(self):
        # v15: complex goal with no own key + no proxy returns a
        # deterministic Free-mode fallback + unlock hint, not an error.
        with mock.patch("price_agent.agent.optional_key",
                        return_value=""), \
                mock.patch("price_agent.agent.chat_available",
                           return_value=False):
            status, data = self._post("/api/agent", {
                "goal": "compare rx 6800 xt vs rtx 3070"})
        self.assertEqual(status, 200)
        self.assertNotIn("error", data)
        self.assertEqual(data["mode"], "fallback")
        self.assertIn("Free mode", data["answer"])
        self.assertIn("Unlock AI brain + Facebook search",
                      data["answer"])

    def test_clean_bad_prices_removes_only_bogus_rows(self):
        from price_agent.catalog import get_part
        store = PriceStore(self.db)
        store.upsert_part(get_part("gtx-1050-ti-4gb"))
        store.add_offer("gtx-1050-ti-4gb", Offer(
            "olx seller", 1_116_201_158, "used",
            source="community-olx"), source="community-olx")
        store.add_offer("gtx-1050-ti-4gb", Offer(
            "real seller", 27_000, "used",
            source="community-olx"), source="community-olx")
        store.close()
        status, data = self._post("/api/clean-bad-prices", {})
        self.assertEqual(status, 200)
        self.assertEqual(data["removed_offers"], 1)
        self.assertEqual(data["removed_history"], 1)
        self.assertEqual(data["removed_total"], 2)
        status, body = self._get(
            "/api/verdict?part_id=gtx-1050-ti-4gb")
        verdicts = json.loads(body)["verdicts"]
        prices = [o["price_pkr"] for v in verdicts
                  for o in v["offers"]]
        self.assertEqual(prices, [27_000])


if __name__ == "__main__":
    unittest.main()
