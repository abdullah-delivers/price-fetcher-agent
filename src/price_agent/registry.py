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
