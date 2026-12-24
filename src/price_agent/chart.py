"""Live price-history charts: one self-contained HTML file per part.

Inline SVG only — no external CDN, fonts, or JS libraries — so the
file works offline, can be shared as-is, and can later be embedded in
FrameForge. Hover uses native SVG <title> tooltips, which degrade
gracefully everywhere.

Honesty rules (same as the rest of the agent):
- Condition buckets (new/tray/used/refurbished) are separate series,
  never merged. Store vs community sources are separate series too
  (solid vs dashed line).
- Main line = daily median of that series; individual offers are
  faint dots. A series with < 2 daily points gets NO line — dots and
  an "insufficient history" note instead of a fake trend.
- Gaps longer than GAP_DAYS break the line; gaps are listed, not
  silently connected across.
- Every number is computed deterministically from price_history.
"""

from __future__ import annotations

import html
import math
import statistics
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .catalog import Part, get_part
from .pricing import CONDITIONS, band_for, clean_seller_label, source_bucket
from .store import PriceStore

GAP_DAYS = 14
# Dark-theme series accents (v12): red/yellow family on charcoal,
# bright enough to read on #17171b. Buckets stay distinct by colour,
# store vs community by solid vs dashed.
CONDITION_COLORS = {
    "new": "#ffd21f",
    "tray": "#ff9f1c",
    "used": "#ff4d5e",
    "refurbished": "#b388ff",
}
SOURCE_DASH = {"store": "", "community": "7 5"}


@dataclass(frozen=True)
class HistoryPoint:
    day: date
    store: str
    source: str  # "store" | "community" | ...
    condition: str
    price_pkr: float

    @property
    def series_key(self) -> tuple[str, str]:
        # community-fb / community-olx / ... chart as ONE community
        # series per condition; raw platform stays on the point/table.
        return (self.condition, source_bucket(self.source))


@dataclass(frozen=True)
class DailyPoint:
    day: date
    median_pkr: float
    lowest_pkr: float
    n_offers: int


