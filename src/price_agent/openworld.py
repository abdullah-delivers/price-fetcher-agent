"""Open-world price check (v20): random component questions.

Muhammad: "he will ask RANDOM component questions — agent should
think cognitively and simply check the internet, not only catalog
parts." A price question for something outside the 197-part
catalog must never dead-end as "unknown part". Deterministic
pipeline gathers evidence first:

1. Extract the component phrase from the question (strip
   price/please/tell-me filler, keep brand/model words).
2. Check the internet: all tech-store search pages + direct
   Reddit/OLX/Daraz public pages + indexed community search
   (own Exa key / hosted proxy when available; honest skip in
   Free mode). Parallel, bounded, polite, cached per day.
3. Parse verbatim prices with the seller-language parser
   (25k = thousand, lakh only when written), filter by phrase
   relevance, reject whole-PC / WTB / faulty / absurd.
4. Answer with listings table, lowest/median/range, graph data,
   labelled "not in catalog — live internet results, variant
   not verified". Saved as a custom part so a repeat question
   is fast and history builds.

The LLM brain only explains gathered listings; it never invents
a price or a listing.
"""

from __future__ import annotations

import re
import statistics
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

from .direct import (
    blocked_note, daraz_search_url, olx_search_url, parse_catalog_html,
    parse_reddit_json, polite_fetch, reddit_search_urls,
)
from .match import compact
from .pricing import Offer, clean_seller_label, plausible_price
from .registry import STORE_SEARCH

_FILLER_RE = re.compile(
    r"\b(please|kindly|tell me|let me know|what is|whats|what's|"
    r"how much is|how much|price of|price for|prices of|the price|"
    r"price|prices|cost of|cost|rate of|rate|kitna|kitne|kitni|"
    r"qeemat|kimat|qimat|in pakistan|pakistan|market|available|"
    r"availability|check|find|search|for me|a|an|the|of|for|is|"
    r"me|i want|want to buy|buy|selling|sale)\b",
    re.IGNORECASE)

_STOP_TOKENS = {"in", "on", "at", "to", "with", "and", "or", "new",
                "used", "second", "hand", "brand", "sealed"}


def extract_phrase(goal: str) -> tuple[str, str]:
    """(component phrase, condition hint) from a price question.

    "how much is a used iPhone 12 in Pakistan" -> ("iPhone 12",
    "used"). "price of Logitech G29 steering wheel Pakistan" ->
    ("Logitech G29 steering wheel", "").
    """
    text = f" {goal.strip()} "
    condition = ""
    if re.search(r"\b(used|second\s*hand)\b", text, re.I):
        condition = "used"
    elif re.search(r"\b(brand\s*new|sealed|new)\b", text, re.I):
        condition = "new"
    phrase = _FILLER_RE.sub(" ", text)
    phrase = re.sub(r"[^A-Za-z0-9+./-]+", " ", phrase)
    phrase = re.sub(r"\s+", " ", phrase).strip(" .-")
    # Drop a trailing condition word left by filler removal.
    phrase = re.sub(r"\b(used|second hand|brand new|sealed|new)\b",
                    " ", phrase, flags=re.I)
    phrase = re.sub(r"\s+", " ", phrase).strip(" .-")
    return phrase, condition


def phrase_tokens(phrase: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9]+", phrase.lower())
            if len(t) >= 2 and t not in _STOP_TOKENS]


