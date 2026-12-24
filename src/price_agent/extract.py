"""Deterministic price extraction from a product page's HTML string.

Order: JSON-LD Product/Offer first, then meta price tags. Every
extracted price must appear verbatim in the page HTML (plain or
comma-formatted) — a price that cannot be found in the page text is
rejected, so the agent can never report an invented number.
No network access here: callers pass HTML in (fixtures in tests).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from html import unescape

from .pricing import plausible_price


@dataclass(frozen=True)
class ExtractedPrice:
    price: float
    currency: str  # e.g. "PKR"; "" if the page did not state it
    source: str  # "json-ld" | "meta"
    raw: str  # the exact price string as found on the page
    in_stock: bool | None = None  # None = page did not state availability


_LD_JSON_RE = re.compile(
    r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.IGNORECASE | re.DOTALL,
)
_META_RE = re.compile(
    r'<meta[^>]+(?:property|name)=["\']'
    r'(?:product:price:amount|og:price:amount|twitter:data1)["\'][^>]*>',
    re.IGNORECASE,
)
_CONTENT_RE = re.compile(r'content=["\']([^"\']+)["\']', re.IGNORECASE)
_CURRENCY_META_RE = re.compile(
    r'<meta[^>]+(?:property|name)=["\'](?:product:price:currency|og:price:currency)["\'][^>]*>',
    re.IGNORECASE,
)


def _parse_price(value: object) -> float | None:
    # Plausibility window applies here too: an 8+ digit id/phone
    # number in structured data is not a component price.
    if isinstance(value, (int, float)):
        price = float(value)
        return price if plausible_price(price) else None
    if isinstance(value, str):
        cleaned = re.sub(r"[^0-9.]", "", value.replace(",", ""))
        try:
            price = float(cleaned) if cleaned else None
        except ValueError:
            return None
        return price if price is not None and plausible_price(price) else None
    return None


def _verbatim_in_page(price: float, raw: str, html: str) -> bool:
    """The price must literally appear on the page (anti-hallucination)."""
    candidates = {
        raw.strip(),
        f"{price:,.0f}",
        f"{price:.0f}",
        f"{price:,.2f}",
        f"{price:.2f}",
    }
    return any(c and c in html for c in candidates)


def _iter_jsonld_objects(html: str):
    for block in _LD_JSON_RE.findall(html):
        try:
            data = json.loads(unescape(block).strip())
        except (json.JSONDecodeError, ValueError):
            continue
        stack = [data]
        while stack:
            node = stack.pop()
            if isinstance(node, dict):
                yield node
                stack.extend(node.values())
            elif isinstance(node, list):
                stack.extend(node)


def _from_json_ld(html: str) -> ExtractedPrice | None:
    for node in _iter_jsonld_objects(html):
        offers = node.get("offers")
        if offers is None:
            continue
        offer_list = offers if isinstance(offers, list) else [offers]
        for offer in offer_list:
            if not isinstance(offer, dict):
                continue
            raw_value = offer.get("price", offer.get("lowPrice"))
            price = _parse_price(raw_value)
            if price is None or price <= 0:
                continue
            raw = str(raw_value)
            if not _verbatim_in_page(price, raw, html):
                continue
            availability = str(offer.get("availability", "")).lower()
            in_stock = None
            if "instock" in availability:
                in_stock = True
            elif "outofstock" in availability or "soldout" in availability:
                in_stock = False
            return ExtractedPrice(
                price=price,
                currency=str(offer.get("priceCurrency", "")).upper(),
                source="json-ld",
                raw=raw,
                in_stock=in_stock,
            )
    return None


def _from_meta(html: str) -> ExtractedPrice | None:
    currency = ""
    currency_tag = _CURRENCY_META_RE.search(html)
    if currency_tag:
        content = _CONTENT_RE.search(currency_tag.group(0))
        if content:
            currency = content.group(1).strip().upper()

    for tag in _META_RE.findall(html):
        content = _CONTENT_RE.search(tag)
        if not content:
            continue
        raw = content.group(1).strip()
        price = _parse_price(raw)
        if price is None or price <= 0:
            continue
        if not _verbatim_in_page(price, raw, html):
            continue
        return ExtractedPrice(price=price, currency=currency, source="meta", raw=raw)
    return None


def extract_price(html: str) -> ExtractedPrice | None:
    """Extract a verbatim-validated price from product-page HTML, or None."""
    if not html:
        return None
    return _from_json_ld(html) or _from_meta(html)
