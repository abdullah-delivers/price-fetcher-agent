"""Agent core tests: tool guardrails, import, alerts, sweep, mock loop."""

import json
import unittest

import _bootstrap  # noqa: F401  (adds src/ to sys.path)

from price_agent.agent import run_agent
from price_agent.registry import load_seed
from price_agent.store import PriceStore
from price_agent.tools import TOOL_SCHEMAS, AgentTools

PAGE = """<html><head><title>ASUS Dual RTX 5060 Ti 8GB - CZONE</title>
<script type="application/ld+json">
{"@type":"Product","name":"ASUS Dual GeForce RTX 5060 Ti 8GB",
 "offers":{"@type":"Offer","price":"177000","priceCurrency":"PKR",
 "availability":"https://schema.org/InStock"}}
</script></head><body>Rs 177,000</body></html>"""


def make_tools(opener=None):
    store = PriceStore(":memory:")
    return AgentTools(store, fetch_delay=0,
                      opener=opener or (lambda url, headers: (404, "")))


class TestSeedRegistry(unittest.TestCase):
    def test_seed_rows(self):
        rows = load_seed()
        self.assertEqual(len(rows), 33)
        rx = [r for r in rows if r.part_id == "rx-580-8gb"]
        self.assertEqual(len(rx), 3)
        dealer = [r for r in rx if r.source == "dealer"]
        self.assertTrue(all(not r.in_stock for r in dealer))


class TestToolValidation(unittest.TestCase):
    def test_schemas_cover_dispatch(self):
        names = {s["function"]["name"] for s in TOOL_SCHEMAS}
        self.assertIn("compare_prices", names)
        self.assertIn("import_community_post", names)

    def test_unknown_tool_and_args_rejected(self):
        tools = make_tools()
        self.assertIn("error", tools.dispatch("rm_rf", {}))
        self.assertIn("error", tools.dispatch("list_parts", {"evil": 1}))
        self.assertIn("error", tools.dispatch("match_part", {"title": 5}))

    def test_fetch_allowlist_and_robots(self):
        def opener(url, headers):
            if url.endswith("/robots.txt"):
                return 200, "User-agent: *\nDisallow: /private\n"
            return 200, PAGE
        tools = make_tools(opener)
        self.assertIn("error", tools.fetch_page("https://evil.example.com/x"))
        self.assertIn("error", tools.fetch_page(
            "https://www.czone.com.pk/private/thing"))
        ok = tools.fetch_page("https://www.czone.com.pk/asus-dual")
        self.assertEqual(ok["status"], 200)

    def test_fetch_403_stops_domain(self):
        tools = make_tools(lambda url, headers: (403, ""))
        tools._robots["czone.com.pk"] = None
        self.assertIn("error", tools.fetch_page("https://www.czone.com.pk/x"))
        again = tools.fetch_page("https://www.czone.com.pk/y")
        self.assertIn("stopped", again["error"])

    def test_search_without_key_no_fake_results(self):
        from unittest import mock
        with mock.patch("price_agent.tools.optional_key",
                        return_value=""), \
                mock.patch("price_agent.tools.search_via",
                           return_value="keyless"):
            result = make_tools().search_web("RX 580 8GB price Pakistan")
        self.assertEqual(result["results"], [])
        self.assertIn("EXA_API_KEY", result["error"])


class TestEvidenceGuardrail(unittest.TestCase):
    def test_extract_then_save(self):
        tools = make_tools(lambda url, headers: (200, PAGE))
        tools._robots["czone.com.pk"] = None
        url = "https://www.czone.com.pk/asus-dual-geforce-rtx-5060-ti-8gb"
        tools.dispatch("fetch_page", {"url": url})
        extracted = tools.dispatch("extract_offer", {
            "url": url, "part_id": "rtx-5060-ti-8gb",
            "store_name": "CZONE", "condition": "new", "source": "store"})
        self.assertEqual(extracted["offer"]["price_pkr"], 177000)
        saved = tools.dispatch("save_history",
                               {"evidence_id": extracted["evidence_id"]})
        self.assertIn("saved_offer_id", saved)

    def test_invented_price_cannot_be_saved(self):
        tools = make_tools()
        self.assertIn("error", tools.save_history("deadbeefdeadbeef"))

    def test_wrong_part_page_rejected(self):
        tools = make_tools()
        result = tools.extract_offer(
            PAGE, "https://www.czone.com.pk/x", "rx-580-8gb", "CZONE")
        self.assertIn("error", result)


class TestCommunityImport(unittest.TestCase):
    def test_ppg_style_post(self):
        tools = make_tools()
        result = tools.import_community_post(
            "WTS Sapphire RX 580 8GB used, sealed temps fine. "
            "Price Rs 26,500 final. Location Lahore, H2H deal via admin.")
        self.assertNotIn("error", result)
        self.assertEqual(result["part_id"], "rx-580-8gb")
        self.assertEqual(result["offer"]["price_pkr"], 26500)
        self.assertEqual(result["offer"]["source"], "community")
        self.assertEqual(result["city"], "Lahore")
        history = tools.get_history("rx-580-8gb")
        self.assertEqual(len(history["points"]), 1)

    def test_no_price_no_guess(self):
        self.assertIn("error", make_tools().import_community_post(
            "RX 580 8GB for sale, DM for price"))


