# Price Fetcher Agent

A Python **agent** — LLM brain + tools + memory + graph output — that
checks the Pakistan market for the **same** PC component and decides
what price is good: store prices, Facebook Marketplace / public group
listings, OLX/Daraz/Reddit, with median-by-bucket graphs. The model
plans and calls tools; deterministic Python validates every argument
and computes the verdict. **The LLM never invents a price** — every
price is extracted verbatim from a fetched page or a pasted post.

## Install in 2 minutes (anyone)

**Option A — zip (Windows, no commands):**
1. Download `price-fetcher-agent-v15.zip`, right-click → **Extract All**.
2. Open the folder, double-click **`install.bat`** — it checks Python
   (asks before installing 3.12 via winget), sets up `.venv` + `.env`,
   adds a Desktop shortcut, and launches the app in your browser.
3. **No keys needed.** The app opens in **Free mode** (store sweep,
   Starter Pack, fast answers, paste-import, graphs) — or
   **Connected** with AI brain + Facebook search when the hosted
   proxy is shipped. Own free keys are optional via
   **Unlock AI brain + Facebook search**.
4. Press **Check Starter Pack**.

**Option B — git clone (Windows/Mac/Linux):**
```sh
git clone https://github.com/abdullah-delivers/price-fetcher-agent.git
cd price-fetcher-agent
install.bat        # Windows
./install.sh       # Mac / Linux
```

Requirements: Python 3.11+ only — the app is **stdlib-only**, nothing
else to download. Full guide, troubleshooting and uninstall:
**[INSTALL.md](INSTALL.md)**. Update by extracting a new zip into the
same folder and choosing Replace — keys and price history survive.

Background analysis (24 Dec 2026): there is no free open API for
Pakistani PC prices, so the plan is search-API discovery (Exa) +
polite retailer-page fetch + JSON-LD extraction + community
paste-import. Fresh project, not built inside the IEC course template.

## Status: agent core built (24 Dec 2026 night)

Built and tested: 183-part catalog (incl. 10 consoles, 24 Dec night), exact-match rules, pricing logic,
JSON-LD/meta extraction, SQLite memory (offers/history/verdicts/
alerts/watchlist), price-history charts, **agent tool layer**
(`tools.py`), **LLM tool-calling loop** (`agent.py`, OpenRouter),
deterministic `sweep` pipeline over the seed URL registry
(`data/seed_urls.csv`, 33 verified rows, 24 Dec 2026 snapshot),
community paste-import, **continuous community intake**
(sources registry + inbox import + public-indexed sweep, 24 Dec
night), and target-price alerts.

Live smoke test 24 Dec: Basit Computers H81 page fetched politely and
extracted Rs 6,000 via JSON-LD end-to-end; CZONE returned 403 to the
agent UA and the agent backed off without retrying (some stores will
need search-index/registry prices or permission). `demo`/`chart-demo`
still use clearly labelled sample data.

## Catalog (183 parts)

Starter basics (kept from v1): Intel Core i5-4570 / i5-4590 / i5-4690
(4th gen), GTX 1050 2GB, GTX 1050 Ti 4GB, RX 570 4GB/8GB, RX 580
4GB/8GB, H81 motherboard (H81/H81M same chipset family; exact board
recorded), AMD Ryzen 5 2600 / 2600X, RTX 5060 Ti 8GB/16GB.

Expansion (Muhammad, 24 Dec 2026 night), counts per category:

