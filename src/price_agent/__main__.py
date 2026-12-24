"""CLI for the price AGENT (LLM brain + tools + memory + charts).

  agent "<goal>"            LLM tool-calling loop (own OPENROUTER_API_KEY
                            or hosted proxy; Free mode = fallback)
  sweep <part-id>           deterministic pipeline over seed registry URLs
                            (--dry-run = 24 Dec registry snapshot, not live;
                            default = polite live fetch, small limit)
  import-post "<text>"      extract a pasted PPG/FB/WhatsApp post
  import-inbox              import post files dropped in data/inbox/
  check-community <part>    public-indexed OLX/Daraz/Reddit/public
                            FB/Insta snippet sweep (own EXA key or hosted proxy; skipped in Free mode)
  sources                   community registry + legal access route
  alert <part-id> <target>  store a target-price alert
  ui                        local red/yellow web UI (double-click
                            start-agent.bat; no commands needed)
  catalog | demo | check | chart | chart-demo   (earlier commands)
"""

from __future__ import annotations

import argparse
import json
import sys

from .catalog import CATALOG, CATEGORY_ORDER, catalog_counts, get_part
from .chart import build_series, generate_chart, load_history, seed_sample_history, trend_summary
from .match import match_against_catalog, match_title
from .pricing import Offer, band_for, clean_seller_label, verdict
from .store import PriceStore
from .community import import_inbox, load_community_sources
from .tools import AgentTools


def cmd_catalog(_args: argparse.Namespace) -> int:
    counts = catalog_counts()
    print(f"Catalog: {len(CATALOG)} parts "
          f"(basics first, RTX 5060 Ti included, v2 expansion)\n")
    for category in CATEGORY_ORDER:
        parts = [part for part in CATALOG if part.category == category]
        if not parts:
            continue
        print(f"{category.upper()} ({counts[category]})")
        for part in parts:
            conditions = "/".join(part.expected_conditions)
            print(f"  {part.id:<34} {part.name}  [usually: {conditions}]")
        print()
    summary = ", ".join(f"{cat} {counts[cat]}" for cat in CATEGORY_ORDER if counts[cat])
    print(f"Total: {len(CATALOG)} parts — {summary}")
    print("\nTODO: Muhammad's \"csb\" item is not in the catalog yet — "
          "meaning unclear, not guessed.")
    return 0


# SAMPLE DATA ONLY — invented round numbers to show output shape.
# These are NOT real market prices; nothing was fetched live.
_DEMO_OFFERS: list[Offer] = [
    Offer("SampleStore A", 24_500, "used", "Sapphire RX 580 8GB (sample)"),
    Offer("SampleStore B", 26_000, "used", "MSI RX 580 8GB Armor (sample)"),
    Offer("SampleStore C", 25_000, "used", "XFX RX 580 8GB (sample)"),
    Offer("SampleStore D", 31_000, "used", "Asus RX 580 8GB (sample, pricey)"),
    Offer("SampleStore E", 12_000, "used", "RX 580 8GB (sample, suspiciously cheap)"),
    Offer("SampleStore F", 48_000, "refurbished", "RX 580 8GB refurbished (sample)"),
]


def cmd_demo(_args: argparse.Namespace) -> int:
    part = get_part("rx-580-8gb")
    print("DEMO — SAMPLE DATA ONLY (invented numbers, not real prices,")
    print("nothing fetched live). Showing the verdict output shape.\n")
    print(f"Part: {part.name}   Condition bucket: used\n")
    result = verdict(part.id, _DEMO_OFFERS, "used")
    for offer in result.kept:
        band = band_for(offer.price_pkr, result.median_pkr) if result.median_pkr else "-"
        print(f"  {clean_seller_label(offer.store, offer.source, offer.url):<16} Rs {offer.price_pkr:>8,.0f}  {band}")
    for offer in result.rejected_outliers:
        print(f"  {clean_seller_label(offer.store, offer.source, offer.url):<16} Rs {offer.price_pkr:>8,.0f}  REJECTED outlier (flagged, not hidden)")
    print("\nNote: the refurbished sample offer is a different condition "
          "bucket and never enters the used median.")
    print(f"\nVerdict: {result.message}")
    if result.verify_first:
        print("Warning: lowest is >10% below second-lowest — verify before buying.")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    title = args.title
    if args.part:
        part = get_part(args.part)
        result = match_title(title, part)
        print(f"{'MATCH' if result.matched else 'NO MATCH'}  {part.id}: {result.reason}")
        return 0 if result.matched else 1
    matches = match_against_catalog(title)
    if matches:
        for result in matches:
            print(f"MATCH  {result.part_id}: {result.reason}")
        return 0
    print("NO MATCH against any catalog part (exact-match rules; "
          "ambiguous titles are not guessed).")
    return 1


def cmd_chart(args: argparse.Namespace) -> int:
    part = get_part(args.part_id)
    out = args.out or f"data/chart-{part.id}.html"
    with PriceStore(args.db) as store:
        path = generate_chart(store, part.id, out)
        points = load_history(store, part.id)
    print(f"Chart written: {path} ({len(points)} history point(s))")
    for series in build_series(points):
        print(f"  {trend_summary(series)}")
    if not points:
        print("  Insufficient history: no checks recorded yet — chart says so honestly.")
    return 0


