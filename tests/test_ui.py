"""Local web UI tests: page, JSON API, import/verdict/history, errors.

Server runs on an ephemeral 127.0.0.1 port with a temp DB. No keys,
no network: agent/Exa endpoints are only checked for honest
missing-key behaviour via /api/status booleans.
"""

import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import _bootstrap  # noqa: F401  (adds src/ to sys.path)

from price_agent.ui import STARTER_PACK, _Handler, make_server


class TestUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = str(Path(cls.tmp.name) / "prices.db")
        cls.server = make_server(cls.db, port=0)  # ephemeral port
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(
            target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    def _get(self, path):
        try:
            with urllib.request.urlopen(
                    f"http://127.0.0.1:{self.port}{path}",
                    timeout=10) as resp:
                return resp.status, resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8")

    def _post(self, path, payload):
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=30) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_home_page_theme_and_title(self):
        status, page = self._get("/")
        self.assertEqual(status, 200)
        self.assertIn("Price Fetcher", page)
        self.assertIn("Pakistan PC Market", page)
        # Red + yellow theme, embedded (no external assets).
        self.assertIn("--red:#d92323", page)
        self.assertIn("--yellow:#ffd21f", page)
        self.assertNotIn("http://cdn", page)
        self.assertNotIn("https://cdn", page)
        for label in ("Ask Agent (full market check)",
                      "Sweep Stores (live — all tech stores)",
                      "Sweep Snapshot (dry-run)",
                      "Check Community (Facebook/Reddit/OLX/Daraz)",
                      "Refresh Summary", "View details",
                      "Import a", "Price", "alert"):
            self.assertIn(label, page)

    def test_parts_count_183(self):
        status, body = self._get("/api/parts")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(data["count"], 183)
        self.assertEqual(len(data["parts"]), 183)
        ids = {p["id"] for p in data["parts"]}
        self.assertIn("rx-580-8gb", ids)
        self.assertIn("console-ps5-disc", ids)

    def test_status_booleans_never_key_values(self):
        secret = "test-secret-value-must-not-leak"
        old = {k: os.environ.get(k)
               for k in ("OPENROUTER_API_KEY", "EXA_API_KEY")}
        os.environ["OPENROUTER_API_KEY"] = secret
        os.environ.pop("EXA_API_KEY", None)
        try:
            status, body = self._get("/api/status")
        finally:
            for key, value in old.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
        self.assertEqual(status, 200)
        self.assertNotIn(secret, body)
        data = json.loads(body)
        self.assertIs(data["openrouter_key_set"], True)
        self.assertIsInstance(data["exa_key_set"], bool)
        self.assertEqual(data["part_count"], 183)

    def test_verdict_no_data_is_honest_empty(self):
        status, body = self._get("/api/verdict?part_id=ryzen-5-2600x")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(data["part"]["id"], "ryzen-5-2600x")
        self.assertFalse(data["has_data"])
        self.assertEqual(data["verdicts"], [])

    def test_import_post_then_verdict_and_history(self):
        status, data = self._post("/api/import-post", {
            "text": "WTS RX 580 8GB used Rs 26,500 Lahore, "
                    "checking warranty",
            "source": "community-fb",
            "group": "PPG Pakistan PC Gamers Buy & Sell",
        })
        self.assertEqual(status, 200)
        self.assertNotIn("error", data)
        self.assertEqual(data["part_id"], "rx-580-8gb")
        self.assertEqual(data["offer"]["price_pkr"], 26500.0)
        self.assertEqual(data["city"], "Lahore")
        self.assertIn("saved", data)

        status, body = self._get("/api/verdict?part_id=rx-580-8gb")
        self.assertEqual(status, 200)
        verdict = json.loads(body)
        self.assertTrue(verdict["has_data"])
        buckets = {(v["condition"], v["source"]): v
                   for v in verdict["verdicts"]}
        self.assertIn(("used", "community"), buckets)
        bucket = buckets[("used", "community")]
        # One seller is not a market: honest insufficient data.
        self.assertEqual(bucket["status"], "insufficient_data")
        prices = [o["price_pkr"] for o in bucket["offers"]]
        self.assertIn(26500.0, prices)

        status, body = self._get("/api/history?part_id=rx-580-8gb")
        self.assertEqual(status, 200)
        history = json.loads(body)
        self.assertTrue(any(p["price_pkr"] == 26500.0
                            and p["source"] == "community-fb"
                            for p in history["points"]))

        # Same post again -> duplicate, not double-counted.
        status, again = self._post("/api/import-post", {
            "text": "WTS RX 580 8GB used Rs 26,500 Lahore, "
                    "checking warranty",
            "source": "community-fb",
            "group": "PPG Pakistan PC Gamers Buy & Sell",
        })
        self.assertEqual(status, 200)
        self.assertTrue(again.get("duplicate"))

    def test_sweep_dry_run_returns_verdicts(self):
        status, data = self._post("/api/sweep", {
            "part_id": "rx-580-8gb", "dry_run": True})
        self.assertEqual(status, 200)
        self.assertNotIn("error", data)
        self.assertEqual(data["checked"], 3)
        self.assertTrue(data["verdicts"])
        for verdict in data["verdicts"]:
            self.assertIn("condition", verdict)
            self.assertIn("source", verdict)
            self.assertIn("offers", verdict)

    def test_starter_pack_page_elements(self):
        status, page = self._get("/")
        self.assertEqual(status, 200)
        for marker in ("Starter Pack —",
                       "14 basics most people start from",
                       'id="btnStarterPack"',
                       "Check Starter Pack",
                       'id="btnStarterCancel"',
                       'id="starterProgressBar"',
                       'id="starterProgressText"',
                       'id="starterRows"',
                       "Lowest store/dealer",
                       "Lowest community",
                       "/api/starter-pack"):
            self.assertIn(marker, page)

    def test_starter_pack_endpoint_14_in_order(self):
        status, body = self._get("/api/starter-pack")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(data["count"], 14)
        self.assertEqual(len(data["parts"]), 14)
        self.assertEqual([p["id"] for p in data["parts"]],
                         list(STARTER_PACK))
        ids = [p["id"] for p in data["parts"]]
        self.assertIn("rx-580-8gb", ids)
        self.assertIn("rtx-5060-ti-16gb", ids)
        for part in data["parts"]:
            self.assertTrue(part["name"])
            self.assertTrue(part["category"])
            self.assertIn("lowest_store_dealer", part)
            self.assertIn("lowest_community", part)
            self.assertIn(part["verdict_label"],
                          ("Good deal possible", "Insufficient data",
                           "No data yet"))

    def test_starter_pack_empty_db_is_honest(self):
        with tempfile.TemporaryDirectory() as tmp:
            server = make_server(str(Path(tmp) / "empty.db"), port=0)
            port = server.server_address[1]
            thread = threading.Thread(
                target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with urllib.request.urlopen(
                        f"http://127.0.0.1:{port}/api/starter-pack",
                        timeout=10) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
            finally:
                server.shutdown()
                server.server_close()
        self.assertEqual(data["count"], 14)
        for part in data["parts"]:
            self.assertFalse(part["has_data"])
            self.assertEqual(part["offer_count"], 0)
            self.assertIsNone(part["lowest_store_dealer"])
            self.assertIsNone(part["lowest_community"])
            self.assertEqual(part["verdict_label"], "No data yet")
            self.assertEqual(part["verdict_statuses"], [])

    def test_starter_pack_lowest_after_import_and_sweep(self):
        # Community import for a starter part shows as lowest community.
        status, data = self._post("/api/import-post", {
            "text": "WTS GTX 1050 Ti 4GB used Rs 27,000 Karachi",
            "source": "community-fb",
            "group": "PPG Pakistan PC Gamers Buy & Sell",
        })
        self.assertEqual(status, 200)
        self.assertEqual(data["part_id"], "gtx-1050-ti-4gb")

        # Dry-run store sweep for another starter part.
        status, data = self._post("/api/sweep", {
            "part_id": "h81-motherboard", "dry_run": True})
        self.assertEqual(status, 200)
        self.assertNotIn("error", data)

        status, body = self._get("/api/starter-pack")
        self.assertEqual(status, 200)
        parts = {p["id"]: p for p in json.loads(body)["parts"]}

        gpu = parts["gtx-1050-ti-4gb"]
        self.assertTrue(gpu["has_data"])
        self.assertIsNotNone(gpu["lowest_community"])
        self.assertEqual(gpu["lowest_community"]["price_pkr"], 27000.0)
        self.assertEqual(gpu["lowest_community"]["condition"], "used")
        # One seller is not a market verdict.
        self.assertEqual(gpu["verdict_label"], "Insufficient data")

        board = parts["h81-motherboard"]
        self.assertTrue(board["has_data"])
        self.assertIsNotNone(board["lowest_store_dealer"])
        self.assertGreater(board["lowest_store_dealer"]["price_pkr"], 0)
        self.assertIn(board["lowest_store_dealer"]["condition"],
                      ("used", "refurbished", "new", "tray"))

    def test_bad_part_id_error_json_not_crash(self):
        status, body = self._get("/api/verdict?part_id=no-such-part")
        self.assertEqual(status, 400)
        self.assertIn("error", json.loads(body))
        status, data = self._post("/api/sweep",
                                  {"part_id": "no-such-part"})
        self.assertEqual(status, 400)
        self.assertIn("error", data)
        # Server still alive afterwards.
        status, _body = self._get("/api/status")
        self.assertEqual(status, 200)

    def test_send_suppresses_client_disconnect(self):
        # Browser refresh/close mid-response (WinError 10053 on
        # Windows) must not traceback or kill the server.
        for exc_type in (ConnectionAbortedError, BrokenPipeError,
                         ConnectionResetError):
            handler = object.__new__(_Handler)
            handler.send_response = lambda status: None
            handler.send_header = lambda name, value: None

            def abort():
                raise exc_type("client went away")

            handler.end_headers = abort
            # Must return quietly, not raise.
            self.assertIsNone(
                handler._send(200, b"hello", "text/plain"))

            handler2 = object.__new__(_Handler)
            handler2.send_response = lambda status: None
            handler2.send_header = lambda name, value: None
            handler2.end_headers = lambda: None

            class BrokenWriter:
                def write(self, body):
                    raise exc_type("client went away")

            handler2.wfile = BrokenWriter()
            self.assertIsNone(
                handler2._send(200, b"hello", "text/plain"))
        # Server still alive afterwards.
        status, _body = self._get("/api/status")
        self.assertEqual(status, 200)

    def test_alert_and_sources_and_chart(self):
        status, data = self._post("/api/alert", {
            "part_id": "rx-580-8gb", "target_pkr": 24000,
            "condition": "used"})
        self.assertEqual(status, 200)
        self.assertEqual(data["target_pkr"], 24000.0)
        self.assertIn("alert_id", data)

        status, data = self._post("/api/alert", {
            "part_id": "rx-580-8gb", "target_pkr": -5})
        self.assertEqual(status, 400)
        self.assertIn("error", data)

        status, body = self._get("/api/sources")
        self.assertEqual(status, 200)
        sources = json.loads(body)
        self.assertTrue(sources["sources"])
        self.assertIn("paste-import", sources["note"])

        status, page = self._get("/chart?part_id=rx-580-8gb")
        self.assertEqual(status, 200)
        self.assertIn("price history", page.lower())
        self.assertIn("background:#17171b", page)  # dark chart (v12)
        self.assertNotIn("background:#f8fafc", page)
        self.assertNotIn("background:#fff", page)

    def test_v5_logo_tabs_and_hierarchy(self):
        status, page = self._get("/")
        self.assertEqual(status, 200)
        # Inline SVG logo + subtitle, sticky header.
        self.assertIn('class="logo"', page)
        self.assertIn("<svg", page)
        self.assertIn("same component, honest price", page)
        self.assertIn("position:sticky", page)
        # Tabs: one secondary section at a time, none open by default.
        for tab in ("ask", "import", "alert", "sources"):
            self.assertIn(f'data-tab="{tab}"', page)
            self.assertIn(f'id="panel-{tab}"', page)
        self.assertNotIn('class="card tab-panel open"', page)
        # Data-spam controls: show-all toggles, flagged evidence,
        # collapsed sources, agent run-details, toasts.
        for marker in ("Show all (", "Flagged evidence (",
                       'id="sourcesDetails"', "Show sources",
                       "Run details", 'id="toasts"', "function toast"):
            self.assertIn(marker, page)
        # Typography, footer, animation + reduced motion.
        self.assertIn('"Segoe UI",Inter,system-ui', page)
        self.assertIn("tabular-nums", page)
        self.assertIn("Local only", page)
        self.assertIn("prefers-reduced-motion", page)
        self.assertIn("@keyframes fadeUp", page)
        self.assertIn("rowFlash", page)

    def test_v11_red_short_footer_no_instagram(self):
        status, page = self._get("/")
        self.assertEqual(status, 200)
        # Red gradient short footer + animation hooks.
        for marker in ("footer-card footer-red", "footer-row",
                       "footer-logo-chip", "footerSlide",
                       "footerPulse", "#a30d26", "#c8102e", "#e85d04",
                       "Same component, honest price",
                       "© 2026 <b>Muhammad Abdullah Khan</b>",
                       'id="keyStatus"', 'id="btnCleanBad"',
                       'id="cleanBadResult"', "Clean bad prices"):
            self.assertIn(marker, page)
        # Instagram pill removed entirely (his instruction).
        self.assertNotIn("instagram.com/emailauthchecker", page)
        self.assertNotIn("Instagram @emailauthchecker", page)
        # Old tall 3-column footer gone.
        self.assertNotIn("footer-top", page)
        self.assertNotIn("footer-col", page)
        # All other 9 profile/tool links present, new tab.
        for href in (
            "https://www.linkedin.com/in/muhammad-abdullah-khan-deliverability",
            "https://contra.com/muhammad_abdullah_khan_oiadqqse/about",
            "https://www.fiverr.com/abdullah_inbox/fix-spf-dkim-dmarc-and-set-up-instantly-or-smartlead-deliverability",
            "https://github.com/abdullah-delivers",
            "https://abdullah-delivers.github.io/email-auth-checker/",
            "https://abdullah-delivers.github.io/gov-jobs-pk/",
            "https://abdullah-delivers.github.io/pc-parts-fps-model/",
            "https://www.youtube.com/@HowItActuallyOperates",
            "https://github.com/abdullah-delivers/cold-email-infrastructure-checklist",
        ):
            self.assertIn(f'href="{href}" target="_blank"', page)


if __name__ == "__main__":
    unittest.main()


class TestCompletionCardAndVoice(unittest.TestCase):
    """v7/v8: white completion card, Roblox Geralt, Meta voice files."""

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

    def _get(self, path):
        try:
            with urllib.request.urlopen(
                    f"http://127.0.0.1:{self.port}{path}",
                    timeout=10) as resp:
                return resp.status, resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8")

    def _get_bytes(self, path):
        try:
            with urllib.request.urlopen(
                    f"http://127.0.0.1:{self.port}{path}",
                    timeout=10) as resp:
                return (resp.status, resp.headers.get_content_type(),
                        resp.read())
        except urllib.error.HTTPError as exc:
            return exc.code, "", exc.read()

    def test_completion_card_markup(self):
        status, page = self._get("/")
        self.assertEqual(status, 200)
        for marker in ('id="starterComplete"', "complete-card",
                       "cc-ring", "ccRingGrad", "cc-kicker",
                       "Price Fetcher Agent · Run Report",
                       "Starter Pack <em>complete</em>",
                       "cc-dot", "cc-gold", "cc-red", "cc-dark",
                       "Offers saved", "Pages skipped",
                       "Prices guessed", "cc-skipped", "cc-badge",
                       "groupedFailures", "classifyFailure",
                       "renderStarterComplete",
                       # Roblox blocky figurine + speech bubble (v8)
                       "cc-geralt", "ccGeralt", "ccSpeech", "cc-bubble",
                       "cc-pupil", "ccEyelids", "ccMouthOpen",
                       "cc-block-head", "cc-block-torso", "cc-block-arm",
                       "cc-block-leg", "cc-baseplate", "cc-stud",
                       "cc-flame", "ccBrowL", "ccBrowR", "ccMouth",
                       "GERALT_EXPRESSIONS", "Roblox-style blocky Geralt",
                       'viewBox="0 0 180 270"', "ccBob", "ccFlick",
                       "Hear Geralt", "View verdicts", "ccVoiceToggle",
                       "pf-geralt-voice", "/voice/geralt-",
                       "GERALT_LINES",
                       "No price guessed. Ever. That is the code."):
            self.assertIn(marker, page)
        # Muhammad's correction: no hint line under the buttons.
        self.assertNotIn("Coloured outlined capsules", page)
        self.assertNotIn("he speaks smooth, not slow", page)
        # No raw failure wall any more.
        self.assertNotIn("Failures (pack kept going)", page)

    def test_v12_compact_summary_details_modal_dark_chart(self):
        status, page = self._get("/")
        self.assertEqual(status, 200)
        # Main page: compact summary + View details, no long paste.
        for marker in ('id="partSummary"', "summary-chips",
                       "renderSummary", 'id="btnViewDetails"',
                       "View details", "Last checked"):
            self.assertIn(marker, page)
        # Separate details window (modal) holds buckets/chart/history.
        for marker in ('id="detailModal"', 'role="dialog"',
                       'aria-modal="true"', 'id="detailTitle"',
                       'id="btnCloseDetails"',
                       'aria-label="Close details window"',
                       "function openDetails", "function closeDetails",
                       "Escape", "modal-open"):
            self.assertIn(marker, page)
        modal_at = page.index('id="detailModal"')
        for inside in ('id="verdicts"', 'id="chart"', 'id="history"'):
            self.assertGreater(page.index(inside), modal_at, inside)
        # Chart & History tab/panel removed; iframe not white.
        self.assertNotIn('data-tab="chart"', page)
        self.assertNotIn('id="panel-chart"', page)
        self.assertIn("background:#17171b", page)
        self.assertNotIn("iframe#chart{width:100%;height:520px;"
                         "border:1px solid var(--line);\n"
                         "  border-radius:12px;background:#fff}", page)
        # Starter row click opens the details window.
        self.assertIn("await selectPart(part); openDetails();", page)

    def test_voice_endpoint_serves_mp3(self):
        for n in range(1, 7):
            status, ctype, body = self._get_bytes(f"/voice/geralt-{n}.mp3")
            self.assertEqual(status, 200, n)
            self.assertEqual(ctype, "audio/mpeg", n)
            self.assertGreater(len(body), 20_000, n)  # real recording
            self.assertTrue(
                body[:3] == b"ID3" or body[:2] in (b"\xff\xfb", b"\xff\xf3",
                                                   b"\xff\xf2"), n)

    def test_voice_endpoint_rejects_traversal_and_others(self):
        for path in ("/voice/geralt-7.mp3", "/voice/geralt-0.mp3",
                     "/voice/../ui.py", "/voice/%2e%2e/ui.py",
                     "/voice/geralt-1.mp3/extra", "/assets/voice/geralt-1.mp3",
                     "/voice/geralt-a.mp3"):
            status, _ctype, _body = self._get_bytes(path)
            self.assertEqual(status, 404, path)
        # Server still alive afterwards.
        status, _body = self._get("/api/status")
        self.assertEqual(status, 200)