| Category | Parts | What is in it |
|---|---:|---|
| cpu | 5 | i5 4th gen ×3, Ryzen 5 2600/2600X |
| motherboard | 1 | H81 (chipset-level) |
| gpu | 54 | GTX 10 series, RTX 20/30 series, RTX 5060 Ti, AMD RX 500, RX 6000, RX 7000 — VRAM variants separate |
| ram | 22 | DDR3 4/8GB 1333/1600; DDR4 8/16GB single + 16/32GB kits 2666/3200/3600; DDR5 16GB single + 32GB kits 4800/5200/5600/6000. Desktop DIMM only (no SODIMM/laptop/ECC/server); single stick ≠ kit |
| cooler | 6 | Stock cooler + air tower 2/3/4/6/8-pipe (6-pipe added alongside the requested 2/3/4/8 — it is also in FrameForge). AIO/liquid never matches air |
| psu | 20 | 450–850W × 80+ Bronze/Gold/Platinum, realistic combos only (no 450W Platinum, no 800/850W Bronze). Wattage and tier both exact |
| case | 5 | ATX stock, ATX gaming, Micro-ATX stock, Micro-ATX gaming, Mini-ITX |
| monitor | 16 | 22/24/27/32 inch × 1080p/1440p/4K × 60/75/100/144Hz, realistic combos only. TVs never match; panel type recorded on offer |
| mouse | 10 | Logitech G102/G304/G402/G502 Hero/G Pro X Superlight; Corsair Harpoon (wired+wireless)/Katar Pro/M65/Dark Core |
| headset | 19 | SteelSeries Arctis 1/3/5/7 + Nova 1/3/7; Logitech G331/G335/G431/G435/G733/Pro X; Corsair HS35/HS50/HS55/HS65/HS80/Void |
| keyboard | 12 | Mechanical (wired/wireless × full/TKL/60%), semi-mechanical, non-mechanical/membrane |
| chair | 3 | Gaming chair, office chair, ergonomic/mesh chair |
| console | 10 | PS4 Slim/Pro, PS5 Disc/Digital, DualSense controller, Xbox Series S/X, Xbox controller, Switch OLED/Lite. Exact variant only (disc ≠ digital ≠ Slim/Pro, S ≠ X, OLED ≠ Lite); bundles with extra controllers excluded; storage recorded on offer |

Interpretation notes: AMD **"6 series" = RX 6000** and **"700 series"
= RX 7000**. Exact-SKU parts (CPU/GPU/mouse/headset) compare
like-for-like; attribute-level parts (cooler pipes, PSU wattage+tier,
case form factor+style, monitor size+resolution+Hz, keyboard switch
type+connection+size, chair type, H81 chipset) compare any brand with
the same attributes, exact brand/model recorded on each offer. Titles
that do not state the attributes are ambiguous and do not match.

> **Open question for Muhammad:** your starter list also included
> **"csb"** — we did not guess what it means and did not invent a part
> for it. What is "csb"? It will be added to the catalog once known.

Exact-match rules: 1050 ≠ 1050 Ti, 2600 ≠ 2600X, 5060 ≠ 5060 Ti,
3060 ≠ 3060 Ti, RX 6600 ≠ 6600 XT, 8GB ≠ 16GB, RX 580 ≠ RX 590/5700,
H81 ≠ B85/Z97, DDR4 ≠ DDR5, single stick ≠ kit, 650W Gold ≠ 750W Gold
≠ 650W Bronze, 4-pipe ≠ 8-pipe ≠ AIO, 27" 1440p 144Hz ≠ 27" 1080p
144Hz, Micro-ATX gaming ≠ ATX gaming, semi-mechanical ≠ mechanical,
G502 ≠ G402. A GPU title with no VRAM stated is ambiguous and does
not match. RAM speed must be stated with MHz/MT.

Condition buckets — **new / tray / used / refurbished** — are separate
from day one and never mixed in one median (i5 4th gen / H81 /
RX 570/580 / GTX 1050 are mostly used market; RTX 5060 Ti is new).

## Setup

See **Install in 2 minutes** at the top and [INSTALL.md](INSTALL.md).
Python >= 3.11, stdlib-only, no third-party dependencies.
Everything works **keyless-first (Free mode, v15)**: store sweep,
Starter Pack (stores; community step skipped with a note), fast
price/profile answers, verdicts/graphs/charts, paste-import,
alerts, history. Unlock order per service: **your own free keys >
hosted proxy > Free mode**. The optional hosted proxy
([proxy/README.md](proxy/README.md)) lets the host deploy once on
Cloudflare with keys as server-side secrets, so end users never
create/paste keys; the app only knows the public `workers.dev`
URL in `proxy_url.txt` (empty until deployed). Own keys paste
into the Unlock card (local `.env` only, never committed).