def relevant(phrase: str, title: str, snippet: str = "") -> bool:
    """Listing must mention the model tokens of the phrase.

    Every digit-bearing token (g29, 12, a320m, s2h) must appear;
    at least half the alpha brand/model tokens must appear.
    """
    tokens = phrase_tokens(phrase)
    if not tokens:
        return False
    hay = compact(f"{title} {snippet}")
    digit_tokens = [t for t in tokens if any(c.isdigit() for c in t)]
    alpha_tokens = [t for t in tokens if not any(c.isdigit() for c in t)]
    if any(compact(t) not in hay for t in digit_tokens):
        return False
    if alpha_tokens:
        hits = sum(1 for t in alpha_tokens if compact(t) in hay)
        # Exact model token + brand word is enough ("Logitech G29
        # Driving Force" for "Logitech G29 steering wheel").
        needed = 1 if digit_tokens else max(
            1, (len(alpha_tokens) + 1) // 2)
        if hits < needed:
            return False
    return True


_REJECT_RE = re.compile(
    r"\b(wtb|want to buy|looking for|price check|complete pc|"
    r"full pc|gaming pc|pc build|faulty|not working|for parts|"
    r"empty box|box only|cover only|case only|charger only|"
    r"cable only|stand only|mount only)\b", re.IGNORECASE)


def _condition_for(title: str, source_tag: str, hint: str) -> str:
    low = title.lower()
    if "refurbished" in low or "repacked" in low:
        return "refurbished"
    if re.search(r"\b(used|second\s*hand)\b", low):
        return "used"
    if re.search(r"\b(brand\s*new|sealed)\b", low):
        return "new"
    if hint:
        return hint
    return "new" if source_tag == "store" else "used"


def _listing(title, price, url, source_tag, source_label, hint):
    return {
        "title": str(title or "").strip()[:200],
        "price_pkr": float(price),
        "url": str(url or ""),
        "source": source_tag,
        "source_label": source_label,
        "condition": _condition_for(str(title or ""), source_tag, hint),
    }


def collect_listings(tools, phrase: str, hint: str = "",
                     fixture_listings: list[dict] | None = None):
    """Gather verbatim-priced listings from every source.

    Returns (listings, diagnostics). ``fixture_listings`` is the
    test seam: pre-shaped listing dicts run through the same
    relevance/price/reject pipeline as live results.
    """
    from .tools import find_price  # local: avoids import cycle

    diagnostics: dict[str, dict] = {}

    def diag(label):
        return diagnostics.setdefault(
            label, {"queries": 0, "found": 0, "saved": 0,
                    "rejected": 0, "errors": 0, "note": ""})

    raw: list[dict] = []  # {title, snippet, url, source, label, price?}

    if fixture_listings is not None:
        for item in fixture_listings:
            raw.append({
                "title": item.get("title", ""),
                "snippet": item.get("snippet", ""),
                "url": item.get("url", ""),
                "source": item.get("source", "community"),
                "label": item.get("source_label", "Fixture"),
                "price": item.get("price_pkr"),
            })
            diag(item.get("source_label", "Fixture"))["found"] += 1
    else:
        query = urllib.parse.quote_plus(phrase)
        opener = getattr(tools, "_opener", None)
        delay = tools.fetch_delay if opener is None else 0

        def fetch_store(spec):
            url = spec.search_template.format(q=query)
            status, text, error = polite_fetch(
                url, opener=opener, delay_s=delay)
            return spec, url, status, text, error

        # All tech stores, parallel bounded (v19 efficiency).
        with ThreadPoolExecutor(max_workers=6) as pool:
            for spec, url, status, text, error in pool.map(
                    fetch_store, STORE_SEARCH):
                entry = diag("Tech stores")
                entry["queries"] += 1
                if status != 200 or not text:
                    entry["errors"] += 1
                    continue
                for listing in parse_catalog_html(text, url):
                    entry["found"] += 1
                    raw.append({
                        "title": listing["title"], "snippet": "",
                        "url": listing["url"] or url,
                        "source": "store", "label": spec.name,
                        "price": listing["price_pkr"]})
        if diag("Tech stores")["errors"]:
            diag("Tech stores")["note"] = (
                f"{diag('Tech stores')['errors']} store search "
                "page(s) blocked/unavailable — named in full "
                "diagnostics, other stores still checked.")

        # Direct Reddit / Daraz / OLX public pages (keyless).
        direct_specs = (
            ("Reddit", "community-reddit", reddit_search_urls(phrase),
             "application/json"),
            ("Daraz", "community-daraz", [daraz_search_url(phrase)],
             "text/html"),
            ("OLX", "community-olx", [olx_search_url(phrase)],
             "text/html"),
        )
        for label, tag, urls, accept in direct_specs:
            entry = diag(label)
            for url in urls:
                entry["queries"] += 1
                status, text, error = polite_fetch(
                    url, accept=accept, opener=opener, delay_s=delay)
                if status != 200 or not text:
                    entry["errors"] += 1
                    entry["note"] = blocked_note(
                        f"{label} direct", status) if status else \
                        f"{label} direct fetch failed: {error}"
                    if status in (401, 403, 429):
                        break
                    continue
                if label == "Reddit":
                    for listing in parse_reddit_json(text):
                        entry["found"] += 1
                        raw.append({
                            "title": listing["title"],
                            "snippet": listing["text"],
                            "url": listing["url"], "source": tag,
                            "label": label, "price": None})
                else:
                    for listing in parse_catalog_html(text, url):
                        entry["found"] += 1
                        raw.append({
                            "title": listing["title"], "snippet": "",
                            "url": listing["url"] or url,
                            "source": tag, "label": label,
                            "price": listing["price_pkr"]})
                if entry["found"] and not entry["note"]:
                    entry["note"] = (
                        f"{label} direct: {entry['found']} public "
                        "listing(s) fetched on this connection.")

        # Indexed community search (own Exa key / hosted proxy).
        entry = diag("Indexed search (FB/Reddit/OLX/Daraz)")
        for domain, tag, label in (
                ("facebook.com", "community-fb", "Facebook"),
                ("reddit.com", "community-reddit", "Reddit"),
                ("olx.com.pk", "community-olx", "OLX"),
                ("daraz.pk", "community-daraz", "Daraz")):
            entry["queries"] += 1
            result = tools.search_web(
                f"{phrase} for sale price Pakistan", [domain], 10)
            if result.get("error"):
                entry["errors"] += 1
                entry["note"] = (
                    "Indexed search unavailable (Free mode / proxy "
                    "or key upstream) — direct + store results "
                    "above still apply; Facebook private groups/"
                    "Marketplace login wall are paste-import.")
                break  # circuit-break: don't retry every domain
            for item in result.get("results") or []:
                entry["found"] += 1
                raw.append({
                    "title": item.get("title", ""),
                    "snippet": item.get("snippet", ""),
                    "url": item.get("url", ""), "source": tag,
                    "label": label, "price": None})

    listings: list[dict] = []
    seen: set[tuple] = set()
    for item in raw:
        entry = diag(item["label"] if item["source"] != "store"
                     else "Tech stores")
        title = item["title"]
        if not title or _REJECT_RE.search(
                f"{title} {item['snippet']}"):
            entry["rejected"] += 1
            continue
        if not relevant(phrase, title, item["snippet"]):
            entry["rejected"] += 1
            continue
        price = item.get("price")
        if price is None:
            price, _absurd = find_price(
                f"{title} {item['snippet']}", allow_bare=True)
        if price is None or not plausible_price(float(price)):
            entry["rejected"] += 1
            continue
        key = (compact(title)[:80], float(price), item["url"])
        if key in seen:
            continue
        seen.add(key)
        listings.append(_listing(
            title, price, item["url"], item["source"],
            item["label"], hint))
        entry["saved"] += 1
    listings.sort(key=lambda x: x["price_pkr"])
    return listings, diagnostics


def custom_part_id(phrase: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", phrase.lower()).strip("-")
    return f"custom-{slug}"[:80]


def _rs(value) -> str:
    return "—" if value is None else f"Rs {float(value):,.0f}"


def run_open_world(tools, store, goal: str,
                   fixture_listings: list[dict] | None = None) -> dict:
    """Deterministic open-world answer for a non-catalog price ask."""
    phrase, hint = extract_phrase(goal)
    part_id = custom_part_id(phrase)
    # Repeat question same day: saved custom offers answer fast.
    from datetime import date as _date
    cached = None
    if fixture_listings is None:
        cached = store.cache_get(part_id, "open-world",
                                 _date.today().isoformat())
    if cached is not None:
        payload = dict(cached)
        payload["cached"] = True
        return payload

    listings, diagnostics = collect_listings(
        tools, phrase, hint, fixture_listings=fixture_listings)

    # Save as custom part: repeat questions fast, history builds,
    # picker shows it under Custom.
    store.upsert_custom_part(part_id, phrase)
    existing = {(o.store, o.url, o.price_pkr)
                for o in store.offers_for(part_id)}
    for listing in listings:
        store_name = listing["source_label"]
        if (store_name, listing["url"], listing["price_pkr"]) in existing:
            continue
        store.add_offer(part_id, Offer(
            store=store_name, price_pkr=listing["price_pkr"],
            condition=listing["condition"], title=listing["title"],
            url=listing["url"], source=listing["source"]),
            source=listing["source"])

    prices = [x["price_pkr"] for x in listings]
    median = statistics.median(prices) if prices else None
    lines = [f"## {phrase} — live internet prices",
             "**Not in catalog — live internet results, variant "
             "not verified.** Prices are verbatim from listings; "
             "check the exact variant/condition on the link "
             "before buying.", ""]
    if listings:
        lines += ["| Listing | Price | Source |",
                  "|---|---|---|"]
        for x in listings[:15]:
            title = x["title"].replace("|", "/")[:90]
            link = f" [link]({x['url']})" if x["url"] else ""
            lines.append(
                f"| {title}{link} | **{_rs(x['price_pkr'])}** "
                f"({x['condition']}) | {x['source_label']} |")
        lowest = listings[0]
        lines.append(
            f"**Lowest: {_rs(lowest['price_pkr'])}** at "
            f"{lowest['source_label']} ({lowest['condition']})"
            + (f" — {lowest['url']}" if lowest["url"] else "")
            + f" · median {_rs(median)} · range "
              f"{_rs(prices[0])}–{_rs(prices[-1])} across "
              f"{len(prices)} listing(s).")
        if len(prices) >= 3 and lowest["price_pkr"] <= 0.92 * median:
            lines.append(
                "Deal judgement: lowest is well below the median "
                "asking price — verify seller/variant before paying.")
        elif len(prices) >= 3:
            lines.append(
                "Deal judgement: lowest is close to the median "
                "asking price — fair range, negotiate from there.")
        else:
            lines.append(
                "Deal judgement: too few listings for a verdict "
                "(needs 3+) — range shown, no price guessed.")
    else:
        lines.append(
            "No listing with a verbatim price was found for this "
            "phrase today — no price is guessed. Diagnostics "
            "below name what each source returned; paste a "
            "Facebook/PPG post in **Import Post** or re-ask with "
            "the exact model name.")
    lines.append("")
    lines.append("**Sources checked:** " + "; ".join(
        f"{label}: found {d['found']}, saved {d['saved']}, "
        f"rejected {d['rejected']}, errors {d['errors']}"
        + (f" ({d['note']})" if d["note"] else "")
        for label, d in diagnostics.items()) + ".")
    lines.append(
        f"Saved as custom part **{phrase}** — repeat questions "
        "answer from saved history and the picker shows it "
        "under Custom.")

    variants = [{
        "part_id": part_id, "name": x["title"][:60],
        "lowest_pkr": x["price_pkr"],
        "lowest_store": clean_seller_label(
            x["source_label"], x["source"], x["url"]),
        "lowest_url": x["url"], "bucket": x["condition"],
        "median_pkr": median, "range_low_pkr": prices[0] if prices else None,
        "range_high_pkr": prices[-1] if prices else None,
        "n_offers": len(prices), "confidence": "open-world",
        "verdict_text": "live internet listing, variant not verified",
        "band": "", "status": "open_world", "n_stores": len(prices),
        "needs_check": False,
    } for x in listings[:15]]

    payload = {
        "answer": "\n".join(lines),
        "mode": "fast-open-world",
        "kind": "open_world",
        "part_id": part_id,
        "part_name": phrase,
        "phrase": phrase,
        "listings": listings,
        "variants": variants,
        "diagnostics": diagnostics,
        "lowest_pkr": prices[0] if prices else None,
        "median_pkr": median,
        "steps": 0,
        "stopped_reason": "fast_path",
        "tool_calls": [{"name": "open_world_router",
                        "arguments": {"phrase": phrase}}],
        "usage_cost": 0.0,
        "checked": [f"internet check for {phrase}"],
        "failures": [],
    }
    if fixture_listings is None:
        store.cache_put(part_id, "open-world",
                        _date.today().isoformat(), payload)
    return payload
