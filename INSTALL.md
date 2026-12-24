# Install Price Fetcher Agent (2 minutes)

Anyone can install this. No coding, no commands to type on Windows.
The app runs **only on your computer** (127.0.0.1) and is
**stdlib-only** — after Python, there is nothing else to download.

## Windows (easiest)

1. Download the zip (`price-fetcher-agent-v18.zip`) or clone the repo.
2. Right-click the zip → **Extract All** (do not run it inside the zip).
3. Open the extracted `price-fetcher-agent` folder.
4. Double-click **`install.bat`**.
   - It checks for Python 3.11+. If missing, it asks before installing
     Python 3.12 with winget — nothing changes without your **Y**.
   - It creates a private `.venv`, checks the app, prepares `.env`
     (never overwriting an existing one), puts a
     **"Price Fetcher Agent"** shortcut on your Desktop, and launches.
5. Your browser opens the app in **Connected mode — AI + Facebook
   search on, no keys needed** (hosted proxy shipped). Nothing to
   paste, no signup. If the proxy is down, it falls back to
   **Free mode** automatically.
6. Press **Check Starter Pack** and watch the graphs.

Next time: double-click the Desktop shortcut or `start-agent.bat`.

> Windows SmartScreen may warn about `install.bat` because it is a
> downloaded script: click **More info → Run anyway**. The script only
> does the steps listed above — open it in Notepad to read it first.

## Mac / Linux

```sh
git clone https://github.com/abdullah-delivers/price-fetcher-agent.git
cd price-fetcher-agent
./install.sh        # checks Python, creates .venv + .env, launches
./start-agent.sh    # start again later
```

Needs Python 3.11+ (`python3 --version`). Mac: `brew install python@3.12`
if missing. Linux: your distro's `python3` + `python3-venv` package.

## Modes — no keys needed (v18)

| Mode | Badge | What works |
|---|---|---|
| **Connected** (default, hosted proxy shipped) | "Connected — AI + Facebook search on, no keys needed" | Everything, incl. agent brain + Facebook/community search — still no keys for you |
| **Free mode** (fallback if proxy down/limit reached) | "Free mode — no keys needed" | Store sweep, Starter Pack (stores; community skipped with a note), fast price answers, paste-import, graphs/charts, alerts |
| **Your keys active** (optional) | "Your keys active" | Everything on your own free quota |

Unlock is optional: click **Unlock AI brain + Facebook search**
to paste a hosted-proxy URL (no key needed) or your own free
[OpenRouter](https://openrouter.ai/keys) /
[Exa](https://dashboard.exa.ai/api-keys) keys. They are saved
only to the local `.env`, take effect immediately, and are never
shown again or uploaded. Hosts: deploy the proxy once — see
[proxy/README.md](proxy/README.md).

**Never share your keys** in chat, screenshots, or GitHub. `.gitignore`
already blocks `.env` from being committed.

## Requirements

- Windows 10/11, macOS, or Linux
- Python 3.11 or newer (installer helps on Windows)
- Any modern browser; internet only for live price checks

## Troubleshooting

| Problem | Fix |
|---|---|
| "Python was not found" | Run `install.bat` / `./install.sh`; on Windows tick **Add python.exe to PATH** when installing Python, then re-run |
| SmartScreen warning | **More info → Run anyway** (read `install.bat` in Notepad first if unsure) |
| Browser did not open | Open http://127.0.0.1:8765/ yourself; if the port was busy the app uses the next free one — check the black window for the exact address |
| "ports 8765-8774 are all busy" | Close other copies of the app (black windows), then start again |
| "Free mode" badge | Proxy down/limit reached — app still works, no keys needed. Try later, or use **Unlock AI brain + Facebook search** for own free keys |
| Proxy unavailable note | Hosted proxy is down/limit reached; app falls back to Free mode. Try later or paste your own free keys via Unlock |
| Extracted into a nested folder | If you see `price-fetcher-agent\price-fetcher-agent`, use the inner folder — or re-extract and choose **Replace** |
| Prices empty for a part | Normal until checked: press **Check Starter Pack** or **Check Community**; history builds over days |

## Update to a new version

Extract the new zip **into** your existing `price-fetcher-agent`
folder and choose **Replace the files in the destination**.
Your `.env` keys and price history (`data/prices.db`) are preserved.

## Uninstall

Delete the `price-fetcher-agent` folder and the Desktop shortcut.
Nothing is installed system-wide except Python itself (if you chose
to install it) and the `.venv` inside the folder.

## Screenshots (for submission)

Placeholders — add before submitting:
`screenshots/01-install.png`, `screenshots/02-free-mode-badge.png`,
`screenshots/03-starter-pack-graph.png`,
`screenshots/04-details-window.png`, `screenshots/05-geralt-card.png`.