## Assignment summary (IEC Agentic AI)

**What it does:** an LLM tool-calling agent (OpenRouter free model) that
checks Pakistan prices for the same PC component across retailer stores
and community listings (Facebook Marketplace/groups public posts, OLX,
Daraz, Reddit, Instagram), saves verbatim evidence to SQLite memory,
and concludes with **graph-based results**: median-by-bucket bars,
offer distribution dots, dark price-history chart, and a Starter Pack
lowest-price graph. Deterministic Python computes every verdict —
the LLM never invents a price.

**Architecture:** `agent.py` tool loop → `tools.py` (14 tools:
list_parts, search_web, fetch_page, extract_offer, match_part,
import_community_post, check_community_posts, save/get history,
compare_prices, make_chart, price_alert, watchlist, sources) →
`catalog.py` (183 parts, exact-match rules) + `pricing.py`
(median/outliers/bands per condition+source bucket, never mixed) +
`store.py` (SQLite) + `graphs.py`/`chart.py` (SVG) + `ui.py`
(localhost web UI, double-click `start-agent.bat`).

**Keys:** none needed. Free mode by default; hosted proxy
(`proxy/worker.js`, keys server-side only) or own free keys via
the Unlock card unlock the brain + Facebook search. Keys are
never committed and never shipped in the app.

**Facebook/community legal limits:** public-indexed snippets only
(8 bounded Exa queries/part, Facebook-first in v13). No scraping
private groups, no automating personal FB/WhatsApp accounts, no fake
accounts, no login-wall bypass. Private-group deals enter by
paste-import (Import Post tab, quick source chips).

**Screenshots:** _placeholder — add UI / completion-card / graph
screenshots here for submission._

## User interface — no commands (v15 keyless-first, 25 Dec 2026)

v15: **Free mode first-class** — mode badge ("Free mode — no keys
needed" / "Connected — AI + Facebook search on, no keys needed" /
"Your keys active"), optional Unlock card (proxy URL or own keys,
never auto-nagging), Starter Pack community step skipped with a
completion-card note in Free mode, complex questions get a
deterministic fallback + unlock hint. Optional hosted proxy in
`proxy/` (Cloudflare Worker: `/search`, `/chat`, `/health`,
per-IP daily caps 60/30, free-model allowlist, localhost CORS).
v14: one-double-click `install.bat`/`install.sh`, Desktop
shortcut, INSTALL.md. v13 below.

v13: Facebook-first community sweep (Marketplace/groups/city
queries), graph-based results everywhere (summary bars, modal
distribution, answer graph, completion-card starter graph),
Community-cheapest chip, Import Post source chips.

Muhammad asked for a user interface with a **red and yellow theme** so
he never has to type commands. Double-click **`start-agent.bat`**
(Windows; `start-agent.sh` on Linux/macOS) in the project folder. A
small window opens and your browser opens the UI automatically at
`http://127.0.0.1:8765/` (if that port is busy, the next free one is
used). Keep the small window open while using the UI; close it to
stop the agent. Nothing is installed and no internet is needed for
the page itself.

### Starter Pack completion card + Geralt voice (v7, Roblox Geralt v8)

When a Starter Pack run finishes, the old failure wall is replaced by
a white run-report card: animated score ring (checked/total), one dot
per part (gold/red check, grey ✕ if that part fully failed), three
coloured outlined capsules — **Offers saved** (gold), **Pages
skipped** (red), **Prices guessed: 0** (dark) — and skipped pages
grouped by reason (429 rate-limited / title match / no verbatim
price / other) behind a tap-to-view list. A small Roblox-style
blocky Geralt figurine stands in the card on a studded baseplate
(v8): his eyes follow your mouse, he blinks and bobs, and clicking
him (or **🔊 Hear Geralt**) plays his next dialogue line.

