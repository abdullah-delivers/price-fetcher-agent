"""v15: keyless-first Free mode + optional hosted proxy.

Priority per service: own keys > hosted proxy > keyless.
Mock proxy is a local http.server — no network, no real keys.
"""
import json
import os
import shutil
import subprocess
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import _bootstrap  # noqa: F401
from price_agent import proxy as proxy_mod
from price_agent.agent import OpenRouterClient
from price_agent.store import PriceStore
from price_agent.tools import AgentTools
from price_agent.ui import PAGE_HTML, make_server

ROOT = Path(__file__).resolve().parents[1]
KEY_ENV = ("OPENROUTER_API_KEY", "EXA_API_KEY", "PRICE_PROXY_URL")


def clean_env(**extra):
    env = {k: v for k, v in os.environ.items() if k not in KEY_ENV}
    # v16 ships a live proxy_url.txt; explicit empty env disables it
    # so keyless tests stay offline/deterministic.
    env["PRICE_PROXY_URL"] = ""
    env.update(extra)
    return mock.patch.dict(os.environ, env, clear=True)


class MockProxy:
    """Tiny stand-in for proxy/worker.js."""

    def __init__(self):
        self.calls = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _json(self, payload):
                body = json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                outer.calls.append(("GET", self.path, None))
                self._json({"ok": True, "service": "price-fetcher-proxy",
                            "search": True, "chat": True})

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                payload = json.loads(self.rfile.read(length) or b"{}")
                outer.calls.append(("POST", self.path, payload))
                if self.path == "/search":
                    self._json({"results": [{
                        "title": "RX 580 8GB used for sale",
                        "url": "https://www.facebook.com/marketplace/"
                               "item/123",
                        "snippet": "Sapphire RX 580 8GB used, demand "
                                   "Rs 24,500, Lahore",
                        "published_date": "",
                    }]})
                elif self.path == "/chat":
                    self._json({
                        "choices": [{"message": {
                            "role": "assistant",
                            "content": "Proxy brain answer."}}],
                        "usage": {"cost": 0},
                    })
                else:
                    self._json({"error": "not found"})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


class TestModeResolution(unittest.TestCase):
    def setUp(self):
        proxy_mod._HEALTH_CACHE.update(url="", ok=False, at=0.0)

    def test_keyless_default(self):
        with clean_env():
            info = proxy_mod.mode_info()
        self.assertEqual(info["mode"], "keyless")
        self.assertEqual(info["mode_label"],
                         "Free mode — no keys needed")
        self.assertEqual(info["search_via"], "keyless")
        self.assertEqual(info["chat_via"], "keyless")
        self.assertFalse(info["proxy_configured"])

    def test_own_keys_win_over_proxy(self):
        with clean_env(OPENROUTER_API_KEY="fake-or",
                       EXA_API_KEY="fake-exa",
                       PRICE_PROXY_URL="https://x.workers.dev"):
            self.assertEqual(proxy_mod.search_via(), "own-key")
            self.assertEqual(proxy_mod.chat_via(), "own-key")
            info = proxy_mod.mode_info(check_health=False)
        self.assertEqual(info["mode"], "own-keys")
        self.assertEqual(info["mode_label"], "Your keys active")

    def test_proxy_connected_badge(self):
        mock_proxy = MockProxy()
        try:
            with clean_env(PRICE_PROXY_URL=mock_proxy.url):
                info = proxy_mod.mode_info()
            self.assertEqual(info["mode"], "proxy")
            self.assertTrue(info["proxy_reachable"])
            self.assertEqual(
                info["mode_label"],
                "Connected — AI + Facebook search on, no keys needed")
            self.assertEqual(info["search_via"], "proxy")
            self.assertEqual(info["chat_via"], "proxy")
        finally:
            mock_proxy.stop()

    def test_proxy_down_falls_back_to_free_mode_label(self):
        with clean_env(PRICE_PROXY_URL="http://127.0.0.1:9"):
            info = proxy_mod.mode_info()
        self.assertEqual(info["mode"], "keyless")
        self.assertIn("Free mode — no keys needed", info["mode_label"])
        self.assertIn("proxy unavailable", info["mode_label"])