def cmd_chart_demo(args: argparse.Namespace) -> int:
    part = get_part("rx-580-8gb")
    out = args.out or "data/chart-demo-rx-580-8gb.html"
    with PriceStore(":memory:") as store:
        seeded = seed_sample_history(store, part.id)
        path = generate_chart(store, part.id, out, sample=True)
        points = load_history(store, part.id)
    print("CHART DEMO — SAMPLE DATA ONLY (invented history, not real prices).")
    print(f"Seeded {seeded} sample history points over ~90 days.")
    print(f"Chart written: {path} ({len(points)} history point(s))")
    for series in build_series(points):
        print(f"  {trend_summary(series)}")
    return 0



def _print_verdicts(verdicts: list[dict]) -> None:
    if not verdicts:
        print("  No offers — no verdict guessed.")
    for v in verdicts:
        print(f"  [{v['condition']} · {v['source']}] {v['message']}")
        for offer in v["offers"]:
            print(f"    {offer.get('display_store') or offer['store']:<28} Rs {offer['price_pkr']:>9,.0f}  {offer['url']}")
        for offer in v["rejected_outliers"]:
            print(f"    {offer.get('display_store') or offer['store']:<28} Rs {offer['price_pkr']:>9,.0f}  REJECTED outlier")
        for offer in v["out_of_stock_evidence"]:
            print(f"    {offer.get('display_store') or offer['store']:<28} Rs {offer['price_pkr']:>9,.0f}  out of stock (evidence, excluded)")


def cmd_sweep(args: argparse.Namespace) -> int:
    with PriceStore(args.db) as store:
        tools = AgentTools(store)
        result = tools.sweep(args.part_id, limit=args.limit,
                             dry_run=args.dry_run)
    if "error" in result:
        print(result["error"]); return 1
    print(f"Sweep {result['part_id']} — {result['mode']}; "
          f"checked {result.get('checked', 0)} seed page(s)")
    if result.get("message"):
        print(result["message"])
    _print_verdicts(result["verdicts"])
    for failure in result.get("failures", []):
        print(f"  FAILED {failure['store']}: {failure['error']}")
    for alert in result.get("alerts_triggered", []):
        print(f"  ALERT: {alert['part_id']} at Rs {alert['lowest_pkr']:,.0f} "
              f"({alert['store']}) <= target Rs {alert['target_pkr']:,.0f}")
    if result.get("chart"):
        print(f"Chart: {result['chart']['chart_path']}")
    return 0


def cmd_agent(args: argparse.Namespace) -> int:
    from .agent import run_agent
    from .config import MissingKeyError
    with PriceStore(args.db) as store:
        tools = AgentTools(store)
        try:
            result = run_agent(args.goal, tools, max_steps=args.max_steps)
        except MissingKeyError as exc:
            print(exc); return 2
    for call in result.tool_calls:
        print(f"[tool] {call['name']}({json.dumps(call['arguments'], default=str)[:160]})")
    print(result.answer)
    if result.usage:
        print(f"[usage] {result.usage}")
    return 0 if result.stopped_reason == "final_answer" else 1


def cmd_import_post(args: argparse.Namespace) -> int:
    with PriceStore(args.db) as store:
        result = AgentTools(store).import_community_post(
            args.text, source=args.source, group=args.group, url=args.url,
            posted_date=args.date)
    print(json.dumps(result, indent=2, default=str))
    return 0 if "error" not in result else 1


def cmd_import_inbox(args: argparse.Namespace) -> int:
    with PriceStore(args.db) as store:
        report = import_inbox(AgentTools(store), args.dir)
    print(f"Inbox import: {report['imported']} imported, "
          f"{report['duplicates_skipped']} duplicate(s) skipped, "
          f"{report['unparseable']} unparseable, "
          f"{len(report['pending_ocr'])} screenshot(s) pending OCR text")
    for file_report in report["files"]:
        for post in file_report["posts"]:
            if post["status"] == "imported":
                print(f"  {file_report['file']}: {post['part_id']} "
                      f"Rs {post['price_pkr']:,.0f} [{post['source']}]"
                      + (f" {post['group']}" if post["group"] else "")
                      + (" SOLD" if post["sold"] else "")
                      + (" STALE>30d" if post["stale"] else ""))
            elif post["status"] == "unparseable":
                print(f"  {file_report['file']}: UNPARSEABLE — "
                      f"{post['error']} (moved to failed/, fix + re-drop)")
    for name in report["pending_ocr"]:
        print(f"  {name}: screenshot — paste its text as a .txt file, "
              "OCR is never guessed")
    print(f"Report: {report['report_path']}")
    return 0 if report["unparseable"] == 0 else 1


def cmd_check_community(args: argparse.Namespace) -> int:
    with PriceStore(args.db) as store:
        result = AgentTools(store).check_community_posts(
            args.part_id, max_results=args.limit)
    print(json.dumps(result, indent=2, default=str))
    return 0 if "error" not in result else 1