His voice files are included in the package
(`src/price_agent/assets/voice/geralt-1.mp3` … `geralt-6.mp3`,
pre-recorded Meta voice, smooth natural speed) and served locally by
the UI at `/voice/geralt-N.mp3` — no internet or key needed, and
nothing autoplays. **Voice: On/Off** toggle in the card is remembered
on this computer. If a voice file cannot play, the browser's own
voice is the fallback. Note: the MP3 voice files ship in the release
zip; a fresh clone of this GitHub repo does not include them, so
Geralt uses the browser-voice fallback until the zip's
`src/price_agent/assets/voice/` folder is copied in.

### Speed (v6): simple price = fast, complex = agent

Simple price questions no longer wait for the free LLM. Ask
**"what the price of the 2600 x amd"**, "price of 2600x" or
"rx 580 8gb price" in the Ask Agent box and plain Python answers in
seconds: from saved prices instantly (**Fast answer ⚡** chip with
elapsed time), or — if nothing is saved yet — by running the store
sweep + public community check directly, no model call. Comparisons,
recommendations, builds and trend questions still use the agent
brain (free model, can take about a minute; a timer counts up while
it thinks). For fresh prices on a fast answer, press **Sweep Stores**
or **Check Community**.

**v9 fast-path fix:** simple price questions for *any* catalog part
now fast-route without OpenRouter — "please let me know the price of
RX 6800xt", "6700 xt price", "3060 ti price", "3070 price", "g502
hero price", "ddr4 16gb 3200 price" all answer deterministically.
Glued suffixes (6800xt / 2060super / 7900xtx), missing brand prefix
and missing category word are understood, and VRAM may be omitted
only when that GPU family has a single VRAM variant (RX 6800 XT is
16GB-only); multi-variant families (RX 580 4/8GB, RTX 5060 Ti
8/16GB, RTX 3060 8/12GB) still require the variant stated — it is
never guessed. If a fast check finds nothing (no seed store pages
and/or no Exa key), the answer says exactly what to do: add
`EXA_API_KEY` to `.env` (copy `.env` from the previous folder if
you extracted into a new one) and press **Check Community**, or
select the part in the Components picker and paste a post in
**Import Post**.

**v10 profile + empty-answer fix:** "tell me about RX 6800xt",
"what is …", info/details questions for one catalog part now answer
deterministically too — catalog attributes only (category, VRAM,
usual conditions; no invented specs) plus the saved-price summary,
with the same live check as a price question when nothing is saved.
An ambiguous family ("tell me about rx 580") asks which variant
(4GB/8GB) instead of guessing. And if the free LLM ever returns an
empty answer, it is retried once with a nudge; a second blank shows
a deterministic **Fallback answer** (part profile / variant question
/ honest next step) — never a raw "(agent returned no answer)".

