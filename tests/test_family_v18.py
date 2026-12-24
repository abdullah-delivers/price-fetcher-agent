"""v18: family routing + agent budget synthesis.

Muhammad's screenshot (25 Dec 02:11 PKT): Ask Agent "xbox prices"
took 80.3s and ended with a raw step-limit message. Family /
brand / category questions must answer deterministically, and a
step/time-limited LLM run must always synthesise a real answer
from gathered tool results.
"""

import json
import os
import time
import unittest
from unittest import mock

import _bootstrap  # noqa: F401

from price_agent.agent import run_agent, synthesize_partial_answer
from price_agent.catalog import get_part
from price_agent.fastpath import classify_goal, run_fast_family
from price_agent.pricing import Offer
from price_agent.store import PriceStore
from price_agent.tools import AgentTools


def make_tools():
    store = PriceStore(":memory:")
    return AgentTools(store, fetch_delay=0), store


def seed(store, part_id, price, condition="used",
         source="community-fb", n=3):
    store.upsert_part(get_part(part_id))
    for i in range(n):
        store.add_offer(
            part_id,
            Offer(f"seller{i}", price + i * 1000, condition,
                  source=source),
            source=source)


class TestFamilyRouting(unittest.TestCase):
    def test_family_questions_never_llm(self):
        cases = {
            "xbox prices": ["console-xbox-series-s",
                            "console-xbox-series-x",
                            "console-xbox-controller"],
            "ps5 price": ["console-ps5-disc", "console-ps5-digital",
                          "console-ps5-controller"],
            "playstation prices": 5,
            "gpu prices": 54,
            "ryzen prices": ["ryzen-5-2600", "ryzen-5-2600x"],
            "rx 580 price": ["rx-580-4gb", "rx-580-8gb"],
            "5060 ti price": ["rtx-5060-ti-8gb", "rtx-5060-ti-16gb"],
            "compare xbox prices": 3,
            "which xbox is better": 3,
        }
        for goal, expected in cases.items():
            with self.subTest(goal=goal):
                route = classify_goal(goal)
                self.assertEqual(route["route"], "fast", route)
                self.assertEqual(route["kind"], "family", route)
                if isinstance(expected, list):
                    self.assertEqual(route["candidates"], expected)
                else:
                    self.assertEqual(len(route["candidates"]), expected)

    def test_exact_part_and_two_parts_unchanged(self):
        route = classify_goal("xbox series x price")
        self.assertEqual(route["kind"], "price")
        self.assertEqual(route["part_id"], "console-xbox-series-x")
        two = classify_goal("rx 580 8gb and 6800 xt price")
        self.assertEqual(two["route"], "fast")  # v19 two-part table
        self.assertEqual(two["candidates"],
                         ["rx-580-8gb", "rx-6800-xt-16gb"])
        self.assertEqual(classify_goal("hello there")["route"], "llm")


class TestFamilyAnswer(unittest.TestCase):
    def test_xbox_saved_data_fast_with_table_and_followups(self):
        tools, store = make_tools()
        seed(store, "console-xbox-series-s", 95_000)
        seed(store, "console-xbox-series-x", 165_000)
        seed(store, "console-xbox-controller", 18_500)
        started = time.perf_counter()
        with mock.patch.dict(os.environ, {"PRICE_PROXY_URL": ""}):
            out = run_fast_family(
                tools, store,
                ["console-xbox-series-s", "console-xbox-series-x",
                 "console-xbox-controller"], "Xbox")
        self.assertLess(time.perf_counter() - started, 1.0)
        self.assertEqual(out["mode"], "fast-family")
        self.assertEqual(len(out["variants"]), 3)
        for name in ("Xbox Series S", "Xbox Series X", "Controller"):
            self.assertIn(name, out["answer"])
        self.assertIn("Rs 95,000", out["answer"])
        self.assertIn("Rs 165,000", out["answer"])
        self.assertIn("| Variant |", out["answer"])
        self.assertEqual(len(out["followups"]), 3)
        self.assertIn("price of Microsoft Xbox Series X",
                      out["followups"])

    def test_family_no_data_honest_and_live_bounded(self):
        tools, store = make_tools()
        calls = []

        def fake_community(part_id):
            calls.append(part_id)
            return {"error": "upstream 401",
                    "diagnostics": {"per_source": {
                        "Facebook": {"errors": 3, "saved": 0}}}}

        tools.check_community_posts = fake_community
        with mock.patch("price_agent.fastpath.optional_key",
                        return_value="key"), \
                mock.patch("price_agent.fastpath.proxy_configured",
                           return_value=False):
            out = run_fast_family(
                tools, store,
                ["console-xbox-series-s", "console-xbox-series-x",
                 "console-xbox-controller"], "Xbox")
        # Upstream error stops further community checks (quota/time).
        self.assertEqual(len(calls), 1)
        self.assertIn("no saved price yet", out["answer"])
        self.assertIn("no saved price yet — press Check", out["answer"])
        self.assertTrue(any("upstream" in f for f in out["failures"]))


class TestBudgetSynthesis(unittest.TestCase):
    def test_step_limit_synthesises_table_not_raw_message(self):
        tools, store = make_tools()
        seed(store, "rx-580-8gb", 24_000)

        def always_tool(messages, tool_schemas):
            return {"choices": [{"message": {
                "content": None, "tool_calls": [{
                    "id": "x", "function": {
                        "name": "compare_prices",
                        "arguments": json.dumps(
                            {"part_id": "rx-580-8gb"})}}]}}]}

        result = run_agent("check everything", tools,
                           client=always_tool, max_steps=3)
        self.assertEqual(result.stopped_reason, "step_limit")
        self.assertNotIn("Stopped: step limit", result.answer)
        self.assertIn("What I found so far", result.answer)
        self.assertIn("RX 580", result.answer)
        self.assertIn("Rs 24,000", result.answer)
        self.assertIn("| Part |", result.answer)

    def test_time_budget_synthesises(self):
        tools, _store = make_tools()
        ticks = iter([0.0, 100.0, 100.0])

        def client(messages, tool_schemas):  # pragma: no cover
            raise AssertionError("client must not run past budget")

        result = run_agent("slow goal", tools, client=client,
                           max_steps=4, time_budget_s=35.0,
                           clock=lambda: next(ticks))
        self.assertEqual(result.stopped_reason, "time_budget")
        self.assertIn("What I found so far", result.answer)
        self.assertNotIn("Stopped: step limit", result.answer)

    def test_synthesis_with_fake_tool_results(self):
        answer = synthesize_partial_answer("xbox prices", [{
            "name": "compare_prices",
            "arguments": {"part_id": "console-xbox-series-x"},
            "result": {"part_id": "console-xbox-series-x",
                       "verdicts": [{
                           "condition": "used", "source": "community",
                           "status": "ok", "lowest_pkr": 165_000,
                           "lowest_store": "fb seller",
                           "median_pkr": 170_000,
                           "lowest_band": "Good"}]}}])
        self.assertIn("Xbox Series X", answer)
        self.assertIn("Rs 165,000", answer)
        self.assertIn("Offers saved this run:** 0", answer)


if __name__ == "__main__":
    unittest.main()
