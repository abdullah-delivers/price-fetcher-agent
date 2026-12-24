"""Pure price-decision logic. No I/O, no LLM, fully testable.

Rules (from the 24 Dec 2026 analysis):
- One offer per store (lowest), in-stock only, PKR.
- Condition buckets (new / tray / used / refurbished) are NEVER mixed
  in one median: a used RX 580 and a new one are different markets.
- A verdict needs >= 3 stores. Below that the real offers still
  show: 2 offers = range + lowest, low confidence; 1 offer =
  single price, no verdict yet; 0 = no saved price. Never a bare
  dash where a real asking price exists (v19).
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


# Clean display labels for community sellers (v19). Internally each
# listing keeps a distinct seller identity ("olx.com.pk seller
# #6f35c5") so verdicts count distinct sellers and two listings
# never collapse into one store slot — but Muhammad should never
# have to read a hash. Display layers use this; the hash survives
# only as a tooltip/reference.
_SOURCE_LABELS = {
    "community-fb": "Facebook post",
    "community-insta": "Instagram post",
    "community-reddit": "Reddit post",
    "community-olx": "OLX listing",
    "community-daraz": "Daraz listing",
    "community-whatsapp": "WhatsApp post",
    "community-discord": "Discord post",
    "community-forum": "Forum post",
    "community": "Community listing",
}
_DOMAIN_LABELS = (
    ("olx", "OLX listing"), ("daraz", "Daraz listing"),
    ("facebook", "Facebook post"), ("fb.", "Facebook post"),
    ("reddit", "Reddit post"), ("instagram", "Instagram post"),
    ("whatsapp", "WhatsApp post"), ("discord", "Discord post"),
)


def clean_seller_label(store: str, source: str = "",
                       url: str = "") -> str:
    """Human seller label for display; never a hash (v19).

    Real store names pass through untouched. Community seller
    identities ("olx.com.pk seller #6f35c5", "PPG seller #a1b2c3
    (Lahore)") become "OLX listing" / "PPG seller (Lahore)".
    """
    name = (store or "").strip()
    if source in _SOURCE_LABELS:
        label = _SOURCE_LABELS[source]
        # Keep a named group/seller/city when the identity has one:
        # "PPG Buy & Sell seller #a1b2c3 (Lahore)" -> keep group+city
        # only when it is not just the platform domain.
        head = name.split(" seller #")[0].strip()
        city = ""
        if name.endswith(")") and "(" in name:
            city = name[name.rfind("("):]
        if head and not any(d in head.lower()
                            for d, _ in _DOMAIN_LABELS) \
                and head.lower() not in (
                    "community", "community seller"):
            return f"{head} seller {city}".strip()
        return f"{label} {city}".strip() if city else label
    lowered = name.lower()
    if "seller #" in lowered:
        for needle, label in _DOMAIN_LABELS:
            if needle in lowered or needle in (url or "").lower():
                return label
        head = name.split(" seller #")[0].strip()
        city = ""
        if name.endswith(")") and "(" in name:
            city = name[name.rfind("("):]
        if head:
            return f"{head} seller {city}".strip()
        return "Community listing"
    return name or "unknown seller"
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
    # v19 display states below the 3-offer verdict line: the real
    # asking prices still show as a range, labelled by confidence.
    range_low_pkr: float | None = None
    range_high_pkr: float | None = None
    confidence: str = "none"  # verdict | low | single | none


def _below_verdict_line(part_id, condition, bucket_name, kept,
                        rejected, absurd_note, prefix="") -> Verdict:
    """1-2 real offers: show them honestly, no verdict (v19).

    2 offers -> range + lowest, "only 2 offers — low confidence".
    1 offer  -> that price, "single offer, no verdict yet".
    0 offers -> no saved price in this bucket.
    """
    kept = sorted(kept, key=lambda o: o.price_pkr)
    n = len(kept)
    if n == 0:
        confidence = "none"
        detail = (f"No saved '{condition}' ({bucket_name}) price "
                  "yet. No price guessed.")
    elif n == 1:
        confidence = "single"
        detail = (f"Single offer: Rs {kept[0].price_pkr:,.0f} at "
                  f"{clean_seller_label(kept[0].store, kept[0].source, kept[0].url)} "
                  f"({condition} · {bucket_name}) — single offer, "
                  f"no verdict yet (need {MIN_STORES}+ offers in "
                  "the same bucket).")
    else:
        confidence = "low"
        detail = (f"Only {n} offers — low confidence: range "
                  f"Rs {kept[0].price_pkr:,.0f}–"
                  f"Rs {kept[-1].price_pkr:,.0f}, lowest "
                  f"Rs {kept[0].price_pkr:,.0f} at "
                  f"{clean_seller_label(kept[0].store, kept[0].source, kept[0].url)} "
                  f"({condition} · {bucket_name}). A good-price "
                  f"verdict needs {MIN_STORES}+ offers in the same "
                  "bucket.")
    return Verdict(
        part_id=part_id, condition=condition, source=bucket_name,
        status="insufficient_data", n_stores=n, kept=kept,
        rejected_outliers=rejected,
        lowest_pkr=kept[0].price_pkr if kept else None,
        lowest_store=kept[0].store if kept else None,
        range_low_pkr=kept[0].price_pkr if kept else None,
        range_high_pkr=kept[-1].price_pkr if kept else None,
        confidence=confidence,
        message=prefix + detail + absurd_note)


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
        return _below_verdict_line(
            part_id, condition, bucket_name, bucket, absurd,
            absurd_note)

    first_median = statistics.median(o.price_pkr for o in bucket)
    kept = [o for o in bucket if OUTLIER_LOW * first_median <= o.price_pkr <= OUTLIER_HIGH * first_median]
    rejected = [o for o in bucket if o not in kept] + absurd

    if len(kept) < MIN_STORES:
        return _below_verdict_line(
            part_id, condition, bucket_name, kept, rejected,
            absurd_note,
            prefix="Too few offers left after outlier rejection "
                   "for a verdict. ")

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
        range_low_pkr=kept[0].price_pkr,
        range_high_pkr=kept[-1].price_pkr,
        confidence="verdict",
        message=(
            f"{condition} ({bucket_name}) market median Rs {median:,.0f} across {len(kept)} stores; "
            f"lowest Rs {lowest.price_pkr:,.0f} at "
            f"{clean_seller_label(lowest.store, lowest.source, lowest.url)} "
            f"({band_for(lowest.price_pkr, median)})." + absurd_note
        ),
    )
