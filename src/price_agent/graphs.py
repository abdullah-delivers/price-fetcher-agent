"""Deterministic SVG price graphs (v13) — no CDN, no JS libraries.

Muhammad: results/conclusion should be GRAPH-based so the price idea
is easy at a glance. Every graph is built in plain Python from the
same verdict data the tables use; insufficient-data buckets never
get a fake bar.
"""

from __future__ import annotations

import html
import math

from .pricing import clean_seller_label

_BAND_COLOURS = {
    "Excellent": "#22c55e", "Good": "#84cc16", "Fair": "#ffd21f",
    "High": "#ff7a1a", "Overpriced": "#ff2a3c",
}
_BUCKET_COLOURS = ["#ffd21f", "#ff2a3c", "#ff7a1a", "#c084fc",
                   "#38bdf8", "#22c55e", "#f472b6", "#a3a3a3"]


def _rs(value) -> str:
    return f"Rs {float(value):,.0f}"


def _esc(value) -> str:
    return html.escape(str(value), quote=True)


def bucket_bars_svg(verdicts: list[dict], theme: str = "dark") -> str:
    """Horizontal bars: one per ok bucket, median bar + lowest dot."""
    ok = [v for v in verdicts or []
          if v.get("status") == "ok" and v.get("median_pkr")]
    dark = theme != "light"
    text = "#f6f6f6" if dark else "#1b1b1f"
    muted = "#a9a9b3" if dark else "#6b6b74"
    track = "#2c2c34" if dark else "#f0ead8"
    if not ok:
        return ('<div class="graph-empty">No graph yet — insufficient '
                'data in every bucket, so no bar is guessed.</div>')
    width, label_w, row_h = 640, 150, 34
    height = 28 + row_h * len(ok)
    plot_w = width - label_w - 130
    scale_max = max(float(v["median_pkr"]) for v in ok) * 1.08
    rows = []
    for i, v in enumerate(ok):
        y = 24 + i * row_h
        median = float(v["median_pkr"])
        lowest = float(v.get("lowest_pkr") or median)
        colour = _BAND_COLOURS.get(v.get("lowest_band") or "",
                                   _BUCKET_COLOURS[i % len(_BUCKET_COLOURS)])
        bar_w = max(4.0, plot_w * median / scale_max)
        dot_x = label_w + plot_w * lowest / scale_max
        label = f'{v.get("condition", "")} · {v.get("source", "")}'
        rows.append(
            f'<text x="0" y="{y + 15}" fill="{text}" font-size="12">'
            f'{_esc(label)}</text>'
            f'<rect x="{label_w}" y="{y}" width="{plot_w}" height="18" '
            f'rx="5" fill="{track}"/>'
            f'<rect class="graph-bar" x="{label_w}" y="{y}" '
            f'width="{bar_w:.1f}" height="18" rx="5" fill="{colour}">'
            f'<title>{_esc(label)} median {_rs(median)}</title></rect>'
            f'<circle class="graph-lowest" cx="{dot_x:.1f}" cy="{y + 9}" '
            f'r="5" fill="#fff" stroke="#17171b" stroke-width="2">'
            f'<title>Lowest {_rs(lowest)}</title></circle>'
            f'<text x="{label_w + plot_w + 10}" y="{y + 15}" '
            f'fill="{text}" font-size="12">{_rs(median)}</text>')
    return (
        f'<svg class="price-graph" viewBox="0 0 {width} {height}" '
        f'role="img" aria-label="Median price by bucket graph">'
        f'<text x="0" y="14" fill="{muted}" font-size="11">'
        'Median by bucket · white dot = lowest offer</text>'
        + "".join(rows) + "</svg>")


def distribution_svg(verdicts: list[dict]) -> str:
    """Dot strip per bucket: every kept offer a dot, median line."""
    buckets = [v for v in verdicts or [] if v.get("offers")]
    if not buckets:
        return ('<div class="graph-empty">No offers to plot yet.</div>')
    width, label_w, row_h = 640, 150, 36
    height = 28 + row_h * len(buckets)
    plot_w = width - label_w - 40
    prices = [float(o["price_pkr"]) for v in buckets
              for o in v["offers"] if o.get("price_pkr")]
    lo, hi = min(prices), max(prices)
    span = (hi - lo) or hi or 1

    def x(price: float) -> float:
        return label_w + plot_w * (price - lo) / span if hi > lo \
            else label_w + plot_w / 2

    rows = []
    for i, v in enumerate(buckets):
        y = 24 + i * row_h
        colour = _BUCKET_COLOURS[i % len(_BUCKET_COLOURS)]
        label = f'{v.get("condition", "")} · {v.get("source", "")}'
        dots = "".join(
            f'<circle class="graph-dot" cx="{x(float(o["price_pkr"])):.1f}" '
            f'cy="{y + 12}" r="5" fill="{colour}" fill-opacity="0.85">'
            f'<title>{_esc(o.get("display_store") or clean_seller_label(o.get("store", ""), o.get("source", ""), o.get("url", "")))} '
            f'{_rs(o["price_pkr"])}</title></circle>'
            for o in v["offers"] if o.get("price_pkr"))
        median_line = ""
        if v.get("median_pkr"):
            mx = x(float(v["median_pkr"]))
            median_line = (
                f'<line class="graph-median" x1="{mx:.1f}" y1="{y}" '
                f'x2="{mx:.1f}" y2="{y + 24}" stroke="#fff" '
                f'stroke-width="2"><title>Median '
                f'{_rs(v["median_pkr"])}</title></line>')
        rows.append(
            f'<text x="0" y="{y + 16}" fill="#f6f6f6" font-size="12">'
            f'{_esc(label)}</text>'
            f'<line x1="{label_w}" y1="{y + 12}" '
            f'x2="{label_w + plot_w}" y2="{y + 12}" stroke="#3d3d47"/>'
            + dots + median_line)
    return (
        f'<svg class="price-graph" viewBox="0 0 {width} {height}" '
        'role="img" aria-label="Offer price distribution graph">'
        f'<text x="0" y="14" fill="#a9a9b3" font-size="11">'
        f'Every offer a dot · white line = median · '
        f'{_rs(lo)} – {_rs(hi)}</text>' + "".join(rows) + "</svg>")