class TestSweepAndAlerts(unittest.TestCase):
    def test_dry_run_rx580_honest_insufficient(self):
        tools = make_tools()
        result = tools.sweep("rx-580-8gb", dry_run=True, make_chart=False)
        self.assertIn("registry snapshot", result["mode"])
        by_bucket = {(v["condition"], v["source"]): v
                     for v in result["verdicts"]}
        used = by_bucket[("used", "dealer")]
        self.assertEqual(used["status"], "insufficient_data")
        self.assertEqual(used["n_stores"], 0)  # OOS excluded
        self.assertEqual(len(used["out_of_stock_evidence"]), 1)
        self.assertEqual(by_bucket[("new", "store")]["n_stores"], 1)

    def test_alert_triggers_on_sweep(self):
        tools = make_tools()
        tools.price_alert("monitor-24in-1080p-144hz", 31000, "new")
        result = tools.sweep("monitor-24in-1080p-144hz",
                             dry_run=True, make_chart=False)
        self.assertEqual(len(result["alerts_triggered"]), 1)
        verdict = result["verdicts"][0]
        # Two CZONE rows + one Connect2Aryans = 2 stores after per-store
        # dedupe, so honestly insufficient until a third store is added.
        self.assertEqual(verdict["status"], "insufficient_data")
        self.assertEqual(verdict["n_stores"], 2)


class TestAgentLoopMock(unittest.TestCase):
    def test_tool_call_then_final(self):
        calls = []

        def mock_client(messages, tools):
            calls.append(messages)
            if len(calls) == 1:
                return {"choices": [{"message": {
                    "content": None,
                    "tool_calls": [{"id": "1", "function": {
                        "name": "match_part",
                        "arguments": json.dumps(
                            {"title": "Sapphire RX 580 8GB"})}}]}}],
                    "usage": {"total_tokens": 10}}
            return {"choices": [{"message": {
                "content": "Matched rx-580-8gb exactly."}}]}

        result = run_agent("match this", make_tools(), client=mock_client)
        self.assertEqual(result.answer, "Matched rx-580-8gb exactly.")
        self.assertEqual(result.tool_calls[0]["name"], "match_part")
        self.assertEqual(result.usage[0]["total_tokens"], 10)

    def test_invalid_args_returned_to_model(self):
        responses = [
            {"choices": [{"message": {"content": None, "tool_calls": [
                {"id": "1", "function": {"name": "save_history",
                 "arguments": '{"evidence_id": "invented"}'}}]}}]},
            {"choices": [{"message": {"content": "Could not save."}}]},
        ]
        result = run_agent("save fake", make_tools(),
                           client=lambda m, t: responses.pop(0))
        self.assertIn("error", result.tool_calls[0]["result"])

    def test_empty_answer_retried_once_with_nudge(self):
        calls = []

        def flaky_client(messages, tools):
            calls.append([dict(m) for m in messages])
            if len(calls) == 1:
                return {"choices": [{"message": {"content": "  "}}]}
            return {"choices": [{"message": {
                "content": "Honest answer after nudge."}}]}

        result = run_agent("tell me something", make_tools(),
                           client=flaky_client, max_steps=5)
        self.assertEqual(result.answer, "Honest answer after nudge.")
        self.assertEqual(result.stopped_reason, "final_answer")
        self.assertEqual(len(calls), 2)
        self.assertIn("previous reply was empty",
                      calls[1][-1]["content"])

    def test_empty_answer_twice_stops_with_honest_message(self):
        calls = []

        def empty_client(messages, tools):
            calls.append(messages)
            return {"choices": [{"message": {"content": None}}]}

        result = run_agent("tell me about RX 6800xt", make_tools(),
                           client=empty_client, max_steps=5)
        self.assertEqual(len(calls), 2)  # one retry, no loop
        self.assertEqual(result.stopped_reason, "empty_answer")
        self.assertTrue(result.answer.strip())
        self.assertIn("free model returned an empty answer",
                      result.answer)
        self.assertIn("price of RX 6800 XT", result.answer)

    def test_empty_answer_fallback_profile_and_generic(self):
        from unittest import mock
        from price_agent.fastpath import empty_answer_fallback
        tools = make_tools()
        with mock.patch("price_agent.fastpath.optional_key",
                        return_value=""):
            payload = empty_answer_fallback(
                tools, tools.store,
                "why is rx 6800 xt a good upgrade")
        self.assertEqual(payload["mode"], "fallback")
        self.assertIn("deterministic part profile",
                      payload["answer"])
        self.assertIn("AMD Radeon RX 6800 XT 16GB",
                      payload["answer"])
        generic = empty_answer_fallback(
            tools, tools.store, "explain quantum tunnelling please")
        self.assertEqual(generic["mode"], "fallback")
        self.assertIn("free model returned an empty answer",
                      generic["answer"])
        self.assertIn("Check Community", generic["answer"])

    def test_step_limit(self):
        def always_tool(messages, tools):
            return {"choices": [{"message": {"content": None, "tool_calls": [
                {"id": "x", "function": {"name": "read_watchlist",
                                         "arguments": "{}"}}]}}]}
        result = run_agent("loop", make_tools(), client=always_tool,
                           max_steps=3)
        self.assertEqual(result.stopped_reason, "step_limit")
        self.assertEqual(result.steps, 3)


if __name__ == "__main__":
    unittest.main()
