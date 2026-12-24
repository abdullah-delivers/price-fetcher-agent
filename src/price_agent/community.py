"""Continuous community-data intake — legal routes only.

Muhammad (24 Dec 2026 night): "keep the data coming from all the PPG
or Pakistani PC groups or console group on FB or insta or reddit etc".

Hard limits (communities report, 24 Dec 2026): NO scraping private
Facebook/Instagram groups, NO automating Muhammad's personal
FB/Insta/WhatsApp accounts, NO fake accounts/self-bots, NO bypassing
login walls, NO bulk scraping. Meta removed the Groups API in Apr
2024 and bans automated collection even logged-in — automating his
account risks a checkpoint/restriction/disable of *his* account.

Legal intake routes implemented here:
1. Public-indexed sweep: search-API (Exa) queries restricted to
   publicly indexed OLX / Daraz / Reddit / public FB / public Insta
   pages (tools.check_community_posts). Snippet prices only, verbatim
   validated, asking-vs-sold + staleness flagged. No direct scraping
   of OLX/Daraz (their terms ban it; search indexing is the layer).
2. Paste/screenshot import: Muhammad drops post text files into
   data/inbox/ (copied from PPG/FB/Insta/WhatsApp groups he is a
   member of, or OCR text from screenshots); import_inbox parses,
   dedupes by content hash, and imports with platform/group tagging.
3. API-if-admin: Discord bot only if a server admin invites it;
   Reddit only with already-approved API credentials. Registry rows
   say so; nothing here pretends otherwise.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

STALE_DAYS = 30
def _project_root() -> Path:
    root = Path(__file__).resolve().parents[2]
    if (root / "data").is_dir():
        return root
    # pip-installed package run from the project folder
    return Path.cwd()


PROJECT_ROOT = _project_root()
DEFAULT_SOURCES_PATH = PROJECT_ROOT / "data" / "community_sources.csv"
DEFAULT_INBOX = PROJECT_ROOT / "data" / "inbox"

# Platform word (header, filename prefix, or domain) -> source tag.
# Every community-* tag is ONE community bucket per condition
# (pricing.source_bucket); the platform shows in the evidence.
PLATFORM_SOURCE: dict[str, str] = {
    "facebook": "community-fb", "fb": "community-fb",
    "instagram": "community-insta", "insta": "community-insta",
    "ig": "community-insta",
    "reddit": "community-reddit",
    "olx": "community-olx",
    "daraz": "community-daraz",
    "whatsapp": "community-whatsapp", "wa": "community-whatsapp",
    "discord": "community-discord",
    "forum": "community-forum", "pakgamers": "community-forum",
    "community": "community",
}
DOMAIN_SOURCE: dict[str, str] = {
    "olx.com.pk": "community-olx",
    "daraz.pk": "community-daraz",
    "reddit.com": "community-reddit",
    "facebook.com": "community-fb",
    "instagram.com": "community-insta",
    "pakgamers.com": "community-forum",
    "pakgamershub.com": "community-forum",
}

ACCESS_TYPES = ("public-indexed", "paste-import", "screenshot-import",
                "api-if-admin")


@dataclass(frozen=True)
class CommunitySource:
    name: str
    platform: str
    url: str  # only verified URLs; blank = Muhammad fills it in
    access_type: str  # ;-separated ACCESS_TYPES
    cadence: str
    source_tag: str
    notes: str = ""


def load_community_sources(
        path: str | Path | None = None) -> list[CommunitySource]:
    csv_path = Path(path) if path else DEFAULT_SOURCES_PATH
    if not csv_path.is_file():
        return []
    rows = []
    with csv_path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            rows.append(CommunitySource(
                name=(row.get("name") or "").strip(),
                platform=(row.get("platform") or "").strip(),
                url=(row.get("url") or "").strip(),
                access_type=(row.get("access_type") or "").strip(),
                cadence=(row.get("cadence") or "").strip(),
                source_tag=(row.get("source_tag") or "community").strip(),
                notes=(row.get("notes") or "").strip(),
            ))
    return rows


def source_tag_for(word: str) -> str:
    """'facebook' / 'fb-ppg-...' / 'olx.com.pk' -> community-* tag."""
    text = (word or "").strip().lower()
    if text in PLATFORM_SOURCE:
        return PLATFORM_SOURCE[text]
    for domain, tag in DOMAIN_SOURCE.items():
        if domain in text:
            return tag
    first = re.split(r"[^a-z]+", text, maxsplit=1)[0]
    return PLATFORM_SOURCE.get(first, "community")


def content_hash(text: str) -> str:
    """Stable hash of normalised post text (repost/bump dedupe)."""
    normalised = re.sub(r"\s+", " ", text.strip().lower())
    return hashlib.sha256(normalised.encode()).hexdigest()


_HEADER_RE = re.compile(
    r"^(source|platform|group|url|date|seller|screenshot)\s*:\s*(.+)$",
    re.IGNORECASE)


def parse_post_block(text: str) -> tuple[dict[str, str], str]:
    """Split optional metadata header lines from the post body.

    Muhammad (or a screenshot OCR note) can head a pasted post with:
        Source: facebook
        Group: PPG Pakistan PC Gamers Buy & Sell
        URL: https://...   (only if he copied it)
        Date: 2026-12-24
        Seller: name
    Headers are metadata, never part of the price/match evidence body.
    """
    meta: dict[str, str] = {}
    lines = text.strip().splitlines()
    body_start = 0
    for index, line in enumerate(lines[:8]):
        match = _HEADER_RE.match(line.strip())
        if match:
            meta[match.group(1).lower()] = match.group(2).strip()
            body_start = index + 1
        elif line.strip() == "" and meta:
            body_start = index + 1
        else:
            break
    return meta, "\n".join(lines[body_start:]).strip()


def split_posts(text: str) -> list[str]:
    """One file may hold many posts separated by a line of ---."""
    blocks = re.split(r"^\s*-{3,}\s*$", text, flags=re.MULTILINE)
    return [block.strip() for block in blocks if block.strip()]


def parse_posted_date(value: str) -> date | None:
    text = (value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(
            text.replace("Z", "+00:00")).date()
    except ValueError:
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            return None


def is_stale(posted: date | None, today: date | None = None) -> bool:
    if posted is None:
        return False
    return ((today or datetime.now(timezone.utc).date()) - posted).days > STALE_DAYS


MAX_PUBLIC_QUERIES = 8  # quota guard: Exa searches per part check


def seller_aliases(part) -> list[str]:
    """How Pakistani sellers actually write the part (v17).

    Catalog names ("AMD Radeon RX 580 8GB") are NOT how FB/OLX
    sellers write listings ("RX580 8GB graphic card", "580 8gb").
    Quoting the full catalog name in a site: query (v13-v16)
    returned almost nothing indexed — that was a real cause of
    zero Facebook prices. Aliases: short name, compact model,
    bare model + category word.
    """
    paren = re.search(r"\(([^)]+)\)", part.name)
    name = re.sub(r"\s*\([^)]*\)", "", part.name).strip()
    short = name
    for prefix in ("NVIDIA GeForce ", "AMD Radeon ", "AMD ",
                   "Intel Core ", "Intel "):
        if short.startswith(prefix):
            short = short[len(prefix):]
            break
    short = short.replace(" (any brand)", "").strip()
    aliases = [short]
    if paren and part.category == "console":
        aliases.insert(0, paren.group(1).strip())
    # Compact model: RX 580 -> RX580, GTX 1050 Ti -> GTX1050Ti,
    # Ryzen 5 2600X stays spaced (sellers space it), i5-4590 -> i5 4590.
    compact = re.sub(r"^(RX|GTX|RTX)\s+", r"\1", short)
    compact = re.sub(r"\s+(Ti|XT|XTX|GRE|Super)\b", r"\1", compact)
    compact = compact.replace("i5-", "i5 ").replace("i7-", "i7 ")
    if compact != short:
        aliases.append(compact)
    # Bare model for GPUs: "580 8GB graphic card" (sellers drop RX).
    if part.category == "gpu" and part.vram_gb:
        model = re.sub(r"^(RX|GTX|RTX)\s*", "", short)
        aliases.append(f"{model} graphic card")
    elif part.category == "cpu":
        aliases.append(f"{short} processor")
    elif part.category == "motherboard":
        # Sellers: "A320 motherboard", "Gigabyte A320M", "B450M DS3H".
        chip = short.split()[0]
        aliases.append(f"Gigabyte {chip}M motherboard")
        aliases.append(f"{chip}M motherboard")
    # Dedupe, keep order.
    seen, out = set(), []
    for alias in aliases:
        if alias and alias.lower() not in seen:
            seen.add(alias.lower()); out.append(alias)
    return out


def public_queries(part) -> list[dict]:
    """Queries for publicly indexed community posts (v17 redesign).

    Only public pages a search engine already indexed — private
    groups/Marketplace login wall never appear here and are never
    scraped. Fixes vs v13-v16 (zero FB yield):
    - NO site: operators and NO quoted full catalog name: Exa is
      semantic search; includeDomains already restricts the domain,
      and site:/quotes polluted the query so FB returned ~nothing.
    - Seller-style aliases (RX580, 580 8GB graphic card) + city and
      "for sale" terms sellers actually use.
    - Facebook queries ask for more results (10) within the same
      8-query quota guard; other sources 5.
    """
    aliases = seller_aliases(part)
    short = aliases[0]
    compact = aliases[1] if len(aliases) > 1 else short
    bare = aliases[-1]
    fb_note = ("PUBLIC indexed FB posts/listings only — private "
               "groups/Marketplace login wall are paste-import")
    specs = [
        (f"facebook marketplace {compact} Lahore Karachi price",
         "facebook.com", "community-fb", fb_note, 10, "Facebook"),
        (f"{short} for sale Pakistan price",
         "facebook.com", "community-fb", fb_note, 10, "Facebook"),
        (f"{bare} for sale Lahore Pakistan",
         "facebook.com", "community-fb", fb_note, 10, "Facebook"),
        # Reddit (v17, Muhammad: r/PakGamers WTS posts gave zero):
        # v16 query was quoted full catalog name + site:reddit.com —
        # sellers title posts "[WTS] RX580 8GB - PKR 24,500 (Lahore)".
        (f"site:reddit.com/r/PakGamers WTS {short} price",
         "reddit.com", "community-reddit",
         "public indexed WTS posts only", 10, "Reddit"),
        (f"r/PakGamers selling {compact} Lahore Karachi PKR",
         "reddit.com", "community-reddit",
         "public indexed WTS posts only", 10, "Reddit"),
        (f"{short} for sale price Pakistan",
         "olx.com.pk", "community-olx",
         "public indexed pages only", 5, "OLX"),
        (f"{short} price Pakistan",
         "daraz.pk", "community-daraz",
         "public indexed pages only", 5, "Daraz"),
        (f"{short} for sale Pakistan price",
         "instagram.com", "community-insta",
         "PUBLIC posts only — private accounts are paste-import",
         5, "Instagram"),
    ]
    assert len(specs) <= MAX_PUBLIC_QUERIES
    return [{"query": query, "domain": domain, "source_tag": tag,
             "note": note, "max_results": max_results,
             "source_label": label}
            for query, domain, tag, note, max_results, label in specs]


_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
_TEXT_SUFFIXES = {".txt", ".md"}


def import_inbox(tools, inbox_dir: str | Path | None = None) -> dict:
    """Import every post file Muhammad dropped in data/inbox/.

    - .txt/.md: one post, or many separated by --- lines. Optional
      metadata headers per post (see parse_post_block). Filename
      prefix sets the platform when no header does
      (fb-..., insta-..., reddit-..., olx-..., whatsapp-...).
    - screenshots (.png/.jpg/...): reported as pending OCR text —
      never guessed. He pastes the screenshot's text (or an OCR note
      naming the file) as a .txt and it imports like any post.
    - Dedupe by content hash against the DB: reposts/bumps and
      re-dropped files are skipped, counted, not double-saved.
    - Fully processed files move to inbox/processed/ with a JSON
      report; files with any unparseable post move to inbox/failed/
      so he can fix and re-drop them. Nothing is silently dropped.
    """
    inbox = Path(inbox_dir) if inbox_dir else DEFAULT_INBOX
    inbox.mkdir(parents=True, exist_ok=True)
    processed_dir = inbox / "processed"
    failed_dir = inbox / "failed"
    processed_dir.mkdir(exist_ok=True)
    failed_dir.mkdir(exist_ok=True)

    report: dict = {
        "inbox": str(inbox), "files": [], "imported": 0,
        "duplicates_skipped": 0, "unparseable": 0, "pending_ocr": [],
    }
    for path in sorted(inbox.iterdir()):
        if path.is_dir() or path.name.startswith("."):
            continue
        if path.suffix.lower() in _IMAGE_SUFFIXES:
            report["pending_ocr"].append(path.name)
            continue
        if path.suffix.lower() not in _TEXT_SUFFIXES:
            continue
        if path.name.lower() == "readme.md":
            continue
        file_report: dict = {"file": path.name, "posts": []}
        text = path.read_text(encoding="utf-8", errors="replace")
        file_failed = False
        for block in split_posts(text):
            meta, body = parse_post_block(block)
            digest = content_hash(body)
            if tools.store.seen_post(digest):
                report["duplicates_skipped"] += 1
                file_report["posts"].append(
                    {"status": "duplicate_skipped", "hash": digest[:12]})
                continue
            source = source_tag_for(
                meta.get("source") or meta.get("platform") or path.name)
            result = tools.import_community_post(
                body, source=source, group=meta.get("group", ""),
                url=meta.get("url", ""), seller=meta.get("seller", ""),
                posted_date=meta.get("date", ""), origin=path.name)
            if "error" in result:
                report["unparseable"] += 1
                file_failed = True
                file_report["posts"].append({
                    "status": "unparseable", "error": result["error"],
                    "candidates": result.get("candidates", []),
                    "preview": body[:120]})
            elif result.get("duplicate"):
                report["duplicates_skipped"] += 1
                file_report["posts"].append(
                    {"status": "duplicate_skipped", "hash": digest[:12]})
            else:
                report["imported"] += 1
                file_report["posts"].append({
                    "status": "imported", "part_id": result["part_id"],
                    "price_pkr": result["offer"]["price_pkr"],
                    "source": result["offer"]["source"],
                    "group": result.get("group", ""),
                    "city": result.get("city", ""),
                    "sold": result.get("sold", False),
                    "stale": result.get("stale", False)})
        destination = (failed_dir if file_failed else processed_dir) / path.name
        if destination.exists():  # re-drop with same name: keep both
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
            destination = destination.with_name(
                f"{path.stem}-{stamp}{path.suffix}")
        path.rename(destination)
        file_report["moved_to"] = str(destination)
        report["files"].append(file_report)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    report_path = processed_dir / f"import-report-{stamp}.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    report["report_path"] = str(report_path)
    return report
