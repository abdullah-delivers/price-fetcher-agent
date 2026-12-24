"""Seed URL registry: verified part x store pages (24 Dec 2026).

Rows in data/seed_urls.csv were verified by hand/search on
2026-12-24. They are a starting registry so known pages can be
re-checked with zero search credits — prices in the CSV are a
dated snapshot, NOT live prices. Out-of-stock rows are kept as
evidence and excluded from verdicts.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from .pricing import Offer

def _default_seed() -> Path:
    root = Path(__file__).resolve().parents[2]
    candidate = root / "data" / "seed_urls.csv"
    if candidate.is_file():
        return candidate
    # pip-installed package run from the project folder
    return Path.cwd() / "data" / "seed_urls.csv"


DEFAULT_SEED = _default_seed()

# Registry condition wording -> (canonical condition, source bucket).
# Dealer-used and community-used are different markets from store-new.
_CONDITION_MAP = {
    "new": ("new", "store"),
    "tray": ("tray", "store"),
    "tray (new)": ("tray", "store"),
    "used": ("used", "dealer"),
    "dealer-used": ("used", "dealer"),
    "dealer-used (system pulled)": ("used", "dealer"),
    "used (store sells tested used)": ("used", "dealer"),
    "used (confirm)": ("used", "dealer"),
    "repacked (claimed new)": ("refurbished", "dealer"),
    "refurbished": ("refurbished", "dealer"),
}


def normalize_condition(raw: str) -> tuple[str, str]:
    """Map registry/free-text condition to (condition, source)."""
    key = raw.strip().lower()
    if key in _CONDITION_MAP:
        return _CONDITION_MAP[key]
    if "dealer" in key or "used" in key:
        return ("used", "dealer")
    if "tray" in key:
        return ("tray", "store")
    if "refurb" in key or "repacked" in key:
        return ("refurbished", "dealer")
    return ("new", "store")


def stock_is_in(stock_text: str) -> bool:
    """True only when stock is clearly stated in. Unknown = not counted."""
    text = stock_text.strip().lower()
    if any(s in text for s in ("out of stock", "sold out", "backorder",
                                "on order", "pre-order", "preorder")):
        return False
    return text.startswith("in stock")


@dataclass(frozen=True)
class SeedRow:
    part_id: str
    store: str
    url: str
    price_pkr: float
    date_checked: str
    stock: str
    condition_raw: str
    warranty: str = ""
    extraction: str = ""
    notes: str = ""

    @property
    def condition(self) -> str:
        return normalize_condition(self.condition_raw)[0]

    @property
    def source(self) -> str:
        return normalize_condition(self.condition_raw)[1]

    @property
    def in_stock(self) -> bool:
        return stock_is_in(self.stock)

    @property
    def domain(self) -> str:
        return urlparse(self.url).netloc.lower().removeprefix("www.")

    def to_offer(self) -> Offer:
        return Offer(
            store=self.store,
            price_pkr=self.price_pkr,
            condition=self.condition,
            title=self.notes or self.part_id,
            url=self.url,
            in_stock=self.in_stock,
            warranty=self.warranty,
            source=self.source,
        )


def load_seed(path: str | Path | None = None) -> list[SeedRow]:
    seed_path = Path(path) if path else DEFAULT_SEED
    if not seed_path.is_file():
        return []
    rows: list[SeedRow] = []
    with seed_path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            try:
                price = float(row["price_pkr"])
            except (KeyError, TypeError, ValueError):
                continue
            rows.append(SeedRow(
                part_id=row["part_id"].strip(),
                store=row["store"].strip(),
                url=row["url"].strip(),
                price_pkr=price,
                date_checked=row.get("date_checked", "").strip(),
                stock=row.get("stock", "").strip(),
                condition_raw=row.get("condition", "").strip(),
                warranty=row.get("warranty", "").strip(),
                extraction=row.get("extraction", "").strip(),
                notes=row.get("notes", "").strip(),
            ))
    return rows


def seed_for(part_id: str, path: str | Path | None = None) -> list[SeedRow]:
    return [row for row in load_seed(path) if row.part_id == part_id]


def seed_domains(path: str | Path | None = None) -> set[str]:
    return {row.domain for row in load_seed(path) if row.domain}


# ------------------------------------------------------- store search (v19)
# Muhammad: "check all the tech store for every search there alot
# of them" — every part search queries each registered Pakistani
# tech store's public search page, not only seed URLs for 14
# basics. Patterns: WooCommerce (?s=&post_type=product) and
# Shopify (/search?q=) are the stores' own platform search;
# Magento (/catalogsearch/result/?q=) likewise. `verified` means
# the pattern returned a real search page in our 25 Dec 2026 test
# (Zestro WooCommerce 200 with prices); others are standard
# platform patterns marked unverified in diagnostics until a live
# check on the user's machine confirms them — a 404/block is
# reported plainly, never silently counted as "no listings".
# ZahComputers is EXCLUDED: its ToS bans scrapers (registry
# research 24 Dec 2026).
@dataclass(frozen=True)
class StoreSearch:
    name: str
    domain: str
    search_template: str  # {q} = url-quoted seller alias
    platform: str
    verified: bool = False
    note: str = ""


_WOO = "https://{domain}/?s={{q}}&post_type=product"
_SHOPIFY = "https://{domain}/search?q={{q}}"
_MAGENTO = "https://{domain}/catalogsearch/result/?q={{q}}"


def _store(name, domain, template, platform, verified=False,
           note=""):
    return StoreSearch(name, domain,
                       template.format(domain=domain),
                       platform, verified, note)


STORE_SEARCH: tuple[StoreSearch, ...] = (
    _store("CZONE (Computer Zone)", "www.czone.com.pk",
           "https://{domain}/search.aspx?searchterm={{q}}",
           "custom", False,
           "Cloudflare 403 from datacenter test; pattern unverified"),
    _store("Galaxy Computers", "www.galaxy.com.pk", _MAGENTO,
           "magento", False, "weak indexing in research; unverified"),
    _store("PakLap", "www.paklap.pk", _MAGENTO, "magento"),
    _store("Shophive", "www.shophive.com", _MAGENTO, "magento",
           False, "weak indexing in research; unverified"),
    _store("TechMatched", "techmatched.pk", _WOO, "woocommerce",
           False, "bank-transfer base price; COD +4% card +6%"),
    _store("RB Tech & Games", "rbtechngames.com", _WOO,
           "woocommerce"),
    _store("Zestro Gaming", "zestrogaming.com", _WOO,
           "woocommerce", True,
           "search page 200 with prices in 25 Dec test"),
    _store("Basit Computers", "basitcomputers.com", _WOO,
           "woocommerce"),
    _store("IT International", "www.itinternational.pk", _WOO,
           "woocommerce"),
    _store("AMD House", "amdhouse.pk", _WOO, "woocommerce"),
    _store("Infinity Store", "infinitystore.pk", _WOO,
           "woocommerce"),
    _store("Techiezoid", "techiezoid.com", _WOO, "woocommerce"),
    _store("ZAT Gaming Store", "zatgamingstore.com", _WOO,
           "woocommerce"),
    _store("ALB (Al-Burhan)", "www.alb.net.pk", _WOO,
           "woocommerce"),
    _store("Connect2Aryans", "www.connect2aryans.com", _WOO,
           "woocommerce"),
    _store("SakoonSay", "sakoonsay.com", _SHOPIFY, "shopify"),
    _store("Tech Core", "techcore.pk", _SHOPIFY, "shopify"),
    _store("PakByte", "www.pakbyte.pk", _SHOPIFY, "shopify"),
    _store("Logitech Online Sale Store",
           "logitech.onlinesalestore.pk", _SHOPIFY, "shopify"),
)

EXCLUDED_STORES: tuple[dict, ...] = (
    {"name": "ZahComputers", "domain": "zahcomputers.pk",
     "reason": "excluded — store ToS bans scrapers "
               "(registry research 24 Dec 2026)"},
)
