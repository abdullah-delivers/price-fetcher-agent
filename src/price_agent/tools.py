"""Agent tools: the hands of the price agent.

The LLM (agent.py) proposes tool calls; this module validates every
argument in plain Python and decides everything that matters:

- fetch_page only opens allowlisted store domains (seed registry +
  known retailers + domains returned by search_web in this session),
  respects robots.txt, delays per domain, stops on 403/429.
- extract_offer / import_community_post produce an *evidence* record;
  save_history only accepts an evidence_id created in this session,
  so the model cannot save a price it invented.
- compare_prices verdicts are deterministic (pricing.py), per
  condition + source bucket, never mixed.
- search_web uses the user's own EXA_API_KEY, else the optional
  hosted proxy (proxy.py, keys server-side), else Free mode: a clear
  skipped result, never fake results (v15 keyless-first).
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.error
import urllib.request
import urllib.robotparser
from dataclasses import asdict
from html import unescape
from pathlib import Path
from urllib.parse import urlparse

from .catalog import CATALOG, CATEGORY_ORDER, get_part
from .community import (
    content_hash, is_stale, load_community_sources, parse_post_block,
    parse_posted_date, public_queries, source_tag_for,
)
from .chart import generate_chart
from .config import optional_key
from .discovery import RETAILER_DOMAINS
from .extract import extract_price
from .match import match_against_catalog, match_title
from .proxy import ProxyError, proxy_configured, search_via, search_via_proxy
from .pricing import (
    CONDITIONS, MAX_PLAUSIBLE_PKR, MIN_PLAUSIBLE_PKR, SOURCES, Offer,
    plausible_price, source_bucket, verdict,
)
from .registry import load_seed, seed_domains, seed_for
from .store import PriceStore

USER_AGENT = "PriceFetcherAgent/0.1 (personal price checker; polite, low volume)"
MAX_PAGE_BYTES = 2_000_000
FETCH_TIMEOUT = 15

_CITIES = (
    "Lahore", "Karachi", "Islamabad", "Rawalpindi", "Faisalabad",
    "Multan", "Peshawar", "Quetta", "Hyderabad", "Gujranwala",
    "Sialkot", "Bahawalpur", "Rahim Yar Khan", "Sargodha", "Abbottabad",
)
# Candidate price mentions. The regex only finds candidates; every
# candidate is strictly validated by _parse_price_token below, because
# snippets also contain phone numbers, ad ids and concatenated digits
# that must never become a price (Rs 1,116,201,158 bug, 24 Dec 2026).
# Lookarounds reject a number glued to another digit/comma group.
_PRICE_RE = re.compile(
    r"(?<![0-9,])(?:rs\.?|pkr|price[:\s]*)\s*"
    r"([0-9][0-9,]*[0-9]|[0-9])\s*(k(?![a-z]))?(?![0-9])(?!,[0-9])"
    r"|(?<![0-9,])([0-9][0-9,]*[0-9]|[0-9])\s*(k(?![a-z]))?\s*"
    r"(?:rs\.?|pkr|/-)(?![0-9])",
    re.IGNORECASE,
)


def _parse_price_token(token: str, k_suffix: str | None) -> float | None:
    """Strict price-token validation; None = not a plausible price.

    Plain: 3-7 digits. Comma-grouped: 1-3 digits then 3-digit groups,
    total digits <= 7 (so 1,116,201,158 is rejected, 26,500 is fine).
    "k" suffix only when the number itself is <= 999 (26k, 999k).
    Final price must sit in the plausibility window.
    """
    if k_suffix:
        if "," in token or not token.isdigit() or len(token) > 3:
            return None
        value = int(token)
        if value > 999:
            return None
        price = float(value * 1000)
    elif "," in token:
        if not re.fullmatch(r"[0-9]{1,3}(,[0-9]{3})+", token):
            return None
        digits = token.replace(",", "")
        if len(digits) > 7:
            return None
        price = float(digits)
    else:
        if not token.isdigit() or not 3 <= len(token) <= 7:
            return None
        price = float(token)
    return price if plausible_price(price) else None


def find_price(text: str) -> tuple[float | None, bool]:
    """First valid verbatim price in text.

    Returns (price, saw_absurd): saw_absurd is True when a price-like
    candidate existed but was rejected as implausible (8+ digits,
    phone-like, bad comma grouping, outside Rs 100–1,000,000), so
    callers can say exactly why nothing was saved.
    """
    saw_absurd = False
    for match in _PRICE_RE.finditer(text):
        token = match.group(1) or match.group(3)
        k_suffix = match.group(2) or match.group(4)
        price = _parse_price_token(token, k_suffix)
        if price is not None:
            return price, saw_absurd
        saw_absurd = True
    return None, saw_absurd


_ABSURD_PRICE_REASON = (
    f"absurd/implausible price rejected (outside "
    f"Rs {MIN_PLAUSIBLE_PKR:,}–{MAX_PLAUSIBLE_PKR:,}; likely a phone "
    "number or ad id, not a price)")
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_OG_TITLE_RE = re.compile(
    r'<meta[^>]+property=["\']og:title["\'][^>]*content=["\']([^"\']+)["\']',
    re.IGNORECASE,
)


def _err(message: str) -> dict:
    return {"error": message}


_WHOLE_PC_RE = re.compile(
    r"\b(complete|full|whole|gaming) pc\b|\bpc build\b|"
    r"\bdesktop computer\b|\bsystem unit\b|"
    r"\b(complete|full) system\b|\bgaming desktop\b|\bprebuilt\b",
    re.IGNORECASE,
)
_PART_ONLY_RE = re.compile(
    r"\b(card|gpu|part|cpu|processor|motherboard) only\b|"
    r"\bonly (card|gpu|cpu|processor|motherboard)\b",
    re.IGNORECASE,
)


def whole_pc_reason(text: str) -> str | None:
    """Reason a listing is a whole PC/system, not the component.

    Shared by paste-import and the public community sweep: a system
    listing that merely mentions the part (e.g. a Rs 6,700 dealer
    system next to a Rs 28,000 card) must never enter a component
    bucket. A part priced alone ("card only") is fine.
    """
    if _WHOLE_PC_RE.search(text) and not _PART_ONLY_RE.search(text):
        return ("whole-PC/system listing, not a component offer — "
                "excluded unless the part is priced alone")
    return None


def _offer_dict(offer: Offer) -> dict:
    return asdict(offer)


class AgentTools:
    """Tool implementations bound to one store + session state."""

    def __init__(
        self,
        store: PriceStore,
        seed_path: str | Path | None = None,
        fetch_delay: float = 2.0,
        opener=None,  # injectable for tests: callable(url, headers) -> (status, text)
        sleep=time.sleep,
        clock=time.monotonic,
    ) -> None:
        self.store = store
        self.seed_path = seed_path
        self.fetch_delay = fetch_delay
        self._opener = opener
        self._sleep = sleep
        self._clock = clock
        self.allowlist: set[str] = set(RETAILER_DOMAINS) | seed_domains(seed_path)
        self._evidence: dict[str, dict] = {}
        self._last_fetch: dict[str, float] = {}
        self._blocked_domains: set[str] = set()
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}

    # ---------------------------------------------------------- helpers
    def _register_evidence(self, record: dict) -> str:
        blob = json.dumps(record, sort_keys=True, default=str)
        evidence_id = hashlib.sha256(blob.encode()).hexdigest()[:16]
        self._evidence[evidence_id] = record
        return evidence_id

    @staticmethod
    def _domain(url: str) -> str:
        return urlparse(url).netloc.lower().removeprefix("www.")

    def _http_get(self, url: str) -> tuple[int, str]:
        if self._opener is not None:
            return self._opener(url, {"User-Agent": USER_AGENT})
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=FETCH_TIMEOUT) as resp:
                body = resp.read(MAX_PAGE_BYTES + 1)
                charset = resp.headers.get_content_charset() or "utf-8"
                return resp.status, body[:MAX_PAGE_BYTES].decode(charset, "replace")
        except urllib.error.HTTPError as exc:
            return exc.code, ""

    def _robots_allow(self, url: str) -> bool:
        domain = self._domain(url)
        if domain not in self._robots:
            parser = urllib.robotparser.RobotFileParser()
            try:
                status, text = self._http_get(f"https://{domain}/robots.txt")
                if status == 200 and text:
                    parser.parse(text.splitlines())
                else:
                    parser = None  # no robots rules published
            except Exception:
                parser = None
            self._robots[domain] = parser
        parser = self._robots[domain]
        return True if parser is None else parser.can_fetch(USER_AGENT, url)

    # ------------------------------------------------------------- tools
    def list_parts(self, category: str | None = None) -> dict:
        if category is not None and category not in CATEGORY_ORDER:
            return _err(f"unknown category {category!r}; known: {list(CATEGORY_ORDER)}")
        parts = [p for p in CATALOG if category is None or p.category == category]
        return {"count": len(parts), "parts": [
            {"id": p.id, "name": p.name, "category": p.category,
             "expected_conditions": list(p.expected_conditions)}
            for p in parts
        ]}

    def read_watchlist(self) -> dict:
        watched = self.store.watchlist()
        alerted = sorted({row["part_id"] for row in self.store.alerts_for()})
        seeded = sorted({row.part_id for row in load_seed(self.seed_path)})
        return {"watchlist": watched, "alert_parts": alerted,
                "seed_registry_parts": seeded}

    def search_web(self, query: str, domains: list[str] | None = None,
                   max_results: int = 8) -> dict:
        if not isinstance(query, str) or not query.strip():
            return _err("query must be a non-empty string")
        include = domains or sorted(self.allowlist)
        via = search_via()
        if via == "keyless":
            return {"error": "Free mode: search is off (no EXA_API_KEY "
                             "and no hosted proxy) — skipped, no results "
                             "invented. Seed registry URLs can still be "
                             "fetched directly, and paste-import always "
                             "works.",
                    "results": [], "skipped": True, "via": "keyless"}
        if via == "proxy":
            try:
                data = search_via_proxy(query, include, max_results)
            except ProxyError as exc:
                return {"error": f"{exc} — search skipped, no results "
                                 "invented. Paste-import still works.",
                        "results": [], "skipped": True, "via": "proxy"}
        else:
            key = optional_key("EXA_API_KEY")
            payload = json.dumps({
                "query": query,
                "numResults": max(1, min(int(max_results), 10)),
                "includeDomains": include,
                "contents": {"text": {"maxCharacters": 1000}},
            }).encode()
            request = urllib.request.Request(
                "https://api.exa.ai/search", data=payload,
                headers={"Content-Type": "application/json",
                         "x-api-key": key})
            try:
                with urllib.request.urlopen(
                        request, timeout=FETCH_TIMEOUT) as resp:
                    data = json.loads(resp.read(MAX_PAGE_BYTES).decode(
                        "utf-8", "replace"))
            except Exception as exc:  # network/HTTP — never fabricate
                return _err(f"Exa search failed: {exc}")
        results = []
        for item in data.get("results", []):
            url = item.get("url", "")
            if url:
                self.allowlist.add(self._domain(url))
            results.append({"title": item.get("title", ""), "url": url,
                            # Direct Exa: text/publishedDate. Hosted
                            # proxy worker: snippet/published_date.
                            "snippet": (item.get("text")
                                        or item.get("snippet")
                                        or "")[:500],
                            "published_date": item.get("publishedDate")
                            or item.get("published_date", "")})
        return {"results": results, "via": via}

    def fetch_page(self, url: str) -> dict:
        if not isinstance(url, str) or not url.startswith(("http://", "https://")):
            return _err("url must be an http(s) URL string")
        domain = self._domain(url)
        if domain in self._blocked_domains:
            return _err(f"{domain} returned 403/429 earlier this session — stopped")
        if domain not in self.allowlist:
            return _err(f"domain {domain!r} not allowlisted (seed registry / "
                        "retailers / search results only)")
        if not self._robots_allow(url):
            return _err(f"robots.txt disallows fetching {url}")
        last = self._last_fetch.get(domain)
        if last is not None and self.fetch_delay > 0:
            wait = self.fetch_delay - (self._clock() - last)
            if wait > 0:
                self._sleep(wait)
        try:
            status, text = self._http_get(url)
        except Exception as exc:
            return _err(f"fetch failed for {url}: {exc}")
        self._last_fetch[domain] = self._clock()
        if status in (403, 429):
            self._blocked_domains.add(domain)
            return _err(f"{domain} returned {status} — backing off, not retrying")
        if status != 200:
            return _err(f"{url} returned HTTP {status}")
        return {"url": url, "status": status, "html": text[:MAX_PAGE_BYTES]}

    def extract_offer(self, html: str, url: str, part_id: str,
                      store_name: str, condition: str = "new",
                      source: str = "store") -> dict:
        try:
            part = get_part(part_id)
        except KeyError:
            return _err(f"unknown part_id {part_id!r}")
        if condition not in CONDITIONS:
            return _err(f"condition must be one of {CONDITIONS}")
        if source not in SOURCES:
            return _err(f"source must be one of {SOURCES}")
        if not isinstance(html, str) or not html:
            return _err("html must be a non-empty string (fetch_page first)")
        extracted = extract_price(html)
        if extracted is None:
            return _err("no verbatim price found on page (JSON-LD/meta) — "
                        "price not guessed")
        if not plausible_price(extracted.price):
            return _err(_ABSURD_PRICE_REASON)
        if extracted.currency and extracted.currency != "PKR":
            return _err(f"page price currency is {extracted.currency}, not PKR")
        title_match = _OG_TITLE_RE.search(html) or _TITLE_RE.search(html)
        title = unescape(title_match.group(1)).strip() if title_match else part.name
        match = match_title(title, part)
        if not match.matched:
            return _err(f"page title does not exactly match {part_id}: {match.reason}")
        offer = Offer(
            store=store_name, price_pkr=extracted.price, condition=condition,
            title=title, url=url,
            in_stock=True if extracted.in_stock is None else extracted.in_stock,
            source=source,
        )
        record = {"part_id": part_id, "offer": _offer_dict(offer),
                  "extraction": extracted.source, "raw_price": extracted.raw}
        return {"evidence_id": self._register_evidence(record), **record}

    def match_part(self, title: str, part_id: str | None = None) -> dict:
        if not isinstance(title, str) or not title.strip():
            return _err("title must be a non-empty string")
        if part_id is not None:
            try:
                part = get_part(part_id)
            except KeyError:
                return _err(f"unknown part_id {part_id!r}")
            result = match_title(title, part)
            return {"part_id": part_id, "matched": result.matched,
                    "reason": result.reason}
        matches = match_against_catalog(title)
        return {"matches": [{"part_id": m.part_id, "reason": m.reason}
                            for m in matches]}

    def import_community_post(self, text: str, save: bool = True,
                              source: str = "community", group: str = "",
                              url: str = "", seller: str = "",
                              posted_date: str = "", origin: str = "") -> dict:
        """Deterministic extraction from a pasted PPG/FB/Insta/Reddit/
        WhatsApp post. Platform-tagged source (community-fb etc.) —
        all community-* share ONE community bucket per condition.
        Duplicates (same normalised text) are skipped by content hash.
        Sold and >30-day-old posts save as evidence, excluded from
        the current verdict. Prices are verbatim from the post text.
        """
        if not isinstance(text, str) or not text.strip():
            return _err("post text must be a non-empty string")
        if source not in SOURCES or not source.startswith("community"):
            return _err(f"source must be a community tag, one of "
                        f"{[x for x in SOURCES if x.startswith('community')]}")
        meta, body = parse_post_block(text)
        if meta:  # headers inside the pasted text fill any gaps
            if source == "community" and (meta.get("source") or meta.get("platform")):
                source = source_tag_for(meta.get("source") or meta["platform"])
            group = group or meta.get("group", "")
            url = url or meta.get("url", "")
            seller = seller or meta.get("seller", "")
            posted_date = posted_date or meta.get("date", "")
        digest = content_hash(body)
        if save and self.store.seen_post(digest):
            return {"duplicate": True, "hash": digest[:12],
                    "message": "same post already imported — skipped"}
        lower = body.lower()
        whole_pc = whole_pc_reason(body)
        if whole_pc:
            return _err(f"looks like a {whole_pc}")
        price, saw_absurd = find_price(body)
        if price is None:
            return _err(_ABSURD_PRICE_REASON if saw_absurd else
                        "no Rs price found in post text — not guessed")
        matches = match_against_catalog(body)
        if len(matches) != 1:
            return {"error": "post does not match exactly one catalog part",
                    "candidates": [m.part_id for m in matches]}
        part_id = matches[0].part_id
        condition = "used"
        if "tray" in lower:
            condition = "tray"
        elif "refurbished" in lower or "repacked" in lower:
            condition = "refurbished"
        elif re.search(r"\bbrand new\b|\bsealed\b|\bnew\b", lower) and "used" not in lower:
            condition = "new"
        city = next((c for c in _CITIES if c.lower() in lower), "")
        sold = bool(re.search(r"\bsold\b", lower))
        posted = parse_posted_date(posted_date)
        stale = is_stale(posted)
        # Distinct seller label per post (verdict counts sellers, and
        # one seller per store-slot): named seller > group > platform,
        # plus a short hash so two Lahore PPG sellers never collapse.
        label = seller or (f"{group} seller" if group else "community seller")
        store_name = f"{label} #{digest[:6]}" + (f" ({city})" if city else "")
        offer = Offer(
            store=store_name, price_pkr=price, condition=condition,
            title=body.strip().splitlines()[0][:160], url=url,
            in_stock=not sold and not stale, source=source,
        )
        record = {"part_id": part_id, "offer": _offer_dict(offer),
                  "city": city, "sold": sold, "stale": stale,
                  "group": group, "posted_date": posted_date,
                  "extraction": "community-import"}
        evidence_id = self._register_evidence(record)
        result = {"evidence_id": evidence_id, **record}
        if save:
            result["saved"] = self.save_history(evidence_id)
            self.store.record_post(digest, part_id, price, source, origin)
        return result

    def list_community_sources(self) -> dict:
        """Registry of PPG/PC/console communities + legal access route."""
        return {"sources": [{
            "name": row.name, "platform": row.platform, "url": row.url,
            "access_type": row.access_type, "cadence": row.cadence,
            "source_tag": row.source_tag, "notes": row.notes,
        } for row in load_community_sources()],
            "note": "Private FB/Insta/WhatsApp groups are paste-import "
                    "only — never scraped, his accounts never automated."}

    def check_community_posts(self, part_id: str, max_results: int = 5,
                              save: bool = True) -> dict:
        """Public-indexed community sweep for one part.

        Search-API (Exa) site-restricted queries over publicly indexed
        OLX/Daraz/Reddit/public-FB/public-Insta pages ONLY. Private
        groups, Marketplace and WhatsApp cannot be read this way and
        are never scraped — they flow in via inbox paste-import.
        Snippet prices must appear verbatim and exact-match the part
        before saving; asking vs sold and >30-day staleness flagged.
        Keyless (no EXA_API_KEY, no proxy): clear skipped result +
        exact queries. Via hosted proxy when configured (v15).
        """
        try:
            part = get_part(part_id)
        except KeyError:
            return _err(f"unknown part_id {part_id!r}")
        queries = public_queries(part)
        if not optional_key("EXA_API_KEY") and not proxy_configured():
            return {
                "error": "Free mode: public community search is off "
                         "(no EXA_API_KEY and no hosted proxy) — "
                         "skipped, no results invented. Store prices "
                         "and paste-import still work.",
                "skipped": True, "via": "keyless",
                "part_id": part_id, "queries_would_run": queries,
                "automatic_when_unlocked": "publicly indexed OLX/Daraz/"
                "Reddit/public FB/public Insta snippets (own free key "
                "or hosted proxy — no key needed with the proxy)",
                "paste_import_always": "PPG + private FB/Insta/WhatsApp "
                "groups via paste-import into data/inbox/ (import-inbox)",
            }
        saved, rejected, seen_urls = [], [], set()
        search_errors = []
        existing_urls = {o.url for o in self.store.offers_for(part_id) if o.url}
        for spec in queries:
            found = self.search_web(spec["query"], domains=[spec["domain"]],
                                    max_results=max_results)
            if "error" in found:
                search_errors.append(found["error"])
                rejected.append({"query": spec["query"],
                                 "error": found["error"]})
                continue
            for item in found.get("results", []):
                url = item.get("url", "")
                text = f"{item.get('title', '')} {item.get('snippet', '')}".strip()
                if not url or url in seen_urls:
                    continue
                seen_urls.add(url)
                if url in existing_urls:
                    rejected.append({"url": url, "reason": "already saved"})
                    continue
                whole_pc = whole_pc_reason(text)
                if whole_pc:
                    rejected.append({"url": url, "reason": whole_pc})
                    continue
                price, saw_absurd = find_price(text)
                if price is None:
                    rejected.append({"url": url, "reason":
                                     _ABSURD_PRICE_REASON if saw_absurd
                                     else "no verbatim Rs price in snippet"})
                    continue
                match = match_title(text, part)
                if not match.matched:
                    rejected.append({"url": url,
                                     "reason": f"no exact match: {match.reason}"})
                    continue
                lower = text.lower()
                condition = ("new" if re.search(
                    r"\bbrand new\b|\bsealed\b", lower)
                    and "used" not in lower else "used")
                sold = bool(re.search(r"\bsold\b", lower))
                posted = parse_posted_date(item.get("published_date", ""))
                stale = is_stale(posted)
                digest = content_hash(url + text)
                offer = Offer(
                    store=f"{spec['domain']} seller #{digest[:6]}",
                    price_pkr=price, condition=condition,
                    title=(item.get("title") or text)[:160], url=url,
                    in_stock=not sold and not stale,
                    source=spec["source_tag"])
                record = {"part_id": part_id, "offer": _offer_dict(offer),
                          "sold": sold, "stale": stale,
                          "posted_date": item.get("published_date", ""),
                          "extraction": "public-indexed-snippet"}
                evidence_id = self._register_evidence(record)
                entry = {"evidence_id": evidence_id, **record}
                if save:
                    entry["saved"] = self.save_history(evidence_id)
                    self.store.record_post(
                        digest, part_id, price, spec["source_tag"], url)
                saved.append(entry)
        result = {"part_id": part_id, "queries_run": queries,
                  "saved": saved, "rejected": rejected,
                  "via": search_via(),
                  "note": "snippet asking prices, verbatim-validated; "
                          "private groups are paste-import only"}
        if search_errors and len(search_errors) == len(queries) \
                and not saved:
            # e.g. hosted proxy down: honest skip, not a failure wall.
            result["error"] = search_errors[0]
            result["skipped"] = True
        return result

    def save_history(self, evidence_id: str) -> dict:
        record = self._evidence.get(evidence_id)
        if record is None:
            return _err("unknown evidence_id — only offers extracted/imported "
                        "in this session can be saved (no invented prices)")
        offer = Offer(**record["offer"])
        if not plausible_price(offer.price_pkr):
            return _err(_ABSURD_PRICE_REASON)
        self.store.upsert_part(get_part(record["part_id"]))
        offer_id = self.store.add_offer(
            record["part_id"], offer, source=offer.source)
        return {"saved_offer_id": offer_id, "part_id": record["part_id"],
                "price_pkr": offer.price_pkr, "source": offer.source}

    def get_history(self, part_id: str, limit: int = 50) -> dict:
        try:
            get_part(part_id)
        except KeyError:
            return _err(f"unknown part_id {part_id!r}")
        rows = self.store.history_for(part_id)[-max(1, int(limit)):]
        return {"part_id": part_id, "points": [
            {"store": r["store"], "price_pkr": r["price_pkr"],
             "condition": r["condition"], "source": r["source"],
             "checked_at": r["checked_at"]} for r in rows]}

    def compare_prices(self, part_id: str,
                       offers: list[Offer] | None = None) -> dict:
        try:
            get_part(part_id)
        except KeyError:
            return _err(f"unknown part_id {part_id!r}")
        pool = offers if offers is not None else self.store.latest_offers(part_id)
        buckets = sorted({(o.condition, source_bucket(o.source)) for o in pool})
        verdicts = []
        for condition, source in buckets:
            result = verdict(part_id, pool, condition, source)
            self.store.upsert_part(get_part(part_id))
            self.store.save_verdict(result)
            verdicts.append({
                "condition": condition, "source": source,
                "status": result.status, "n_stores": result.n_stores,
                "median_pkr": result.median_pkr,
                "lowest_pkr": result.lowest_pkr,
                "lowest_store": result.lowest_store,
                "lowest_band": result.lowest_band,
                "verify_first": result.verify_first,
                "message": result.message,
                "offers": [_offer_dict(o) for o in result.kept],
                "rejected_outliers": [_offer_dict(o)
                                      for o in result.rejected_outliers],
                "out_of_stock_evidence": [
                    _offer_dict(o) for o in pool
                    if o.condition == condition
                    and source_bucket(o.source) == source
                    and not o.in_stock],
            })
        return {"part_id": part_id, "verdicts": verdicts,
                "note": "buckets never mixed; verdict computed by Python"}

    def make_chart(self, part_id: str, out: str | None = None) -> dict:
        try:
            get_part(part_id)
        except KeyError:
            return _err(f"unknown part_id {part_id!r}")
        path = generate_chart(
            self.store, part_id, out or f"data/chart-{part_id}.html")
        return {"chart_path": str(path)}

    def price_alert(self, part_id: str, target_pkr: float,
                    condition: str = "") -> dict:
        try:
            get_part(part_id)
        except KeyError:
            return _err(f"unknown part_id {part_id!r}")
        if condition and condition not in CONDITIONS:
            return _err(f"condition must be one of {CONDITIONS} or empty")
        try:
            alert_id = self.store.add_alert(part_id, float(target_pkr), condition)
        except (TypeError, ValueError) as exc:
            return _err(str(exc))
        self.store.watch(part_id)
        return {"alert_id": alert_id, "part_id": part_id,
                "target_pkr": float(target_pkr), "condition": condition}

    def check_alerts(self, part_id: str, offers: list[Offer]) -> list[dict]:
        triggered = []
        for row in self.store.alerts_for(part_id):
            pool = [o for o in offers if o.in_stock
                    and (not row["condition"] or o.condition == row["condition"])]
            if pool and min(o.price_pkr for o in pool) <= row["target_pkr"]:
                best = min(pool, key=lambda o: o.price_pkr)
                self.store.mark_alert_triggered(row["id"])
                triggered.append({
                    "alert_id": row["id"], "part_id": part_id,
                    "target_pkr": row["target_pkr"],
                    "lowest_pkr": best.price_pkr, "store": best.store,
                    "condition": best.condition, "source": best.source})
        return triggered

    # ------------------------------------------------------------ sweep
    def sweep(self, part_id: str, limit: int = 5, dry_run: bool = False,
              make_chart: bool = True) -> dict:
        """Deterministic pipeline over seed registry URLs (no LLM)."""
        try:
            part = get_part(part_id)
        except KeyError:
            return _err(f"unknown part_id {part_id!r}")
        rows = seed_for(part_id, self.seed_path)[:max(1, int(limit))]
        if not rows:
            return {"part_id": part_id, "status": "no_seed_urls",
                    "message": "No seed registry URLs for this part yet — "
                               "discovery (Exa key) or community import needed.",
                    "verdicts": []}
        offers: list[Offer] = []
        failures: list[dict] = []
        self.store.upsert_part(part)
        for row in rows:
            if dry_run:
                offer = row.to_offer()
                self.store.add_offer(part_id, offer,
                                     checked_at=row.date_checked,
                                     source=offer.source)
                offers.append(offer)
                continue
            fetched = self.fetch_page(row.url)
            if "error" in fetched:
                failures.append({"store": row.store, "url": row.url,
                                 "error": fetched["error"]})
                continue
            extracted = self.extract_offer(
                fetched["html"], row.url, part_id, row.store,
                condition=row.condition, source=row.source)
            if "error" in extracted:
                failures.append({"store": row.store, "url": row.url,
                                 "error": extracted["error"]})
                continue
            offer = Offer(**extracted["offer"])
            # Registry stock wording governs when page states nothing.
            if not row.in_stock and offer.in_stock:
                offer = Offer(**{**asdict(offer), "in_stock": False})
            self.store.add_offer(part_id, offer, source=offer.source)
            offers.append(offer)
        comparison = self.compare_prices(part_id, offers)
        result = {
            "part_id": part_id,
            "mode": "dry-run registry snapshot 2026-12-24 (not live)"
                    if dry_run else "live fetch",
            "checked": len(rows), "offers": [_offer_dict(o) for o in offers],
            "failures": failures, "verdicts": comparison["verdicts"],
            "alerts_triggered": self.check_alerts(part_id, offers),
        }
        if make_chart:
            result["chart"] = self.make_chart(part_id)
        return result

    # --------------------------------------------------------- dispatch
    def dispatch(self, name: str, arguments: dict) -> dict:
        """Validate + run one LLM-proposed tool call. Never raises."""
        fn = _TOOL_FUNCTIONS.get(name)
        if fn is None:
            return _err(f"unknown tool {name!r}")
        if not isinstance(arguments, dict):
            return _err("tool arguments must be a JSON object")
        allowed = _TOOL_ARGUMENTS[name]
        unknown = set(arguments) - allowed
        if unknown:
            return _err(f"unknown argument(s) for {name}: {sorted(unknown)}")
        try:
            result = fn(self, **arguments)
        except TypeError as exc:
            return _err(f"bad arguments for {name}: {exc}")
        except Exception as exc:  # tool errors go back to the model
            return _err(f"{name} failed: {exc}")
        # Never send full HTML back to the model (tokens + injection).
        if name == "fetch_page" and "html" in result:
            html = result.pop("html")
            self._evidence[f"page:{result['url']}"] = {"html": html}
            result["html_chars"] = len(html)
            result["note"] = "html held by Python; call extract_offer with url"
        if name == "extract_offer" and "html" not in arguments:
            pass
        return result

    def extract_offer_from_url(self, url: str, part_id: str, store_name: str,
                               condition: str = "new",
                               source: str = "store") -> dict:
        page = self._evidence.get(f"page:{url}")
        if page is None:
            fetched = self.fetch_page(url)
            if "error" in fetched:
                return fetched
            html = fetched["html"]
        else:
            html = page["html"]
        return self.extract_offer(html, url, part_id, store_name,
                                  condition, source)


_TOOL_FUNCTIONS = {
    "list_parts": AgentTools.list_parts,
    "read_watchlist": AgentTools.read_watchlist,
    "search_web": AgentTools.search_web,
    "fetch_page": AgentTools.fetch_page,
    "extract_offer": AgentTools.extract_offer_from_url,
    "match_part": AgentTools.match_part,
    "import_community_post": AgentTools.import_community_post,
    "check_community_posts": AgentTools.check_community_posts,
    "list_community_sources": AgentTools.list_community_sources,
    "save_history": AgentTools.save_history,
    "get_history": AgentTools.get_history,
    "compare_prices": AgentTools.compare_prices,
    "make_chart": AgentTools.make_chart,
    "price_alert": AgentTools.price_alert,
}
_TOOL_ARGUMENTS = {
    "list_parts": {"category"},
    "read_watchlist": set(),
    "search_web": {"query", "domains", "max_results"},
    "fetch_page": {"url"},
    "extract_offer": {"url", "part_id", "store_name", "condition", "source"},
    "match_part": {"title", "part_id"},
    "import_community_post": {"text", "save", "source", "group", "url",
                              "seller", "posted_date"},
    "check_community_posts": {"part_id", "max_results", "save"},
    "list_community_sources": set(),
    "save_history": {"evidence_id"},
    "get_history": {"part_id", "limit"},
    "compare_prices": {"part_id"},
    "make_chart": {"part_id", "out"},
    "price_alert": {"part_id", "target_pkr", "condition"},
}


def _schema(name: str, description: str, properties: dict,
            required: list[str]) -> dict:
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties,
                       "required": required, "additionalProperties": False}}}


TOOL_SCHEMAS: list[dict] = [
    _schema("list_parts", "List catalog parts, optionally by category.",
            {"category": {"type": "string", "enum": list(CATEGORY_ORDER)}}, []),
    _schema("read_watchlist", "Watched parts, alert parts, seed-registry parts.",
            {}, []),
    _schema("search_web", "Search Pakistan retailer pages (own Exa key or hosted proxy; skipped in Free mode).",
            {"query": {"type": "string"},
             "domains": {"type": "array", "items": {"type": "string"}},
             "max_results": {"type": "integer"}}, ["query"]),
    _schema("fetch_page", "Fetch an allowlisted store page (robots respected).",
            {"url": {"type": "string"}}, ["url"]),
    _schema("extract_offer",
            "Extract verbatim price from a fetched page and exact-match it. "
            "Returns evidence_id; nothing is saved yet.",
            {"url": {"type": "string"}, "part_id": {"type": "string"},
             "store_name": {"type": "string"},
             "condition": {"type": "string", "enum": list(CONDITIONS)},
             "source": {"type": "string", "enum": list(SOURCES)}},
            ["url", "part_id", "store_name"]),
    _schema("match_part", "Exact-match a listing title to catalog part(s).",
            {"title": {"type": "string"}, "part_id": {"type": "string"}},
            ["title"]),
    _schema("import_community_post",
            "Extract part/price/city/condition from a pasted community "
            "post (PPG/FB/Insta/Reddit/WhatsApp). Platform-tagged source; "
            "all community-* share one bucket per condition.",
            {"text": {"type": "string"}, "save": {"type": "boolean"},
             "source": {"type": "string", "enum": [
                 x for x in SOURCES if x.startswith("community")]},
             "group": {"type": "string"}, "url": {"type": "string"},
             "seller": {"type": "string"},
             "posted_date": {"type": "string"}}, ["text"]),
    _schema("check_community_posts",
            "Public-indexed community sweep (OLX/Daraz/Reddit/public FB/"
            "public Insta snippets via Exa). Private groups cannot be "
            "read; they are paste-import via the inbox.",
            {"part_id": {"type": "string"},
             "max_results": {"type": "integer"},
             "save": {"type": "boolean"}}, ["part_id"]),
    _schema("list_community_sources",
            "PPG/PC/console community registry with legal access route "
            "per source (public-indexed vs paste-import vs api-if-admin).",
            {}, []),
    _schema("save_history",
            "Save an extracted/imported offer by evidence_id. Invented "
            "prices cannot be saved.",
            {"evidence_id": {"type": "string"}}, ["evidence_id"]),
    _schema("get_history", "Price history points for a part.",
            {"part_id": {"type": "string"}, "limit": {"type": "integer"}},
            ["part_id"]),
    _schema("compare_prices",
            "Deterministic verdict per condition+source bucket from latest "
            "saved offers. Python decides; present its numbers unchanged.",
            {"part_id": {"type": "string"}}, ["part_id"]),
    _schema("make_chart", "Generate price-history chart HTML for a part.",
            {"part_id": {"type": "string"}, "out": {"type": "string"}},
            ["part_id"]),
    _schema("price_alert", "Store a target-price alert for a part.",
            {"part_id": {"type": "string"}, "target_pkr": {"type": "number"},
             "condition": {"type": "string", "enum": list(CONDITIONS)}},
            ["part_id", "target_pkr"]),
]