**v11 footer:** short red-gradient footer (animated top border,
pulsing logo chip, one pill row for profiles/tools, Instagram pill
removed at Muhammad's word) with the same Clean bad prices button
and key-status line.

**v12 details window + dark chart:** the main page shows only a
compact summary per component (bucket chips with median/lowest/band,
last checked); full verdict buckets, offers, flagged evidence,
price-history chart and history open in a separate details window
(modal) via **View details** or a Starter Pack row click, for any
component. The chart is dark charcoal with red/yellow series to
match the page — no white chart area.

Absurd prices are rejected everywhere: a component price must be
Rs 100–1,000,000, so phone numbers / ad ids captured from snippets
(the Rs 1.1-billion bug) never enter a verdict — old bogus rows are
flagged as rejected outliers, and the footer's **Clean bad prices**
button deletes them after a confirmation.

### Layout (v5 polish, v6 header/footer)

Red/yellow/dark theme with a price-tag logo, sticky header with
"Don't overpay for your next upgrade — check the market first." plus
quick chips for popular parts (RX 580 8GB, Ryzen 5 2600X, RTX 5060 Ti
8GB, GTX 1050 Ti — click to load that part), and a clean first
screen: **Starter Pack table + selected part's verdict**. The footer
carries Muhammad's Profiles (LinkedIn, Contra, Fiverr, GitHub) and
More tools (Email Auth Checker, GOVJOBS PK, FrameForge PC Builder,
How It Actually Operates, Instagram @emailauthchecker, Cold Email
Checklist); key status sits discreetly in the footer bottom line.
Everything else lives behind tabs — **Chart & History**, **Ask
Agent**, **Import Post**, **Price Alert**, **Community Sources** —
one open at a time, none open by default, so the page never dumps
all its data at once. Verdict cards show the lowest 5 offers with a
"Show all" toggle; outliers/out-of-stock sit behind "Flagged
evidence"; history shows the latest 10; sources and agent run
details are collapsed. Subtle fade/hover/progress animation only,
and it respects your system's reduced-motion setting. Works on
phone width too (panels stack, tables scroll sideways).

### Starter Pack — fill the basics in one press

Only parts you have checked have prices; the other catalog parts are
honestly empty until checked. The **Starter Pack** panel at the top
of the UI fixes that for the 14 basics most people start from:
i5-4570, i5-4590, H81 motherboard, GTX 1050 Ti 4GB, RX 570 8GB,
RX 580 8GB, Ryzen 5 2600, Ryzen 5 2600X, DDR4 16GB 3200, 650W Gold
PSU, 24" 1080p 144Hz monitor, Logitech G502 Hero, RTX 5060 Ti 8GB
and RTX 5060 Ti 16GB (exactly the parts with seed store URLs).

Press **Check Starter Pack** once. For each of the 14 parts, one by
one, it sweeps the live store pages, then searches public community
listings (OLX / Daraz / Reddit / public FB / Insta via Exa, about 5
searches per part). It takes a few minutes; a progress bar shows
"Checking 3/14 — … (stores…/community…)" and **Cancel** stops after
the current step. A store blocking us (e.g. 403), an Exa error, or
one part failing never stops the pack — the failure is written in
that part's row and listed plainly at the end, and the rest keep
going. In Free mode (no own Exa key, no hosted proxy) the store
sweep still runs, the community step is skipped, and the
completion card carries one clear note — not a failure wall.

The summary table is there on page load from your saved prices and
updates live during the run: Part | Lowest store/dealer | Lowest
community | Verdict | Status. Lowest prices are in-stock only and
labelled with their condition (e.g. "Rs 28,499 (used)") — buckets
are never mixed into one fake price, and a part with no data shows
"—" / "No data yet". "Good deal possible" only appears when a bucket
has a real verdict (3+ stores); otherwise it says "Insufficient
data". Click any row to open that part's full verdict cards, history
and chart. When the pack finishes it reports how many of the 14 were
checked, how many offers were saved during the run, and any failures.

What each button does:

- **Check Starter Pack**: the one-press 14-basics check described
  above, with progress and Cancel.
- **Choose a part** (left panel): search box + category filter over
  all 183 catalog parts. Clicking a part loads its verdicts, price
  history table, and chart.
- **Ask Agent (full market check)**: the LLM agent plans and uses its
  tools (search, fetch, extract, compare, chart) for the selected
  part. Takes about a minute; a spinner shows while it runs. Uses
  own OpenRouter key or the hosted proxy; in Free mode it returns
  a deterministic answer + unlock hint instead.
- **Sweep Stores (live)**: politely fetches the saved store pages for
  the part and re-computes the verdict from verbatim page prices.
- **Sweep Snapshot (dry-run)**: same verdict from the saved 24 Dec
  2026 store snapshot, no fetching — for a quick offline look.
- **Check Community (OLX/Daraz/Reddit)**: searches publicly indexed
  OLX/Daraz/Reddit/public FB/public Insta listings via Exa (own
  key or hosted proxy) and saves only verbatim, exact-match
  asking prices. Skipped honestly in Free mode.
- **Refresh Summary / View details**: reloads the compact summary; View details opens the separate window with verdict buckets, offers, dark chart and history.
- **Ask the agent anything**: free-text box. Simple price questions
  ("price of 2600x") answer fast from saved data; comparisons and
  recommendations use the agent brain. The answer (markdown tables
  render as real tables), mode chip, elapsed time, tools used, and
  cost are shown under it.
- **Import a community post**: paste a PPG / Facebook / Instagram /
  WhatsApp post, pick where it came from, press Import. Private
  groups are paste-import only — never scraped, accounts never
  automated. Duplicates are skipped automatically.
- **Price alert**: target Rs + condition for the selected part;
  checked on every sweep.
- **Community sources**: the registry of PPG/PC/console communities
  and the legal route prices come in by.

Verdict cards are per condition · source bucket (new/used/tray/
refurbished × store/dealer/community, never mixed), with median,
lowest + store + band, the offers table, and rejected outliers /
out-of-stock evidence flagged, not hidden. Fewer than 3 stores in a
bucket shows an honest "insufficient data" — no price is guessed.

Safety: the UI binds **127.0.0.1 only** (your own computer, never the
network). The mode badge/footer show only the mode label — key
values stay in `.env` (or server-side in the proxy) and are never
displayed or sent to the browser. Updating: extract a newer zip over this folder and
choose **Yes to All**; `.env` is not in the zip, so your keys and
price history stay untouched.

## Run

From the project root, without installing:

```bash
PYTHONPATH=src python3 -m price_agent catalog
PYTHONPATH=src python3 -m price_agent demo
PYTHONPATH=src python3 -m price_agent check "Sapphire RX 580 8GB"
PYTHONPATH=src python3 -m price_agent check "GTX 1050 Ti 4GB" --part gtx-1050-2gb
PYTHONPATH=src python3 -m price_agent chart-demo
PYTHONPATH=src python3 -m price_agent chart rx-580-8gb
PYTHONPATH=src python3 -m price_agent chart rx-580-8gb --db data/prices.db --out data/chart-rx-580-8gb.html
# Agent commands:
PYTHONPATH=src python3 -m price_agent sweep rx-580-8gb --dry-run   # registry snapshot, no fetching
PYTHONPATH=src python3 -m price_agent sweep rtx-5060-ti-8gb --limit 3  # polite live fetch
PYTHONPATH=src python3 -m price_agent import-post "WTS RX 580 8GB used Rs 26,500 Lahore" --source community-fb --group "PPG Pakistan PC Gamers Buy & Sell"
PYTHONPATH=src python3 -m price_agent import-inbox        # posts dropped in data/inbox/
PYTHONPATH=src python3 -m price_agent check-community rx-580-8gb   # public sweep (EXA key)
PYTHONPATH=src python3 -m price_agent sources             # community registry
PYTHONPATH=src python3 -m price_agent alert rx-580-8gb 24000 --condition used
PYTHONPATH=src python3 -m price_agent agent "Check RX 580 8GB market, verdict + chart"
PYTHONPATH=src python3 -m price_agent ui        # red/yellow web UI (or double-click start-agent.bat)
```

Or with uv (installs the package in a venv):

```bash
uv run price-agent catalog
uv run price-agent demo
```

## Tests

Stdlib `unittest` (also pytest-compatible; pytest is the `dev` extra):

```bash
python3 -m unittest discover -s tests -v
# or, if pytest is installed:
python3 -m pytest
```

## Price-history charts

`chart <part-id>` writes one self-contained HTML file (inline SVG,
no CDN/JS libraries — works offline, embeddable in FrameForge later)
showing how the component's price changed over time:

- Daily-median line per series, faint dots for individual offers,
  hover tooltips, Rs/date axes, legend.
- Series are never merged: condition buckets (new/tray/used/
  refurbished) get separate colours; store prices are solid lines,
  community (e.g. PPG) prices dashed. The `source` column is added
  to older databases by a safe automatic migration.
- "What changed" table: current lowest + median, change vs 7 days /
  30 days / all-time (Rs and %, down = green/cheaper, up = red),
  lowest/highest ever with dates, plus a deterministic trend
  sentence. A comparison is only shown when a check exists near
  that date — a 30-day-old point is never labelled "7 days".
- Honest states: fewer than 2 check days = "insufficient history",
  dots only, no fake line; gaps over 14 days break the line and are
  listed instead of being connected across.
- Full data table under the chart (date, store/seller, source,
  condition, price, band vs current median).

How it becomes *live*: every price check appends one row per store
to `price_history` in SQLite; re-running `chart <part-id>`
regenerates the page from the full history, so the graph grows with
each sweep. `chart-demo` seeds clearly-labelled SAMPLE history
(RX 580 8GB, ~90 days, banner "SAMPLE DATA — NOT REAL PRICES") to
`data/chart-demo-rx-580-8gb.html` so the shape can be judged before
live data exists. Generated HTML under `data/` is gitignored.

## Community intake — PPG / PC groups / console groups (legal routes only)

Muhammad (24 Dec 2026 night): *"keep the data coming from all the PPG
or Pakistani PC groups or console group on FB or insta or reddit
etc"*. Registry: `data/community_sources.csv` (21 sources — PPG,
PPG Buy & Sell, Pakistani PC Garage, Pakistan Tech Arena, Graphics
Card Buy And Sell, Marketplace, PakGamers forum/Hub, r/PakGamers,
r/pakistan, OLX, Daraz, WhatsApp groups, PPG/PakGamers Discord,
Instagram seller pages, generic PS/Xbox/Switch console groups).
URLs are only filled where verified in the 24 Dec research; blank =
Muhammad supplies the exact group/handle. `sources` CLI lists them.