def starter_bars_svg(parts: list[dict]) -> str:
    """Mini bars: lowest saved price per starter part (log scale)."""
    rows_data = []
    for part in parts or []:
        candidates = [part.get("lowest_store_dealer"),
                      part.get("lowest_community")]
        prices = [float(c["price_pkr"]) for c in candidates
                  if c and c.get("price_pkr")]
        if prices:
            rows_data.append((part.get("name", part.get("id", "")),
                              min(prices)))
    if not rows_data:
        return ('<div class="graph-empty">No lowest prices yet — '
                'run the Starter Pack to fill the graph.</div>')
    width, label_w, row_h = 640, 170, 24
    height = 28 + row_h * len(rows_data)
    plot_w = width - label_w - 120
    logs = [math.log10(p) for _n, p in rows_data]
    lo, hi = min(logs), max(logs)
    span = (hi - lo) or 1
    rows = []
    for i, (name, price) in enumerate(rows_data):
        y = 24 + i * row_h
        frac = 0.12 + 0.88 * (math.log10(price) - lo) / span \
            if hi > lo else 0.6
        colour = "#f5b800" if i % 2 == 0 else "#c8102e"
        rows.append(
            f'<text x="0" y="{y + 13}" fill="#1b1b1f" font-size="11.5">'
            f'{_esc(name)}</text>'
            f'<rect x="{label_w}" y="{y}" width="{plot_w}" height="15" '
            'rx="4" fill="#f0ead8"/>'
            f'<rect class="graph-bar" x="{label_w}" y="{y}" '
            f'width="{plot_w * frac:.1f}" height="15" rx="4" '
            f'fill="{colour}"><title>{_esc(name)} lowest '
            f'{_rs(price)}</title></rect>'
            f'<text x="{label_w + plot_w + 8}" y="{y + 13}" '
            f'fill="#1b1b1f" font-size="11.5">{_rs(price)}</text>')
    return (
        f'<svg class="price-graph" viewBox="0 0 {width} {height}" '
        'role="img" aria-label="Lowest price per starter part graph">'
        '<text x="0" y="14" fill="#6b6b74" font-size="11">'
        'Lowest saved price per part · log scale</text>'
        + "".join(rows) + "</svg>")


def family_bars_svg(rows: list[dict]) -> str:
    """Bars: lowest saved price per family variant (v18).

    Rows: {"name", "lowest_pkr", "median_pkr", "band"}. Variants
    with no saved price get no bar — never a guessed one. Log scale
    because a controller and a console differ by 10x.
    """
    data = [r for r in rows or [] if r.get("lowest_pkr")]
    if not data:
        return ('<div class="graph-empty">No saved prices for these '
                'variants yet — no bar is guessed.</div>')
    width, label_w, row_h = 640, 210, 30
    height = 28 + row_h * len(data)
    plot_w = width - label_w - 120
    logs = [math.log10(float(r["lowest_pkr"])) for r in data]
    lo, hi = min(logs), max(logs)
    span = (hi - lo) or 1
    out = []
    for i, r in enumerate(data):
        y = 24 + i * row_h
        price = float(r["lowest_pkr"])
        frac = 0.12 + 0.88 * (math.log10(price) - lo) / span \
            if hi > lo else 0.6
        colour = _BAND_COLOURS.get(r.get("band") or "",
                                   _BUCKET_COLOURS[i % len(_BUCKET_COLOURS)])
        name = str(r.get("name") or "")
        if len(name) > 34:
            name = name[:33] + "…"
        title = f'{r.get("name", "")} lowest {_rs(price)}'
        if r.get("median_pkr"):
            title += f' · median {_rs(r["median_pkr"])}'
        out.append(
            f'<text x="0" y="{y + 14}" fill="#f6f6f6" font-size="12">'
            f'{_esc(name)}</text>'
            f'<rect x="{label_w}" y="{y}" width="{plot_w}" height="17" '
            f'rx="5" fill="#2c2c34"/>'
            f'<rect class="graph-bar" x="{label_w}" y="{y}" '
            f'width="{plot_w * frac:.1f}" height="17" rx="5" '
            f'fill="{colour}"><title>{_esc(title)}</title></rect>'
            f'<text x="{label_w + plot_w + 10}" y="{y + 14}" '
            f'fill="#f6f6f6" font-size="12">{_rs(price)}</text>')
    return (
        f'<svg class="price-graph" viewBox="0 0 {width} {height}" '
        'role="img" aria-label="Lowest price per variant graph">'
        '<text x="0" y="14" fill="#a9a9b3" font-size="11">'
        'Lowest saved price per variant · log scale</text>'
        + "".join(out) + "</svg>")
