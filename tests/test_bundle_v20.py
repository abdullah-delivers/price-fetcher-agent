"""v20: bundle/combo routing + motherboard catalog + suggestions.

Muhammad screenshot (25 Dec 02:57 PKT): "please let me know the
price of 5 2600 with a320 gigabyte" took 38.1s in the LLM loop,
ended at step budget with "Blocked by: unknown part_id
'gigabyte-a320m'", offers saved 3 but no verdict/total shown.
Root causes: A320 not in catalog, "with" never split into two
parts, unknown part_id dead-ended with no suggestions.
"""

import time
import unittest

import _bootstrap  # noqa: F401

from price_agent.agent import synthesize_partial_answer
from price_agent.catalog import CATALOG, catalog_counts, get_part
from price_agent.community import seller_aliases
from price_agent.fastpath import (
    classify_goal, identify_part, run_fast_bundle, two_part_match)
from price_agent.match import match_title
from price_agent.pricing import Offer
from price_agent.store import PriceStore
from price_agent.tools import AgentTools, suggest_parts

SCREENSHOT_Q = "please let me know the price of 5 2600 with a320 gigabyte"


def make_tools():
    store = PriceStore(":memory:")
    return AgentTools(store, fetch_delay=0), store


def seed(store, part_id, offers):
    store.upsert_part(get_part(part_id))
    for store_name, price, condition, source in offers:
        store.add_offer(
            part_id,
            Offer(store_name, price, condition, source=source,
                  url="https://example.com/listing"),
            source=source)


class TestMotherboardCatalog(unittest.TestCase):
    def test_chipsets_present_197_total(self):
        self.assertEqual(len(CATALOG), 197)
        self.assertEqual(catalog_counts()["motherboard"], 15)
        for chip in ("a320", "b350", "b450", "b550", "x470", "x570",
                     "h110", "h310", "b360", "b460", "b560", "h510",
                     "h610", "b660"):
            self.assertIn(f"{chip}-motherboard",
                          {p.id for p in CATALOG})

    def test_brand_aliases_resolve(self):
        self.assertEqual(identify_part("a320 gigabyte"),
                         "a320-motherboard")
        self.assertEqual(identify_part("gigabyte a320m price"),
                         "a320-motherboard")
        self.assertEqual(identify_part("MSI B450M price"),
                         "b450-motherboard")
        self.assertEqual(identify_part("5 2600"), "ryzen-5-2600")
        self.assertEqual(identify_part("5 2600x"), "ryzen-5-2600x")

    def test_board_title_matching_and_forbidden(self):
        self.assertTrue(match_title(
            "Gigabyte A320M-S2H Motherboard",
            get_part("a320-motherboard")).matched)
        self.assertFalse(match_title(
            "Gigabyte B450M DS3H Motherboard",
            get_part("a320-motherboard")).matched)
        self.assertTrue(match_title(
            "MSI B660M Mortar DDR4",
            get_part("b660-motherboard")).matched)

    def test_seller_aliases_for_boards(self):
        aliases = seller_aliases(get_part("a320-motherboard"))
        self.assertIn("Gigabyte A320M motherboard", aliases)