**Honest access table — what flows automatically vs paste-import:**

| Route | Sources | How |
|---|---|---|
| Automatic (own EXA key or hosted proxy) | OLX, Daraz, Reddit, **public** FB posts, **public** Insta seller pages | `check-community <part-id>` / agent tool `check_community_posts`: site-restricted search-API queries over pages search engines already indexed. Snippet price must be verbatim + exact-match before saving; asking ≠ sold; >30 days = stale evidence only. No direct OLX/Daraz scraping (their terms ban it). |
| Paste / screenshot import | PPG, PPG Buy & Sell, PC Garage, Graphics Card group, Marketplace, WhatsApp groups, private Insta, console FB groups | Muhammad copies posts (he is the member) into `data/inbox/*.txt` — one post or many separated by `---`, optional `Source:/Group:/Date:/Seller:` headers, filename prefix sets platform (`fb-…`, `insta-…`, `whatsapp-…`) — then `import-inbox`. Screenshots: paste the OCR text; images left in the inbox are reported pending-OCR, never guessed. |
| API-if-admin only | Discord servers, Reddit API | Discord bot only if a server admin invites it; Reddit closed new API access 31 Oct 2026 (only pre-approved credentials work). |
| Never | Private FB/Insta groups, Marketplace feed, WhatsApp groups | No scraping, no fake accounts/self-bots, no login-wall bypass, **never automating Muhammad's personal FB/Insta/WhatsApp** — Meta removed the Groups API (Apr 2024) and bans automated collection even logged-in; enforcement risks checkpoint/restriction/disable of *his* account. |

