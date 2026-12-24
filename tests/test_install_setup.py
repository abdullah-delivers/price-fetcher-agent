"""v14: easy install + first-run setup card."""
import json
import os
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

import _bootstrap  # noqa: F401
from price_agent import config
from price_agent.ui import PAGE_HTML, make_server

ROOT = Path(__file__).resolve().parents[1]


class TestSetupKeysEndpoint(unittest.TestCase):
    def setUp(self):
        self.server = make_server(db_path=":memory:", port=0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def post(self, payload):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/setup-keys",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def test_save_keys_writes_env_never_echoes(self):
        fake_or = "sk-or-v1-" + "a" * 40
        fake_exa = "exa-" + "b" * 32
        saved = {}

        def fake_save(values):
            saved.update(values)
            return {"OPENROUTER_API_KEY": True, "EXA_API_KEY": True}

        with mock.patch("price_agent.ui.save_keys", fake_save):
            status, body = self.post({"openrouter_key": fake_or,
                                      "exa_key": fake_exa})
        self.assertEqual(status, 200)
        self.assertEqual(saved, {"OPENROUTER_API_KEY": fake_or,
                                 "EXA_API_KEY": fake_exa})
        self.assertTrue(body["openrouter_key_set"])
        self.assertNotIn(fake_or, json.dumps(body))
        self.assertNotIn(fake_exa, json.dumps(body))

    def test_rejects_garbage_and_empty(self):
        status, body = self.post({"openrouter_key": "has spaces in it!!"})
        self.assertEqual(status, 400)
        self.assertIn("does not look like a key", body["error"])
        status, body = self.post({})
        self.assertEqual(status, 400)
        self.assertIn("works without keys", body["error"])


class TestSaveKeysFile(unittest.TestCase):
    def test_preserves_other_lines_and_updates_env(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data").mkdir()
            (root / ".env").write_text(
                "# mine\nTAVILY_API_KEY=keepme\nOPENROUTER_API_KEY=old\n")
            with mock.patch.object(config, "project_root",
                                   return_value=root), \
                    mock.patch.dict(os.environ, {}, clear=False):
                status = config.save_keys(
                    {"OPENROUTER_API_KEY": "fake-new-key"})
                self.assertEqual(
                    os.environ["OPENROUTER_API_KEY"],
                    "fake-new-key")
            text = (root / ".env").read_text()
            self.assertIn("TAVILY_API_KEY=keepme", text)
            self.assertIn("OPENROUTER_API_KEY=fake-new-key", text)
            self.assertNotIn("=old", text)
            self.assertTrue(status["OPENROUTER_API_KEY"])


class TestInstallArtifacts(unittest.TestCase):
    def test_setup_card_markup(self):
        for marker in ('id="setupCard"', 'id="setupOpenRouter"',
                       'id="setupExa"', 'type="password"',
                       "openrouter.ai/keys", "dashboard.exa.ai/api-keys",
                       "works without", "/api/setup-keys"):
            self.assertIn(marker, PAGE_HTML)

    def test_install_scripts_exist_and_safe(self):
        bat = (ROOT / "install.bat").read_bytes()
        self.assertIn(b"\r\n", bat)  # CRLF for Windows
        text = bat.decode()
        for marker in ("winget install", "Python.Python.3.12",
                       "-m venv .venv", ".env.example",
                       "Price Fetcher Agent.lnk", "[1/6]", "[6/6]"):
            self.assertIn(marker, text)
        # never overwrites .env: copy only behind existence check
        self.assertIn('if exist ".env" goto :env_keep', text)
        sh = (ROOT / "install.sh").read_text()
        self.assertIn("--yes", sh)
        self.assertIn("python3", sh)
        start = (ROOT / "start-agent.bat").read_text()
        self.assertIn(r".venv\Scripts\python.exe", start)
        self.assertIn("install.bat", start)

    def test_docs_install_first(self):
        readme = (ROOT / "README.md").read_text()
        self.assertLess(readme.index("Install in 2 minutes"),
                        readme.index("## How to use"))
        self.assertLess(len(readme.splitlines()), 150)  # concise README
        self.assertIn("install.bat", readme)
        install = (ROOT / "INSTALL.md").read_text()
        for marker in ("SmartScreen", "Troubleshooting", "Uninstall",
                       "127.0.0.1:8765"):
            self.assertIn(marker, install)


if __name__ == "__main__":
    unittest.main()
