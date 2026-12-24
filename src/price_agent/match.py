"""Deterministic title -> part matching. No LLM in the v1 core.

A listing matches a catalog part only if every mandatory token group
is present, no forbidden token is present, and (for GPUs) the VRAM
stated in the title equals the part's VRAM exactly. Ambiguous titles
(e.g. GPU with no VRAM stated) do not match — they are flagged for
human/LLM adjudication in a later step, never guessed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .catalog import CATALOG, Part

# Listings that are not the component itself, whatever the model tokens say.
GLOBAL_FORBIDDEN: tuple[str, ...] = (
    "emptybox",
    "boxonly",
    "cooleronly",
    "fanonly",
    "backplateonly",
    "bracketonly",
    "notworking",
    "faulty",
    "deadcard",
    "forparts",
    "spareparts",
)

_VRAM_RE = re.compile(r"(\d{1,2})\s*gb\b", re.IGNORECASE)


def compact(text: str) -> str:
    """Lowercase and strip everything non-alphanumeric.

    "GTX 1050 Ti 4GB" -> "gtx1050ti4gb"; "i5-4570" -> "i54570".
    """
    return re.sub(r"[^a-z0-9]", "", text.lower())


def stated_vram_gb(title: str) -> int | None:
    """VRAM stated in a title, e.g. 'RX 580 8GB' -> 8. None if unstated."""
    match = _VRAM_RE.search(title)
    return int(match.group(1)) if match else None


@dataclass(frozen=True)
class MatchResult:
    part_id: str
    matched: bool
    reason: str


_CHIPSET_RE = re.compile(r"^[abhx]\d{3}$")


def _present(token: str, text: str) -> bool:
    """Token in compact text; chipset tokens need a real mention.

    "rx570" (GPU) contains "x570" (motherboard chipset) — that
    occurrence is the GPU model, not a board. Brand-glued boards
    ("gigabytea320m") still count.
    """
    start = 0
    while True:
        i = text.find(token, start)
        if i < 0:
            return False
        if _CHIPSET_RE.match(token) and i > 0 and text[i - 1] == "r" \
                and token[0] == "x":
            start = i + 1
            continue
        return True


def match_title(title: str, part: Part) -> MatchResult:
    """Decide whether a listing title is exactly this part."""
    text = compact(title)

    for token in GLOBAL_FORBIDDEN:
        if token in text:
            return MatchResult(part.id, False, f"rejected: listing looks like '{token}' (not a working component)")

    for token in part.forbidden:
        if _present(token, text):
            return MatchResult(part.id, False, f"rejected: forbidden token '{token}' means a different variant")

    for group in part.mandatory:
        if not any(_present(token, text) for token in group):
            wanted = " or ".join(group)
            return MatchResult(part.id, False, f"no match: missing mandatory token ({wanted})")

    if part.vram_gb is not None:
        vram = stated_vram_gb(title)
        if vram is None:
            return MatchResult(
                part.id,
                False,
                f"ambiguous: VRAM not stated in title (need {part.vram_gb}GB) — needs adjudication",
            )
        if vram != part.vram_gb:
            return MatchResult(
                part.id,
                False,
                f"rejected: title states {vram}GB, part is {part.vram_gb}GB",
            )

    return MatchResult(part.id, True, "exact match: all mandatory tokens present, no forbidden variant")


def match_against_catalog(title: str) -> list[MatchResult]:
    """Match a title against every catalog part; returns only matches."""
    return [r for part in CATALOG if (r := match_title(title, part)).matched]
