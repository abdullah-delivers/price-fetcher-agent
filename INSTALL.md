# Install Price Fetcher Agent (2 minutes)

Anyone can install this. No coding, no commands to type on Windows.
The app runs **only on your computer** (127.0.0.1) and is
**stdlib-only** — after Python, there is nothing else to download.

## Windows (easiest)

1. Download the zip (`price-fetcher-agent-v14.zip`) or clone the repo.
2. Right-click the zip → **Extract All** (do not run it inside the zip).
3. Open the extracted `price-fetcher-agent` folder.
4. Double-click **`install.bat`**.
   - It checks for Python 3.11+. If missing, it asks before installing
     Python 3.12 with winget — nothing changes without your **Y**.
   - It creates a private `.venv`, checks the app, prepares `.env`
     (never overwriting an existing one), puts a
     **"Price Fetcher Agent"** shortcut on your Desktop, and launches.
5. Your browser opens the app. On first run a **setup card** appears:
   paste free keys if you want them (below), or press **Skip**.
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

## Free keys (optional, 1 minute)

The app works **without keys**: store sweep, paste-import of
Facebook/PPG posts, and fast saved-price answers. Keys unlock more:

| Key | Unlocks | Get it free |
|---|---|---|
| OpenRouter | Agent brain (complex questions, full market check) | https://openrouter.ai/keys |
| Exa | Web + Facebook/community search | https://dashboard.exa.ai/api-keys |

Paste them into the setup card in the app and press **Save keys** —
they are written only to the local `.env` file, take effect
immediately (no restart), and are never shown again or uploaded.
Prefer files? Copy `.env.example` to `.env` and fill it in yourself.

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
| Keys "not set" in footer | Paste them in the setup card, or check `.env` sits next to `install.bat` (not in a nested folder) |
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
`screenshots/01-install.png`, `screenshots/02-setup-card.png`,
`screenshots/03-starter-pack-graph.png`,
`screenshots/04-details-window.png`, `screenshots/05-geralt-card.png`.