def cmd_sources(_args: argparse.Namespace) -> int:
    rows = load_community_sources()
    print(f"Community sources ({len(rows)}) — legal routes only; "
          "private groups are paste-import, never scraped\n")
    for row in rows:
        print(f"  {row.name} [{row.platform}] {row.access_type} "
              f"· {row.cadence} · {row.source_tag}")
        if row.url:
            print(f"    {row.url}")
    return 0


def cmd_ui(args: argparse.Namespace) -> int:
    from .ui import serve_ui
    return serve_ui(db_path=args.db, port=args.port,
                    open_browser=not args.no_open)


def cmd_alert(args: argparse.Namespace) -> int:
    with PriceStore(args.db) as store:
        result = AgentTools(store).price_alert(
            args.part_id, args.target, args.condition or "")
    print(json.dumps(result, indent=2, default=str))
    return 0 if "error" not in result else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="price-agent",
        description="Price agent: LLM + tools + memory + charts for Pakistan PC prices.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("catalog", help="list starter parts")
    sub.add_parser("demo", help="pricing verdict on labelled sample offers")
    check = sub.add_parser("check", help="test a listing title against the catalog")
    check.add_argument("title", help='e.g. "Sapphire RX 580 8GB"')
    check.add_argument("--part", help="only test this part id, e.g. rx-580-8gb")
    chart = sub.add_parser("chart", help="price-history chart (HTML) for one part")
    chart.add_argument("part_id", help="catalog part id, e.g. rx-580-8gb")
    chart.add_argument("--db", default="data/prices.db", help="SQLite db path")
    chart.add_argument("--out", help="output HTML (default data/chart-<part-id>.html)")
    chart_demo = sub.add_parser(
        "chart-demo", help="chart from labelled SAMPLE history (not real prices)"
    )
    chart_demo.add_argument("--out", help="output HTML (default data/chart-demo-rx-580-8gb.html)")
    sweep = sub.add_parser("sweep", help="deterministic price sweep over seed registry URLs")
    sweep.add_argument("part_id", help="catalog part id, e.g. rx-580-8gb")
    sweep.add_argument("--limit", type=int, default=5, help="max seed pages (default 5)")
    sweep.add_argument("--dry-run", action="store_true",
                       help="use 24 Dec registry snapshot prices, fetch nothing")
    sweep.add_argument("--db", default="data/prices.db")
    agent = sub.add_parser("agent", help="LLM agent loop (needs OPENROUTER_API_KEY in .env)")
    agent.add_argument("goal", help='e.g. "Check RX 580 8GB market and chart it"')
    agent.add_argument("--max-steps", type=int, default=4)
    agent.add_argument("--db", default="data/prices.db")
    imp = sub.add_parser("import-post", help="import a pasted community post")
    imp.add_argument("text", help="post text with part + Rs price")
    imp.add_argument("--source", default="community",
                     help="community-fb|community-insta|community-reddit|"
                          "community-olx|community-whatsapp|...")
    imp.add_argument("--group", default="", help="group name, e.g. PPG Buy & Sell")
    imp.add_argument("--url", default="")
    imp.add_argument("--date", default="", help="post date YYYY-MM-DD (staleness)")
    imp.add_argument("--db", default="data/prices.db")
    inbox = sub.add_parser("import-inbox",
                           help="import post files dropped in data/inbox/")
    inbox.add_argument("--dir", default="data/inbox")
    inbox.add_argument("--db", default="data/prices.db")
    community = sub.add_parser(
        "check-community",
        help="public-indexed community snippet sweep (own EXA key or hosted proxy; Free mode skips)")
    community.add_argument("part_id")
    community.add_argument("--limit", type=int, default=5)
    community.add_argument("--db", default="data/prices.db")
    sub.add_parser("sources", help="community registry + access routes")
    alert = sub.add_parser("alert", help="target-price alert")
    alert.add_argument("part_id"); alert.add_argument("target", type=float)
    alert.add_argument("--condition", default="")
    alert.add_argument("--db", default="data/prices.db")
    ui = sub.add_parser(
        "ui", help="local web UI on 127.0.0.1 (start-agent.bat double-click)")
    ui.add_argument("--port", type=int, default=8765)
    ui.add_argument("--db", default="data/prices.db")
    ui.add_argument("--no-open", action="store_true",
                    help="do not open the browser automatically")

    args = parser.parse_args(argv)
    handlers = {
        "catalog": cmd_catalog,
        "demo": cmd_demo,
        "check": cmd_check,
        "chart": cmd_chart,
        "chart-demo": cmd_chart_demo,
        "sweep": cmd_sweep,
        "agent": cmd_agent,
        "import-post": cmd_import_post,
        "import-inbox": cmd_import_inbox,
        "check-community": cmd_check_community,
        "sources": cmd_sources,
        "alert": cmd_alert,
        "ui": cmd_ui,
    }
    try:
        return handlers[args.command](args)
    except BrokenPipeError:  # e.g. `catalog | head`
        return 0


if __name__ == "__main__":
    sys.exit(main())
