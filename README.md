# Price Fetcher Agent

A Python **agent** that checks the Pakistan market for the **same** PC
component and decides what price is good — store prices, Facebook
Marketplace / public groups, OLX, Daraz and Reddit, shown as
median-by-bucket graphs. The LLM plans and calls tools; deterministic
Python validates everything and computes the verdict. **The LLM never
invents a price** — every price is extracted verbatim from a fetched
page or a post you paste.

## Install in 2 minutes

**Windows (zip, no commands):**

1. Download the zip, right-click → **Extract All**.
2. Open the folder, double-click **`install.bat`** — it checks Python
   (asks before installing 3.12), sets up the app, adds a Desktop
   shortcut and launches it in your browser.
3. Press **Check Starter Pack**.

**Mac / Linux (or git clone):**

```sh
git clone https://github.com/abdullah-delivers/price-fetcher-agent.git
cd price-fetcher-agent
./install.sh        # Windows clone: install.bat
```

Requirements: Python 3.11+ only — the app is **stdlib-only**.
Full guide, troubleshooting and uninstall: **[INSTALL.md](INSTALL.md)**.
Update by extracting a new zip into the same folder and choosing
Replace — your keys and price history survive.

**No keys needed.** The app opens in **Connected mode** via the
hosted proxy — AI brain + Facebook/community search on, still no
keys for you. If the proxy is down or its daily limit is reached,
it falls back to **Free mode** (store sweep, Starter Pack, fast
price answers, paste-import, graphs, history). Your own free keys
are optional via **Unlock AI brain + Facebook search**; they stay
in your local `.env` and are never shown.

## How to use

- **Check Starter Pack** — checks 14 basic parts (i5 4th gen, H81,
  GTX 1050 Ti, RX 570/580, Ryzen 5 2600/2600X, RAM, PSU, monitor,
  mouse, RTX 5060 Ti) across stores + community, then shows a
  completion card with a price graph — and Geralt. Click him.
- **Component picker** — search all **197 parts** (CPUs, GPUs, RAM,
  boards, PSUs, monitors, peripherals, consoles). The summary shows
  median bars per bucket and the **community cheapest** price.
- **View details** — opens a separate window with full verdicts,
  offers with links, price distribution and history chart.
- **Ask Agent** — e.g. *"what the price of the 2600 x amd"*,
  *"xbox prices"*, *"price of 5 2600 with a320 gigabyte"*
  (bundle total) or *"tell me about RX 6800xt"*. Simple, family
  and bundle questions answer instantly with a table + graph.
  **Random component not in the catalog?** Ask anyway — e.g.
  *"price of Logitech G29 steering wheel"* — the agent checks
  stores + Reddit/OLX/Daraz + indexed search live, shows verbatim
  listings with lowest/median/range (variant not verified), and
  saves it as a custom part under Custom in the picker.
  Rows with 1–2 saved offers show their real range (low
  confidence / single offer) instead of a dash — a verdict needs
  3+ offers in the same bucket — and **Check** / **Check all
  shown variants** fetch fresh prices per row;
  complex ones use the agent tool loop, capped at ~35 seconds and
  always summarising whatever it gathered.
- **Check Community** — Facebook Marketplace/public groups +
  Reddit r/PakGamers WTS + OLX/Daraz, seller-style queries
  (RX580, 25k), with **per-source diagnostics**: found / saved /
  rejected + reasons per source, never a silent zero.
- **Import Post** — paste a Facebook/PPG/OLX/WhatsApp sale post;
  the agent extracts part, price, condition and city.
- **Price Alert** — set a target price per component.

New / used / tray / refurbished and store / dealer / community
buckets are **never mixed** — each gets its own median and verdict
(Excellent / Good / Fair / High / Overpriced).

## Features

- 197-part catalog (incl. A320–B660 motherboards) with exact-match
  rules (VRAM, Ti/Super/XT,
  wattage, size/Hz variants never confused)
- Facebook-first community search (Marketplace + public groups,
  Lahore/Karachi/Islamabad), then OLX/Daraz/Reddit/Instagram
- Graph results: median bars, lowest markers, distribution dots,
  price-history charts — dark theme, no external libraries
- SQLite memory: offers, append-only history, verdicts, alerts
- Absurd-price protection, outlier flagging, whole-PC rejection
- Roblox Geralt completion card with voice lines (zip version;
  git clones fall back to browser voice)
- Localhost only (`127.0.0.1:8765`) — nothing leaves your computer
  except the price searches you run

## Architecture

```
UI (ui.py, red/yellow, localhost)
 └─ fastpath.py   instant deterministic price/profile answers
 └─ agent.py      LLM tool-calling loop (OpenRouter, free model)
     └─ tools.py  search · fetch · extract · match · compare · chart
         ├─ catalog.py / community.py   parts + sources
         ├─ pricing.py / graphs.py      verdicts + SVG graphs
         ├─ chart.py                    price-history chart
         └─ store.py                    SQLite memory
proxy/worker.js   optional Cloudflare proxy (keys server-side)
```

## Hosted proxy (Connected mode)

So end users never create API keys, [`proxy/worker.js`](proxy/worker.js)
is hosted on free Cloudflare and shipped in `proxy_url.txt` —
keys live only as Worker secrets, with per-IP daily caps.
Deploy/operate guide: **[proxy/README.md](proxy/README.md)**.

**Assignment demo + checklist:** [docs/DEMO.md](docs/DEMO.md) · screenshots: [docs/SCREENSHOTS.md](docs/SCREENSHOTS.md)

## Legal limits

- Private Facebook/PPG groups and WhatsApp cannot be auto-read
  legally (no API; automating a personal account risks a ban) —
  those prices enter by paste-import only.
- Public listings are read via search index snippets and polite
  page fetches (robots/rate-limit respecting, backs off on 403/429).
- Asking price ≠ sold price; stale and sold posts are flagged and
  excluded from verdicts.

## Development

```sh
PYTHONPATH=src python3 -m unittest discover -s tests
```

191 tests. CLI also available: `python -m price_agent catalog |
demo | sweep <part-id> | check-community <part-id> | ui`
(with `PYTHONPATH=src`).

## About

Built by **Muhammad Abdullah Khan** as an IEC Agentic AI assignment
project — a fresh build, not the course template. Demo/sample data
is always labelled; real prices come only from live checks.
