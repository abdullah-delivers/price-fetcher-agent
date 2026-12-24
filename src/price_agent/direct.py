"""Direct public fetchers that run on the USER's machine (v19).

Muhammad (25 Dec 2026): tons of FB/Reddit posts exist and Daraz /
other sites have catalog prices, but the agent only showed OLX.
Exa/proxy indexing is thin for these sources, so the app now also
fetches public pages directly from the user's own connection:

- Reddit: public search JSON for r/PakGamers + r/pakistan WTS
  queries. No login, no account automation. Reddit often blocks
  datacenter IPs (403 in our test) — a home connection may differ;
  either way the diagnostics say plainly what happened.
- Daraz / OLX: public catalog/search pages, listing title+price
  parsed verbatim from page JSON/HTML where present. Daraz search
  is JS-rendered (no prices in raw HTML in our test) and OLX
  returned 401 from a datacenter IP — both degrade honestly.
- Tech stores: each registered store's public search page
  (registry.STORE_SEARCH), WooCommerce/Shopify/JSON-LD listing
  parsing, exact-match before saving.

Polite by construction: honest UA, one request per source/store
per check, per-domain delay, size/time caps, stop a domain on
403/429, results cached per part per day in the DB (tools.py).
No bulk scraping, no login walls bypassed, Facebook Marketplace
stays Exa/proxy + paste-import (login-walled).
"""

from __future__ import annotations

import html as html_lib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = ("PriceFetcherAgent/0.20 (personal price checker; "
              "polite, low volume)")
MAX_BYTES = 2_500_000
FETCH_TIMEOUT = 6  # v19: never hang on one store
DOMAIN_DELAY_S = 1.0

_last_fetch: dict[str, float] = {}


def polite_fetch(url: str, accept: str = "text/html",
                 opener=None, delay_s: float = DOMAIN_DELAY_S):
    """One polite GET. Returns (status, text, error).

    status 0 = network failure. Never raises. `opener` is
    injectable for tests: opener(url, headers) -> (status, text).
    """
    domain = urllib.parse.urlparse(url).netloc.lower()
    if opener is None and delay_s:
        wait = delay_s - (time.monotonic()
                          - _last_fetch.get(domain, 0.0))
        if wait > 0:
            time.sleep(min(wait, delay_s))
    headers = {"User-Agent": USER_AGENT, "Accept": accept}
    try:
        if opener is not None:
            status, text = opener(url, headers)
            return int(status), text or "", ""
        request = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(request,
                                    timeout=FETCH_TIMEOUT) as resp:
            body = resp.read(MAX_BYTES + 1)
            status = resp.status
        _last_fetch[domain] = time.monotonic()
        if len(body) > MAX_BYTES:
            return status, "", "page too large — skipped"
        return status, body.decode("utf-8", "replace"), ""
    except urllib.error.HTTPError as exc:
        _last_fetch[domain] = time.monotonic()
        return exc.code, "", f"HTTP {exc.code}"
    except Exception as exc:  # DNS/timeout/TLS — honest, never crash
        return 0, "", f"network error: {exc}"


def blocked_note(label: str, status: int) -> str:
    if status in (401, 403):
        return (f"{label} blocked this connection (HTTP {status} — "
                "login/bot wall). On your home connection it may "
                "work; paste-import always works.")
    if status == 429:
        return f"{label} rate-limited us (HTTP 429) — backed off."
    if status == 404:
        return (f"{label} search URL returned 404 — pattern "
                "unverified for this store, marked in diagnostics.")
    return f"{label} fetch failed (HTTP {status or 'network'})."


# ---------------------------------------------------------------- Reddit
REDDIT_SUBS = ("PakGamers", "pakistan")


def reddit_search_urls(alias: str) -> list[str]:
    query = urllib.parse.quote(f'"{alias}" OR {alias} WTS')
    return [
        f"https://www.reddit.com/r/{sub}/search.json"
        f"?q={query}&restrict_sr=1&sort=new&limit=25"
        for sub in REDDIT_SUBS
    ]


def parse_reddit_json(text: str) -> list[dict]:
    """Listing dicts from Reddit search JSON (pure, fixture-tested)."""
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return []
    children = ((data.get("data") or {}).get("children") or [])
    listings = []
    for child in children:
        post = child.get("data") or {}
        title = str(post.get("title") or "").strip()
        if not title:
            continue
        permalink = str(post.get("permalink") or "")
        url = ("https://www.reddit.com" + permalink
               if permalink.startswith("/") else permalink)
        created = post.get("created_utc")
        published = ""
        if isinstance(created, (int, float)) and created > 0:
            from datetime import datetime, timezone
            published = datetime.fromtimestamp(
                created, timezone.utc).date().isoformat()
        listings.append({
            "title": title,
            "text": f"{title} {post.get('selftext') or ''}".strip(),
            "url": url,
            "published_date": published,
            "subreddit": post.get("subreddit") or "",
        })
    return listings


# ------------------------------------------------------- Daraz / OLX HTML
_PRICE_TEXT_RE = re.compile(
    r"(?:Rs\.?|PKR)\s*([\d,]{3,})", re.IGNORECASE)


