"""Local web UI for the price agent — double-click, no terminal commands.

Muhammad asked (24 Dec 2026 night) for a user interface with a red and
yellow theme so he never has to type commands. `start-agent.bat`
(Windows) / `start-agent.sh` launch this module; it serves one page on
127.0.0.1 only and opens it in his browser.

Design rules:
- Stdlib only (http.server), embedded HTML/CSS/JS, no CDN, offline OK.
- Binds 127.0.0.1 ONLY — never reachable from the network.
- All price logic is reused from AgentTools / pricing.py; this module
  only validates input, calls tools, and renders. No duplicated verdict
  math.
- Key status is reported as set/not-set booleans ONLY. Key values are
  never read into a response, page, or log line.
- A bad request returns {"error": ...} JSON; it never crashes the
  server. One lock serialises database work (single local user).
"""

from __future__ import annotations

import json
import re
import threading
import time
import webbrowser
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .catalog import CATALOG, CATEGORY_ORDER, get_part
from .chart import load_history, render_chart_html
from .config import MissingKeyError, optional_key, save_keys
from .graphs import (bucket_bars_svg, distribution_svg, family_bars_svg,
                     starter_bars_svg)
from .pricing import CONDITIONS, SOURCES, clean_seller_label
from .proxy import chat_via, mode_info, save_proxy_url
from .store import PriceStore
from .tools import AgentTools

DEFAULT_PORT = 8765
MAX_BODY_BYTES = 64_000
COMMUNITY_SOURCES = tuple(s for s in SOURCES if s.startswith("community"))

# Geralt voice lines (v7): pre-recorded Meta voice MP3s shipped with
# the agent, served locally only. The route regex below is the whole
# allowlist — no other file under assets/ is reachable, and path
# traversal (../, %2e%2e) simply never matches.
VOICE_DIR = Path(__file__).resolve().parent / "assets" / "voice"
VOICE_ROUTE = re.compile(r"^/voice/geralt-([1-6])\.mp3$")

# The 14 basics most people start from (Muhammad, 24 Dec 2026 night).
# These are exactly the parts with seed store URLs in
# data/seed_urls.csv, so a live store sweep has pages to fetch for
# every one of them; community prices come from the public sweep.
STARTER_PACK = (
    "i5-4570",
    "i5-4590",
    "h81-motherboard",
    "gtx-1050-ti-4gb",
    "rx-570-8gb",
    "rx-580-8gb",
    "ryzen-5-2600",
    "ryzen-5-2600x",
    "ram-ddr4-16gb-3200",
    "psu-650w-gold",
    "monitor-24in-1080p-144hz",
    "mouse-logitech-g502-hero",
    "rtx-5060-ti-8gb",
    "rtx-5060-ti-16gb",
)


class _BadRequest(Exception):
    """Client input problem -> 400 {"error": ...}, never a crash."""


@contextmanager
def _session(db_path: str):
    """Fresh store+tools per request (sqlite connections are not shared
    across handler threads; evidence guardrail stays per-request)."""
    store = PriceStore(db_path)
    try:
        yield AgentTools(store), store
    finally:
        store.close()


def build_agent_goal(part) -> str:
    return (
        f"Check the Pakistan market for the {part.name} (part id "
        f"{part.id}): search stores and public community listings, "
        "extract verbatim prices only, save the evidence, compare "
        "prices per condition and source bucket (never mixed), make "
        "the price-history chart, and report the verdict per bucket "
        "with the lowest offer and its link. If a bucket has fewer "
        "than 3 stores, say insufficient data honestly — never guess "
        "a price."
    )


def _lowest_offer(verdicts: list[dict], sources: tuple[str, ...]):
    """Lowest in-stock kept offer across buckets of the given sources.

    Buckets stay labelled (condition + source on the result) — this is
    a display summary, never a mixed median. Outliers rejected by
    pricing.verdict are already excluded from verdict "offers".
    """
    best = None
    for verdict in verdicts:
        if verdict.get("source") not in sources:
            continue
        for offer in verdict.get("offers") or []:
            if not offer.get("in_stock"):
                continue
            if best is None or offer["price_pkr"] < best["price_pkr"]:
                best = {
                    "price_pkr": offer["price_pkr"],
                    "condition": offer.get("condition", ""),
                    "source": offer.get("source", verdict.get("source", "")),
                    "store": offer.get("display_store")
                        or clean_seller_label(
                            offer.get("store", ""),
                            offer.get("source", ""),
                            offer.get("url", "")),
                    "seller_ref": offer.get("seller_ref")
                        or offer.get("store", ""),
                    "url": offer.get("url", ""),
                }
    return best


def starter_pack_summary(tools: AgentTools, store: PriceStore) -> dict:
    """Per-part starter summary from saved DB data only.

    Reuses AgentTools.compare_prices (which reuses pricing.verdict) —
    no pricing math is duplicated here and no price is invented:
    a part never checked reports null lowests and "No data yet".
    """
    parts = []
    for part_id in STARTER_PACK:
        part = get_part(part_id)
        verdicts = tools.compare_prices(part_id).get("verdicts") or []
        statuses = [{
            "condition": v.get("condition"),
            "source": v.get("source"),
            "status": v.get("status"),
            "n_stores": v.get("n_stores"),
            "median_pkr": v.get("median_pkr"),
            "lowest_pkr": v.get("lowest_pkr"),
            "lowest_band": v.get("lowest_band"),
            "n_offers": v.get("n_offers"),
            "confidence": v.get("confidence"),
            "range_low_pkr": v.get("range_low_pkr"),
            "range_high_pkr": v.get("range_high_pkr"),
        } for v in verdicts]
        if any(v.get("status") == "ok" for v in verdicts):
            label = "Good deal possible"
        elif verdicts:
            label = "Insufficient data"
        else:
            label = "No data yet"
        parts.append({
            "id": part.id,
            "name": part.name,
            "category": part.category,
            "has_data": bool(verdicts),
            "offer_count": len(store.latest_offers(part_id)),
            "lowest_store_dealer": _lowest_offer(
                verdicts, ("store", "dealer")),
            "lowest_community": _lowest_offer(verdicts, ("community",)),
            "verdict_label": label,
            "verdict_statuses": statuses,
        })
    return {"count": len(parts), "parts": parts,
            "graph_svg": starter_bars_svg(parts)}


class _UIServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, db_path: str):
        self.db_path = db_path
        self.lock = threading.Lock()
        super().__init__(address, _Handler)


def make_server(db_path: str = "data/prices.db",
                port: int = DEFAULT_PORT) -> _UIServer:
    """Bind 127.0.0.1; if the port is busy try the next few.

    port=0 means an ephemeral port (tests) — bound exactly once.
    """
    if port == 0:
        return _UIServer(("127.0.0.1", 0), db_path)
    last_error: OSError | None = None
    for candidate in range(port, port + 10):
        try:
            return _UIServer(("127.0.0.1", candidate), db_path)
        except OSError as exc:  # port busy — try the next one
            last_error = exc
    raise OSError(
        f"ports {port}-{port + 9} are all busy; close the other "
        "program or start with a different --port") from last_error


def serve_ui(db_path: str = "data/prices.db", port: int = DEFAULT_PORT,
             open_browser: bool = True) -> int:
    server = make_server(db_path, port)
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Price Fetcher Agent UI: {url}", flush=True)
    print("Keep this window open while using it. "
          "Press Ctrl+C (or close the window) to stop.", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
    return 0


class _Handler(BaseHTTPRequestHandler):
    server_version = "PriceFetcherUI/1.0"

    # ------------------------------------------------------------ utils
    def log_message(self, *args):  # keep Muhammad's window clean
        pass

    @property
    def _db(self) -> str:
        return self.server.db_path  # type: ignore[attr-defined]

    @property
    def _lock(self) -> threading.Lock:
        return self.server.lock  # type: ignore[attr-defined]

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionAbortedError, BrokenPipeError,
                ConnectionResetError):
            # Browser closed/refreshed mid-response (Windows WinError
            # 10053). A client disconnect is normal, not a server
            # error: suppress the traceback, keep serving.
            pass

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, default=str).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _read_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise _BadRequest("bad Content-Length")
        if length <= 0:
            return {}
        if length > MAX_BODY_BYTES:
            raise _BadRequest("request body too large")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise _BadRequest("body must be valid JSON")
        if not isinstance(data, dict):
            raise _BadRequest("body must be a JSON object")
        return data

    @staticmethod
    def _part(part_id) -> object:
        if not isinstance(part_id, str) or not part_id.strip():
            raise _BadRequest("part_id is required")
        try:
            return get_part(part_id.strip())
        except KeyError:
            raise _BadRequest(f"unknown part_id {part_id!r}")

    # -------------------------------------------------------------- GET
    def do_GET(self) -> None:
        try:
            parsed = urlparse(self.path)
            query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
            route = parsed.path
            if route == "/":
                self._send(200, PAGE_HTML.encode("utf-8"),
                           "text/html; charset=utf-8")
            elif route == "/chart":
                self._chart(query)
            elif route == "/api/parts":
                self._parts(query)
            elif route == "/api/status":
                self._status()
            elif route == "/api/verdict":
                self._verdict(query)
            elif route == "/api/history":
                self._history(query)
            elif route == "/api/starter-pack":
                with self._lock, _session(self._db) as (tools, store):
                    self._send_json(
                        200, starter_pack_summary(tools, store))
            elif VOICE_ROUTE.match(route):
                self._voice(route)
            elif route == "/api/sources":
                with self._lock, _session(self._db) as (tools, _store):
                    self._send_json(200, tools.list_community_sources())
            else:
                self._send_json(404, {"error": f"no such page: {route}"})
        except _BadRequest as exc:
            self._send_json(400, {"error": str(exc)})
        except Exception as exc:  # never crash the server
            self._send_json(500, {"error": f"server error: {exc}"})

    def _voice(self, route: str) -> None:
        match = VOICE_ROUTE.match(route)
        path = VOICE_DIR / f"geralt-{match.group(1)}.mp3"
        try:
            body = path.read_bytes()
        except OSError:
            self._send_json(404, {"error": "voice file not found"})
            return
        self._send(200, body, "audio/mpeg")

    def _parts(self, query: dict) -> None:
        category = query.get("category") or None
        if category is not None and category not in CATEGORY_ORDER + ("custom",):
            raise _BadRequest(f"unknown category {category!r}")
        parts = [p for p in CATALOG
                 if category is None or p.category == category]
        part_rows = [{"id": p.id, "name": p.name, "category": p.category,
                      "expected_conditions": list(p.expected_conditions)}
                     for p in parts]
        categories = list(CATEGORY_ORDER)
        if category in (None, "custom"):
            with _session(self._db) as (_tools, store):
                custom = store.custom_parts()
            if custom:
                part_rows += custom
                categories = categories + ["custom"]
        self._send_json(200, {
            "count": len(part_rows),
            "categories": categories,
            "parts": part_rows,
        })

    def _status(self) -> None:
        # Mode badge + booleans ONLY — key values never leave .env.
        # v15: own keys > hosted proxy > Free mode (keyless-first).
        payload = mode_info()
        payload["part_count"] = len(CATALOG)
        payload["categories"] = list(CATEGORY_ORDER)
        self._send_json(200, payload)

    def _verdict(self, query: dict) -> None:
        part = self._part(query.get("part_id"))
        with self._lock, _session(self._db) as (tools, _store):
            result = tools.compare_prices(part.id)
        result["part"] = {"id": part.id, "name": part.name,
                          "category": part.category,
                          "expected_conditions":
                              list(part.expected_conditions)}
        result["has_data"] = bool(result.get("verdicts"))
        verdicts = result.get("verdicts") or []
        result["graph_svg"] = bucket_bars_svg(verdicts)
        result["distribution_svg"] = distribution_svg(verdicts)
        result["community_cheapest"] = _lowest_offer(
            verdicts, ("community",))
        self._send_json(200, result)

    def _history(self, query: dict) -> None:
        part = self._part(query.get("part_id"))
        with self._lock, _session(self._db) as (tools, _store):
            self._send_json(200, tools.get_history(part.id, limit=200))

    def _chart(self, query: dict) -> None:
        part = self._part(query.get("part_id"))
        with self._lock, _session(self._db) as (_tools, store):
            page = render_chart_html(
                part, load_history(store, part.id),
                store.latest_verdicts(part.id))
        self._send(200, page.encode("utf-8"),
                   "text/html; charset=utf-8")

    # ------------------------------------------------------------- POST
    def do_POST(self) -> None:
        try:
            route = urlparse(self.path).path
            body = self._read_json()
            handlers = {
                "/api/sweep": self._sweep,
                "/api/check-community": self._check_community,
                "/api/check-variant": self._check_variant,
                "/api/import-post": self._import_post,
                "/api/agent": self._agent,
                "/api/alert": self._alert,
                "/api/clean-bad-prices": self._clean_bad_prices,
                "/api/setup-keys": self._setup_keys,
            }
            handler = handlers.get(route)
            if handler is None:
                self._send_json(404, {"error": f"no such page: {route}"})
                return
            handler(body)
        except _BadRequest as exc:
            self._send_json(400, {"error": str(exc)})
        except Exception as exc:  # never crash the server
            self._send_json(500, {"error": f"server error: {exc}"})

    def _sweep(self, body: dict) -> None:
        part = self._part(body.get("part_id"))
        dry_run = bool(body.get("dry_run"))
        try:
            limit = max(1, min(int(body.get("limit", 5)), 10))
        except (TypeError, ValueError):
            raise _BadRequest("limit must be a number")
        with self._lock, _session(self._db) as (tools, _store):
            # Chart is served live by /chart; no file write needed.
            result = tools.sweep(part.id, limit=limit, dry_run=dry_run,
                                 make_chart=False,
                                 force=bool(body.get("force")))
        self._send_json(200, result)

    def _check_community(self, body: dict) -> None:
        part = self._part(body.get("part_id"))
        with self._lock, _session(self._db) as (tools, _store):
            result = tools.check_community_posts(
                part.id, force=bool(body.get("force")))
        # Missing-Exa-key payload is helpful info, shown in the UI.
        self._send_json(200, result)

    def _check_variant(self, body: dict) -> None:
        # v19 per-row / check-all family buttons: bounded live
        # check for ONE variant; the page loops shown variants
        # sequentially with progress and stops on upstream_error.
        part = self._part(body.get("part_id"))
        from .fastpath import check_one_variant
        with self._lock, _session(self._db) as (tools, store):
            result = check_one_variant(tools, store, part.id)
        self._send_json(200, result)

    def _import_post(self, body: dict) -> None:
        text = body.get("text")
        if not isinstance(text, str) or not text.strip():
            raise _BadRequest("paste the post text first")
        if len(text) > 20_000:
            raise _BadRequest("post text is too long")
        source = body.get("source") or "community"
        if source not in COMMUNITY_SOURCES:
            raise _BadRequest(
                f"source must be one of {list(COMMUNITY_SOURCES)}")
        group = body.get("group") or ""
        if not isinstance(group, str) or len(group) > 200:
            raise _BadRequest("group name is too long")
        with self._lock, _session(self._db) as (tools, _store):
            result = tools.import_community_post(
                text, source=source, group=group.strip())
        self._send_json(200, result)

    def _agent(self, body: dict) -> None:
        started = time.perf_counter()

        def elapsed_ms() -> int:
            return int((time.perf_counter() - started) * 1000)

        goal = body.get("goal")
        if goal is not None and (not isinstance(goal, str)
                                 or not goal.strip()):
            raise _BadRequest("goal must be a non-empty string")
        if not goal:
            part = self._part(body.get("part_id"))
            goal = build_agent_goal(part)
        if len(goal) > 4_000:
            raise _BadRequest("goal is too long")
        goal = goal.strip()
        # Fast path (v6): a simple "price of X" goal is answered by
        # deterministic Python from saved data (or a direct sweep +
        # community check) — no slow free-LLM loop. The full-market
        # button (part_id, no free-text goal) and complex goals keep
        # the LLM agent. See fastpath.py for the routing rules.
        def add_graph(payload):
            if payload.get("variants"):
                try:
                    payload["graph_svg"] = family_bars_svg(
                        payload["variants"])
                except Exception:
                    pass
                return payload
            pid = payload.get("part_id")
            if pid:
                try:
                    with self._lock, _session(self._db) as (tools, _s):
                        verdicts = tools.compare_prices(pid).get(
                            "verdicts") or []
                    payload["graph_svg"] = bucket_bars_svg(verdicts)
                    payload["community_cheapest"] = _lowest_offer(
                        verdicts, ("community",))
                except Exception:
                    pass
            return payload

        if body.get("goal"):
            from .fastpath import (
                classify_goal, run_fast_bundle, run_fast_family,
                run_fast_price, run_fast_variant)
            route = classify_goal(goal)
            if route["route"] == "fast":
                with self._lock, _session(self._db) as (tools, store):
                    if route.get("kind") == "open_world":
                        from .openworld import run_open_world
                        payload = run_open_world(tools, store, goal)
                    elif route.get("kind") == "bundle":
                        payload = run_fast_bundle(
                            tools, store, route["candidates"],
                            route.get("family_label") or "Bundle")
                    elif route.get("kind") == "family":
                        payload = run_fast_family(
                            tools, store, route["candidates"],
                            route.get("family_label") or "Family")
                    elif route.get("kind") == "variant":
                        payload = run_fast_variant(
                            tools, store, route["candidates"])
                    else:
                        payload = run_fast_price(
                            tools, store, route["part_id"],
                            kind=route.get("kind") or "price")
                payload["elapsed_ms"] = elapsed_ms()
                self._send_json(200, add_graph(payload))
                return
        from .agent import run_agent  # local import: keeps UI start fast
        try:
            with self._lock, _session(self._db) as (tools, _store):
                result = run_agent(goal, tools, max_steps=4,
                                   time_budget_s=35.0)
        except MissingKeyError:
            # v15 Free mode: complex goal, brain off — deterministic
            # fallback + unlock hint, never a dead error.
            from .fastpath import free_mode_fallback
            with self._lock, _session(self._db) as (tools, store):
                payload = free_mode_fallback(tools, store, goal)
            payload["elapsed_ms"] = elapsed_ms()
            self._send_json(200, add_graph(payload))
            return
        except RuntimeError as exc:  # e.g. OpenRouter HTTP error / 429
            if chat_via() == "proxy" and \
                    not optional_key("OPENROUTER_API_KEY"):
                # Hosted proxy down/limit: honest Free-mode fallback.
                from .fastpath import free_mode_fallback
                with self._lock, _session(self._db) as (tools, store):
                    payload = free_mode_fallback(
                        tools, store, goal, reason="proxy-down")
                payload["elapsed_ms"] = elapsed_ms()
                self._send_json(200, add_graph(payload))
                return
            self._send_json(200, {
                "error":
                    f"The agent could not finish: {exc}. "
                    "Wait a minute and try again.",
                "mode": "llm", "elapsed_ms": elapsed_ms()})
            return
        cost = 0.0
        for usage in result.usage:
            try:
                cost += float(usage.get("cost") or 0)
            except (TypeError, ValueError):
                pass
        if result.stopped_reason == "empty_answer" \
                or not (result.answer or "").strip():
            # v10: never show a raw blank answer. Deterministic
            # fallback (part profile / variant question / honest
            # message), labelled mode "fallback".
            from .fastpath import empty_answer_fallback
            with self._lock, _session(self._db) as (tools, store):
                payload = empty_answer_fallback(tools, store, goal)
            payload["elapsed_ms"] = elapsed_ms()
            payload["steps"] = result.steps
            payload["usage_cost"] = cost
            self._send_json(200, add_graph(payload))
            return
        llm_verdicts = []
        llm_part = None
        for call in result.tool_calls:
            res = call.get("result") or {}
            llm_part = llm_part or res.get("part_id") or \
                (call.get("arguments") or {}).get("part_id")
            llm_verdicts.extend(res.get("verdicts") or [])
        self._send_json(200, {
            "answer": result.answer,
            "mode": "llm",
            "part_id": llm_part,
            "graph_svg": bucket_bars_svg(llm_verdicts)
            if llm_verdicts else "",
            "elapsed_ms": elapsed_ms(),
            "steps": result.steps,
            "stopped_reason": result.stopped_reason,
            "tool_calls": [{"name": c["name"],
                            "arguments": c["arguments"]}
                           for c in result.tool_calls],
            "usage_cost": cost,
        })

    def _alert(self, body: dict) -> None:
        part = self._part(body.get("part_id"))
        try:
            target = float(body.get("target_pkr"))
        except (TypeError, ValueError):
            raise _BadRequest("target price must be a number, e.g. 24000")
        if target <= 0:
            raise _BadRequest("target price must be more than 0")
        condition = body.get("condition") or ""
        if condition and condition not in CONDITIONS:
            raise _BadRequest(
                f"condition must be one of {list(CONDITIONS)} or empty")
        with self._lock, _session(self._db) as (tools, _store):
            result = tools.price_alert(part.id, target, condition)
        self._send_json(200, result)

    def _clean_bad_prices(self, body: dict) -> None:
        # Deletes only absurd rows (> Rs 1,000,000 or < Rs 100) —
        # phone/ad-id numbers saved as prices before the v6 guard.
        with self._lock, _session(self._db) as (_tools, store):
            result = store.delete_implausible_prices()
        self._send_json(200, result)

    def _setup_keys(self, body: dict) -> None:
        # Optional unlock card (v15): save free API keys / proxy URL
        # .env only. Localhost-only server; values are validated
        # loosely, never echoed in the response, never logged.
        values: dict[str, str] = {}
        for field, env_name in (("openrouter_key", "OPENROUTER_API_KEY"),
                                ("exa_key", "EXA_API_KEY")):
            raw = body.get(field)
            if raw is None or (isinstance(raw, str) and not raw.strip()):
                continue
            if not isinstance(raw, str):
                raise _BadRequest(f"{field} must be text")
            key = raw.strip()
            if not (10 <= len(key) <= 300) or \
                    not re.fullmatch(r"[A-Za-z0-9._\-]+", key):
                raise _BadRequest(
                    "That does not look like a key — paste the whole "
                    "key with no spaces, or leave the box empty.")
            values[env_name] = key
        proxy_raw = body.get("proxy_url")
        proxy_url_value = ""
        if proxy_raw is not None and not (
                isinstance(proxy_raw, str) and not proxy_raw.strip()):
            if not isinstance(proxy_raw, str):
                raise _BadRequest("proxy_url must be text")
            proxy_url_value = proxy_raw.strip()
        if not values and not proxy_url_value:
            raise _BadRequest("Paste at least one key or a proxy URL, "
                              "or close setup — the app works without "
                              "keys in Free mode.")
        saved = sorted(values)
        with self._lock:
            status = save_keys(values) if values else {
                "OPENROUTER_API_KEY":
                    bool(optional_key("OPENROUTER_API_KEY")),
                "EXA_API_KEY": bool(optional_key("EXA_API_KEY"))}
            if proxy_url_value:
                try:
                    save_proxy_url(proxy_url_value)
                except ValueError as exc:
                    raise _BadRequest(str(exc))
                saved.append("PRICE_PROXY_URL")
        payload = mode_info()
        payload.update({
            "saved": saved,
            "openrouter_key_set": status["OPENROUTER_API_KEY"],
            "exa_key_set": status["EXA_API_KEY"],
        })
        self._send_json(200, payload)