@dataclass
class SeriesStats:
    condition: str
    source: str
    daily: list[DailyPoint]
    points: list[HistoryPoint]

    @property
    def series_key(self) -> tuple[str, str]:
        return (self.condition, self.source)

    @property
    def label(self) -> str:
        return f"{self.condition} · {self.source}"

    @property
    def color(self) -> str:
        return CONDITION_COLORS.get(self.condition, "#c2c2c2")

    @property
    def dash(self) -> str:
        return SOURCE_DASH.get(self.source, "2 4")

    @property
    def current(self) -> DailyPoint | None:
        return self.daily[-1] if self.daily else None

    @property
    def min_point(self) -> HistoryPoint | None:
        return min(self.points, key=lambda p: p.price_pkr) if self.points else None

    @property
    def max_point(self) -> HistoryPoint | None:
        return max(self.points, key=lambda p: p.price_pkr) if self.points else None

    def change_since(self, days: int | None) -> tuple[float, float] | None:
        """(Rs change, % change) of daily median vs `days` ago.

        days=None means all-time (first daily point). Uses the last
        daily point on or before the target date. None when history
        does not reach that far — never extrapolated.
        """
        if len(self.daily) < 2:
            return None
        now = self.daily[-1]
        if days is None:
            then = self.daily[0]
        else:
            target = now.day - timedelta(days=days)
            # The comparison point must be near the target date; a
            # 30-day-old point must never be labelled "7 days".
            tolerance = timedelta(days=max(3, days // 3))
            earlier = [
                d for d in self.daily if target - tolerance <= d.day <= target
            ]
            if not earlier:
                return None
            then = earlier[-1]
        if then.day == now.day or then.median_pkr <= 0:
            return None
        delta = now.median_pkr - then.median_pkr
        return delta, delta / then.median_pkr * 100.0

    def gaps(self) -> list[tuple[date, date, int]]:
        out = []
        for prev, cur in zip(self.daily, self.daily[1:]):
            span = (cur.day - prev.day).days
            if span > GAP_DAYS:
                out.append((prev.day, cur.day, span))
        return out


def _parse_day(value: str) -> date:
    text = value.strip()
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        return date.fromisoformat(text[:10])


def load_history(store: PriceStore, part_id: str) -> list[HistoryPoint]:
    points = []
    for row in store.history_for(part_id):
        keys = row.keys()
        points.append(
            HistoryPoint(
                day=_parse_day(row["checked_at"]),
                store=clean_seller_label(row["store"], row["source"] if "source" in keys and row["source"] else "store"),
                source=row["source"] if "source" in keys and row["source"] else "store",
                condition=row["condition"],
                price_pkr=float(row["price_pkr"]),
            )
        )
    return points


def build_series(points: list[HistoryPoint]) -> list[SeriesStats]:
    grouped: dict[tuple[str, str], list[HistoryPoint]] = {}
    for point in points:
        grouped.setdefault(point.series_key, []).append(point)
    series = []
    order = {name: i for i, name in enumerate(CONDITIONS)}
    for (condition, source), pts in sorted(
        grouped.items(), key=lambda kv: (order.get(kv[0][0], 99), kv[0][1])
    ):
        by_day: dict[date, list[float]] = {}
        for point in pts:
            by_day.setdefault(point.day, []).append(point.price_pkr)
        daily = [
            DailyPoint(
                day=day,
                median_pkr=statistics.median(prices),
                lowest_pkr=min(prices),
                n_offers=len(prices),
            )
            for day, prices in sorted(by_day.items())
        ]
        series.append(SeriesStats(condition, source, daily, sorted(pts, key=lambda p: p.day)))
    return series


def _rs(value: float) -> str:
    return f"Rs {value:,.0f}"


def _change_text(change: tuple[float, float] | None) -> tuple[str, str]:
    """(text, css class). Down is green (cheaper), up is red."""
    if change is None:
        return "not enough history", "muted"
    delta, pct = change
    if abs(pct) < 0.05:
        return "no change (0%)", "muted"
    arrow = "▼ down" if delta < 0 else "▲ up"
    return f"{arrow} {_rs(abs(delta))} ({abs(pct):.1f}%)", "down" if delta < 0 else "up"


def trend_summary(series: SeriesStats) -> str:
    """One deterministic trend sentence for agent reports."""
    if not series.daily:
        return f"No price history yet for {series.label}."
    current = series.current
    assert current is not None
    if len(series.daily) < 2:
        return (
            f"{series.label}: only one check so far "
            f"(median {_rs(current.median_pkr)} on {current.day.isoformat()}); "
            "insufficient history for a trend."
        )
    parts = [f"{series.label} median {_rs(current.median_pkr)}"]
    for days, label in ((7, "7 days"), (30, "30 days")):
        change = series.change_since(days)
        if change is not None:
            delta, pct = change
            direction = "down" if delta < 0 else "up" if delta > 0 else "flat"
            parts.append(f"{direction} {abs(pct):.1f}% in {label}")
    lowest = series.min_point
    if lowest is not None:
        parts.append(
            f"lowest ever {_rs(lowest.price_pkr)} at {lowest.store} "
            f"on {lowest.day.isoformat()}"
        )
    return "; ".join(parts) + "."


# ---------------------------------------------------------------- SVG

def _svg_chart(series_list: list[SeriesStats]) -> str:
    width, height = 960, 430
    left, right, top, bottom = 78, 24, 26, 56
    plot_w, plot_h = width - left - right, height - top - bottom
    all_points = [p for s in series_list for p in s.points]
    days = [p.day for p in all_points]
    prices = [p.price_pkr for p in all_points]
    day_min, day_max = min(days), max(days)
    if day_min == day_max:
        day_min -= timedelta(days=1)
        day_max += timedelta(days=1)
    span_days = max((day_max - day_min).days, 1)
    price_min, price_max = min(prices), max(prices)
    pad = max((price_max - price_min) * 0.12, price_max * 0.03, 100.0)
    price_min = max(0.0, price_min - pad)
    price_max += pad

    def x(day: date) -> float:
        return left + (day - day_min).days / span_days * plot_w

    def y(price: float) -> float:
        return top + (price_max - price) / (price_max - price_min) * plot_h

    out = [
        f'<svg viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="Price history chart" xmlns="http://www.w3.org/2000/svg">'
    ]
    # Gridlines + y axis (Rs)
    for i in range(6):
        value = price_min + (price_max - price_min) * i / 5
        yy = y(value)
        out.append(
            f'<line x1="{left}" y1="{yy:.1f}" x2="{width - right}" y2="{yy:.1f}" class="grid"/>'
            f'<text x="{left - 8}" y="{yy + 4:.1f}" text-anchor="end" class="axis">'
            f"{value:,.0f}</text>"
        )
    out.append(
        f'<text x="18" y="{top + plot_h / 2:.0f}" class="axis-title" '
        f'transform="rotate(-90 18 {top + plot_h / 2:.0f})" text-anchor="middle">'
        "Price (Rs)</text>"
    )
    # X axis (dates)
    ticks = min(7, span_days + 1)
    for i in range(ticks):
        day = day_min + timedelta(days=round(span_days * i / max(ticks - 1, 1)))
        xx = x(day)
        out.append(
            f'<line x1="{xx:.1f}" y1="{top + plot_h}" x2="{xx:.1f}" '
            f'y2="{top + plot_h + 5}" class="grid"/>'
            f'<text x="{xx:.1f}" y="{top + plot_h + 22}" text-anchor="middle" '
            f'class="axis">{day.strftime("%d %b %y")}</text>'
        )
    out.append(
        f'<text x="{left + plot_w / 2:.0f}" y="{height - 8}" text-anchor="middle" '
        'class="axis-title">Check date</text>'
    )
    # Series: faint offer dots first, daily-median line on top.
    for series in series_list:
        for point in series.points:
            out.append(
                f'<circle cx="{x(point.day):.1f}" cy="{y(point.price_pkr):.1f}" r="3" '
                f'fill="{series.color}" opacity="0.28">'
                f"<title>{html.escape(point.store)} · {html.escape(series.label)} · "
                f"{point.day.isoformat()} · {_rs(point.price_pkr)}</title></circle>"
            )
        if len(series.daily) < 2:
            continue  # no fake line from a single check
        segments: list[list[DailyPoint]] = [[series.daily[0]]]
        for prev, cur in zip(series.daily, series.daily[1:]):
            if (cur.day - prev.day).days > GAP_DAYS:
                segments.append([cur])  # break across long gaps
            else:
                segments[-1].append(cur)
        dash = f' stroke-dasharray="{series.dash}"' if series.dash else ""
        for segment in segments:
            if len(segment) < 2:
                continue
            coords = " ".join(
                f"{x(d.day):.1f},{y(d.median_pkr):.1f}" for d in segment
            )
            out.append(
                f'<polyline points="{coords}" fill="none" stroke="{series.color}" '
                f'stroke-width="2.5" stroke-linejoin="round"{dash}/>'
            )
        for daily in series.daily:
            out.append(
                f'<circle cx="{x(daily.day):.1f}" cy="{y(daily.median_pkr):.1f}" r="4" '
                f'fill="{series.color}" stroke="#17171b" stroke-width="1.2">'
                f"<title>{html.escape(series.label)} median · {daily.day.isoformat()} · "
                f"{_rs(daily.median_pkr)} ({daily.n_offers} offer(s), "
                f"lowest {_rs(daily.lowest_pkr)})</title></circle>"
            )
    out.append("</svg>")
    return "\n".join(out)


# ---------------------------------------------------------------- HTML

_CSS = """
body{font-family:system-ui,-apple-system,'Segoe UI',sans-serif;margin:24px auto;
max-width:1020px;padding:0 16px;color:#f6f6f3;background:#17171b}
h1{font-size:24px;margin:0 0 4px}.sub{color:#a9a9b3;margin:0 0 16px}
.banner{background:#2e2708;border:2px dashed #ffd21f;color:#ffe873;
font-weight:700;text-align:center;padding:10px;border-radius:8px;margin-bottom:16px}
.card{background:#1e1e22;border:1px solid #383838;border-radius:12px;padding:16px 20px;margin-bottom:16px}
svg{width:100%;height:auto}.grid{stroke:#33333c;stroke-width:1}
.axis{font-size:12px;fill:#a9a9b3}.axis-title{font-size:13px;fill:#f6f6f3;font-weight:600}
.legend{display:flex;gap:18px;flex-wrap:wrap;margin:8px 0 0;font-size:14px}
.swatch{display:inline-block;width:26px;height:0;border-top:3px solid;vertical-align:middle;margin-right:6px}
table{border-collapse:collapse;width:100%;font-size:14px}
th,td{border-bottom:1px solid #383838;padding:7px 8px;text-align:left}
th{background:#26262e;color:#ffd21f}.num{text-align:right}
.up{color:#ff6b6b;font-weight:600}.down{color:#69db7c;font-weight:600}.muted{color:#9a9aa4}
.band{display:inline-block;padding:2px 10px;border-radius:999px;background:#26262e;
border:1px solid #ffd21f;color:#ffd21f;font-weight:700}
.note{color:#a9a9b3;font-size:14px}
a{color:#ffe873}code{color:#ffd21f}
"""


def render_chart_html(
    part: Part,
    points: list[HistoryPoint],
    verdict_rows: list | None = None,
    sample: bool = False,
) -> str:
    series_list = build_series(points)
    esc = html.escape
    generated = datetime.now(timezone.utc).strftime("%d %b %Y %H:%M UTC")
    parts = [
        "<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">",
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{esc(part.name)} — price history</title>",
        f"<style>{_CSS}</style></head><body>",
    ]
    if sample:
        parts.append(
            '<div class="banner">SAMPLE DATA — NOT REAL PRICES. '
            "Invented history to show the chart shape; nothing was fetched live.</div>"
        )
    parts.append(f"<h1>{esc(part.name)}</h1>")
    parts.append(
        f'<p class="sub">Price history · {esc(part.category)} · part id '
        f"<code>{esc(part.id)}</code> · generated {generated}. "
        "Each new price check appends to history; regenerate this file "
        "for the live chart.</p>"
    )

    # Current verdict band(s) from the verdicts table, if saved.
    if verdict_rows:
        bands = []
        for row in verdict_rows:
            if row["status"] == "ok" and row["lowest_band"]:
                bands.append(
                    f'{esc(row["condition"])}: <span class="band">'
                    f'{esc(row["lowest_band"])}</span> lowest '
                    f'{_rs(row["lowest_pkr"])} at {esc(clean_seller_label(row["lowest_store"] or "", row["source"] if "source" in row.keys() else ""))} '
                    f'(median {_rs(row["median_pkr"])}, {row["n_stores"]} stores)'
                )
            elif row["lowest_pkr"]:
                n = row["n_stores"] or 0
                label = ("single offer, no verdict yet" if n <= 1
                         else f"only {n} offers — low confidence")
                bands.append(
                    f'{esc(row["condition"])}: <span class="band">'
                    f'{esc(label)}</span> lowest '
                    f'{_rs(row["lowest_pkr"])} at '
                    f'{esc(clean_seller_label(row["lowest_store"] or "", row["source"] if "source" in row.keys() else ""))}'
                )
            else:
                bands.append(
                    f'{esc(row["condition"])}: <span class="band">no saved price yet</span>'
                )
        parts.append(
            '<div class="card"><strong>Current verdict</strong><br>'
            + "<br>".join(bands)
            + "</div>"
        )

    if not points:
        parts.append(
            '<div class="card"><strong>Insufficient history.</strong> '
            "No price checks recorded for this part yet, so there is no "
            "chart to draw — nothing is guessed. Run a price check first; "
            "each check appends one history point per store.</div>"
        )
    else:
        parts.append('<div class="card">')
        parts.append(_svg_chart(series_list))
        legend = []
        for series in series_list:
            dash_note = "dashed = community" if series.source.startswith("community") else "solid = store"
            legend.append(
                f'<span><span class="swatch" style="border-top-color:{series.color}'
                f'{";border-top-style:dashed" if series.dash else ""}"></span>'
                f"{esc(series.label)} daily median ({dash_note}); faint dots = offers</span>"
            )
        parts.append(f'<div class="legend">{"".join(legend)}</div>')
        thin = [s for s in series_list if len(s.daily) < 2]
        for series in thin:
            parts.append(
                f'<p class="note">Insufficient history for {esc(series.label)}: '
                f"only {len(series.daily)} check day(s), so no trend line is drawn.</p>"
            )
        for series in series_list:
            for start, end, span in series.gaps():
                parts.append(
                    f'<p class="note">Gap in {esc(series.label)} history: no checks '
                    f"for {span} days ({start.isoformat()} → {end.isoformat()}); "
                    "the line is broken there instead of connecting across.</p>"
                )
        parts.append("</div>")

        # Per-series summary: current, changes, min/max, trend sentence.
        rows = []
        for series in series_list:
            current = series.current
            assert current is not None
            c7 = _change_text(series.change_since(7))
            c30 = _change_text(series.change_since(30))
            call = _change_text(series.change_since(None))
            lo, hi = series.min_point, series.max_point
            assert lo is not None and hi is not None
            rows.append(
                "<tr>"
                f"<td>{esc(series.label)}</td>"
                f'<td class="num">{_rs(current.lowest_pkr)}</td>'
                f'<td class="num">{_rs(current.median_pkr)}</td>'
                f'<td class="{c7[1]}">{esc(c7[0])}</td>'
                f'<td class="{c30[1]}">{esc(c30[0])}</td>'
                f'<td class="{call[1]}">{esc(call[0])}</td>'
                f"<td>{_rs(lo.price_pkr)}<br><span class=\"muted\">{lo.day.isoformat()} · {esc(lo.store)}</span></td>"
                f"<td>{_rs(hi.price_pkr)}<br><span class=\"muted\">{hi.day.isoformat()} · {esc(hi.store)}</span></td>"
                "</tr>"
            )
        parts.append(
            '<div class="card"><strong>What changed</strong>'
            "<table><tr><th>Series</th><th class=\"num\">Current lowest</th>"
            "<th class=\"num\">Current median</th><th>vs 7 days</th>"
            "<th>vs 30 days</th><th>All-time</th><th>Lowest ever</th>"
            "<th>Highest ever</th></tr>" + "".join(rows) + "</table>"
            + "".join(
                f'<p class="note">{esc(trend_summary(s))}</p>' for s in series_list
            )
            + '<p class="note">Down = cheaper (green), up = pricier (red). '
            "Changes compare daily medians; condition buckets and "
            "store/community sources are never merged.</p></div>"
        )

        # Data table, newest first. Band vs that series' current median.
        current_median = {
            s.series_key: (s.current.median_pkr if s.current else None)
            for s in series_list
        }
        table_rows = []
        for point in sorted(points, key=lambda p: (p.day, p.price_pkr), reverse=True):
            median = current_median.get(point.series_key)
            band = band_for(point.price_pkr, median) if median else "—"
            table_rows.append(
                "<tr>"
                f"<td>{point.day.isoformat()}</td>"
                f"<td>{esc(point.store)}</td>"
                f"<td>{esc(point.source)}</td>"
                f"<td>{esc(point.condition)}</td>"
                f'<td class="num">{_rs(point.price_pkr)}</td>'
                f"<td>{esc(band)}</td></tr>"
            )
        parts.append(
            '<div class="card"><strong>All checks</strong>'
            "<table><tr><th>Date</th><th>Store / seller</th><th>Source</th>"
            "<th>Condition</th><th class=\"num\">Price</th>"
            "<th>Band vs current median</th></tr>"
            + "".join(table_rows)
            + "</table></div>"
        )

    parts.append("</body></html>")
    return "\n".join(parts)


def generate_chart(
    store: PriceStore, part_id: str, out_path: str | Path, sample: bool = False
) -> Path:
    part = get_part(part_id)
    points = load_history(store, part_id)
    html_text = render_chart_html(part, points, store.latest_verdicts(part_id), sample=sample)
    out = Path(out_path)
    if out.parent != Path("."):
        out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html_text, encoding="utf-8")
    return out


# ------------------------------------------------------------ sample demo

def seed_sample_history(store: PriceStore, part_id: str = "rx-580-8gb") -> int:
    """Deterministic SAMPLE history (~90 days). Invented numbers only."""
    part = get_part(part_id)
    store.upsert_part(part)
    from .pricing import Offer, verdict

    today = datetime.now(timezone.utc).date()
    stores = ["SampleStore A", "SampleStore B", "SampleStore C", "SampleStore D"]
    count = 0
    latest_offers: list[Offer] = []
    for step in range(31):  # every 3 days over 90 days
        day = today - timedelta(days=90 - step * 3)
        # Gentle downtrend with a wave: ~Rs 29,500 -> ~Rs 24,800.
        base = 29_500 - step * 155 + 650 * math.sin(step / 3.2)
        latest_offers = []
        for i, name in enumerate(stores):
            price = round((base + (i - 1.5) * 420) / 50) * 50
            offer = Offer(name, float(price), "used", f"{part.name} (sample)")
            store.add_offer(part_id, offer, checked_at=day.isoformat(), source="store")
            latest_offers.append(offer)
            count += 1
        if step % 2 == 0:  # community used, a bit cheaper, dashed series
            price = round((base - 1_150) / 50) * 50
            store.add_offer(
                part_id,
                Offer("Sample PPG seller", float(price), "used", f"{part.name} (sample)"),
                checked_at=day.isoformat(),
                source="community",
            )
            count += 1
        if step % 4 == 0:  # refurbished bucket, separate series (12-day spacing)
            price = round((base + 9_500) / 50) * 50
            store.add_offer(
                part_id,
                Offer("SampleStore F", float(price), "refurbished", f"{part.name} (sample)"),
                checked_at=day.isoformat(),
                source="store",
            )
            count += 1
    store.save_verdict(verdict(part_id, latest_offers, "used"))
    return count