Mechanics: platform-tagged sources (`community-fb`, `community-insta`,
`community-reddit`, `community-olx`, `community-daraz`,
`community-whatsapp`, `community-discord`, `community-forum`) all
share **one community bucket per condition** — platform/group/city
show in the evidence, medians never split by platform and never mix
with store/dealer. Inbox import dedupes by content hash (reposts,
bumps, re-dropped files skipped), moves processed files to
`data/inbox/processed/` with a JSON report, unparseable files to
`data/inbox/failed/` for fixing. Whole-PC/build posts are rejected
unless the part is priced alone. Inbox drops are gitignored (seller
names/links never committed).

### Scheduler design (not created — Muhammad approves first)

Daily, on his laptop (Windows Task Scheduler) or here (cron), once
keys are in `.env`:

```
# ~11:00 PKT daily: store sweep + public community sweep per watchlist part
PYTHONPATH=src python3 -m price_agent sweep rx-580-8gb
PYTHONPATH=src python3 -m price_agent check-community rx-580-8gb
# whenever posts are dropped in data/inbox/ (or same daily job):
PYTHONPATH=src python3 -m price_agent import-inbox
# then regenerate charts / check alerts for changed parts
PYTHONPATH=src python3 -m price_agent chart rx-580-8gb
```

Windows: Task Scheduler → daily trigger → action `python -m
price_agent …` with working directory = project root (`.env` stays
local). Linux/cron equivalent: `0 11 * * * cd ~/price-fetcher-agent
&& PYTHONPATH=src python3 -m price_agent import-inbox && …`.
Search-quota guard: public sweep is 5 queries/part/day; keep the
daily watchlist small (Exa free ≈2,500 searches/month). **No cron or
scheduled job has been created** — that needs Muhammad's approval.