# The single page. Embedded so the UI works offline with zero assets.
# Red + yellow theme on dark charcoal, per Muhammad's request.
PAGE_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Price Fetcher Agent — Pakistan PC Market</title>
<style>
:root{
  --bg:#121212; --panel:#1c1c1c; --panel2:#242424; --line:#383838;
  --red:#d92323; --red-dark:#a81616; --yellow:#ffd21f; --yellow-soft:#ffe873;
  --text:#f6f6f6; --muted:#c2c2c2; --radius:14px;
  --shadow:0 10px 28px rgba(0,0,0,.38);
}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;background:radial-gradient(900px 420px at 85% -120px,rgba(217,35,35,.20),transparent 60%),var(--bg);
  color:var(--text);line-height:1.5;
  font-family:"Segoe UI",Inter,system-ui,-apple-system,Roboto,Arial,sans-serif}
h1,h2,h3{letter-spacing:-.02em;line-height:1.2}
button,input,select,textarea{font:inherit}
:focus-visible{outline:3px solid var(--yellow);outline-offset:2px;border-radius:6px}
/* ---------- header ---------- */
header{position:sticky;top:0;z-index:20;background:rgba(18,18,18,.94);
  backdrop-filter:blur(8px);padding:12px 20px;
  display:flex;flex-wrap:wrap;gap:10px;align-items:center;justify-content:space-between}
header::after{content:"";position:absolute;left:0;right:0;bottom:0;height:4px;
  background:linear-gradient(90deg,var(--red-dark),var(--red) 45%,var(--yellow))}
.brand{display:flex;gap:13px;align-items:center;min-width:0}
.logo{width:46px;height:46px;flex:0 0 auto;filter:drop-shadow(0 4px 10px rgba(217,35,35,.45))}
header h1{margin:0;font-size:23px;font-weight:800}
header h1 .accent{color:var(--yellow)}
header p{margin:1px 0 0;color:var(--muted);font-size:13.5px}
.header-right{text-align:right;max-width:560px}
.client-line{margin:0 0 8px;font-size:15px;font-weight:800;color:var(--text)}
.client-line .accent{color:var(--yellow)}
.quick-chips{display:flex;gap:8px;flex-wrap:wrap;justify-content:flex-end}
.quick-chip{border-radius:999px;padding:8px 14px;min-height:40px;
  font-size:13px;font-weight:700;cursor:pointer;color:var(--yellow-soft);
  border:1.5px solid var(--yellow);background:rgba(0,0,0,.4);
  transition:background .15s,color .15s,transform .15s}
