"""Pure price-decision logic. No I/O, no LLM, fully testable.

Rules (from the 24 Dec 2026 analysis):
- One offer per store (lowest), in-stock only, PKR.
- Condition buckets (new / tray / used / refurbished) are NEVER mixed
  in one median: a used RX 580 and a new one are different markets.
- A verdict needs >= 3 stores, else "insufficient data".
- Outliers outside 0.7x-1.4x the median are rejected and flagged,
  never silently deleted.
- Reference price = median of kept offers. Bands vs median:
  <=0.92 Excellent, 0.92-0.97 Good, 0.97-1.03 Fair,
  1.03-1.08 High, >1.08 Overpriced.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field

CONDITIONS: tuple[str, ...] = ("new", "tray", "used", "refurbished")
# Where an offer came from. Store-new, dealer-used and community-used
# are different markets and are never merged into one median.
# Platform-tagged community sources (community-fb, community-olx, ...)
# all belong to ONE "community" bucket per condition: the platform is
# shown in the evidence, never split into separate medians.
SOURCES: tuple[str, ...] = (
    "store", "dealer", "community",
    "community-fb", "community-insta", "community-reddit",
    "community-olx", "community-daraz", "community-whatsapp",
    "community-discord", "community-forum",
)


def source_bucket(source: str) -> str:
    """Bucket a source belongs to: every community-* is 'community'."""
    return "community" if source.startswith("community") else source
MIN_STORES = 3
OUTLIER_LOW = 0.7
OUTLIER_HIGH = 1.4
# Plausibility window for a PC component price in PKR. Anything
# outside is a parsing/data error (phone number, ad id, concatenated
# digits captured as a "price" — Muhammad's Rs 1.1-billion 2600X,
# 24 Dec 2026), never a market price. Such offers are flagged as
# rejected outliers so old bogus rows stop poisoning verdicts
# immediately, without deleting his data.
MIN_PLAUSIBLE_PKR = 100
MAX_PLAUSIBLE_PKR = 1_000_000


def plausible_price(price_pkr: float) -> bool:
    return MIN_PLAUSIBLE_PKR <= float(price_pkr) <= MAX_PLAUSIBLE_PKR


@dataclass(frozen=True)
class Offer:
    store: str
    price_pkr: float
    condition: str  # one of CONDITIONS
    title: str = ""
    url: str = ""
    in_stock: bool = True
    warranty: str = ""  # e.g. "official", "shop", "checking", "" = unknown
    source: str = "store"  # one of SOURCES

    def __post_init__(self) -> None:
        if self.condition not in CONDITIONS:
            raise ValueError(f"condition must be one of {CONDITIONS}, got {self.condition!r}")
        if self.source not in SOURCES:
            raise ValueError(f"source must be one of {SOURCES}, got {self.source!r}")
        if self.price_pkr <= 0:
            raise ValueError(f"price_pkr must be positive, got {self.price_pkr}")


def band_for(price_pkr: float, median_pkr: float) -> str:
    """Price band of one price relative to the market median."""
    if median_pkr <= 0:
        raise ValueError("median_pkr must be positive")
    ratio = price_pkr / median_pkr
    if ratio <= 0.92:
        return "Excellent"
    if ratio <= 0.97:
        return "Good"
    if ratio <= 1.03:
        return "Fair"
    if ratio <= 1.08:
        return "High"
    return "Overpriced"


@dataclass
class Verdict:
    part_id: str
    condition: str
    status: str  # "ok" | "insufficient_data"
    n_stores: int = 0
    median_pkr: float | None = None
    lowest_pkr: float | None = None
    lowest_store: str | None = None
    lowest_band: str | None = None
    kept: list[Offer] = field(default_factory=list)
    rejected_outliers: list[Offer] = field(default_factory=list)
    verify_first: bool = False  # lowest is >10% below second-lowest
    message: str = ""
    source: str = "store"


def verdict(
    part_id: str, offers: list[Offer], condition: str, source: str = "store"
) -> Verdict:
    """Verdict for ONE condition bucket from ONE source. Never mixed."""
    if condition not in CONDITIONS:
        raise ValueError(f"condition must be one of {CONDITIONS}, got {condition!r}")
    if source not in SOURCES:
        raise ValueError(f"source must be one of {SOURCES}, got {source!r}")

    bucket_name = source_bucket(source)
    # Absurd prices (outside the plausibility window) are data errors:
    # flagged as rejected outliers, never in a median or lowest, even
    # when several bogus values agree with each other.
    absurd = [o for o in offers
              if o.condition == condition
              and source_bucket(o.source) == bucket_name
              and o.in_stock and not plausible_price(o.price_pkr)]
    absurd_note = (
        f" {len(absurd)} absurd price(s) excluded as data errors "
        f"(outside Rs {MIN_PLAUSIBLE_PKR:,}–{MAX_PLAUSIBLE_PKR:,})."
        if absurd else "")
    # Only this condition+source-bucket, in stock, plausible;
    # one (lowest) per store.
    per_store: dict[str, Offer] = {}
    for offer in offers:
        if (offer.condition != condition
                or source_bucket(offer.source) != bucket_name
                or not offer.in_stock
                or not plausible_price(offer.price_pkr)):
            continue
        current = per_store.get(offer.store)
        if current is None or offer.price_pkr < current.price_pkr:
            per_store[offer.store] = offer
    bucket = sorted(per_store.values(), key=lambda o: o.price_pkr)

    if len(bucket) < MIN_STORES:
        return Verdict(
            part_id=part_id,
            condition=condition,
            source=bucket_name,
            status="insufficient_data",
            n_stores=len(bucket),
            kept=bucket,
            rejected_outliers=absurd,
            message=(
                f"Only {len(bucket)} store(s) with in-stock '{condition}' ({bucket_name}) offers; "
                f"need >= {MIN_STORES} for a verdict. No price guessed."
                + absurd_note
            ),
        )

    first_median = statistics.median(o.price_pkr for o in bucket)
    kept = [o for o in bucket if OUTLIER_LOW * first_median <= o.price_pkr <= OUTLIER_HIGH * first_median]
    rejected = [o for o in bucket if o not in kept] + absurd

    if len(kept) < MIN_STORES:
        return Verdict(
            part_id=part_id,
            condition=condition,
            source=bucket_name,
            status="insufficient_data",
            n_stores=len(kept),
            kept=kept,
            rejected_outliers=rejected,
            message=("Too few offers left after outlier rejection "
                     "for a verdict." + absurd_note),
        )

    median = statistics.median(o.price_pkr for o in kept)
    lowest, second = kept[0], kept[1]
    return Verdict(
        part_id=part_id,
        condition=condition,
        source=bucket_name,
        status="ok",
        n_stores=len(kept),
        median_pkr=median,
        lowest_pkr=lowest.price_pkr,
        lowest_store=lowest.store,
        lowest_band=band_for(lowest.price_pkr, median),
        kept=kept,
        rejected_outliers=rejected,
        verify_first=lowest.price_pkr < 0.9 * second.price_pkr,
        message=(
            f"{condition} ({bucket_name}) market median Rs {median:,.0f} across {len(kept)} stores; "
            f"lowest Rs {lowest.price_pkr:,.0f} at {lowest.store} "
            f"({band_for(lowest.price_pkr, median)})." + absurd_note
        ),
    )