## Pricing logic

- One in-stock offer per store, per condition bucket; verdict needs
  ≥ 3 stores, else "insufficient data" (no price guessed).
- Outliers outside 0.7×–1.4× the median are rejected and flagged.
- Reference = median of kept offers. Bands vs median: ≤0.92
  Excellent · 0.92–0.97 Good · 0.97–1.03 Fair · 1.03–1.08 High ·
  >1.08 Overpriced. Lowest >10% below second-lowest = verify first.

## Agent architecture

```
Muhammad goal
  -> agent.py   LLM loop (OpenRouter, pinned :free tools model,
                max_steps, 429 backoff, usage logged)
  -> tools.py   list_parts / read_watchlist / search_web (Exa) /
                fetch_page (allowlist+robots+delay, stop 403/429) /
                extract_offer (verbatim price + exact match) /
                match_part / import_community_post /
                save_history (evidence_id only) / get_history /
                compare_prices (Python verdict) / make_chart /
                price_alert
  -> memory     SQLite offers + append-only price_history +
                verdicts + alerts + watchlist (data/prices.db)
  -> output     verdict per condition+source bucket (store-new /
                dealer-used / community-used never mixed),
                evidence links, price-history chart HTML

Deterministic fallback (no LLM key): `sweep <part-id>` runs the same
tools in fixed order over seed registry URLs. `--dry-run` uses the
24 Dec 2026 registry snapshot and is labelled not-live; out-of-stock
rows are saved as evidence and excluded from verdicts.
```

Guardrails: fetch allowlist = seed registry + known retailers +
search-result domains; robots.txt respected; per-domain delay;
403/429 stops that domain for the session; HTML is held by Python,
not sent to the model; `save_history` only accepts evidence created
by extract/import in-session, so invented prices cannot enter memory.

## Layout

```
src/price_agent/
  agent.py      LLM tool-calling loop + system prompt (the brain)
  tools.py      agent tools + schemas + guardrails + sweep pipeline
  community.py  sources registry, inbox import, public-sweep queries
  registry.py   seed URL registry loader (data/seed_urls.csv)
  catalog.py    canonical parts + mandatory/forbidden match tokens
  match.py      deterministic title -> part matching
  pricing.py    median / outliers / bands per condition+source (pure)
  extract.py    JSON-LD + meta price extraction, verbatim validation
  store.py      SQLite memory: offers/history/verdicts/alerts/watchlist
  discovery.py  search wrapper (live impl in tools.search_web)
  llm.py        model config (live loop in agent.py)
  config.py     env/.env key loading with clear errors
  chart.py      price-history HTML/SVG charts + trend sentences
  ui.py         local red/yellow web UI (127.0.0.1, stdlib http.server)
  __main__.py   CLI: ui | agent | sweep | import-post | alert | catalog |
                demo | check | chart | chart-demo
start-agent.bat Windows double-click launcher for the UI (start-agent.sh too)
data/           seed_urls.csv + community_sources.csv + inbox/ (drops gitignored)
                + prices.db/charts (gitignored)
tests/          catalog, match, pricing, extraction, chart, agent tools, UI
```

## Next steps

1. Muhammad adds OPENROUTER_API_KEY + EXA_API_KEY to local `.env`
   himself (never in chat) to switch on the LLM loop + search.
2. Grow seed registry per part (more stores = verdicts reach >=3);
   scheduled daily sweep; history feeding FrameForge.
3. Muhammad supplies: which PPG/PC/console groups he is a member of
   (exact names/links for the registry), public Instagram seller
   handles he follows, and drops first posts into data/inbox/.
   Store permission before any public/commercial launch.
