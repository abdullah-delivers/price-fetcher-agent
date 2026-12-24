# Demo + assignment checklist

## 5-minute demo (assignment)

1. **Install (1 min):** extract zip → double-click `install.bat` →
   browser opens. Mode badge shows Connected or Free — no keys
   needed either way.
2. **Family answer (30s):** Ask Agent: `xbox prices` → instant
   table of Series S / Series X / Controller with lowest saved
   price, range, graph, and per-row **Check** buttons. Empty rows
   say "no saved price yet" — press **Check all shown variants**.
3. **Community diagnostics (1 min):** select RX 580 8GB →
   **Check Community** → per-source table (Facebook / Reddit /
   OLX / Daraz: queries, found, saved, rejected) plus plain notes:
   Facebook is login-walled (paste-import), Reddit/Daraz/OLX are
   fetched directly from your machine. Zero saved is never silent —
   the reason is printed.
4. **Two-part compare (30s):** Ask Agent:
   `what the price for the 6600 and 6600xt` → both variants side
   by side, table + graph, no LLM wait.
5. **All tech stores (1 min):** **Sweep Stores (live — all tech
   stores)** → 19 stores checked in parallel, per-store
   checked/found/saved/blocked table (ZahComputers excluded: its
   terms ban scrapers).
6. **Details + mascot (1 min):** **View details** → verdict
   buckets, distribution graph, history chart. Run **Check Starter
   Pack** → white completion card with score ring; click the
   Roblox Geralt to hear his verdict line.

5. **Bundle + open-world (60s):** Ask Agent:
   `price of 5 2600 with a320 gigabyte` → both parts + labelled
   bundle total instantly. Then `price of Logitech G29 steering
   wheel Pakistan` → live internet listings (not in catalog,
   variant not verified), saved as a custom part.

Expected: simple/family/compare/bundle answers in under a second from
saved data; live checks bounded (6s per store/source, parallel,
same-day cache labelled "cached today", explicit buttons force
refresh). Prices are never invented — every saved price has a
verbatim source link; buckets (new/used/tray/refurbished ×
store/community) are never mixed; a verdict needs 3+ offers,
below that a range + low-confidence label is shown.

## Assignment checklist

- [x] Public repo, short README, one-click install (`install.bat`)
- [x] Architecture: LLM tool-calling agent + deterministic pricing
      (model never invents prices; evidence-id guard on saving)
- [x] Tools: list_parts, search_web, fetch_page, extract_offer,
      match_part, import_community_post, save/get_history,
      compare_prices, make_chart, price_alert,
      check_community_posts, list_community_sources
- [x] Keyless default + optional hosted proxy (secrets server-side)
- [x] Honest limitations below + per-source diagnostics in UI
- [ ] Screenshots: capture per [docs/SCREENSHOTS.md](docs/SCREENSHOTS.md)