class TestProxyRouting(unittest.TestCase):
    def setUp(self):
        proxy_mod._HEALTH_CACHE.update(url="", ok=False, at=0.0)
        self.proxy = MockProxy()

    def tearDown(self):
        self.proxy.stop()

    def test_search_and_community_via_proxy_no_keys(self):
        with clean_env(PRICE_PROXY_URL=self.proxy.url), \
                PriceStore(":memory:") as store:
            tools = AgentTools(store)
            found = tools.search_web("RX 580 8GB price Pakistan",
                                     domains=["facebook.com"])
            self.assertEqual(found["via"], "proxy")
            self.assertEqual(len(found["results"]), 1)
            result = tools.check_community_posts("rx-580-8gb")
        self.assertNotIn("error", result)
        self.assertEqual(result["via"], "proxy")
        self.assertTrue(result["saved"])
        self.assertEqual(result["saved"][0]["offer"]["price_pkr"], 24500)
        self.assertTrue(any(c[1] == "/search" for c in self.proxy.calls))

    def test_chat_via_proxy_no_keys(self):
        with clean_env(PRICE_PROXY_URL=self.proxy.url):
            client = OpenRouterClient()
            response = client([{"role": "user", "content": "hi"}], [])
        self.assertEqual(
            response["choices"][0]["message"]["content"],
            "Proxy brain answer.")
        chat_calls = [c for c in self.proxy.calls if c[1] == "/chat"]
        self.assertEqual(len(chat_calls), 1)
        self.assertTrue(
            chat_calls[0][2]["model"].endswith(":free"))

    def test_own_key_search_beats_proxy(self):
        seen = {}

        class FakeResp:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, _n=-1):
                return json.dumps({"results": []}).encode()

        def fake_urlopen(request, timeout=0):
            seen["url"] = request.full_url
            return FakeResp()

        with clean_env(EXA_API_KEY="fake-exa",
                       PRICE_PROXY_URL=self.proxy.url), \
                mock.patch("price_agent.tools.urllib.request.urlopen",
                           fake_urlopen), \
                PriceStore(":memory:") as store:
            found = AgentTools(store).search_web("RX 580 price")
        self.assertEqual(found["via"], "own-key")
        self.assertIn("api.exa.ai", seen["url"])
        self.assertFalse(any(c[1] == "/search" for c in self.proxy.calls))

    def test_proxy_down_search_skips_honestly(self):
        with clean_env(PRICE_PROXY_URL="http://127.0.0.1:9"), \
                PriceStore(":memory:") as store:
            tools = AgentTools(store)
            found = tools.search_web("RX 580 price")
            self.assertTrue(found["skipped"])
            self.assertEqual(found["results"], [])
            result = tools.check_community_posts("rx-580-8gb")
        self.assertTrue(result["skipped"])
        self.assertIn("error", result)
        self.assertEqual(result["saved"], [])


class TestKeylessUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = make_server(db_path=":memory:", port=0)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(
            target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def _get(self, path):
        with urllib.request.urlopen(
                f"http://127.0.0.1:{self.port}{path}", timeout=10) as r:
            return r.status, json.loads(r.read())

    def _post(self, path, payload):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())

    def test_status_free_mode_badge(self):
        with clean_env():
            status, data = self._get("/api/status")
        self.assertEqual(status, 200)
        self.assertEqual(data["mode"], "keyless")
        self.assertEqual(data["mode_label"],
                         "Free mode — no keys needed")
        self.assertEqual(data["search_via"], "keyless")

    def test_page_mode_badge_unlock_and_starter_skip(self):
        for marker in ('id="modeBadge"', 'id="modeLabel"',
                       "Free mode — no keys needed",
                       'id="btnUnlock"',
                       "Unlock AI brain + Facebook search",
                       'id="setupProxy"',
                       "communitySkipped",
                       "Community search skipped in Free mode",
                       'id="ccGeralt"' if False else "GERALT_LINES"):
            self.assertIn(marker, PAGE_HTML)
        # Setup card never auto-nags: hidden in markup, unlock opens it.
        self.assertIn('id="setupCard" style="--d:0s;display:none"',
                      PAGE_HTML)
        self.assertNotIn("pf-setup-skipped", PAGE_HTML)

    def test_complex_goal_keyless_deterministic_fallback(self):
        with clean_env():
            status, data = self._post(
                "/api/agent",
                {"goal": "compare rx 6800 xt vs rtx 3070, which "
                         "should i buy?"})
        self.assertEqual(status, 200)
        self.assertNotIn("error", data)
        self.assertEqual(data["mode"], "fallback")
        self.assertIn("Free mode", data["answer"])
        self.assertIn("Unlock AI brain + Facebook search",
                      data["answer"])

    def test_check_community_keyless_skipped_not_dead(self):
        with clean_env():
            status, data = self._post(
                "/api/check-community", {"part_id": "rx-580-8gb"})
        self.assertEqual(status, 200)
        # v19: direct fetch runs keyless (disabled in tests via
        # PRICE_DIRECT_FETCH=0); diagnostics explain FB wall.
        self.assertIn("diagnostics", data)
        self.assertIn("login-walled",
                      data["diagnostics"]["facebook"]["note"])
        self.assertIn("queries_would_run", data)


class TestWorkerArtifacts(unittest.TestCase):
    def test_worker_files_and_no_secrets(self):
        worker = (ROOT / "proxy" / "worker.js").read_text()
        for marker in ("/health", "/search", "/chat",
                       "SEARCH_DAILY_CAP = 60", "CHAT_DAILY_CAP = 30",
                       "ALLOWED_MODELS", ":free", "RATE_KV",
                       "isLocalhostOrigin", "env.EXA_API_KEY",
                       "env.OPENROUTER_API_KEY"):
            self.assertIn(marker, worker)
        self.assertNotIn("sk-or-", worker)
        self.assertTrue((ROOT / "proxy" / "wrangler.toml").is_file())
        readme = (ROOT / "proxy" / "README.md").read_text()
        for marker in ("Variables and Secrets", "RATE_KV",
                       "proxy_url.txt", "/health", "quota"):
            self.assertIn(marker, readme)
        shipped = (ROOT / "proxy_url.txt").read_text()
        lines = [ln.strip() for ln in shipped.splitlines()
                 if ln.strip() and not ln.strip().startswith("#")]
        # v16: live hosted proxy shipped — Connected by default.
        self.assertEqual(
            lines,
            ["https://price-fetcher-proxy.abdullah-iyrixtech.workers.dev"])

    @unittest.skipUnless(shutil.which("node"), "node not available")
    def test_worker_syntax_and_rate_logic(self):
        check = subprocess.run(
            ["node", "--check", str(ROOT / "proxy" / "worker.js")],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(check.returncode, 0, check.stderr)
        script = (
            "import {capFor, rateAllowed, rateKey, "
            "isLocalhostOrigin, validDomain} from "
            f"'{(ROOT / 'proxy' / 'worker.js').as_uri()}';"
            "const assert=(c,m)=>{if(!c)throw new Error(m)};"
            "assert(capFor('search')===60,'search cap');"
            "assert(capFor('chat')===30,'chat cap');"
            "assert(rateAllowed('search',59),'59 ok');"
            "assert(!rateAllowed('search',60),'60 blocked');"
            "assert(!rateAllowed('chat',30),'chat blocked');"
            "assert(rateKey('search','1.2.3.4','2026-12-25')"
            "==='search:1.2.3.4:2026-12-25','rate key');"
            "assert(isLocalhostOrigin('http://127.0.0.1:8765'),'local');"
            "assert(!isLocalhostOrigin('https://evil.example'),'evil');"
            "assert(validDomain('facebook.com'),'domain');"
            "assert(!validDomain('not a domain'),'bad domain');"
            "console.log('worker logic ok');")
        run = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("worker logic ok", run.stdout)


if __name__ == "__main__":
    unittest.main()
