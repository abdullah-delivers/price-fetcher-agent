"""v20 open-world: random component questions check the internet.

Muhammad: he will ask RANDOM component questions — agent should
think cognitively and simply check the internet, not only catalog
parts. Non-catalog price question -> phrase extraction ->
all-stores + direct Reddit/OLX/Daraz + indexed search -> verbatim
listings table/lowest/median/graph, labelled variant not
verified, saved as custom part. Never unknown-part dead end.
"""

import unittest

import _bootstrap  # noqa: F401

from price_agent.fastpath import classify_goal
from price_agent.openworld import (
    extract_phrase, relevant, run_open_world)
from price_agent.store import PriceStore
from price_agent.tools import AgentTools


def make_tools():
    store = PriceStore(":memory:")
    return AgentTools(store, fetch_delay=0), store


G29_FIXTURES = [
    {"title": "Logitech G29 Driving Force Steering Wheel",
     "snippet": "Logitech G29 steering wheel demand 65k Lahore",
     "url": "https://example.com/g29-a", "source": "community-fb",
     "source_label": "Facebook"},
    {"title": "Logitech G29 Steering Wheel for PS5 PC",
     "snippet": "Price Rs 72,500 Karachi",
     "url": "https://example.com/g29-b", "source": "community-olx",
     "source_label": "OLX"},
    {"title": "[WTS] Logitech G29 wheel - PKR 60,000 (Islamabad)",
     "snippet": "used G29 steering wheel",
     "url": "https://example.com/g29-c",
     "source": "community-reddit", "source_label": "Reddit"},
    {"title": "WTB Logitech G29 steering wheel budget 40k",
     "snippet": "want to buy",
     "url": "https://example.com/g29-wtb",
     "source": "community-reddit", "source_label": "Reddit"},
    {"title": "Logitech G502 Hero gaming mouse",
     "snippet": "Rs 12,000",
     "url": "https://example.com/g502", "source": "store",
     "source_label": "CZONE"},
]

IPHONE_FIXTURES = [
    {"title": "iPhone 12 128GB PTA approved",
     "snippet": "used iPhone 12 demand 1.15 lakh Lahore",
     "url": "https://example.com/ip-a", "source": "community-olx",
     "source_label": "OLX"},
    {"title": "Apple iPhone 12 64GB",
     "snippet": "Rs 98,000 Karachi",
     "url": "https://example.com/ip-b", "source": "community-fb",
     "source_label": "Facebook"},
    {"title": "iPhone 12 Pro Max 256GB",
     "snippet": "Rs 165,000",
     "url": "https://example.com/ip-c", "source": "community-olx",
     "source_label": "OLX"},
]


class TestPhraseExtraction(unittest.TestCase):
    def test_phrases(self):
        self.assertEqual(
            extract_phrase(
                "price of Logitech G29 steering wheel Pakistan"),
            ("Logitech G29 steering wheel", ""))
        self.assertEqual(
            extract_phrase("how much is a used iPhone 12 in Pakistan"),
            ("iPhone 12", "used"))
        self.assertEqual(
            extract_phrase("price of Gigabyte A320M S2H"),
            ("Gigabyte A320M S2H", ""))

    def test_routing_open_world_not_family_or_llm(self):
        for goal in ("price of Logitech G29 steering wheel Pakistan",
                     "how much is a used iPhone 12 in Pakistan"):
            route = classify_goal(goal)
            self.assertEqual(route["route"], "fast", goal)
            self.assertEqual(route["kind"], "open_world", goal)
        # Brand-only stays family; catalog bundle stays bundle.
        self.assertEqual(classify_goal("logitech prices")["kind"],
                         "family")
        self.assertEqual(classify_goal(
            "price of 5 2600 with a320 gigabyte")["kind"], "bundle")

    def test_relevance_model_tokens(self):
        self.assertTrue(relevant("Logitech G29 steering wheel",
                                 "Logitech G29 Driving Force"))
        self.assertFalse(relevant("Logitech G29 steering wheel",
                                  "Logitech G502 Hero mouse"))


class TestOpenWorldAnswer(unittest.TestCase):
    def test_g29_fixture_listings(self):
        tools, store = make_tools()
        payload = run_open_world(
            tools, store,
            "price of Logitech G29 steering wheel Pakistan",
            fixture_listings=G29_FIXTURES)
        self.assertEqual(payload["mode"], "fast-open-world")
        self.assertEqual(len(payload["listings"]), 3)  # WTB+G502 out
        self.assertEqual(payload["lowest_pkr"], 60_000)
        self.assertEqual(payload["median_pkr"], 65_000)
        self.assertIn("Not in catalog", payload["answer"])
        self.assertIn("variant not verified", payload["answer"])
        self.assertIn("Rs 60,000", payload["answer"])
        self.assertTrue(payload["variants"])  # graph rows
        # Saved as custom part for repeat/picker.
        customs = store.custom_parts()
        self.assertEqual(len(customs), 1)
        self.assertEqual(customs[0]["category"], "custom")
        self.assertTrue(store.offers_for(payload["part_id"]))

    def test_iphone_lakh_and_range(self):
        tools, store = make_tools()
        payload = run_open_world(
            tools, store, "how much is a used iPhone 12 in Pakistan",
            fixture_listings=IPHONE_FIXTURES)
        prices = [x["price_pkr"] for x in payload["listings"]]
        self.assertIn(115_000, prices)  # 1.15 lakh written out
        self.assertEqual(payload["lowest_pkr"], 98_000)
        self.assertIn("median", payload["answer"])

    def test_no_results_honest_diagnostics(self):
        tools, store = make_tools()
        payload = run_open_world(
            tools, store, "price of Logitech G29 steering wheel",
            fixture_listings=[
                {"title": "Logitech G29 cover only",
                 "snippet": "Rs 2,000", "url": "https://example.com/x",
                 "source": "community-olx", "source_label": "OLX"}])
        self.assertEqual(payload["listings"], [])
        self.assertIn("No listing with a verbatim price",
                      payload["answer"])
        self.assertIn("Sources checked", payload["answer"])
        self.assertNotIn("unknown part", payload["answer"].lower())


if __name__ == "__main__":
    unittest.main()