.quick-chip:hover{background:var(--yellow);color:#141414;transform:translateY(-1px)}
@media(max-width:720px){
  .header-right{text-align:left;max-width:none}
  .quick-chips{justify-content:flex-start}
  .client-line{font-size:14px}
}
/* ---------- layout / cards ---------- */
main{display:grid;grid-template-columns:300px minmax(0,1fr);gap:16px;padding:18px 16px 8px;
  max-width:1280px;margin:0 auto;align-items:start}
@media(max-width:880px){main{grid-template-columns:1fr;padding:12px 10px 4px}}
.card{background:linear-gradient(180deg,#202020,var(--panel));border:1px solid var(--line);
  border-radius:var(--radius);padding:18px;margin-bottom:16px;box-shadow:var(--shadow);
  animation:fadeUp .45s ease both;animation-delay:var(--d,0s)}
@keyframes fadeUp{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:none}}
.card h2{margin:0 0 6px;font-size:18px;font-weight:800}
.card h2 .accent{color:var(--yellow)}
.card h3{margin:14px 0 8px;font-size:15px;color:var(--yellow-soft)}
.setup-card{border:2px solid var(--yellow)}
.mode-bar{display:flex;flex-wrap:wrap;gap:10px;align-items:center;
  justify-content:space-between;margin-bottom:16px;padding:12px 16px;
  background:linear-gradient(90deg,rgba(217,35,35,.18),rgba(255,210,31,.10));
  border:1.5px solid var(--yellow);border-radius:var(--radius)}
.mode-badge{font-weight:800;font-size:15px;color:var(--yellow-soft)}
.mode-badge .dot{display:inline-block;width:10px;height:10px;border-radius:50%;
  background:#35d07f;margin-right:8px;box-shadow:0 0 8px #35d07f}
.unlock-link{background:none;border:none;color:var(--yellow);cursor:pointer;
  font-weight:700;font-size:14px;text-decoration:underline;padding:8px 4px;
  min-height:40px}
.unlock-link:hover{color:var(--yellow-soft)}
.cc-note{margin:12px 0 0;padding:10px 14px;border:1.5px solid #d99a00;
  border-radius:10px;background:#fff8e1;color:#5c4300;font-size:14px}
#setupMsg{min-height:22px;color:var(--yellow-soft);font-size:14px;font-weight:700}
.lede{color:var(--muted);font-size:14px;margin:0 0 6px;max-width:72ch}
.muted{color:var(--muted);font-size:14px}
.warn{color:#ffb3b3;font-weight:700}
label{display:block;font-size:13px;font-weight:600;color:var(--muted);margin:10px 0 4px}
input,select,textarea{width:100%;background:#101010;color:var(--text);
  border:1px solid var(--line);border-radius:10px;padding:10px 12px;font-size:15px;min-height:44px}
input:focus,select:focus,textarea:focus{outline:2px solid var(--yellow);border-color:var(--yellow)}
textarea{min-height:88px;resize:vertical}
/* ---------- part picker ---------- */
#partList{max-height:46vh;overflow:auto;margin-top:10px;display:flex;
  flex-direction:column;gap:4px;padding-right:2px;scrollbar-width:thin}
.part-btn{text-align:left;background:var(--panel2);color:var(--text);min-height:44px;
  border:1px solid var(--line);border-radius:9px;padding:7px 11px;
  font-size:14px;cursor:pointer;transition:border-color .15s,transform .15s,background .15s}
.part-btn:hover{border-color:var(--yellow);transform:translateX(2px)}
.part-btn.selected{background:linear-gradient(90deg,var(--red-dark),var(--red));
  border-color:var(--yellow);color:#fff;font-weight:700}
.part-btn .cat{display:block;font-size:10.5px;color:var(--yellow-soft);
  text-transform:uppercase;letter-spacing:.7px;font-weight:700}
.part-btn.selected .cat{color:var(--yellow)}
/* ---------- buttons ---------- */
.actions{display:flex;flex-wrap:wrap;gap:9px;margin:12px 0}
button.action{background:transparent;color:#ffb3b3;border:2px solid var(--red);
  border-radius:11px;padding:11px 15px;min-height:44px;font-size:14.5px;font-weight:700;
  cursor:pointer;transition:transform .15s,background .15s,color .15s,box-shadow .15s}
button.action:hover:not(:disabled){background:var(--red);color:#fff;transform:translateY(-1px);
  box-shadow:0 6px 16px rgba(217,35,35,.35)}
button.action:active:not(:disabled){transform:translateY(0)}
button.action.yellow{background:var(--yellow);border-color:var(--yellow);color:#141414}
button.action.yellow:hover:not(:disabled){background:var(--yellow-soft);color:#141414;
  box-shadow:0 6px 18px rgba(255,210,31,.30)}
button.action.ghost{color:var(--yellow);border-color:var(--yellow)}
button.action.ghost:hover:not(:disabled){background:rgba(255,210,31,.14);color:var(--yellow)}
button.action:disabled{opacity:.45;cursor:wait;transform:none;box-shadow:none}
button.action.big{font-size:17px;padding:14px 24px;border-radius:12px}
button.cancel-btn{background:transparent;color:#ffb3b3;border:2px solid var(--red);
  border-radius:11px;padding:11px 15px;min-height:44px;font-size:14.5px;font-weight:700;cursor:pointer}
button.cancel-btn:hover:not(:disabled){background:var(--red);color:#fff}
button.cancel-btn:disabled{opacity:.45;cursor:wait}
#statusLine{min-height:22px;color:var(--yellow-soft);font-size:14px;margin:6px 0}
.community-diag{border:1px solid var(--line);border-radius:12px;padding:10px 14px;margin:8px 0;background:rgba(255,210,31,.04)}
.community-diag h3{margin:2px 0 6px;font-size:15px}
.community-diag .diag-note{color:var(--yellow-soft);font-size:13.5px;margin:6px 0}
.community-diag .diag-reasons{color:var(--muted);font-size:13px;margin:6px 0}
.community-diag button{margin-top:4px}
.spinner{display:inline-block;width:15px;height:15px;vertical-align:-2px;
  border:3px solid var(--line);border-top-color:var(--yellow);
  border-radius:50%;animation:spin .8s linear infinite;margin-right:8px}
@keyframes spin{to{transform:rotate(360deg)}}
/* ---------- starter pack ---------- */
.progress-wrap{display:none;margin:12px 0}
.progress-track{height:16px;background:#101010;border:1px solid var(--line);
  border-radius:999px;overflow:hidden}
#starterProgressBar{height:100%;width:0%;border-radius:999px;
  background:linear-gradient(90deg,var(--red),var(--yellow));
  background-size:200% 100%;animation:shimmer 1.4s linear infinite;
  transition:width .4s ease}
@keyframes shimmer{from{background-position:0 0}to{background-position:-200% 0}}
#starterProgressText{margin-top:8px;color:var(--yellow-soft);
  font-size:14.5px;font-weight:700;min-height:22px}
#starterNote{margin-top:10px}
#starterDone{margin-top:10px;font-weight:700;color:var(--yellow-soft)}
/* ---------- tables ---------- */
.table-wrap{overflow-x:auto;-webkit-overflow-scrolling:touch}
table{width:100%;border-collapse:collapse;font-size:14px;margin-top:8px}
th,td{border-bottom:1px solid var(--line);padding:8px;text-align:left;vertical-align:top}
th{color:var(--yellow);font-size:11.5px;text-transform:uppercase;letter-spacing:.6px}
td.num,th.num{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
tr.flagged td{color:var(--muted)}
.flag{font-weight:800;color:#ff8a8a}
a{color:var(--yellow-soft)}
tr.starter-row{cursor:pointer;transition:background .2s}
tr.starter-row:hover td{background:#2b2b2b}
tr.starter-row.selected td{background:#3a1414}
tr.starter-row.flash td{animation:rowFlash 1.2s ease}
@keyframes rowFlash{0%{background:rgba(255,210,31,.38)}100%{background:transparent}}
td .cond{color:var(--muted);font-size:12px}
.starter-status{font-size:13px;color:var(--muted)}
.starter-status.running{color:var(--yellow);font-weight:700}
.starter-status.done{color:#a8e063;font-weight:700}
.starter-status.failed{color:#ff8a8a}
/* ---------- verdicts ---------- */
.verdict{border:1px solid var(--line);border-left:6px solid var(--yellow);
  border-radius:12px;padding:14px 16px;margin:12px 0;background:var(--panel2);
  animation:fadeUp .35s ease both}
.verdict h3{margin:0 0 6px;color:var(--text);font-size:16px}
.verdict p{margin:6px 0}
.chip{display:inline-block;border-radius:999px;padding:2px 10px;font-size:12px;
  font-weight:800;background:var(--yellow);color:#141414;margin-left:8px;vertical-align:2px}
.chip.ok{animation:chipPulse 2.2s ease-in-out infinite}
@keyframes chipPulse{0%,100%{box-shadow:0 0 0 0 rgba(255,210,31,.45)}
  50%{box-shadow:0 0 0 6px rgba(255,210,31,0)}}
.chip.bad{background:var(--red);color:#fff}
.chip.grey{background:#454545;color:#fff}
.big{font-size:19px;font-weight:800;color:var(--yellow);font-variant-numeric:tabular-nums}
.empty{text-align:center;padding:20px 14px}
.empty svg{width:42px;height:42px;opacity:.9}
.empty h3{margin:8px 0 4px}
details{margin-top:10px;border:1px dashed var(--line);border-radius:10px;padding:8px 12px}
summary{cursor:pointer;font-weight:700;color:var(--yellow-soft);min-height:32px;
  display:flex;align-items:center}
.toggle-btn{margin-top:10px;background:transparent;color:var(--yellow);
  border:1.5px solid var(--yellow);border-radius:999px;padding:7px 14px;min-height:40px;
  font-size:13.5px;font-weight:700;cursor:pointer;transition:background .15s}
.toggle-btn:hover{background:rgba(255,210,31,.14)}
tr.extra-row{display:none}
table.show-all tr.extra-row{display:table-row}
/* ---------- compact summary + details window (v12) ---------- */
.summary-chips{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0}
.summary-chip{background:var(--panel2);border:1px solid var(--line);
  border-left:5px solid var(--yellow);border-radius:11px;
  padding:9px 13px;font-size:13.5px;line-height:1.45}
.summary-chip .bucket{color:var(--yellow-soft);font-weight:800;
  text-transform:capitalize}
.summary-chip .price{color:var(--yellow);font-weight:800;
  font-variant-numeric:tabular-nums}
.summary-chip.grey{border-left-color:#666;color:var(--muted)}
.summary-meta{color:var(--muted);font-size:13px;margin:4px 0 0}
#detailModal{position:fixed;inset:0;z-index:60;display:none;
  align-items:center;justify-content:center;padding:18px;
  background:rgba(8,8,10,.78);backdrop-filter:blur(4px)}
#detailModal.open{display:flex}
.detail-panel{background:linear-gradient(180deg,#202020,var(--panel));
  border:2px solid var(--yellow);border-radius:18px;width:min(980px,100%);
  max-height:calc(100vh - 36px);display:flex;flex-direction:column;
  box-shadow:0 30px 80px rgba(0,0,0,.65);animation:fadeUp .3s ease both}
.detail-head{display:flex;align-items:flex-start;gap:14px;
  padding:16px 20px 10px;border-bottom:1px solid var(--line)}
.detail-head h2{margin:0;font-size:21px}
.detail-head .muted{margin:2px 0 0;font-size:13px}
.detail-close{margin-left:auto;flex:0 0 auto;width:44px;height:44px;
  border-radius:50%;border:2px solid var(--red);background:transparent;
  color:#ffb3b3;font-size:20px;font-weight:800;cursor:pointer;
  transition:background .15s,color .15s,transform .15s}
.detail-close:hover{background:var(--red);color:#fff;transform:rotate(90deg)}
.detail-body{overflow-y:auto;padding:6px 20px 20px;scrollbar-width:thin}
.detail-body h3.section{color:var(--yellow);margin:18px 0 8px;font-size:16px}
body.modal-open{overflow:hidden}
@media(max-width:560px){#detailModal{padding:8px}
  .detail-panel{max-height:calc(100vh - 16px)}
  .detail-body{padding:6px 12px 16px}}
/* ---------- tabs ---------- */
.tabbar{display:flex;flex-wrap:wrap;gap:8px;margin:2px 0 16px}
.tab-btn{background:var(--panel);color:var(--muted);border:1px solid var(--line);
  border-radius:999px;padding:10px 16px;min-height:44px;font-size:14px;font-weight:700;
  cursor:pointer;transition:all .18s}
.tab-btn:hover{border-color:var(--yellow);color:var(--text);transform:translateY(-1px)}
.tab-btn[aria-selected="true"]{background:var(--yellow);border-color:var(--yellow);color:#141414}
.tab-panel{display:none}
.tab-panel.open{display:block;animation:fadeUp .35s ease both}
iframe#chart{width:100%;height:520px;border:1px solid var(--line);
  border-radius:12px;background:#17171b}
@media(max-width:560px){iframe#chart{height:420px}header h1{font-size:20px}.logo{width:40px;height:40px}}
#agentAnswer{line-height:1.6}
#agentAnswer h3,#agentAnswer h4{color:var(--yellow)}
.mode-chip{display:inline-block;border-radius:999px;padding:4px 13px;
  font-size:13px;font-weight:800;margin:10px 0 4px;
  background:var(--yellow);color:#141414}
.mode-chip.llm{background:transparent;color:var(--yellow-soft);
  border:1.5px solid var(--yellow)}
.fast-hint{color:var(--muted);font-size:13.5px;margin:8px 0 0}
.fast-hint b{color:var(--yellow-soft)}
.offer-title{display:block;color:var(--muted);font-size:12px;
  max-width:340px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.answer-table{width:100%;border-collapse:collapse;font-size:14px;margin:10px 0}
.answer-table th,.answer-table td{border:1px solid var(--line);
  padding:7px 9px;text-align:left;vertical-align:top}
.answer-table th{background:#2b2b2b;color:var(--yellow)}
.answer-table tr:nth-child(even) td{background:rgba(255,255,255,.03)}
.result-box{background:#101010;border:1px solid var(--line);
  border-left:6px solid var(--yellow);border-radius:10px;padding:12px;margin-top:12px;
  white-space:pre-wrap;word-break:break-word;font-size:14px;animation:fadeUp .3s ease both}
.result-box.error{border-left-color:var(--red);color:#ffd7d7}
.row2{display:grid;grid-template-columns:1fr 1fr;gap:12px}
@media(max-width:560px){.row2{grid-template-columns:1fr}}
/* ---------- toast + footer ---------- */
#toasts{position:fixed;right:16px;bottom:16px;z-index:40;display:flex;
  flex-direction:column;gap:8px;max-width:min(360px,calc(100vw - 32px))}
.toast{background:#242424;border:1px solid var(--yellow);border-left:6px solid var(--yellow);
  color:var(--text);border-radius:11px;padding:11px 14px;font-size:14px;font-weight:600;
  box-shadow:var(--shadow);animation:toastIn .3s ease both}
.toast.error{border-color:var(--red);border-left-color:var(--red)}
@keyframes toastIn{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}
footer{padding:6px 20px 30px;font-size:13px;max-width:1280px;margin:0 auto}
.footer-card{position:relative;overflow:hidden;border:2px solid #8f0b21;
  border-radius:18px;color:#fff;padding:15px 18px;
  background:linear-gradient(150deg,#a30d26,#c8102e 55%,#e85d04);
  box-shadow:0 18px 40px rgba(200,16,46,.35)}
.footer-card:before{content:"";position:absolute;inset:0 0 auto 0;height:4px;
  background:linear-gradient(90deg,#c8102e,#ff7a1a,#ffd21f,#c8102e);
  background-size:200% 100%;animation:footerSlide 3.2s linear infinite}
@keyframes footerSlide{to{background-position:200% 0}}
.footer-row{display:flex;align-items:center;gap:14px;flex-wrap:wrap}
.footer-brand{display:flex;align-items:center;gap:10px;min-width:190px}
.footer-logo-chip{width:38px;height:38px;border-radius:12px;flex:0 0 auto;
  background:#ffd21f;display:grid;place-items:center;
  box-shadow:0 8px 18px rgba(255,150,0,.35);
  animation:footerPulse 2.4s ease-in-out infinite}
.footer-logo-chip .logo{width:28px;height:28px}
@keyframes footerPulse{0%,100%{transform:scale(1) rotate(-3deg)}
  50%{transform:scale(1.08) rotate(3deg)}}
.footer-brand .name{color:#fff;font-size:15px;font-weight:800}
.footer-brand .name .accent{color:#ffd21f}
.footer-brand .tag{color:#ffe3e7;font-size:11.5px}
.footer-links{display:flex;flex-wrap:wrap;gap:7px;flex:1}
.footer-links a{display:inline-flex;align-items:center;gap:6px;
  padding:7px 12px;border-radius:999px;border:1.5px solid rgba(255,255,255,.45);
  background:rgba(255,255,255,.14);color:#fff;text-decoration:none;
  font-size:12.5px;font-weight:650;position:relative;overflow:hidden;
  transition:transform .22s,background .22s,color .22s}
.footer-links a svg{width:15px;height:15px;flex:0 0 auto}
.footer-links a:after{content:"";position:absolute;inset:0;
  background:linear-gradient(115deg,transparent 30%,rgba(255,255,255,.55) 50%,transparent 70%);
  transform:translateX(-120%);transition:transform .55s}
.footer-links a:hover{background:#ffd21f;color:#5c4300;
  transform:translateY(-3px);box-shadow:0 9px 18px rgba(0,0,0,.22)}
.footer-links a:hover:after{transform:translateX(120%)}
.footer-bottom{display:flex;align-items:center;gap:12px;flex-wrap:wrap;
  margin-top:12px;padding-top:11px;border-top:1.5px solid rgba(255,255,255,.35);
  font-size:11.5px;color:#ffe3e7}
.footer-bottom b{color:#ffd21f}
.footer-clean{margin-left:auto;display:flex;align-items:center;gap:10px;flex-wrap:wrap}
#btnCleanBad{border:0;background:#ffd21f;color:#5c4300;font-weight:700;
  font-size:12px;border-radius:999px;padding:7px 14px;cursor:pointer;
  transition:transform .2s,box-shadow .2s}
#btnCleanBad:hover{transform:translateY(-2px);
  box-shadow:0 8px 16px rgba(0,0,0,.25)}
@media(max-width:640px){.footer-clean{margin-left:0}}

.price-graph{width:100%;height:auto;display:block;margin:10px 0}
.graph-empty{color:var(--muted);font-size:13px;margin:8px 0}
.community-cheapest{display:inline-block;background:linear-gradient(145deg,#14532d,#166534);
  color:#dcfce7;border:1.5px solid #22c55e;border-radius:999px;
  padding:6px 13px;font-weight:700;font-size:13px;margin:8px 0}
.followups{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
.followup-chip{border:1px solid #f5b800;background:transparent;color:#ffd21f;
border-radius:999px;padding:6px 12px;cursor:pointer;font-size:13px}
.followup-chip:hover{background:#f5b800;color:#17171b}
.family-checks{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px;align-items:center}
.family-note{color:var(--muted);font-size:13px;margin-top:10px;line-height:1.5}
.check-chip{border:1px solid var(--red);background:transparent;color:#ffb3b3;
  border-radius:999px;padding:6px 12px;cursor:pointer;font-weight:700}
.check-chip:hover:not(:disabled){background:var(--red);color:#fff}
.check-chip:disabled{opacity:.45;cursor:wait}
.import-chips{display:flex;gap:7px;flex-wrap:wrap;margin:10px 0}
.import-chip{border:1.5px solid var(--line);background:var(--panel2);color:var(--text);
  border-radius:999px;padding:7px 13px;font:650 12.5px inherit;cursor:pointer;transition:.2s}
.import-chip:hover{border-color:var(--yellow);color:var(--yellow);transform:translateY(-2px)}
.cc-graph{background:#fffdf4;border:2px solid #f0d98a;border-radius:16px;
  padding:12px 15px;margin-top:12px}
.cc-graph .graph-empty{color:#6b6b74}
/* ---------- starter completion card (v7, white) ---------- */
#starterComplete{margin-top:16px}
.complete-card{font-family:Inter,"Segoe UI",system-ui,sans-serif;
  background:radial-gradient(600px 240px at 85% -10%,rgba(255,210,31,.40),transparent 60%),
  radial-gradient(500px 220px at -10% 110%,rgba(200,16,46,.12),transparent 60%),#fff;
  color:#1b1b1f;border:2px solid #f0d98a;border-radius:22px;padding:24px;
  box-shadow:0 22px 54px rgba(30,25,10,.16);position:relative;overflow:hidden;
  animation:fadeUp .55s ease both}
.complete-card:before{content:"";position:absolute;inset:0 0 auto 0;height:5px;
  background:linear-gradient(90deg,#c8102e,#ff2a3c 45%,#ffd21f)}
.cc-top{display:flex;gap:20px;align-items:center}
.cc-ring{width:108px;height:108px;flex:0 0 108px;border-radius:50%;
  display:grid;place-items:center;position:relative;background:#fffdf4;
  box-shadow:0 0 0 5px #fff3bf,0 10px 22px rgba(245,184,0,.25)}
.cc-ring svg{position:absolute;inset:0;transform:rotate(-90deg)}
.cc-ring circle{fill:none;stroke-width:9}
.cc-ring .track{stroke:#f3e9c8}
.cc-ring .bar{stroke:url(#ccRingGrad);stroke-linecap:round;
  stroke-dasharray:289;stroke-dashoffset:289;
  transition:stroke-dashoffset 1.4s cubic-bezier(.2,.8,.2,1)}
.cc-ring-in{text-align:center}
.cc-ring b{font-size:24px;color:#17171b;font-variant-numeric:tabular-nums;line-height:1}
.cc-ring span{display:block;font-size:9px;letter-spacing:.16em;
  text-transform:uppercase;color:#9a7600;font-weight:700;margin-top:3px}
.cc-kicker{display:inline-block;font-size:10.5px;letter-spacing:.22em;
  text-transform:uppercase;color:#c8102e;font-weight:800;
  border:1.5px solid #f3c2c8;background:#fff5f6;border-radius:999px;padding:4px 11px}
.cc-title{font-family:Georgia,"Palatino Linotype","Times New Roman",serif;
  font-size:31px;line-height:1.08;margin:9px 0 6px;color:#17171b;font-weight:700}
.cc-title em{color:#c8102e;font-style:normal}
.cc-sub{color:#5c5c66;font-size:13.5px;line-height:1.6;margin:0;max-width:48ch}
.cc-dots{display:flex;gap:5px;margin-top:13px;flex-wrap:wrap}
.cc-dot{width:19px;height:19px;border-radius:50%;
  background:linear-gradient(145deg,#ffe45c,#f5b800);
  border:1.5px solid #d99a00;color:#5c4300;font-size:10px;font-weight:800;
  display:grid;place-items:center;transition:transform .2s;
  box-shadow:0 3px 7px rgba(245,184,0,.35)}
.cc-dot.alt{background:linear-gradient(145deg,#ff5a68,#c8102e);
  border-color:#9c0c24;color:#fff;box-shadow:0 3px 7px rgba(200,16,46,.30)}
.cc-dot.failed{background:#ececf0;border-color:#b9b9c2;color:#c8102e;box-shadow:none}
.cc-dot.pending{background:#f4f4f6;border-color:#d8d8de;color:#9a9aa4;box-shadow:none}
.cc-dot:hover{transform:translateY(-3px) scale(1.12)}
.cc-stats{display:grid;grid-template-columns:repeat(3,1fr);gap:11px;margin-top:18px}
.cc-stat{border-radius:17px;padding:14px 15px;transition:transform .22s;
  position:relative;overflow:hidden}
.cc-stat:before{content:"";position:absolute;inset:0 0 auto 0;height:5px}
.cc-stat:hover{transform:translateY(-3px)}
.cc-stat b{display:block;font-size:25px;font-variant-numeric:tabular-nums;line-height:1.05}
.cc-stat .cc-label{font-size:10.5px;letter-spacing:.1em;
  text-transform:uppercase;font-weight:700}
.cc-stat .cc-ic{display:inline-grid;place-items:center;width:27px;height:27px;
  border-radius:9px;font-size:14px;margin-bottom:8px;color:#fff}
.cc-gold{background:linear-gradient(160deg,#fffbe8,#fff3bf);
  border:2px solid #e8c33a;box-shadow:0 10px 20px rgba(245,184,0,.18)}
.cc-gold:before{background:linear-gradient(90deg,#f5b800,#ffd21f)}
.cc-gold .cc-ic{background:linear-gradient(145deg,#ffd21f,#f5b800);color:#5c4300}
.cc-gold b{color:#8a6d00}.cc-gold .cc-label{color:#9a7600}
.cc-red{background:linear-gradient(160deg,#fff5f6,#ffe3e7);
  border:2px solid #f0a3ad;box-shadow:0 10px 20px rgba(200,16,46,.13)}
.cc-red:before{background:linear-gradient(90deg,#c8102e,#ff5a68)}
.cc-red .cc-ic{background:linear-gradient(145deg,#ff5a68,#c8102e)}
.cc-red b{color:#c8102e}.cc-red .cc-label{color:#b04a56}
.cc-dark{background:linear-gradient(160deg,#26262e,#17171b);
  border:2px solid #3d3d47;box-shadow:0 10px 20px rgba(20,20,25,.25)}
.cc-dark:before{background:linear-gradient(90deg,#ffd21f,#c8102e)}
.cc-dark .cc-ic{background:#ffd21f;color:#171717}
.cc-dark b{color:#ffd21f}.cc-dark .cc-label{color:#c9c9d1}
.cc-skipped{margin-top:12px;background:#fffdf4;border:2px solid #f0d98a;
  border-radius:16px;padding:12px 15px}
.cc-skipped summary{cursor:pointer;color:#9a7600;font-size:13px;font-weight:700}
.cc-skipped ul{margin:11px 0 2px;padding:0;list-style:none;color:#3d3d46;
  font-size:12.5px;line-height:1.65}
.cc-skipped li{padding:6px 0;border-top:1px solid #f0ead8}
.cc-skipped li:first-child{border-top:0}
.cc-badge{display:inline-block;background:#fdecec;color:#c8102e;
  border:1.5px solid #f0a3ad;border-radius:999px;padding:1px 8px;
  font-size:10.5px;font-weight:800;margin-right:7px}
.cc-mascot-row{display:flex;gap:15px;align-items:flex-end;margin-top:16px}
.cc-bubble{flex:1;background:#17171b;color:#f6f6f3;border:2px solid #ffd21f;
  border-radius:17px;padding:13px 15px;font-size:13.5px;line-height:1.6;
  position:relative;box-shadow:0 10px 24px rgba(20,20,25,.22);
  min-height:58px;margin-bottom:48px}
.cc-bubble:after{content:"";position:absolute;right:-8px;bottom:24px;
  border:8px solid transparent;border-left-color:#17171b;border-right:0}
.cc-bubble b{color:#ffd21f;font-family:Georgia,serif}
.cc-eq{display:inline-flex;gap:2.5px;vertical-align:middle;margin-left:8px;
  height:12px;align-items:flex-end}
.cc-eq i{width:3px;background:#ffd21f;border-radius:2px;height:3px}
.complete-card.speaking .cc-eq i{animation:ccEq .5s ease-in-out infinite alternate}
.complete-card.speaking .cc-eq i:nth-child(2){animation-delay:.12s}
.complete-card.speaking .cc-eq i:nth-child(3){animation-delay:.24s}
.complete-card.speaking .cc-eq i:nth-child(4){animation-delay:.06s}
@keyframes ccEq{from{height:3px}to{height:12px}}
.cc-geralt{width:152px;flex:0 0 152px;cursor:pointer;
  filter:drop-shadow(0 14px 16px rgba(30,25,10,.30));
  transition:transform .35s cubic-bezier(.2,.9,.3,1.45);
  animation:ccBob 2.8s ease-in-out infinite;transform-origin:50% 97%}
.cc-geralt:hover{transform:translateY(-6px) rotate(-1.5deg) scale(1.03)}
@keyframes ccBob{0%,100%{margin-bottom:0}50%{margin-bottom:5px}}
.cc-flame{animation:ccFlick .85s ease-in-out infinite alternate;transform-origin:30px 150px}
@keyframes ccFlick{from{transform:scale(.9) rotate(-4deg)}to{transform:scale(1.12) rotate(4deg)}}
.cc-actions{display:flex;gap:9px;margin-top:14px;flex-wrap:wrap}
.cc-btn{border-radius:999px;padding:10px 17px;min-height:44px;
  font:650 13px Inter,"Segoe UI",sans-serif;cursor:pointer;transition:all .2s}
.cc-btn-red{background:linear-gradient(145deg,#ff5a68,#c8102e);color:#fff;
  border:1.5px solid #9c0c24}
.cc-btn-red:hover{transform:translateY(-2px);box-shadow:0 8px 18px rgba(200,16,46,.35)}
.cc-btn-yellow{background:linear-gradient(145deg,#ffe45c,#ffd21f);color:#171717;
  border:1.5px solid #d99a00}
.cc-btn-yellow:hover{transform:translateY(-2px);box-shadow:0 8px 18px rgba(245,184,0,.4)}
.cc-btn-ghost{background:#fff;color:#17171b;border:1.5px solid #ddd6c4}
.cc-btn-ghost:hover{border-color:#c8102e;color:#c8102e}
@media(max-width:560px){.cc-title{font-size:25px}
  .cc-ring{width:90px;height:90px;flex-basis:90px}
  .cc-geralt{width:124px;flex-basis:124px}.cc-stat b{font-size:20px}
  .complete-card{padding:18px}}

@media(prefers-reduced-motion:reduce){
  *,*::before,*::after{animation:none!important;transition:none!important;
    scroll-behavior:auto!important}
}
</style>
</head>
<body>
<header>
  <div class="brand">
    <svg class="logo" viewBox="0 0 64 64" role="img" aria-label="Price Fetcher Agent logo">
      <path d="M10 6h24l24 24-28 28L6 34V10a4 4 0 0 1 4-4z" fill="#ffd21f"/>
      <path d="M10 6h24l24 24-28 28L6 34V10a4 4 0 0 1 4-4z" fill="none" stroke="#d92323" stroke-width="3"/>
      <circle cx="19" cy="19" r="5" fill="#141414"/>
      <polyline points="14,42 24,42 29,32 35,48 40,42 50,42" fill="none"
        stroke="#d92323" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>
    </svg>
    <div>
      <h1>Price Fetcher <span class="accent">Agent</span></h1>
      <p>Pakistan PC market — same component, honest price</p>
    </div>
  </div>
  <div class="header-right">
    <p class="client-line">Don't overpay for your next upgrade —
      <span class="accent">check the market first.</span></p>
    <div class="quick-chips" aria-label="Popular components">
      <button type="button" class="quick-chip" data-part-id="rx-580-8gb">RX 580 8GB</button>
      <button type="button" class="quick-chip" data-part-id="ryzen-5-2600x">Ryzen 5 2600X</button>
      <button type="button" class="quick-chip" data-part-id="rtx-5060-ti-8gb">RTX 5060 Ti 8GB</button>
      <button type="button" class="quick-chip" data-part-id="gtx-1050-ti-4gb">GTX 1050 Ti</button>
    </div>
  </div>
</header>

<main>
  <section class="card" style="--d:0s" aria-label="Choose a part">
    <h2>Components <span class="accent" id="partsCount">(197)</span></h2>
    <label for="search">Search</label>
    <input id="search" type="search" placeholder="e.g. RX 580, Ryzen, monitor 144">
    <label for="category">Category</label>
    <select id="category"><option value="">All categories</option></select>
    <div id="partList"></div>
  </section>

  <div>
    <div class="mode-bar" aria-label="App mode">
      <span class="mode-badge" id="modeBadge"><span class="dot"></span><span id="modeLabel">Free mode — no keys needed</span></span>
      <button type="button" class="unlock-link" id="btnUnlock">Unlock AI brain + Facebook search</button>
    </div>

    <section class="card setup-card" id="setupCard" style="--d:0s;display:none"
      aria-label="Optional unlock setup">
      <h2>Unlock — <span class="accent">optional, Free mode already works</span></h2>
      <p class="lede">No keys are needed: store sweep, Starter Pack,
      fast price answers, paste-import and graphs work in
      <b>Free mode</b>. Unlock adds the agent brain and
      Facebook/community search — either through the
      <b>hosted proxy (no key needed at all)</b> when it is
      configured, or with your own two <b>free</b> keys below.
      Keys are saved only in the local <b>.env</b> file on this
      computer — never uploaded, never shown again.</p>
      <label for="setupProxy">Hosted proxy URL — no keys needed
        (filled automatically when the host ships it)</label>
      <input id="setupProxy" type="url" autocomplete="off"
        placeholder="https://price-fetcher-proxy.example.workers.dev">
      <label for="setupOpenRouter">OpenRouter key — the agent brain
        (<a href="https://openrouter.ai/keys" target="_blank"
        rel="noopener noreferrer">get a free key</a>)</label>
      <input id="setupOpenRouter" type="password" autocomplete="off"
        placeholder="Paste OpenRouter key (or leave empty)">
      <label for="setupExa">Exa key — web + Facebook/community search
        (<a href="https://dashboard.exa.ai/api-keys" target="_blank"
        rel="noopener noreferrer">get a free key</a>)</label>
      <input id="setupExa" type="password" autocomplete="off"
        placeholder="Paste Exa key (or leave empty)">
      <div class="actions">
        <button class="action yellow" id="btnSetupSave">Save</button>
        <button class="action ghost" id="btnSetupSkip">Close — stay in Free mode</button>
      </div>
      <div id="setupMsg" role="status"></div>
    </section>

    <section class="card" style="--d:.05s" aria-label="Starter pack">
      <h2>Starter Pack — <span class="accent">14 basics most people start from</span></h2>
      <p class="lede">One press checks live stores for all 14 — plus
      public community listings when unlocked (hosted proxy or own
      key); in Free mode the community step is skipped with a note.
      A few minutes, progress shown, cancel any time.
      Click a row to open that part's details window.</p>
      <div class="actions">
        <button class="action yellow big" id="btnStarterPack">Check Starter Pack</button>
        <button class="cancel-btn" id="btnStarterCancel" style="display:none">Cancel</button>
      </div>
      <div class="progress-wrap" id="starterProgressWrap">
        <div class="progress-track">
          <div id="starterProgressBar"></div>
        </div>
        <div id="starterProgressText" role="status"></div>
      </div>
      <div class="table-wrap" id="starterTableWrap">
        <table id="starterTable">
          <tr><th>Part</th><th class="num">Lowest store/dealer</th>
          <th class="num">Lowest community</th><th>Verdict</th>
          <th>Status</th></tr>
          <tbody id="starterRows">
            <tr><td colspan="5" class="muted">Loading saved prices…</td></tr>
          </tbody>
        </table>
      </div>
      <div id="starterNote"></div>
      <div id="starterDone" role="status"></div>
      <div id="starterComplete"></div>
    </section>

    <section class="card" style="--d:.1s" aria-label="Selected part">
      <h2 id="partTitle">Select a part</h2>
      <p class="muted" id="partMeta" style="margin:0"></p>
      <div class="actions">
        <button class="action yellow" id="btnAgent">Ask Agent (full market check)</button>
        <button class="action" id="btnSweepLive">Sweep Stores (live — all tech stores)</button>
        <button class="action" id="btnSweepDry">Sweep Snapshot (dry-run)</button>
        <button class="action" id="btnCommunity">Check Community (Facebook/Reddit/OLX/Daraz)</button>
        <button class="action ghost" id="btnRefresh">Refresh Summary</button>
        <button class="action yellow" id="btnViewDetails">View details</button>
      </div>
      <div id="statusLine" role="status"></div>
      <div id="storeDiag" aria-label="Store search diagnostics"></div>
      <div id="communityDiag" aria-label="Community search diagnostics"></div>
      <div id="partSummary" aria-label="Price summary"></div>
    </section>

    <nav class="tabbar" aria-label="More tools">
      <button class="tab-btn" data-tab="ask" aria-selected="false">Ask Agent</button>
      <button class="tab-btn" data-tab="import" aria-selected="false">Import Post</button>
      <button class="tab-btn" data-tab="alert" aria-selected="false">Price Alert</button>
      <button class="tab-btn" data-tab="sources" aria-selected="false">Community Sources</button>
    </nav>

    <section class="card tab-panel" id="panel-ask" aria-label="Ask the agent anything">
      <h2>Ask the <span class="accent">agent</span> anything</h2>
      <label for="goal">Your question or goal</label>
      <textarea id="goal" placeholder="e.g. what the price of the 2600 x amd"></textarea>
      <p class="fast-hint"><b>Fast price lookup ⚡</b> — simple questions
      like “price of 2600x” or “rx 580 8gb price” answer in seconds from
      saved data. Comparisons and recommendations use the agent brain
      (free model via hosted proxy or own key; in Free mode you get
      a deterministic answer instead — never a dead error).</p>
      <div class="actions">
        <button class="action yellow" id="btnGoal">Ask Agent</button>
      </div>
      <div id="agentAnswer"></div>
      <div id="agentMeta" class="muted"></div>
    </section>

    <section class="card tab-panel" id="panel-import" aria-label="Import a community post">
      <h2>Import a <span class="accent">community post</span></h2>
      <p class="lede">Cheaper Facebook Marketplace / group deals live
      here: <b>1)</b> copy the post text in the Facebook app,
      <b>2)</b> paste it below, <b>3)</b> press Import Post.
      Private groups are paste-import only — never scraped.</p>
      <div class="import-chips" aria-label="Quick source">
        <button type="button" class="import-chip" data-source="community-fb" data-label="Facebook Marketplace">Facebook Marketplace</button>
        <button type="button" class="import-chip" data-source="community-fb" data-label="Facebook Group">FB Group</button>
        <button type="button" class="import-chip" data-source="community-fb" data-label="PPG Pakistan PC Gamers Buy &amp; Sell">PPG</button>
        <button type="button" class="import-chip" data-source="community-olx" data-label="OLX">OLX</button>
        <button type="button" class="import-chip" data-source="community-whatsapp" data-label="WhatsApp">WhatsApp</button>
      </div>
      <label for="postText">Post text</label>
      <textarea id="postText" placeholder="WTS RX 580 8GB used Rs 26,500 Lahore"></textarea>
      <div class="row2">
        <div>
          <label for="postSource">Where is it from?</label>
          <select id="postSource">
            <option value="community-fb">Facebook group</option>
            <option value="community-insta">Instagram</option>
            <option value="community-reddit">Reddit</option>
            <option value="community-olx">OLX</option>
            <option value="community-daraz">Daraz</option>
            <option value="community-whatsapp">WhatsApp</option>
            <option value="community-discord">Discord</option>
            <option value="community-forum">Forum</option>
            <option value="community">Other community</option>
          </select>
        </div>
        <div>
          <label for="postGroup">Group name (optional)</label>
          <input id="postGroup" type="text" placeholder="PPG Pakistan PC Gamers Buy &amp; Sell">
        </div>
      </div>
      <div class="actions">
        <button class="action" id="btnImport">Import Post</button>
      </div>
      <div id="importResult"></div>
    </section>

    <section class="card tab-panel" id="panel-alert" aria-label="Price alert">
      <h2>Price <span class="accent">alert</span></h2>
      <p class="lede">For the selected part. Checked on every sweep.</p>
      <div class="row2">
        <div>
          <label for="alertTarget">Target price (Rs)</label>
          <input id="alertTarget" type="number" min="1" placeholder="24000">
        </div>
        <div>
          <label for="alertCondition">Condition</label>
          <select id="alertCondition">
            <option value="">Any condition</option>
            <option value="used">Used</option>
            <option value="new">New</option>
            <option value="tray">Tray</option>
            <option value="refurbished">Refurbished</option>
          </select>
        </div>
      </div>
      <div class="actions">
        <button class="action ghost" id="btnAlert">Set Alert for Selected Part</button>
      </div>
      <div id="alertResult"></div>
    </section>

    <section class="card tab-panel" id="panel-sources" aria-label="Community sources">
      <h2>Community <span class="accent">sources</span></h2>
      <p class="lede" id="sourcesNote"></p>
      <details id="sourcesDetails">
        <summary id="sourcesSummary">Show sources</summary>
        <div id="sources"></div>
      </details>
    </section>
  </div>
</main>

<footer>
  <div class="footer-card footer-red">
    <div class="footer-row">
      <div class="footer-brand">
        <div class="footer-logo-chip">
          <svg class="logo" viewBox="0 0 64 64" role="img" aria-label="Price Fetcher Agent logo">
          <path d="M10 6h24l24 24-28 28L6 34V10a4 4 0 0 1 4-4z" fill="#ffd21f"/>
          <path d="M10 6h24l24 24-28 28L6 34V10a4 4 0 0 1 4-4z" fill="none" stroke="#d92323" stroke-width="3"/>
          <circle cx="19" cy="19" r="5" fill="#141414"/>
          <polyline points="14,42 24,42 29,32 35,48 40,42 50,42" fill="none"
          stroke="#d92323" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>
          </svg>
        </div>
        <div>
          <div class="name">Price Fetcher <span class="accent">Agent</span></div>
          <div class="tag">Same component, honest price</div>
        </div>
      </div>
      <nav class="footer-links" aria-label="Muhammad's profiles and tools">
        <a href="https://www.linkedin.com/in/muhammad-abdullah-khan-deliverability" target="_blank" rel="noopener noreferrer">
          <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="2" y="2" width="20" height="20" rx="4" fill="#0a66c2"/><path d="M7 10v7H4.5v-7H7zM5.7 8.6a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3zM10 17v-7h2.4v1c.4-.6 1.2-1.2 2.5-1.2 2 0 3.1 1.3 3.1 3.9V17h-2.5v-3.1c0-1-.4-1.7-1.3-1.7-.9 0-1.7.7-1.7 1.9V17H10z" fill="#fff"/></svg>
          LinkedIn</a>
        <a href="https://contra.com/muhammad_abdullah_khan_oiadqqse/about" target="_blank" rel="noopener noreferrer">
          <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10" fill="#ffd21f"/><path d="M15.5 8.2A5 5 0 1 0 15.5 15.8" fill="none" stroke="#141414" stroke-width="2.6" stroke-linecap="round"/></svg>
          Contra</a>
        <a href="https://www.fiverr.com/abdullah_inbox/fix-spf-dkim-dmarc-and-set-up-instantly-or-smartlead-deliverability" target="_blank" rel="noopener noreferrer">
          <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10" fill="#1dbf73"/><path d="M9.5 17V11H8V8.8h1.5V7.6c0-1.6.9-2.6 2.7-2.6h1.3v2.2h-1c-.5 0-.7.3-.7.8v.8H14L13.6 11h-1.8v6H9.5z" fill="#fff"/><circle cx="16.6" cy="16.4" r="1.4" fill="#fff"/></svg>
          Fiverr</a>
        <a href="https://github.com/abdullah-delivers" target="_blank" rel="noopener noreferrer">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2a10 10 0 0 0-3.2 19.5c.5.1.7-.2.7-.5v-1.7c-2.8.6-3.4-1.3-3.4-1.3-.4-1.2-1.1-1.5-1.1-1.5-.9-.6.1-.6.1-.6 1 .1 1.5 1 1.5 1 .9 1.6 2.4 1.1 3 .9.1-.7.4-1.1.6-1.4-2.2-.2-4.6-1.1-4.6-4.9 0-1.1.4-2 1-2.7-.1-.2-.4-1.2.1-2.6 0 0 .8-.3 2.7 1a9.4 9.4 0 0 1 5 0c1.9-1.3 2.7-1 2.7-1 .5 1.4.2 2.4.1 2.6.6.7 1 1.6 1 2.7 0 3.8-2.4 4.7-4.6 4.9.4.3.7.9.7 1.9V21c0 .3.2.6.7.5A10 10 0 0 0 12 2z" fill="#f6f6f6"/></svg>
          GitHub</a>
        <a href="https://abdullah-delivers.github.io/email-auth-checker/" target="_blank" rel="noopener noreferrer">Email Auth Checker</a>
        <a href="https://abdullah-delivers.github.io/gov-jobs-pk/" target="_blank" rel="noopener noreferrer">GOVJOBS PK</a>
        <a href="https://abdullah-delivers.github.io/pc-parts-fps-model/" target="_blank" rel="noopener noreferrer">FrameForge PC Builder</a>
        <a href="https://www.youtube.com/@HowItActuallyOperates" target="_blank" rel="noopener noreferrer">How It Actually Operates (YouTube)</a>
        <a href="https://github.com/abdullah-delivers/cold-email-infrastructure-checklist" target="_blank" rel="noopener noreferrer">Cold Email Checklist</a>
      </nav>
    </div>
    <div class="footer-bottom">
      <span>© 2026 <b>Muhammad Abdullah Khan</b> · Local only<span id="keyStatus"></span></span>
      <span class="footer-clean">
        <button type="button" id="btnCleanBad">Clean bad prices</button>
        <span id="cleanBadResult"></span>
      </span>
    </div>
  </div>
</footer>
<div id="detailModal" role="dialog" aria-modal="true"
  aria-labelledby="detailTitle" aria-hidden="true">
  <div class="detail-panel">
    <div class="detail-head">
      <div>
        <h2 id="detailTitle">Component details</h2>
        <p class="muted" id="detailMeta"></p>
      </div>
      <button type="button" class="detail-close" id="btnCloseDetails"
        aria-label="Close details window">✕</button>
    </div>
    <div class="detail-body" id="detailBody">
      <h3 class="section">Price graph</h3>
      <div id="detailGraph"></div>
      <div id="detailDistribution"></div>
      <h3 class="section">Verdict by bucket</h3>
      <div id="verdicts"></div>
      <h3 class="section">Price history chart</h3>
      <iframe id="chart" title="Price history chart"></iframe>
      <h3 class="section">History</h3>
      <div id="history"></div>
    </div>
  </div>
</div>
<div id="toasts" aria-live="polite"></div>

<script>
"use strict";
const $ = id => document.getElementById(id);
let allParts = [];
let selected = null;
let busy = false;
let starterParts = [];
let starterGraphSvg = "";
let starterStatus = {};
let starterPrev = {};
let starterFlash = new Set();
let packRunning = false;
let appStatus = {};
let packCancel = false;
let lastFamilyGoal = "";
let lastFamilyVariants = [];

function esc(value) {
  return String(value == null ? "" : value)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}
function cleanSeller(store, source) {
  const labels = {"community-fb": "Facebook post",
    "community-insta": "Instagram post",
    "community-reddit": "Reddit post",
    "community-olx": "OLX listing",
    "community-daraz": "Daraz listing",
    "community-whatsapp": "WhatsApp post",
    "community-discord": "Discord post",
    "community-forum": "Forum post",
    "community": "Community listing"};
  if (labels[source]) return labels[source];
  const name = String(store || "");
  if (name.indexOf("seller #") !== -1) {
    const low = name.toLowerCase();
    if (low.indexOf("olx") !== -1) return "OLX listing";
    if (low.indexOf("daraz") !== -1) return "Daraz listing";
    if (low.indexOf("facebook") !== -1) return "Facebook post";
    if (low.indexOf("reddit") !== -1) return "Reddit post";
    if (low.indexOf("instagram") !== -1) return "Instagram post";
    const head = name.split(" seller #")[0].trim();
    return head ? head + " seller" : "Community listing";
  }
  return name || "unknown seller";
}
function rs(value) {
  if (value == null || isNaN(value)) return "—";
  return "Rs " + Math.round(Number(value)).toLocaleString("en-US");
}
function toast(text, isError) {
  const box = $("toasts");
  const el = document.createElement("div");
  el.className = "toast" + (isError ? " error" : "");
  el.textContent = text;
  box.appendChild(el);
  setTimeout(() => el.remove(), 5200);
}
function setStatus(text, spinning) {
  $("statusLine").innerHTML =
    (spinning ? '<span class="spinner"></span>' : "") + esc(text || "");
}
function setBusy(on, text) {
  busy = on;
  document.querySelectorAll("button.action").forEach(b => { b.disabled = on; });
  setStatus(text || "", on);
}
async function api(path, options) {
  const resp = await fetch(path, options || {});
  let data = {};
  try { data = await resp.json(); } catch (e) { /* keep empty */ }
  if (!resp.ok && !data.error) data.error = "Request failed (" + resp.status + ")";
  return data;
}
function postJson(path, payload) {
  return api(path, {method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(payload)});
}
function resultBox(el, text, isError) {
  el.innerHTML = '<div class="result-box' + (isError ? " error" : "") +
    '">' + esc(text) + "</div>";
}
/* ---------------- tabs: one secondary section at a time ---------------- */
function openTab(name) {
  document.querySelectorAll(".tab-btn").forEach(b => {
    const on = b.dataset.tab === name;
    b.setAttribute("aria-selected", on ? "true" : "false");
  });
  document.querySelectorAll(".tab-panel").forEach(p => {
    p.classList.toggle("open", p.id === "panel-" + name);
  });
}
document.querySelectorAll(".tab-btn").forEach(b => {
  b.addEventListener("click", () => {
    const already = b.getAttribute("aria-selected") === "true";
    openTab(already ? "" : b.dataset.tab);
  });
});

/* ---------------- parts picker ---------------- */
function renderParts() {
  const q = $("search").value.trim().toLowerCase();
  const cat = $("category").value;
  const list = $("partList");
  list.innerHTML = "";
  const shown = allParts.filter(p =>
    (!cat || p.category === cat) &&
    (!q || (p.name + " " + p.id + " " + p.category).toLowerCase().includes(q)));
  if (!shown.length) {
    list.innerHTML = '<p class="muted">No part matches that search.</p>';
    return;
  }
  shown.forEach(p => {
    const btn = document.createElement("button");
    btn.className = "part-btn" + (selected && selected.id === p.id ? " selected" : "");
    btn.innerHTML = '<span class="cat">' + esc(p.category) + "</span>" + esc(p.name);
    btn.addEventListener("click", () => selectPart(p));
    list.appendChild(btn);
  });
}
async function loadParts() {
  const data = await api("/api/parts");
  allParts = data.parts || [];
  const sel = $("category");
  (data.categories || []).forEach(c => {
    const opt = document.createElement("option");
    opt.value = c; opt.textContent = c;
    sel.appendChild(opt);
  });
  renderParts();
}
async function loadStatus() {
  const s = await api("/api/status");
  appStatus = s || {};
  // v15 mode badge: Free mode / Connected (proxy) / Your keys active.
  $("modeLabel").textContent =
    s.mode_label || "Free mode — no keys needed";
  $("btnUnlock").style.display =
    s.mode === "keyless" ? "" : "none";
  // Footer keeps the mode, discreetly (booleans/labels only).
  $("keyStatus").textContent = " · " + (s.mode_label || "Free mode");
  if (s.part_count) $("partsCount").textContent = "(" + s.part_count + ")";
  // Setup card is optional unlock only — never auto-shown/nagging.
}
$("btnUnlock").addEventListener("click", () => {
  const card = $("setupCard");
  const show = card.style.display === "none";
  card.style.display = show ? "" : "none";
  if (show) card.scrollIntoView({behavior: "smooth"});
});
$("btnSetupSkip").addEventListener("click", () => {
  $("setupCard").style.display = "none";
  toast("Free mode it is — sweep, import and fast answers need no keys.");
});
$("btnSetupSave").addEventListener("click", async () => {
  const payload = {
    openrouter_key: $("setupOpenRouter").value.trim(),
    exa_key: $("setupExa").value.trim(),
    proxy_url: $("setupProxy").value.trim()
  };
  if (!payload.openrouter_key && !payload.exa_key && !payload.proxy_url) {
    $("setupMsg").textContent =
      "Paste a proxy URL or at least one key, or close — Free mode works without keys.";
    return;
  }
  $("setupMsg").textContent = "Saving locally…";
  const r = await postJson("/api/setup-keys", payload);
  // Clear key boxes either way; keys are never shown again.
  $("setupOpenRouter").value = "";
  $("setupExa").value = "";
  if (r.error) { $("setupMsg").textContent = r.error; return; }
  $("setupMsg").textContent =
    "Saved ✓ " + (r.mode_label || "Unlocked") +
    " — no restart needed. Run Check Starter Pack!";
  toast("Saved locally. " + (r.mode_label || "Unlocked") + ".");
  await loadStatus();
  setTimeout(() => { $("setupCard").style.display = "none"; }, 2500);
});
document.querySelectorAll(".quick-chip").forEach(chip => {
  chip.addEventListener("click", async () => {
    if (!allParts.length) await loadParts();
    const part = allParts.find(p => p.id === chip.dataset.partId);
    if (part) selectPart(part);
  });
});

/* ---------------- verdict + history + chart ---------------- */
const EMPTY_ICON = '<svg viewBox="0 0 64 64" aria-hidden="true">' +
  '<path d="M10 6h24l24 24-28 28L6 34V10a4 4 0 0 1 4-4z" fill="none" ' +
  'stroke="#ffd21f" stroke-width="3"/><circle cx="19" cy="19" r="5" fill="#d92323"/></svg>';
function offerRow(o, flag, extra) {
  const link = o.url
    ? '<a href="' + esc(o.url) + '" target="_blank" rel="noopener noreferrer">open</a>'
    : "—";
  return '<tr class="' + (flag ? "flagged" : "") + (extra ? " extra-row" : "") + '">' +
    '<td title="' + esc(o.seller_ref || o.store || "") + '">' +
      esc(o.display_store || cleanSeller(o.store, o.source)) +
      (flag ? ' <span class="flag">' + esc(flag) + "</span>" : "") +
      (o.title ? '<span class="offer-title" title="' + esc(o.title) +
        '">' + esc(o.title) + "</span>" : "") + "</td>" +
    '<td class="num">' + esc(rs(o.price_pkr)) + "</td>" +
    "<td>" + esc(o.condition) + "</td>" +
    "<td>" + esc(o.source) + "</td>" +
    "<td>" + (o.in_stock ? "yes" : "no") + "</td>" +
    "<td>" + link + "</td></tr>";
}
function offersTable(v) {
  const offers = (v.offers || []).slice()
    .sort((a, b) => Number(a.price_pkr) - Number(b.price_pkr));
  if (!offers.length) return "";
  const rows = offers.map((o, i) => offerRow(o, "", i >= 5)).join("");
  const toggle = offers.length > 5
    ? '<button type="button" class="toggle-btn toggle-offers" data-n="' +
      offers.length + '">Show all (' + offers.length + ")</button>"
    : "";
  return '<div class="table-wrap"><table class="offers-table"><tr>' +
    '<th>Store / seller</th><th class="num">Price</th><th>Condition</th>' +
    "<th>Source</th><th>In stock</th><th>Link</th></tr>" + rows +
    "</table></div>" + toggle;
}
function flaggedBlock(v) {
  const flagged = (v.rejected_outliers || []).map(o => [o, "REJECTED outlier"])
    .concat((v.out_of_stock_evidence || []).map(o => [o, "out of stock"]));
  if (!flagged.length) return "";
  const rows = flagged.map(pair => offerRow(pair[0], pair[1], false)).join("");
  return "<details><summary>Flagged evidence (" + flagged.length +
    ') — outliers / out of stock</summary><div class="table-wrap"><table>' +
    '<tr><th>Store / seller</th><th class="num">Price</th><th>Condition</th>' +
    "<th>Source</th><th>In stock</th><th>Link</th></tr>" + rows +
    "</table></div></details>";
}
function renderVerdicts(data) {
  $("detailGraph").innerHTML = data.graph_svg || "";
  $("detailDistribution").innerHTML = data.distribution_svg || "";
  const box = $("verdicts");
  const verdicts = data.verdicts || [];
  if (!verdicts.length) {
    box.innerHTML = '<div class="verdict empty">' + EMPTY_ICON +
      "<h3>No price data yet</h3>" +
      '<p class="muted">Nothing recorded, so no verdict is guessed.<br>' +
      "Press <b>Sweep Stores</b>, <b>Check Community</b> or <b>Ask Agent</b>.</p></div>";
    return;
  }
  box.innerHTML = verdicts.map(v => {
    const ok = v.status === "ok";
    const head = "<h3>" + esc(v.condition) + " · " + esc(v.source) +
      '<span class="chip' + (ok ? " ok" : " grey") + '">' +
      esc(ok ? "verdict" : (v.confidence === "low" ? "low confidence" : v.confidence === "single" ? "single offer" : "no price yet")) + "</span></h3>";
    let summary = "";
    if (ok) {
      summary = '<p>Median <span class="big">' + esc(rs(v.median_pkr)) +
        "</span> · " + esc(v.n_stores) + " stores<br>Lowest " +
        '<span class="big">' + esc(rs(v.lowest_pkr)) + "</span> at " +
        esc(v.lowest_store || "") +
        (v.lowest_band ? ' <span class="chip">' + esc(v.lowest_band) + "</span>" : "") +
        "</p>";
    }
    if (!ok) {
      const n = v.n_offers != null ? v.n_offers
        : (v.offers || []).length;
      if (n >= 2) {
        summary = '<p>Range <span class="big">' +
          esc(rs(v.range_low_pkr)) + "–" +
          esc(rs(v.range_high_pkr)) + "</span> · only " + esc(n) +
          " offers — low confidence<br>Lowest " +
          '<span class="big">' + esc(rs(v.lowest_pkr)) +
          "</span> at " + esc(v.lowest_store || "") + "</p>";
      } else if (n === 1) {
        summary = '<p>Single offer <span class="big">' +
          esc(rs(v.lowest_pkr)) + "</span> at " +
          esc(v.lowest_store || "") +
          " — single offer, no verdict yet</p>";
      } else {
        summary = '<p>No saved price in this bucket yet.</p>';
      }
    }
    const warn = v.verify_first
      ? '<p class="warn">Lowest is far below the second-lowest — verify the seller before buying.</p>'
      : "";
    return '<div class="verdict">' + head + summary +
      '<p class="muted">' + esc(v.message || "") + "</p>" + warn +
      offersTable(v) + flaggedBlock(v) + "</div>";
  }).join("");
}
$("verdicts").addEventListener("click", e => {
  const btn = e.target.closest(".toggle-offers");
  if (!btn) return;
  const table = btn.parentElement.querySelector(".offers-table");
  const open = table.classList.toggle("show-all");
  btn.textContent = open ? "Show less" : "Show all (" + btn.dataset.n + ")";
});
function renderHistory(data) {
  const points = (data.points || []).slice().reverse();
  if (!points.length) {
    $("history").innerHTML = '<p class="muted">No checks recorded yet for this part.</p>';
    return;
  }
  const rows = points.map((p, i) =>
    '<tr' + (i >= 10 ? ' class="extra-row"' : "") + "><td>" +
    esc(String(p.checked_at || "").slice(0, 10)) +
    "</td><td>" + esc(p.store) + "</td><td>" + esc(p.condition) +
    "</td><td>" + esc(p.source) + '</td><td class="num">' +
    esc(rs(p.price_pkr)) + "</td></tr>").join("");
  const toggle = points.length > 10
    ? '<button type="button" class="toggle-btn" id="toggleHistory" data-n="' +
      points.length + '">Show all (' + points.length + ")</button>"
    : "";
  $("history").innerHTML =
    '<div class="table-wrap"><table id="historyTable"><tr><th>Date</th>' +
    '<th>Store / seller</th><th>Condition</th><th>Source</th>' +
    '<th class="num">Price</th></tr>' + rows + "</table></div>" + toggle;
  const btn = $("toggleHistory");
  if (btn) btn.addEventListener("click", () => {
    const open = $("historyTable").classList.toggle("show-all");
    btn.textContent = open ? "Show less" : "Show all (" + btn.dataset.n + ")";
  });
}
/* Compact main-page summary; full buckets/chart/history live in
   the details window (modal), never pasted long on the main page. */
let lastFocus = null;
function renderSummary(verdict, history) {
  const box = $("partSummary");
  const verdicts = (verdict && verdict.verdicts) || [];
  const points = (history && history.points) || [];
  const last = points.length
    ? String(points[points.length - 1].checked_at || "").slice(0, 10)
    : "";
  if (!verdicts.length) {
    box.innerHTML = '<p class="muted">No price data yet — nothing ' +
      'recorded, so no verdict is guessed. Press <b>Sweep Stores</b>, ' +
      '<b>Check Community</b> or <b>Ask Agent</b>.</p>';
    return;
  }
  const chips = verdicts.map(v => {
    if (v.status === "ok") {
      return '<span class="summary-chip"><span class="bucket">' +
        esc(v.condition) + " · " + esc(v.source) + '</span><br>Median ' +
        '<span class="price">' + esc(rs(v.median_pkr)) + "</span>" +
        " · Lowest " + '<span class="price">' + esc(rs(v.lowest_pkr)) +
        "</span>" + (v.lowest_band
          ? ' <span class="chip">' + esc(v.lowest_band) + "</span>" : "") +
        "</span>";
    }
    const n = v.n_offers != null ? v.n_offers
      : (v.offers || []).length;
    let detail = "no saved price yet";
    if (n >= 2) detail = "Range " + rs(v.range_low_pkr) + "–" +
      rs(v.range_high_pkr) + " · only " + n +
      " offers — low confidence";
    else if (n === 1) detail = rs(v.lowest_pkr) +
      " · single offer, no verdict yet";
    return '<span class="summary-chip grey"><span class="bucket">' +
      esc(v.condition) + " · " + esc(v.source) + "</span><br>" +
      esc(detail) + "</span>";
  }).join("");
  const cheap = verdict.community_cheapest;
  const cheapChip = cheap
    ? '<span class="community-cheapest">Community cheapest ' +
      esc(rs(cheap.price_pkr)) + " (" + esc(cheap.condition || "") +
      " · " + esc(cheap.store || "community") + ")</span>"
    : "";
  box.innerHTML = cheapChip + (verdict.graph_svg || "") +
    '<div class="summary-chips">' + chips + "</div>" +
    '<p class="summary-meta">' +
    (last ? "Last checked " + esc(last) + " · " : "") +
    "Full buckets, offers, chart and history are in " +
    "<b>View details</b>.</p>";
}
function openDetails() {
  if (!selected) { setStatus("Choose a part first."); return; }
  lastFocus = document.activeElement;
  $("detailTitle").textContent = selected.name;
  $("detailMeta").textContent = selected.category + " · " + selected.id +
    " · usually: " + (selected.expected_conditions || []).join(" / ");
  const modal = $("detailModal");
  modal.classList.add("open");
  modal.setAttribute("aria-hidden", "false");
  document.body.classList.add("modal-open");
  $("detailBody").scrollTop = 0;
  $("btnCloseDetails").focus();
}
function closeDetails() {
  const modal = $("detailModal");
  modal.classList.remove("open");
  modal.setAttribute("aria-hidden", "true");
  document.body.classList.remove("modal-open");
  if (lastFocus && lastFocus.focus) lastFocus.focus();
}
$("btnViewDetails").addEventListener("click", openDetails);
$("btnCloseDetails").addEventListener("click", closeDetails);
$("detailModal").addEventListener("click", e => {
  if (e.target === $("detailModal")) closeDetails();
});
document.addEventListener("keydown", e => {
  if (e.key === "Escape" && $("detailModal").classList.contains("open"))
    closeDetails();
});
async function refreshPart() {
  if (!selected) return;
  const [verdict, history] = await Promise.all([
    api("/api/verdict?part_id=" + encodeURIComponent(selected.id)),
    api("/api/history?part_id=" + encodeURIComponent(selected.id)),
  ]);
  if (verdict.error) { setStatus(verdict.error); return; }
  renderSummary(verdict, history);
  renderVerdicts(verdict);
  renderHistory(history);
  $("chart").src = "/chart?part_id=" + encodeURIComponent(selected.id) +
    "&t=" + Date.now();
  await loadStarter();
}
async function selectPart(part) {
  if (packRunning) return;
  selected = part;
  $("partTitle").textContent = part.name;
  $("partMeta").textContent = part.category + " · " + part.id +
    " · usually: " + (part.expected_conditions || []).join(" / ");
  renderParts();
  renderStarter();
  setStatus("Loading summary…", true);
  await refreshPart();
  setStatus("");
}

/* ---------------- starter pack ---------------- */
function lowestCell(lowest) {
  if (!lowest) return "—";
  return esc(rs(lowest.price_pkr)) +
    ' <span class="cond">(' + esc(lowest.condition || "") + ")</span>";
}
function renderStarter() {
  const body = $("starterRows");
  if (!starterParts.length) {
    body.innerHTML =
      '<tr><td colspan="5" class="muted">Loading saved prices…</td></tr>';
    return;
  }
  body.innerHTML = starterParts.map(p => {
    const st = starterStatus[p.id] ||
      {text: p.has_data ? "Saved data" : "Not checked yet", cls: ""};
    const good = p.verdict_label === "Good deal possible";
    return '<tr class="starter-row' +
      (selected && selected.id === p.id ? " selected" : "") +
      (starterFlash.has(p.id) ? " flash" : "") +
      '" data-part-id="' + esc(p.id) + '">' +
      "<td>" + esc(p.name) + "</td>" +
      '<td class="num">' + lowestCell(p.lowest_store_dealer) + "</td>" +
      '<td class="num">' + lowestCell(p.lowest_community) + "</td>" +
      "<td>" + esc(p.verdict_label) +
        '<span class="chip' + (good ? " ok" : " grey") + '">' +
        esc(p.offer_count || 0) + " offer(s)</span></td>" +
      '<td><span class="starter-status ' + esc(st.cls || "") + '">' +
        esc(st.text) + "</span></td></tr>";
  }).join("");
  starterFlash.clear();
  body.querySelectorAll("tr.starter-row").forEach(row => {
    row.addEventListener("click", async () => {
      if (packRunning) return;
      const part = allParts.find(p => p.id === row.dataset.partId);
      if (part) { await selectPart(part); openDetails(); }
    });
  });
}
async function loadStarter() {
  const data = await api("/api/starter-pack");
  if (data.error) {
    $("starterRows").innerHTML =
      '<tr><td colspan="5" class="warn">' + esc(data.error) + "</td></tr>";
    return;
  }
  starterParts = data.parts || [];
  starterGraphSvg = data.graph_svg || "";
  starterParts.forEach(p => {
    const sig = JSON.stringify([p.lowest_store_dealer, p.lowest_community,
      p.verdict_label, p.offer_count]);
    if (starterPrev[p.id] && starterPrev[p.id] !== sig)
      starterFlash.add(p.id);
    starterPrev[p.id] = sig;
  });
  renderStarter();
}
function setStarterStatus(partId, text, cls) {
  starterStatus[partId] = {text: text, cls: cls || ""};
  renderStarter();
}
function setPackProgress(doneSteps, totalSteps, text) {
  $("starterProgressWrap").style.display = "block";
  const pct = Math.round(100 * doneSteps / totalSteps);
  $("starterProgressBar").style.width = pct + "%";
  $("starterProgressText").textContent = text + "  ·  " + pct + "%";
}
async function runStarterPack() {
  if (busy || packRunning) return;
  if (!starterParts.length) await loadStarter();
  const pack = starterParts.slice();
  if (!pack.length) { setStatus("Starter pack could not load."); return; }
  packRunning = true;
  packCancel = false;
  $("starterDone").textContent = "";
  $("starterNote").innerHTML = "";
  const cancelBtn = $("btnStarterCancel");
  cancelBtn.style.display = "";
  cancelBtn.disabled = false;
  pack.forEach(p => { starterStatus[p.id] = {text: "Waiting", cls: ""}; });
  renderStarter();
  setBusy(true, "Checking the starter pack — progress is in the Starter Pack panel.");
  const totalSteps = pack.length * 2;
  let doneSteps = 0, checked = 0, savedOffers = 0;
  const failures = [];
  const failureDetails = [];
  const partOutcomes = {};
  $("starterComplete").innerHTML = "";
  let communitySkipped = false;
  let communitySkipNote = "";
  try {
    for (let i = 0; i < pack.length; i++) {
      const part = pack[i];
      if (packCancel) {
        for (let j = i; j < pack.length; j++)
          starterStatus[pack[j].id] = {text: "Cancelled", cls: "failed"};
        renderStarter();
        break;
      }
      const rowNotes = [];
      let storeFailed = false, communityFailed = false;
      setStarterStatus(part.id, "Checking stores…", "running");
      setPackProgress(doneSteps, totalSteps,
        "Checking " + (i + 1) + "/" + pack.length + " — " +
        part.name + " (stores…)");
      try {
        const sweep = await postJson("/api/sweep",
          {part_id: part.id, dry_run: false});
        if (sweep.error) {
          storeFailed = true;
          rowNotes.push("stores: " + sweep.error);
          failures.push(part.name + " stores: " + sweep.error);
          failureDetails.push({part: part.name, store: "stores",
            error: sweep.error});
        } else {
          savedOffers += (sweep.offers || []).length;
          (sweep.failures || []).forEach(f => {
            failures.push(part.name + " — " + (f.store || "store") +
              ": " + (f.error || "fetch failed"));
            failureDetails.push({part: part.name,
              store: f.store || "store",
              error: f.error || "fetch failed"});
          });
          if ((sweep.failures || []).length)
            rowNotes.push((sweep.failures || []).length +
              " store page(s) failed");
          if (sweep.message) rowNotes.push(sweep.message);
        }
      } catch (e) {
        storeFailed = true;
        rowNotes.push("stores: " + e.message);
        failures.push(part.name + " stores: " + e.message);
        failureDetails.push({part: part.name, store: "stores",
          error: e.message});
      }
      doneSteps++;
      await loadStarter();
      if (packCancel) {
        setStarterStatus(part.id, "Cancelled after stores", "failed");
        for (let j = i + 1; j < pack.length; j++)
          starterStatus[pack[j].id] = {text: "Cancelled", cls: "failed"};
        renderStarter();
        break;
      }
      if (false) {
        // v19: direct Reddit/Daraz/OLX works keyless — community
        // check always runs; Facebook indexed search still needs
        // proxy/own key and says so in diagnostics.
      } else {
        setStarterStatus(part.id, "Checking community…", "running");
        setPackProgress(doneSteps, totalSteps,
          "Checking " + (i + 1) + "/" + pack.length + " — " +
          part.name + " (community…)");
        try {
          const comm = await postJson("/api/check-community",
            {part_id: part.id});
          if (comm.error && comm.skipped) {
            communitySkipped = true;
            communitySkipNote =
              "Community search skipped: " + comm.error;
            rowNotes.push("community skipped");
          } else if (comm.error) {
            communityFailed = true;
            rowNotes.push("community: " + comm.error);
            failures.push(part.name + " community: " + comm.error);
            failureDetails.push({part: part.name, store: "community",
              error: comm.error});
          } else {
            savedOffers += (comm.saved || []).length;
            const cd = comm.diagnostics || {};
            if (cd.facebook || cd.reddit)
              rowNotes.push("FB " + ((cd.facebook || {}).saved || 0) +
                " saved, Reddit " + ((cd.reddit || {}).saved || 0) +
                " saved");
          }
        } catch (e) {
          communityFailed = true;
          rowNotes.push("community: " + e.message);
          failures.push(part.name + " community: " + e.message);
          failureDetails.push({part: part.name, store: "community",
            error: e.message});
        }
      }
      doneSteps++;
      checked++;
      partOutcomes[part.id] =
        (storeFailed && communityFailed) ? "failed" : "checked";
      await loadStarter();
      setStarterStatus(part.id,
        rowNotes.length ? "Done — " + rowNotes.join("; ") : "Done",
        (storeFailed || communityFailed) ? "failed" : "done");
      setPackProgress(doneSteps, totalSteps,
        "Checked " + checked + "/" + pack.length + " — " + part.name);
    }
  } finally {
    packRunning = false;
    cancelBtn.style.display = "none";
    setBusy(false, "");
  }
  const verb = packCancel ? "Cancelled" : "Starter pack finished";
  $("starterDone").textContent =
    verb + ": " + checked + "/" + pack.length + " parts checked, " +
    savedOffers + " offer(s) saved during this run.";
  renderStarterComplete({checked: checked, total: pack.length,
    savedOffers: savedOffers, failures: failureDetails,
    cancelled: packCancel, parts: pack, outcomes: partOutcomes,
    communitySkipped: communitySkipped,
    communitySkipNote: communitySkipNote});
  setPackProgress(doneSteps, totalSteps,
    verb + " — " + checked + "/" + pack.length + " checked.");
  toast(verb + ": " + checked + "/" + pack.length + " parts checked.",
    !!failures.length);
  await loadStarter();
  await refreshPart();
  renderStarter();
}
$("btnStarterPack").addEventListener("click", runStarterPack);
$("btnStarterCancel").addEventListener("click", () => {
  packCancel = true;
  $("btnStarterCancel").disabled = true;
  $("starterProgressText").textContent =
    "Cancelling after the current step…";
});


/* ---------------- starter completion card + Roblox Geralt (v8) ---------------- */
const GERALT_LINES = [
  "Prices hunted. Some stores hid from me. We ride again tomorrow.",
  "Hmm. Good prices. Fair band. Even a witcher approves.",
  "That store returned four twenty nine. It fears us. We back off, and return.",
  "No price guessed. Ever. That is the code.",
  "Wind is howling. Prices are falling. A good day to buy.",
  "A bargain, or a trap. Check the verdict before you pay.",
];
let geraltNext = 0;
let geraltAudio = null;
let geraltBlink = null;
let geraltTyping = null;
let geraltMouthTimer = null;
function geraltVoiceOn() {
  try { return localStorage.getItem("pf-geralt-voice") !== "off"; }
  catch (e) { return true; }
}
function classifyFailure(error) {
  const text = String(error || "");
  if (/429|rate.?limit/i.test(text)) return "rate";
  if (/match|mandatory token|exact/i.test(text)) return "match";
  if (/verbatim|no price|price found|no .*price/i.test(text)) return "price";
  return "other";
}
function groupedFailures(failures) {
  const groups = {rate: [], match: [], price: [], other: []};
  (failures || []).forEach(f => groups[classifyFailure(f.error)].push(f));
  return groups;
}
const GERALT_SVG = `
<svg class="cc-geralt" id="ccGeralt" viewBox="0 0 180 270" role="img"
  aria-label="Roblox-style blocky Geralt figurine — click to hear him">
  <defs>
    <linearGradient id="ccHair" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffffff"/><stop offset="1" stop-color="#c3c8d4"/></linearGradient>
    <linearGradient id="ccSkin" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#f7d6b2"/><stop offset="1" stop-color="#e0aa76"/></linearGradient>
    <linearGradient id="ccArmor" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#3d3d47"/><stop offset="1" stop-color="#17171b"/></linearGradient>
    <linearGradient id="ccBlade" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#f4f6f8"/><stop offset="1" stop-color="#8f99a5"/></linearGradient>
    <radialGradient id="ccFlame"><stop offset="0" stop-color="#fff3b0"/><stop offset=".45" stop-color="#ffb703"/><stop offset="1" stop-color="#e85d04" stop-opacity="0"/></radialGradient>
  </defs>
  <!-- twin swords on back -->
  <line x1="116" y1="16" x2="150" y2="96" stroke="url(#ccBlade)" stroke-width="7" stroke-linecap="round"/>
  <line x1="102" y1="10" x2="132" y2="86" stroke="#7d8791" stroke-width="7" stroke-linecap="round"/>
  <!-- block legs + boots -->
  <rect class="cc-block-leg" x="64" y="176" width="24" height="48" rx="4" fill="#26262e"/>
  <rect class="cc-block-leg" x="92" y="176" width="24" height="48" rx="4" fill="#2e2e36"/>
  <rect x="60" y="220" width="30" height="14" rx="4" fill="#121216"/>
  <rect x="90" y="220" width="30" height="14" rx="4" fill="#121216"/>
  <rect x="64" y="206" width="24" height="8" fill="#c8102e"/>
  <rect x="92" y="206" width="24" height="8" fill="#c8102e"/>
  <!-- block arms + hands -->
  <rect class="cc-block-arm" x="34" y="108" width="22" height="56" rx="5" fill="url(#ccArmor)" transform="rotate(10 45 136)"/>
  <rect class="cc-block-arm" x="124" y="108" width="22" height="56" rx="5" fill="url(#ccArmor)" transform="rotate(-10 135 136)"/>
  <rect x="28" y="158" width="22" height="20" rx="5" fill="url(#ccSkin)"/>
  <rect x="130" y="158" width="22" height="20" rx="5" fill="url(#ccSkin)"/>
  <!-- sword in right hand, Igni flame in left -->
  <line x1="141" y1="168" x2="154" y2="238" stroke="url(#ccBlade)" stroke-width="7" stroke-linecap="round"/>
  <rect x="128" y="164" width="26" height="7" rx="3.5" fill="#8a6d3b"/>
  <circle class="cc-flame" cx="30" cy="150" r="20" fill="url(#ccFlame)"/>
  <path class="cc-flame" d="M30 130 Q41 147 30 164 Q19 147 30 130Z" fill="#ffb703"/>
  <!-- block torso: studded armor print, cross straps, belt, medallion -->
  <rect class="cc-block-torso" x="56" y="100" width="68" height="80" rx="7" fill="url(#ccArmor)"/>
  <rect x="56" y="100" width="68" height="18" rx="7" fill="#2a2a32"/>
  <circle cx="68" cy="109" r="2.6" fill="#b9c0c9"/>
  <circle cx="90" cy="109" r="2.6" fill="#b9c0c9"/>
  <circle cx="112" cy="109" r="2.6" fill="#b9c0c9"/>
  <path d="M60 122 L120 156" stroke="#5d3d1e" stroke-width="9" stroke-linecap="round"/>
  <path d="M120 122 L60 156" stroke="#4a3320" stroke-width="9" stroke-linecap="round" opacity=".85"/>
  <rect x="56" y="162" width="68" height="12" fill="#c8102e"/>
  <rect x="82" y="163" width="16" height="10" rx="2" fill="#ffd21f"/>
  <circle cx="90" cy="128" r="8" fill="#232329" stroke="#ffd21f" stroke-width="2.6"/>
  <path d="M85 128 L90 122 L95 128 L90 134Z" fill="#ffd21f"/>
  <!-- block head + white block hair + beard -->
  <rect class="cc-block-head" x="58" y="34" width="64" height="62" rx="9" fill="url(#ccSkin)"/>
  <rect x="54" y="24" width="72" height="26" rx="8" fill="url(#ccHair)"/>
  <rect x="54" y="24" width="16" height="78" rx="7" fill="url(#ccHair)"/>
  <rect x="110" y="24" width="16" height="78" rx="7" fill="url(#ccHair)"/>
  <rect x="70" y="44" width="40" height="10" rx="5" fill="url(#ccHair)"/>
  <rect x="70" y="82" width="40" height="14" rx="6" fill="#dde0e7"/>
  <g id="ccEyelids">
    <rect x="72" y="60" width="11" height="12" rx="3" fill="#fff"/>
    <rect x="97" y="60" width="11" height="12" rx="3" fill="#fff"/>
    <circle class="cc-pupil" cx="77.5" cy="66" r="3.2" fill="#d9930d"/>
    <circle class="cc-pupil" cx="102.5" cy="66" r="3.2" fill="#d9930d"/>
    <circle class="cc-pupil" cx="77.5" cy="66" r="1.3" fill="#141414"/>
    <circle class="cc-pupil" cx="102.5" cy="66" r="1.3" fill="#141414"/>
  </g>
  <path id="ccBrowL" d="M70 55 L85 57" stroke="#5c5c66" stroke-width="3.4" stroke-linecap="round"/>
  <path id="ccBrowR" d="M110 55 L95 57" stroke="#5c5c66" stroke-width="3.4" stroke-linecap="round"/>
  <ellipse id="ccMouthOpen" cx="90" cy="80" rx="5" ry="1.8" fill="#6e3b2a" opacity="0"/>
  <path id="ccMouth" d="M81 79 Q90 84 99 79" stroke="#8a5a3b" stroke-width="3.2"
    fill="none" stroke-linecap="round"/>
  <path d="M104 48 L108 72" stroke="#d99a8a" stroke-width="2.6" stroke-linecap="round"/>
  <!-- Roblox studded baseplate -->
  <rect class="cc-baseplate" x="30" y="238" width="120" height="16" rx="7" fill="#2e2e36"/>
  <rect x="30" y="238" width="120" height="7" rx="3.5" fill="#454552"/>
  <circle class="cc-stud" cx="48" cy="241.5" r="3.4" fill="#ffd21f"/>
  <circle class="cc-stud" cx="72" cy="241.5" r="3.4" fill="#c8102e"/>
  <circle class="cc-stud" cx="96" cy="241.5" r="3.4" fill="#ffd21f"/>
  <circle class="cc-stud" cx="120" cy="241.5" r="3.4" fill="#c8102e"/>
  <circle class="cc-stud" cx="138" cy="241.5" r="3.4" fill="#ffd21f"/>
</svg>`;
function geraltSetSpeaking(on) {
  const card = $("ccCard");
  if (card) card.classList.toggle("speaking", !!on);
  clearInterval(geraltMouthTimer);
  const open = $("ccMouthOpen"), mouth = $("ccMouth");
  if (!on) {
    if (open) open.setAttribute("opacity", "0");
    if (mouth) mouth.setAttribute("opacity", "1");
    return;
  }
  geraltMouthTimer = setInterval(() => {
    const o = $("ccMouthOpen"), m = $("ccMouth");
    if (!o || !m) { clearInterval(geraltMouthTimer); return; }
    const isOpen = o.getAttribute("opacity") === "1";
    o.setAttribute("opacity", isOpen ? "0" : "1");
    m.setAttribute("opacity", isOpen ? "1" : "0");
  }, 170);
}
function geraltStopVoice() {
  if (geraltAudio) { geraltAudio.pause(); geraltAudio = null; }
  if (window.speechSynthesis) speechSynthesis.cancel();
  geraltSetSpeaking(false);
}
function geraltSpeakFallback(text) {
  if (!window.speechSynthesis) { geraltSetSpeaking(false); return; }
  speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  u.lang = "en-GB"; u.pitch = 0.62; u.rate = 1.02; u.volume = 1;
  u.onstart = () => geraltSetSpeaking(true);
  u.onend = u.onerror = () => geraltSetSpeaking(false);
  speechSynthesis.speak(u);
}
function geraltSay(text, lineIndex) {
  const bubble = $("ccSpeech");
  if (bubble) {
    clearInterval(geraltTyping);
    let n = 0;
    bubble.innerHTML = "<b>Geralt:</b> ";
    geraltTyping = setInterval(() => {
      n += 3;
      bubble.innerHTML = "<b>Geralt:</b> “" + esc(text.slice(0, n)) +
        (n >= text.length ? "”" : "") +
        '<span class="cc-eq"><i></i><i></i><i></i><i></i></span>';
      if (n >= text.length) clearInterval(geraltTyping);
    }, 16);
  }
  if (!geraltVoiceOn()) return;
  geraltStopVoice();
  // Pre-recorded Meta voice file (smooth, not slow); browser voice
  // is only a fallback if the file cannot play.
  const audio = new Audio("/voice/geralt-" + (lineIndex + 1) + ".mp3");
  geraltAudio = audio;
  audio.addEventListener("play", () => geraltSetSpeaking(true));
  audio.addEventListener("ended", () => geraltSetSpeaking(false));
  audio.addEventListener("error", () => geraltSpeakFallback(text));
  const played = audio.play();
  if (played && played.catch)
    played.catch(() => geraltSpeakFallback(text));
}
const GERALT_EXPRESSIONS = [
  {mouth: "M81 79 Q90 84 99 79", browL: "M70 55 L85 57", browR: "M110 55 L95 57"},
  {mouth: "M80 78 Q90 88 100 78", browL: "M70 53 L85 54", browR: "M110 53 L95 54"},
  {mouth: "M83 82 Q90 79 97 82", browL: "M70 51 L85 56", browR: "M110 51 L95 56"},
  {mouth: "M82 81 L98 81", browL: "M70 57 L85 52", browR: "M110 57 L95 52"},
];
function geraltNextLine() {
  const index = geraltNext % GERALT_LINES.length;
  geraltNext++;
  const expr = GERALT_EXPRESSIONS[index % GERALT_EXPRESSIONS.length];
  const mouth = $("ccMouth"), browL = $("ccBrowL"), browR = $("ccBrowR");
  if (mouth) mouth.setAttribute("d", expr.mouth);
  if (browL) browL.setAttribute("d", expr.browL);
  if (browR) browR.setAttribute("d", expr.browR);
  geraltSay(GERALT_LINES[index], index);
}
function renderStarterComplete(run) {
  const groups = groupedFailures(run.failures);
  const groupMeta = [
    ["rate", "429", "Rate-limited, backed off"],
    ["match", "Match", "Title didn't exact-match"],
    ["price", "Price", "No verbatim price"],
    ["other", "Other", "Other skipped pages"],
  ];
  const skippedItems = groupMeta
    .filter(([key]) => groups[key].length)
    .map(([key, badge, label]) => {
      const where = groups[key]
        .map(f => esc(f.store) + " (" + esc(f.part) + ")").join(" · ");
      return "<li><span class=\"cc-badge\">" + badge + " ×" +
        groups[key].length + "</span>" + label + " — " + where + "</li>";
    }).join("");
  const dots = run.parts.map((part, i) => {
    const outcome = run.outcomes[part.id];
    const cls = outcome === "failed" ? "cc-dot failed"
      : outcome === "checked" ? "cc-dot" + (i % 2 ? " alt" : "")
      : "cc-dot pending";
    const mark = outcome === "failed" ? "✕"
      : outcome === "checked" ? "✓" : "–";
    return '<span class="' + cls + '" title="' + esc(part.name) +
      '">' + mark + "</span>";
  }).join("");
  const title = run.cancelled
    ? "Starter Pack <em>cancelled</em>"
    : "Starter Pack <em>complete</em>";
  $("starterComplete").innerHTML = `
  <div class="complete-card" id="ccCard">
    <div class="cc-top">
      <div class="cc-ring">
        <svg viewBox="0 0 104 104"><defs>
          <linearGradient id="ccRingGrad" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stop-color="#c8102e"/>
            <stop offset=".55" stop-color="#ff7a1a"/>
            <stop offset="1" stop-color="#ffd21f"/>
          </linearGradient></defs>
          <circle class="track" cx="52" cy="52" r="46"/>
          <circle class="bar" id="ccRingBar" cx="52" cy="52" r="46"/></svg>
        <div class="cc-ring-in"><b id="ccScore">0/${run.total}</b>
          <span>checked</span></div>
      </div>
      <div>
        <div class="cc-kicker">Price Fetcher Agent · Run Report</div>
        <div class="cc-title">${title}</div>
        <p class="cc-sub">All ${run.total} basics checked across stores${run.communitySkipped ? "" : " and community"}. Prices saved, verdicts and charts refreshed.</p>
        <div class="cc-dots">${dots}</div>
      </div>
    </div>
    <div class="cc-stats">
      <div class="cc-stat cc-gold"><span class="cc-ic">◆</span>
        <b id="ccOffers">0</b><span class="cc-label">Offers saved</span></div>
      <div class="cc-stat cc-red"><span class="cc-ic">↷</span>
        <b id="ccSkipped">0</b><span class="cc-label">Pages skipped</span></div>
      <div class="cc-stat cc-dark"><span class="cc-ic">✓</span>
        <b>0</b><span class="cc-label">Prices guessed</span></div>
    </div>
    ${run.communitySkipped ? `<p class="cc-note">${esc(run.communitySkipNote || "Community search skipped in Free mode.")}</p>` : ""}
    ${starterGraphSvg ? `<div class="cc-graph">${starterGraphSvg}</div>` : ""}
    ${run.failures.length ? `<details class="cc-skipped">
      <summary>Skipped pages (${run.failures.length}) — grouped, tap to view</summary>
      <ul>${skippedItems}</ul></details>` : ""}
    <div class="cc-mascot-row">
      <div class="cc-bubble" id="ccSpeech"><b>Geralt:</b>
        “${esc(GERALT_LINES[0])}”<span class="cc-eq"><i></i><i></i><i></i><i></i></span></div>
      ${GERALT_SVG}
    </div>
    <div class="cc-actions">
      <button type="button" class="cc-btn cc-btn-red" id="ccHear">🔊 Hear Geralt</button>
      <button type="button" class="cc-btn cc-btn-yellow" id="ccView">View verdicts</button>
      <button type="button" class="cc-btn cc-btn-ghost" id="ccVoiceToggle"></button>
    </div>
  </div>`;
  // Animated ring + count-ups (respect reduced motion via CSS for
  // transitions; counts still land on the true numbers).
  const reduced = window.matchMedia &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const scoreEl = $("ccScore"), offersEl = $("ccOffers"),
        skippedEl = $("ccSkipped"), bar = $("ccRingBar");
  const frac = run.total ? run.checked / run.total : 0;
  if (reduced) {
    scoreEl.textContent = run.checked + "/" + run.total;
    offersEl.textContent = run.savedOffers;
    skippedEl.textContent = run.failures.length;
    bar.style.strokeDashoffset = String(289 * (1 - frac));
  } else {
    let t0 = null;
    const tick = ts => {
      if (!t0) t0 = ts;
      const k = Math.min(1, (ts - t0) / 1300);
      const e = 1 - Math.pow(1 - k, 3);
      scoreEl.textContent = Math.round(run.checked * e) + "/" + run.total;
      offersEl.textContent = Math.round(run.savedOffers * e);
      skippedEl.textContent = Math.round(run.failures.length * e);
      bar.style.strokeDashoffset = String(289 * (1 - frac * e));
      if (k < 1) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }
  // Eyes follow the mouse; blinking; click = next voice line.
  const card = $("ccCard");
  card.addEventListener("mousemove", e => {
    const r = card.getBoundingClientRect();
    const dx = (e.clientX - r.left) / r.width - .5;
    const dy = (e.clientY - r.top) / r.height - .5;
    card.querySelectorAll(".cc-pupil").forEach(p =>
      p.setAttribute("transform",
        "translate(" + (dx * 3.6) + " " + (dy * 2.8) + ")"));
  });
  clearInterval(geraltBlink);
  geraltBlink = setInterval(() => {
    const g = $("ccEyelids");
    if (!g) { clearInterval(geraltBlink); return; }
    g.setAttribute("transform", "translate(0 11.9) scale(1 .82)");
    setTimeout(() => g.removeAttribute("transform"), 130);
  }, 3400);
  $("ccGeralt").addEventListener("click", geraltNextLine);
  $("ccHear").addEventListener("click", geraltNextLine);
  const toggle = $("ccVoiceToggle");
  const paintToggle = () =>
    toggle.textContent = "Voice: " + (geraltVoiceOn() ? "On" : "Off");
  paintToggle();
  toggle.addEventListener("click", () => {
    const on = !geraltVoiceOn();
    try { localStorage.setItem("pf-geralt-voice", on ? "on" : "off"); }
    catch (e) { /* private mode: toggle lasts this session only */ }
    if (!on) geraltStopVoice();
    paintToggle();
  });
  $("ccView").addEventListener("click", () => {
    $("starterTableWrap").scrollIntoView({behavior: "smooth"});
  });
}

/* Import quick-source chips: set source + prepend Source header. */
document.querySelectorAll(".import-chip").forEach(chip => {
  chip.addEventListener("click", () => {
    $("postSource").value = chip.dataset.source;
    $("postGroup").value = chip.dataset.label;
    const box = $("postText");
    const header = "Source: " + chip.dataset.label + "\n";
    if (!box.value.startsWith("Source:")) box.value = header + box.value;
    box.focus();
  });
});

/* ---------------- actions ---------------- */
async function runAction(label, fn) {
  if (busy) return;
  setBusy(true, label);
  try { await fn(); }
  catch (e) { setStatus("Something went wrong: " + e.message); toast(e.message, true); }
  finally { setBusy(false, $("statusLine").textContent); }
}
function needPart() {
  if (!selected) { setStatus("Choose a part first."); return false; }
  return true;
}
function renderAnswer(text) {
  // Escaped markdown-lite: headings, bold, and pipe tables.
  // Everything is HTML-escaped first; only our own tags are added.
  const bold = s => s.replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>");
  const cells = line => line.trim().replace(/^\||\|$/g, "")
    .split("|").map(c => bold(c.trim()));
  const isSep = line => /^\|?[\s:|-]+\|?$/.test(line.trim()) &&
    line.indexOf("-") !== -1;
  const lines = esc(text && text.trim() ? text :
    "The free model returned an empty answer. Try asking as a " +
    "price question, e.g. 'price of RX 6800 XT', or press Check " +
    "Community for the selected part.").split("\n");
  const out = [];
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (line.indexOf("|") !== -1 && i + 1 < lines.length &&
        isSep(lines[i + 1])) {
      const head = cells(line);
      const rows = [];
      i += 2;
      while (i < lines.length && lines[i].indexOf("|") !== -1 &&
             lines[i].trim()) {
        rows.push(cells(lines[i]));
        i++;
      }
      i--;  // outer loop re-advances
      out.push('<div class="table-wrap"><table class="answer-table"><tr>' +
        head.map(h => "<th>" + h + "</th>").join("") + "</tr>" +
        rows.map(r => "<tr>" +
          head.map((_, j) => "<td>" + (r[j] || "") + "</td>").join("") +
          "</tr>").join("") +
        "</table></div>");
    } else if (/^###\s+/.test(line)) {
      out.push("<h4>" + bold(line.replace(/^###\s+/, "")) + "</h4>");
    } else if (/^##\s+/.test(line)) {
      out.push("<h3>" + bold(line.replace(/^##\s+/, "")) + "</h3>");
    } else if (line.trim()) {
      out.push(bold(line) + "<br>");
    }
  }
  return out.join("");
}
function showAgentResult(data) {
  if (data.error) {
    $("agentAnswer").innerHTML = "";
    resultBox($("agentMeta"), data.error, true);
    toast("Agent could not finish — see Ask Agent tab.", true);
    return;
  }
  const html = renderAnswer(data.answer);
  const secs = data.elapsed_ms != null
    ? " · " + (Number(data.elapsed_ms) / 1000).toFixed(1) + "s" : "";
  const chip = data.mode && data.mode.indexOf("fast") === 0
    ? '<span class="mode-chip">Fast answer ⚡' + esc(secs) + "</span>"
    : data.mode === "fallback"
    ? '<span class="mode-chip llm">Fallback answer' +
      esc(secs) + "</span>"
    : '<span class="mode-chip llm">Agent thinking… done' +
      esc(secs) + "</span>";
  const cheap = data.community_cheapest;
  const cheapChip = cheap
    ? '<span class="community-cheapest">Community cheapest ' +
      esc(rs(cheap.price_pkr)) + " (" + esc(cheap.condition || "") +
      ")</span>" : "";
  const followups = (data.followups || []).map((q, i) =>
    '<button type="button" class="followup-chip" data-followup="' +
    i + '">' + esc(q) + "</button>").join("");
  // v19 family table actions: per-row Check + Check all shown.
  const variants = data.variants || [];
  lastFamilyVariants = variants;
  let familyChecks = "";
  if (variants.length) {
    const rowBtns = variants.map(v =>
      '<button type="button" class="check-chip" data-check-part="' +
      esc(v.part_id) + '" title="' + esc(v.name) + '">Check ' +
      esc(v.name) + "</button>").join("");
    familyChecks = '<div class="family-checks">' +
      '<button type="button" class="action yellow" ' +
      'id="btnCheckAllVariants">Check all shown variants (' +
      variants.length + ")</button>" + rowBtns + "</div>" +
      '<p class="family-note">A good-price verdict needs 3+ ' +
      "offers in the same bucket (same condition + source). " +
      "Below that the range of real asking prices is shown — " +
      "2 offers is low confidence, 1 offer is a single asking " +
      "price, and \"no saved price yet\" means nothing is " +
      "saved for that variant. Check fetches fresh store + " +
      "community prices for that variant.</p>";
  }
  $("agentAnswer").innerHTML = chip + cheapChip +
    (data.graph_svg || "") + "<div>" + html + "</div>" +
    familyChecks +
    (followups ? '<div class="followups">' + followups + "</div>" : "");
  $("agentAnswer").querySelectorAll("[data-followup]").forEach(btn => {
    btn.addEventListener("click", () => {
      const q = (data.followups || [])[Number(btn.dataset.followup)];
      if (q) { $("goal").value = q; askAgent({goal: q},
        "Checking saved data…"); }
    });
  });
  $("agentAnswer").querySelectorAll("[data-check-part]")
    .forEach(btn => {
      btn.addEventListener("click", () =>
        checkVariants([btn.dataset.checkPart]));
    });
  const checkAll = $("btnCheckAllVariants");
  if (checkAll) checkAll.addEventListener("click", () =>
    checkVariants(lastFamilyVariants.map(v => v.part_id)));
  const tools = (data.tool_calls || []).map(c => c.name).join(", ");
  $("agentMeta").innerHTML =
    "<details><summary>Run details</summary><p>Steps: " +
    esc(data.steps || 0) +
    (tools ? " · Tools used: " + esc(tools) : "") +
    " · Cost: $" + esc(Number(data.usage_cost || 0).toFixed(4)) +
    "</p></details>";
}
async function checkVariants(partIds) {
  // Sequential, quota-aware: one variant at a time with progress;
  // stop the batch at the first upstream error (proxy/key 401)
  // with diagnostics instead of burning quota on every row.
  if (busy || !partIds.length) return;
  const names = {};
  lastFamilyVariants.forEach(v => { names[v.part_id] = v.name; });
  let done = 0, stopped = "";
  await runAction("Checking variants…", async () => {
    for (const pid of partIds) {
      setStatus("Checking " + (names[pid] || pid) + " (" +
        (done + 1) + "/" + partIds.length +
        ") — stores + community…", true);
      const data = await postJson("/api/check-variant",
        {part_id: pid});
      done += 1;
      if (data.diagnostics) renderCommunityDiag(data);
      if (data.upstream_error) {
        stopped = "Stopped after " + done + "/" +
          partIds.length + ": community search upstream error " +
          "(proxy/key rejected — re-paste current, unswapped " +
          "Cloudflare secrets). Diagnostics below.";
        break;
      }
      if (data.error) {
        stopped = "Stopped after " + done + "/" +
          partIds.length + ": " + data.error;
        break;
      }
    }
    if (lastFamilyGoal) {
      const data = await postJson("/api/agent",
        {goal: lastFamilyGoal});
      showAgentResult(data);
    }
    await refreshPart();
    setStatus(stopped || ("Checked " + done + " variant(s) — " +
      "table refreshed with fresh prices."));
    toast(stopped || "Variant check done.", !!stopped);
  });
}
async function askAgent(payload, label) {
  if (payload && payload.goal) lastFamilyGoal = payload.goal;
  openTab("ask");
  const started = Date.now();
  const tick = () => {
    const secs = (Date.now() - started) / 1000;
    setStatus(label + "  " + secs.toFixed(1) + "s" +
      (secs >= 5
        ? " — simple/family price questions answer fast; complex goals use the free model, capped at ~35s"
        : ""), true);
  };
  tick();
  const timer = setInterval(tick, 100);
  try {
    await runAction(label, async () => {
      const data = await postJson("/api/agent", payload);
      showAgentResult(data);
      const secs = data.elapsed_ms != null
        ? (Number(data.elapsed_ms) / 1000).toFixed(1) : null;
      const fast = data.mode && data.mode.indexOf("fast") === 0;
      setStatus(data.error ? data.error
        : (fast ? "Fast answer" : "Agent finished") +
          (secs ? " in " + secs + "s" : "") + ". Verdict refreshed.");
      if (!data.error)
        toast((fast ? "Fast answer" : "Agent finished") +
          (secs ? " in " + secs + "s" : "") + " — see Ask Agent tab.");
      if (data.part_id && (!selected || selected.id !== data.part_id)) {
        const part = allParts.find(p => p.id === data.part_id);
        if (part) { await selectPart(part); return; }
      }
      await refreshPart();
    });
  } finally {
    clearInterval(timer);
  }
}
$("btnAgent").addEventListener("click", () => {
  if (!needPart()) return;
  askAgent({part_id: selected.id},
    "Free model thinking — checking the market for " + selected.name +
    ", capped at ~35 seconds…");
});
$("btnGoal").addEventListener("click", () => {
  const goal = $("goal").value.trim();
  if (!goal) { setStatus("Type a goal for the agent first."); return; }
  askAgent({goal: goal}, "Checking saved data…");
});
$("btnSweepLive").addEventListener("click", () => {
  if (!needPart()) return;
  runAction("Sweeping all tech stores in parallel (polite per store, 6s cap each)…", async () => {
    const data = await postJson("/api/sweep",
      {part_id: selected.id, dry_run: false, force: true});
    renderStoreDiag(data);
    const ss = data.store_search || {};
    setStatus(data.error || data.message ||
      ("Sweep done: " + (ss.stores_checked || 0) +
       " tech stores checked, " + (ss.offers_saved || 0) +
       " store price(s) saved. Per-store breakdown below."));
    toast(data.error || "Store sweep done.", !!data.error);
    await refreshPart();
  });
});
$("btnSweepDry").addEventListener("click", () => {
  if (!needPart()) return;
  runAction("Loading the saved store snapshot…", async () => {
    const data = await postJson("/api/sweep",
      {part_id: selected.id, dry_run: true});
    setStatus(data.error || data.message ||
      ("Snapshot sweep done: " + (data.checked || 0) +
       " saved store price(s). This is the 24 Dec snapshot, not live."));
    toast(data.error || "Snapshot loaded (24 Dec, not live).", !!data.error);
    await refreshPart();
  });
});

function renderStoreDiag(data) {
  const box = $("storeDiag");
  const ss = data && data.store_search;
  if (!box) return;
  if (!ss) { box.innerHTML = ""; return; }
  const rows = (ss.per_store || []).map(e =>
    "<tr><td>" + esc(e.name) +
    (e.verified_pattern ? "" : ' <span class="flag">unverified pattern</span>') +
    '</td><td class="num">' + (e.checked ? "yes" : "no") +
    '</td><td class="num">' + e.found + '</td><td class="num">' +
    e.saved + '</td><td>' +
    esc(e.blocked ? "blocked" : (e.saved ? "saved" :
      (e.found ? "no exact match" : "no listings parsed"))) +
    "</td><td>" + esc(e.note || "") + "</td></tr>").join("");
  const excluded = (ss.excluded_stores || []).map(e =>
    '<p class="diag-note">' + esc(e.name) + ": " +
    esc(e.reason) + "</p>").join("");
  box.innerHTML = '<div class="community-diag">' +
    "<h3>All tech stores — per store" +
    (ss.cached ? " (cached today)" : "") + "</h3>" +
    '<div class="table-wrap"><table><tr><th>Store</th>' +
    '<th class="num">Checked</th><th class="num">Found</th>' +
    '<th class="num">Saved</th><th>Result</th><th>Note</th></tr>' +
    rows + "</table></div>" + excluded + "</div>";
}
function renderCommunityDiag(data) {
  const box = $("communityDiag");
  const d = data && data.diagnostics;
  if (!box) return;
  if (!d) { box.innerHTML = ""; return; }
  const rows = Object.values(d.per_source || {}).map(r =>
    "<tr><td>" + esc(r.label) + "</td><td class=\"num\">" + r.queries +
    "</td><td class=\"num\">" + r.found + "</td><td class=\"num\">" +
    r.saved + "</td><td class=\"num\">" + r.rejected +
    "</td><td class=\"num\">" + r.errors + "</td></tr>").join("");
  const reasonLabels = {no_price: "no price in snippet",
    mismatch: "didn't match part", whole_pc: "whole-PC listing",
    absurd_price: "absurd price rejected",
    already_saved: "already saved", search_error: "search error"};
  const reasons = Object.entries(d.rejection_reasons || {})
    .map(([k, v]) => esc(reasonLabels[k] || k) + " ×" + v).join(" · ");
  const notes = [d.facebook && d.facebook.note,
                 d.reddit && d.reddit.note].filter(Boolean)
    .map(n => '<p class="diag-note">' + esc(n) + "</p>").join("");
  box.innerHTML = '<div class="community-diag">' +
    "<h3>Community search — per source</h3>" +
    '<div class="table-wrap"><table><tr><th>Source</th>' +
    '<th class="num">Queries</th><th class="num">Found</th>' +
    '<th class="num">Saved</th><th class="num">Rejected</th>' +
    '<th class="num">Errors</th></tr>' + rows + "</table></div>" +
    notes +
    (reasons ? '<p class="diag-reasons">Rejected: ' + reasons +
      "</p>" : "") +
    '<button type="button" class="action ghost" id="btnPastePost">' +
    "Paste a Facebook/Reddit post instead</button></div>";
  const paste = $("btnPastePost");
  if (paste) paste.addEventListener("click", () => {
    openTab("import");
    const el = $("postText");
    if (el) { el.scrollIntoView({behavior: "smooth"}); el.focus(); }
  });
}
$("btnCommunity").addEventListener("click", () => {
  if (!needPart()) return;
  runAction("Searching Facebook / Reddit r/PakGamers / OLX / Daraz listings…",
    async () => {
      const data = await postJson("/api/check-community",
        {part_id: selected.id, force: true});
      renderCommunityDiag(data);
      const d = data.diagnostics || {};
      const fb = d.facebook || {}, rd = d.reddit || {};
      if (data.error) setStatus(data.error);
      else setStatus("Community check done: saved " +
        ((data.saved || []).length) + " price(s) — Facebook " +
        (fb.saved || 0) + "/" + (fb.found || 0) + " found, Reddit " +
        (rd.saved || 0) + "/" + (rd.found || 0) + " found. " +
        "Per-source breakdown below.");
      toast(data.skipped ? "Community search skipped — Free mode. Paste-import still works."
        : (data.error || "Community check done."),
        !!data.error && !data.skipped);
      await refreshPart();
    });
});
$("btnRefresh").addEventListener("click", () => {
  if (!needPart()) return;
  runAction("Refreshing summary…", async () => {
    await refreshPart();
    setStatus("Refreshed.");
  });
});
$("btnImport").addEventListener("click", () => {
  const text = $("postText").value.trim();
  if (!text) { resultBox($("importResult"), "Paste the post text first.", true); return; }
  runAction("Importing post…", async () => {
    const data = await postJson("/api/import-post", {
      text: text,
      source: $("postSource").value,
      group: $("postGroup").value.trim(),
    });
    if (data.error) {
      resultBox($("importResult"),
        "Could not import: " + data.error +
        ((data.candidates && data.candidates.length)
          ? "\nCandidates: " + data.candidates.join(", ") : ""), true);
      toast("Import failed — see Import Post tab.", true);
      return;
    }
    if (data.duplicate) {
      resultBox($("importResult"),
        "Already imported before — duplicate skipped, nothing double-counted.");
      toast("Duplicate post skipped.");
      return;
    }
    const offer = data.offer || {};
    resultBox($("importResult"),
      "Saved: " + data.part_id + " · " + rs(offer.price_pkr) +
      " · " + (offer.condition || "") + " · " + (offer.source || "") +
      (data.city ? " · " + data.city : "") +
      (data.sold ? " · SOLD (evidence only)" : "") +
      (data.stale ? " · stale >30 days (evidence only)" : ""));
    toast("Post imported: " + data.part_id + " " + rs(offer.price_pkr));
    const part = allParts.find(p => p.id === data.part_id);
    if (part) await selectPart(part); else await refreshPart();
  });
});
$("btnAlert").addEventListener("click", () => {
  if (!needPart()) return;
  const target = Number($("alertTarget").value);
  if (!target || target <= 0) {
    resultBox($("alertResult"), "Enter a target price in Rs first.", true);
    return;
  }
  runAction("Saving alert…", async () => {
    const data = await postJson("/api/alert", {
      part_id: selected.id,
      target_pkr: target,
      condition: $("alertCondition").value,
    });
    if (data.error) resultBox($("alertResult"), data.error, true);
    else resultBox($("alertResult"),
      "Alert set: tell me when " + selected.name + " is at or below " +
      rs(data.target_pkr) +
      (data.condition ? " (" + data.condition + ")" : " (any condition)") +
      ". It is checked on every sweep.");
    toast(data.error || "Price alert set.", !!data.error);
  });
});

/* ---------------- sources + boot ---------------- */
async function loadSources() {
  const data = await api("/api/sources");
  $("sourcesNote").textContent = data.note || "";
  const rows = data.sources || [];
  $("sourcesSummary").textContent = "Show sources (" + rows.length + ")";
  $("sources").innerHTML =
    '<div class="table-wrap"><table><tr><th>Community</th><th>Platform</th>' +
    "<th>Access</th><th>How prices come in</th></tr>" +
    rows.map(s => "<tr><td>" + esc(s.name) + "</td><td>" + esc(s.platform) +
      "</td><td>" + esc(s.access_type) + "</td><td>" +
      esc(s.cadence) + " · " + esc(s.source_tag) +
      (s.notes ? "<br><span class=\"muted\">" + esc(s.notes) + "</span>" : "") +
      "</td></tr>").join("") + "</table></div>";
}
$("search").addEventListener("input", renderParts);
$("category").addEventListener("change", renderParts);
$("btnCleanBad").addEventListener("click", async () => {
  if (!confirm("Delete absurd saved prices (over Rs 1,000,000 or " +
      "under Rs 100)? These are data errors like phone numbers saved " +
      "as prices. Real prices are not touched.")) return;
  const data = await postJson("/api/clean-bad-prices", {});
  if (data.error) {
    $("cleanBadResult").textContent = data.error;
    toast(data.error, true);
    return;
  }
  $("cleanBadResult").textContent =
    "Removed " + (data.removed_total || 0) + " bad row(s): " +
    (data.removed_offers || 0) + " offer(s), " +
    (data.removed_history || 0) + " history row(s).";
  toast("Cleaned " + (data.removed_total || 0) + " bad price row(s).");
  await loadStarter();
  await refreshPart();
});

(async function boot() {
  await Promise.all(
    [loadStatus(), loadParts(), loadSources(), loadStarter()]);
  const start = allParts.find(p => p.id === "rx-580-8gb") || allParts[0];
  if (start) await selectPart(start);
})();
</script>
</body>
</html>
"""