def _strip_tags(fragment: str) -> str:
    text = re.sub(r"<[^>]+>", " ", fragment)
    return re.sub(r"\s+", " ", html_lib.unescape(text)).strip()


def _json_blobs(text: str):
    """Yield parsed JSON objects embedded in a page (scripts/data)."""
    for match in re.finditer(
            r"<script[^>]*>(.*?)</script>", text,
            re.IGNORECASE | re.DOTALL):
        blob = match.group(1).strip()
        for candidate in (blob,):
            try:
                yield json.loads(candidate)
                continue
            except ValueError:
                pass
            # window.__DATA__ = {...}; style assignments
            eq = candidate.find("=")
            if eq != -1:
                tail = candidate[eq + 1:].strip().rstrip(";")
                try:
                    yield json.loads(tail)
                except ValueError:
                    pass


def _walk_items(node, out, depth=0):
    """Collect dicts that look like listings (name/title + price)."""
    if depth > 8 or len(out) > 200:
        return
    if isinstance(node, dict):
        title = node.get("name") or node.get("title")
        price = None
        for key in ("price", "priceShow", "salePrice", "amount",
                    "price_pkr"):
            value = node.get(key)
            if isinstance(value, (int, float)) and value > 0:
                price = float(value)
                break
            if isinstance(value, str):
                found = _PRICE_TEXT_RE.search(value) or \
                    re.search(r"^([\d,]{3,})$", value.strip())
                if found:
                    price = float(found.group(1).replace(",", ""))
                    break
        offers = node.get("offers")
        if price is None and isinstance(offers, dict):
            value = offers.get("price")
            if isinstance(value, (int, float, str)):
                try:
                    price = float(str(value).replace(",", ""))
                except ValueError:
                    price = None
        if isinstance(title, str) and title.strip() and price:
            url = node.get("url") or node.get("itemUrl") or \
                node.get("productUrl") or node.get("link") or ""
            out.append({"title": title.strip(), "price_pkr": price,
                        "url": str(url)})
        for value in node.values():
            _walk_items(value, out, depth + 1)
    elif isinstance(node, list):
        for value in node:
            _walk_items(value, out, depth + 1)


def parse_catalog_html(text: str, base_url: str = "") -> list[dict]:
    """Listing title+price from Daraz/OLX/store search HTML.

    Three verbatim routes, in order: embedded JSON (JSON-LD
    ItemList/Product, Daraz/OLX page data), WooCommerce product
    cards, Shopify product cards. Prices are copied from the page,
    never computed. Returns [{title, price_pkr, url}].
    """
    listings: list[dict] = []
    seen: set[tuple[str, float]] = set()

    def add(title, price, url):
        title = _strip_tags(str(title or ""))
        try:
            price = float(price)
        except (TypeError, ValueError):
            return
        if not title or price <= 0:
            return
        key = (title.lower(), price)
        if key in seen:
            return
        seen.add(key)
        listings.append({
            "title": title, "price_pkr": price,
            "url": urllib.parse.urljoin(base_url, str(url or "")),
        })

    for blob in _json_blobs(text or ""):
        found: list[dict] = []
        _walk_items(blob, found)
        for item in found:
            add(item["title"], item["price_pkr"], item["url"])

    # WooCommerce cards: <li class="product ..."> title link + price
    for card in re.finditer(
            r'<li[^>]+class="[^"]*\bproduct\b[^"]*"[^>]*>(.*?)</li>',
            text or "", re.IGNORECASE | re.DOTALL):
        body = card.group(1)
        link = re.search(
            r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', body,
            re.IGNORECASE | re.DOTALL)
        price_match = re.search(
            r'woocommerce-Price-amount[^>]*>(.*?)</span>\s*</span>',
            body, re.IGNORECASE | re.DOTALL) or \
            re.search(r'woocommerce-Price-amount[^>]*>(.*?)</bdi>',
                      body, re.IGNORECASE | re.DOTALL)
        if not link or not price_match:
            continue
        price_text = _strip_tags(price_match.group(1))
        digits = re.search(r"([\d,]{3,})", price_text)
        title = _strip_tags(link.group(2))
        if digits and title:
            add(title, digits.group(1).replace(",", ""),
                html_lib.unescape(link.group(1)))

    # Shopify cards: product link + Rs price nearby in the card.
    for card in re.finditer(
            r'<a[^>]+href="(/products/[^"]+)"[^>]*>(.*?)</a>'
            r'(?:(?!</a>).){0,600}?(?:Rs\.?|PKR)\s*([\d,]{3,})',
            text or "", re.IGNORECASE | re.DOTALL):
        title = _strip_tags(card.group(2))
        if title:
            add(title, card.group(3).replace(",", ""), card.group(1))

    return listings


def daraz_search_url(alias: str) -> str:
    return ("https://www.daraz.pk/catalog/?q="
            + urllib.parse.quote_plus(alias))


def olx_search_url(alias: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", alias.lower()).strip("-")
    return f"https://www.olx.com.pk/items/q-{slug}"
