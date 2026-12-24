# Community inbox — drop posts here

Copy sale posts from PPG / Pakistani PC groups / console groups
(Facebook, Instagram, Reddit, WhatsApp — groups **you** are a member
of) into `.txt` or `.md` files in this folder, then run:

```bash
PYTHONPATH=src python3 -m price_agent import-inbox
```

Rules the agent follows: it never logs into or automates your
Facebook/Instagram/WhatsApp accounts and never scrapes private
groups (Meta bans automated collection; your account would be at
risk). You paste, the agent extracts part / price / city / condition.

## File format

- One post per file, or many posts in one file separated by a line
  containing only `---`.
- Filename prefix sets the platform: `fb-ppg-2026-12-24.txt`,
  `insta-sellers.txt`, `reddit-pakgamers.txt`, `olx-rx580.txt`,
  `whatsapp-group.txt`.
- Optional header lines at the top of each post:

```
Source: facebook
Group: PPG Pakistan PC Gamers Buy & Sell
Date: 2026-12-24
Seller: seller name
WTS Sapphire RX 580 8GB used, price Rs 26,500, Lahore, deal via admin
```

- Screenshots: the agent does not guess OCR. Paste the screenshot's
  text into a `.txt` file (note the screenshot filename in a
  `Screenshot:` header if you want). Image files left here are
  reported as pending OCR text.
- Duplicates (same post re-dropped / bumped) are skipped by content
  hash. Posts older than 30 days and sold posts are saved as
  evidence but excluded from the current verdict.
- Processed files move to `processed/` with a JSON report; files
  with an unparseable post move to `failed/` so you can fix them.