class TestBundleRouting(unittest.TestCase):
    def test_screenshot_question_is_fast_bundle(self):
        self.assertEqual(two_part_match(SCREENSHOT_Q),
                         ["ryzen-5-2600", "a320-motherboard"])
        route = classify_goal(SCREENSHOT_Q)
        self.assertEqual(route["route"], "fast")
        self.assertEqual(route["kind"], "bundle")
        self.assertEqual(route["candidates"],
                         ["ryzen-5-2600", "a320-motherboard"])

    def test_plus_and_combo_forms(self):
        for goal in ("ryzen 5 2600 + b450 price",
                     "2600 with b450 combo price",
                     "bundle price of ryzen 5 2600 and a320"):
            route = classify_goal(goal)
            self.assertEqual(route["kind"], "bundle", goal)

    def test_bundle_total_same_bucket_fast(self):
        tools, store = make_tools()
        seed(store, "ryzen-5-2600", [
            ("olx seller", 13_000, "used", "community-olx"),
            ("fb seller", 14_000, "used", "community-fb")])
        seed(store, "a320-motherboard", [
            ("olx seller", 9_000, "used", "community-olx"),
            ("daraz seller", 11_000, "used", "community-daraz")])
        started = time.perf_counter()
        payload = run_fast_bundle(
            tools, store, ["ryzen-5-2600", "a320-motherboard"],
            "Ryzen 5 2600 + A320")
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 1.0)
        self.assertEqual(payload["mode"], "fast-bundle")
        self.assertIn("Bundle total", payload["answer"])
        self.assertIn("Rs 22,000", payload["answer"])  # 13k + 9k
        self.assertTrue(payload["bundle_totals"][0]["same_bucket"])

    def test_bundle_mixed_buckets_labelled(self):
        tools, store = make_tools()
        seed(store, "ryzen-5-2600", [
            ("olx seller", 13_000, "used", "community-olx")])
        seed(store, "a320-motherboard", [
            ("czone", 16_999, "new", "store")])
        payload = run_fast_bundle(
            tools, store, ["ryzen-5-2600", "a320-motherboard"])
        self.assertIn("Cheapest combination", payload["answer"])
        self.assertIn("used · community", payload["answer"])
        self.assertIn("new · store", payload["answer"])
        self.assertIn("Rs 29,999", payload["answer"])

    def test_bundle_no_price_no_guessed_total(self):
        tools, store = make_tools()
        # Live check would hit network; stub sweep/community off by
        # seeding one side only and monkeypatching tools.
        seed(store, "ryzen-5-2600", [
            ("olx seller", 13_000, "used", "community-olx")])
        tools.sweep = lambda *a, **k: {"checked": 0, "failures": []}
        tools.check_community_posts = lambda *a, **k: {
            "diagnostics": {"per_source": {}}}
        payload = run_fast_bundle(
            tools, store, ["ryzen-5-2600", "a320-motherboard"])
        self.assertIn("No bundle total yet", payload["answer"])
        self.assertEqual(payload["bundle_totals"], [])


class TestUnknownPartSuggestions(unittest.TestCase):
    def test_gigabyte_a320m_suggests_a320(self):
        suggestions = suggest_parts("gigabyte-a320m")
        self.assertEqual(suggestions[0]["part_id"], "a320-motherboard")

    def test_tool_error_carries_suggestions(self):
        tools, _store = make_tools()
        result = tools.compare_prices("gigabyte-a320m")
        self.assertIn("suggestions", result)
        self.assertEqual(result["suggestions"][0]["part_id"],
                         "a320-motherboard")
        self.assertIn("a320-motherboard", result["error"])


class TestSynthesisShowsOffers(unittest.TestCase):
    def test_saved_offers_and_specific_next_step(self):
        answer = synthesize_partial_answer(SCREENSHOT_Q, [{
            "name": "compare_prices",
            "arguments": {"part_id": "ryzen-5-2600"},
            "result": {"part_id": "ryzen-5-2600", "verdicts": [{
                "condition": "used", "source": "community",
                "status": "insufficient_data", "n_offers": 1,
                "lowest_pkr": 13_000, "lowest_store": "OLX listing",
                "offers": [{"price_pkr": 13_000,
                            "display_store": "OLX listing",
                            "url": "https://example.com/x"}]}]},
        }])
        self.assertIn("Saved offers", answer)
        self.assertIn("Rs 13,000", answer)
        self.assertIn("https://example.com/x", answer)
        self.assertIn("AMD Ryzen 5 2600", answer)
        self.assertNotIn("ask a narrower", answer)


if __name__ == "__main__":
    unittest.main()
