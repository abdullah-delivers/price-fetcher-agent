"""Optional hosted proxy client + Free-mode resolution (v15).

End users should never need to create/paste API keys. Three modes,
in priority order per service (search / chat independently):

1. **Own keys** — the user's own EXA_API_KEY / OPENROUTER_API_KEY in
   local .env. Direct calls, their own quota.
2. **Hosted proxy** — Muhammad hosts proxy/worker.js once on
   Cloudflare (free); his keys live only as Worker secrets,
   server-side, never in this app or repo. The app only knows the
   public workers.dev URL (env PRICE_PROXY_URL or the shipped
   proxy_url.txt, empty until he deploys). Per-IP daily caps in the
   Worker protect his free quota.
3. **Keyless / Free mode** — fully usable: store sweep, Starter Pack
   (stores), fast price/profile answers, verdicts/graphs/charts,
   paste-import, alerts, history. Community search + agent brain
   degrade honestly (skipped / deterministic fallback), never a
   dead error, never invented results.

If the proxy is configured but unreachable, callers fall back to
keyless behaviour with an honest note.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from .config import load_env, optional_key, project_root

PROXY_TIMEOUT = 12
_HEALTH_CACHE: dict = {"url": "", "ok": False, "at": 0.0}
_HEALTH_TTL = 60.0
# v19 circuit breaker: upstream 401/502 once -> skip proxy search
# for 10 min instead of retrying (and waiting) for every part.
_BREAKER = {"until": 0.0, "reason": ""}


def proxy_breaker_open() -> str:
    """Reason string while breaker open, else ''."""
    if time.monotonic() < _BREAKER["until"]:
        return _BREAKER["reason"]
    return ""


def _trip_breaker(reason: str) -> None:
    _BREAKER.update(until=time.monotonic() + 600, reason=reason)


class ProxyError(RuntimeError):
    """Proxy unreachable / rejected — caller falls back to keyless."""


def _clean_url(raw: str) -> str:
    url = (raw or "").strip().rstrip("/")
    if not url:
        return ""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return ""
    return url


def proxy_url(root: Path | None = None) -> str:
    """Configured proxy base URL, or "" (keyless).

    Env PRICE_PROXY_URL wins (explicit empty value disables the
    shipped proxy — used by tests / opt-out); else first
    non-comment line of the shipped proxy_url.txt in the project
    root (live hosted proxy since v16, see proxy/README.md).
    """
    load_env()
    import os
    if "PRICE_PROXY_URL" in os.environ:
        return _clean_url(os.environ.get("PRICE_PROXY_URL", ""))
    from_env = _clean_url(optional_key("PRICE_PROXY_URL"))
    if from_env:
        return from_env
    path = (root or project_root()) / "proxy_url.txt"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    for line in lines:
        line = line.strip()
        if line and not line.startswith("#"):
            return _clean_url(line)
    return ""


def proxy_configured() -> bool:
    return bool(proxy_url())


def save_proxy_url(url: str) -> str:
    """Save a proxy URL from the setup card to proxy_url.txt.

    The URL is public (workers.dev), not a secret. Validates shape;
    https required except localhost (local dev/testing).
    """
    cleaned = _clean_url(url)
    if not cleaned:
        raise ValueError(
            "That does not look like a proxy URL — paste the full "
            "https://…workers.dev address, or leave the box empty.")
    host = urlparse(cleaned).hostname or ""
    if urlparse(cleaned).scheme != "https" and host not in (
            "127.0.0.1", "localhost"):
        raise ValueError("Proxy URL must start with https://")
    path = project_root() / "proxy_url.txt"
    path.write_text(
        "# Hosted proxy URL (public, not a secret). See proxy/README.md\n"
        + cleaned + "\n", encoding="utf-8")
    import os
    os.environ["PRICE_PROXY_URL"] = cleaned
    _HEALTH_CACHE.update(url="", ok=False, at=0.0)
    return cleaned


def search_via() -> str:
    """'own-key' | 'proxy' | 'keyless' for Exa search."""
    if optional_key("EXA_API_KEY"):
        return "own-key"
    if proxy_configured():
        return "proxy"
    return "keyless"


def chat_via() -> str:
    """'own-key' | 'proxy' | 'keyless' for the agent brain."""
    if optional_key("OPENROUTER_API_KEY"):
        return "own-key"
    if proxy_configured():
        return "proxy"
    return "keyless"


def search_available() -> bool:
    return search_via() != "keyless"


def chat_available() -> bool:
    return chat_via() != "keyless"


def mode_info(check_health: bool = True) -> dict:
    """UI mode badge data. Booleans/labels only — no key values."""
    search, chat = search_via(), chat_via()
    configured = proxy_configured()
    reachable = proxy_health() if (configured and check_health) else False
    own_any = bool(optional_key("EXA_API_KEY")
                   or optional_key("OPENROUTER_API_KEY"))
    if search == "own-key" and chat == "own-key":
        mode, label = "own-keys", "Your keys active"
    elif configured and reachable and not own_any:
        mode = "proxy"
        label = "Connected — AI + Facebook search on, no keys needed"
    elif configured and reachable:
        mode = "proxy"
        label = "Connected — AI + Facebook search on, no keys needed"
    elif configured and not reachable and not own_any:
        mode = "keyless"
        label = ("Free mode — no keys needed "
                 "(hosted proxy unavailable right now)")
    elif own_any:
        mode, label = "own-keys", "Your keys active"
    else:
        mode, label = "keyless", "Free mode — no keys needed"
    return {
        "mode": mode,
        "mode_label": label,
        "search_via": search,
        "chat_via": chat,
        "proxy_configured": configured,
        "proxy_reachable": reachable,
        "openrouter_key_set": bool(optional_key("OPENROUTER_API_KEY")),
        "exa_key_set": bool(optional_key("EXA_API_KEY")),
    }


def proxy_health(timeout: float = 3.0) -> bool:
    """GET /health, cached 60s so /api/status stays snappy."""
    url = proxy_url()
    if not url:
        return False
    now = time.monotonic()
    if _HEALTH_CACHE["url"] == url and \
            now - _HEALTH_CACHE["at"] < _HEALTH_TTL:
        return bool(_HEALTH_CACHE["ok"])
    ok = False
    try:
        request = urllib.request.Request(
            url + "/health",
            headers={"Accept": "application/json",
                     # Cloudflare 403s the default Python-urllib UA
                     # (error 1010) — identify the app honestly.
                     "User-Agent": "PriceFetcherAgent/0.20"})
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            data = json.loads(resp.read(8192).decode("utf-8", "replace"))
            ok = resp.status == 200 and bool(data.get("ok"))
    except Exception:
        ok = False
    _HEALTH_CACHE.update(url=url, ok=ok, at=now)
    return ok


def _post(path: str, payload: dict, timeout: float = PROXY_TIMEOUT) -> dict:
    url = proxy_url()
    if not url:
        raise ProxyError("no hosted proxy configured")
    request = urllib.request.Request(
        url + path, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json",
                 "Accept": "application/json",
                 "User-Agent": "PriceFetcherAgent/0.20"},
        method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            data = json.loads(
                resp.read(2_000_000).decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        # Generic worker errors only; never echo upstream bodies.
        if exc.code in (401, 502, 503):
            _trip_breaker(
                f"hosted proxy upstream unavailable (HTTP "
                f"{exc.code}) — skipping proxy search for 10 "
                "minutes instead of retrying every part")
        if exc.code == 429:
            raise ProxyError(
                "hosted proxy daily limit reached — try again "
                "tomorrow, or use your own free keys") from exc
        raise ProxyError(
            f"hosted proxy unavailable (HTTP {exc.code})") from exc
    except Exception as exc:
        raise ProxyError("hosted proxy unreachable") from exc
    if not isinstance(data, dict):
        raise ProxyError("hosted proxy returned an unreadable response")
    if data.get("error"):
        raise ProxyError(str(data["error"])[:200])
    return data


def search_via_proxy(query: str, domains: list[str] | None,
                     max_results: int) -> dict:
    """POST /search -> Exa-shaped {results:[...]} (worker normalises)."""
    return _post("/search", {
        "query": query,
        "domains": list(domains or []),
        "max_results": max(1, min(int(max_results), 10)),
    })


def chat_via_proxy(payload: dict, timeout: float = 20) -> dict:
    """POST /chat -> OpenRouter-shaped chat completion dict."""
    return _post("/chat", payload, timeout=timeout)
