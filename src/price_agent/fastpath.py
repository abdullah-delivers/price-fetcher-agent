"""Fast deterministic price answers — no LLM for simple lookups.

Muhammad's complaint (24 Dec 2026 night): "why agent taking too much
time to aswer simple thing" — he asked "what the price of the 2600 x
amd" and waited on the free LLM tool loop (up to 8 slow free-model
calls). A simple "price of X" question does not need a model at all:
plain Python can identify the part, read saved offers from SQLite,
and compose the answer instantly. If nothing is saved yet, the
deterministic store sweep + public community check run directly.

Routing rules (conservative — when in doubt, the LLM agent runs):
- Exactly ONE catalog part confidently identified (tolerant aliases
  first, then relaxed catalog matching, then exact catalog matching).
  Relaxed matching (v9) understands how people type ANY catalog part:
  glued suffixes ("6800xt", "2060super"), brand prefix optional
  ("6700 xt", "3060 ti"), category word optional for exact-model
  parts ("g502 hero", "arctis nova 7"), bare numbers for speed/Hz/
  wattage ("ddr4 16gb 3200", "650 gold"), and VRAM optional ONLY
  when that GPU family has a single VRAM variant in the catalog
  (RX 6800 XT is 16GB-only, so no variant needs stating; RX 580
  4/8GB and RTX 5060 Ti 8/16GB still require the variant — never
  guessed), AND
- The goal is a simple price query (price/cost/rate/kitna/how much/
  cheap/good price, or just the part name), OR a part-profile query
  ("tell me about X" / "what is X" / info / details — v10, after
  "tell me about RX 6800xt" waited 27.5s on the free LLM and got an
  empty answer). Profile answers are deterministic: catalog
  attributes only (no invented specs) + saved-offer summary, with
  the same live check as a price query when nothing is saved.
  An ambiguous family ("tell me about rx 580" — 4GB or 8GB?) gets a
  fast variant question instead of a guess or an LLM wait.
- Anything comparative or analytical (compare/vs/recommend/build/why/
  trend/chart/alert/import/...) goes to the LLM loop as before.

Prices in a fast answer come only from saved verbatim offers
(compare_prices / pricing.verdict) — nothing is invented, buckets are
never mixed, and insufficient data is said honestly.
"""

from __future__ import annotations

import re

from .catalog import CATALOG, get_part
from .config import optional_key
from .match import (
    GLOBAL_FORBIDDEN,
    compact,
    match_against_catalog,
    stated_vram_gb,
)
from .proxy import proxy_configured
from .registry import seed_for

# Goals that need the LLM brain, even if a part is named.
_COMPLEX_RE = re.compile(
    r"\b(compare|comparison|vs\.?|versus|recommend\w*|suggest\w*|build|"
    r"why|trend|chart|graph|history|analy[sz]e|analysis|alert|import|"
    r"better|difference|should i|worth|future|forecast|upgrade|budget|"
    r"setup|which one|or the|between)\b",
    re.IGNORECASE,
)

# Simple price-query wording (English + Roman Urdu basics).
_SIMPLE_RE = re.compile(
    r"\b(price|prices|cost|rate|rates|kitna|kitne|kitni|how much|cheap|"
    r"cheapest|lowest|good price|qeemat|kimat|qimat|market price|"
    r"available|availability)\b",
    re.IGNORECASE,
)

_FILLER = {
    "what", "whats", "is", "the", "a", "an", "of", "for", "in", "pakistan",
    "please", "tell", "me", "amd", "intel", "nvidia", "processor", "cpu",
    "gpu", "card", "graphics", "motherboard", "board",
}

# Part-profile wording (v10): "tell me about X", "what is X",
# "info/details about X". Deterministic profile, no LLM.
_ABOUT_RE = re.compile(
    r"\b(tell me about|about|info|information|details?|what is|"
    r"whats|what's|describe)\b",
    re.IGNORECASE,
)

# Tolerant aliases for how people actually type part names.
# Ordered most-specific first. Each entry: (regex, part_id).
# Searched against a normalised goal (lowercase, punctuation -> space,
# letter/digit boundaries kept), so "2600 x", "2600x" and "ryzen 2600x"
# all land on ryzen-5-2600x, while plain "2600" (no x) stays the 2600.
_ALIASES: tuple[tuple[str, str], ...] = (
    (r"\b5060\s*ti\b.*\b16\s*(?:gb)?\b", "rtx-5060-ti-16gb"),
    (r"\b5060\s*ti\b.*\b8\s*(?:gb)?\b", "rtx-5060-ti-8gb"),
    (r"\b16\s*(?:gb)?\b.*\b5060\s*ti\b", "rtx-5060-ti-16gb"),
    (r"\b8\s*(?:gb)?\b.*\b5060\s*ti\b", "rtx-5060-ti-8gb"),
    (r"\b1050\s*ti\b", "gtx-1050-ti-4gb"),
    (r"\b1050\b(?!\s*ti)", "gtx-1050-2gb"),
    (r"\brx\s*580\b.*\b8\s*(?:gb)?\b", "rx-580-8gb"),
    (r"\brx\s*580\b.*\b4\s*(?:gb)?\b", "rx-580-4gb"),
    (r"\b8\s*(?:gb)?\b.*\brx\s*580\b", "rx-580-8gb"),
    (r"\b4\s*(?:gb)?\b.*\brx\s*580\b", "rx-580-4gb"),
    (r"\brx\s*570\b.*\b8\s*(?:gb)?\b", "rx-570-8gb"),
    (r"\brx\s*570\b.*\b4\s*(?:gb)?\b", "rx-570-4gb"),
    (r"\b2600\s*x\b", "ryzen-5-2600x"),
    (r"\b(?:ryzen|r5|amd)\b.*\b2600\b(?!\s*x)", "ryzen-5-2600"),
    (r"\b2600\b(?!\s*x).*\b(?:ryzen|r5|amd)\b", "ryzen-5-2600"),
    (r"\bh\s*81\s*m?\b", "h81-motherboard"),
)

def _normalise(goal: str) -> str:
    """Lowercase, punctuation -> space, collapse whitespace.

    "RX580 8GB!" -> "rx 580 8 gb"; "2600-x" -> "2600 x".
    Also splits glued model suffixes (v9): "6800xt" -> "6800 xt",
    "7900xtx" -> "7900 xtx", "2060super" -> "2060 super",
    "7900gre" -> "7900 gre", "1050ti" -> "1050 ti". "2600x" stays
    "2600x" (alias handles it, and the \\b2600\\s*x\\b pattern
    matches "2600x" too).
    """
    text = re.sub(r"[^a-z0-9]+", " ", goal.lower())
    text = re.sub(r"\b(rx|gtx|rtx)(\d)", r"\1 \2", text)
    text = re.sub(r"(\d)\s*xtx\b", r"\1 xtx", text)
    text = re.sub(r"(\d)\s*xt\b", r"\1 xt", text)
    text = re.sub(r"(\d)\s*gre\b", r"\1 gre", text)
    text = re.sub(r"(\d)\s*super\b", r"\1 super", text)
    text = re.sub(r"(\d)\s*ti\b", r"\1 ti", text)
    text = re.sub(r"\b(\d+)\s*gb\b", r"\1 gb", text)
    return re.sub(r"\s+", " ", text).strip()


# ---------------------------------------------------- relaxed matching
# v9: a simple price question for ANY catalog part must fast-route
# without OpenRouter. Muhammad asked "please let me know the price of
# RX 6800xt" and it fell through to the LLM route (then errored on
# his missing key) because exact catalog matching requires the 16GB
# VRAM token and the aliases only covered a few parts. Relaxed
# matching below derives tolerant name matching from the catalog
# itself, while keeping the never-guess rules:
# - VRAM may be omitted only when the GPU family has ONE VRAM
#   variant in the catalog; multi-variant families (RX 580 4/8,
#   RTX 5060 Ti 8/16, RTX 3060 8/12, RX 570 4/8, ...) still
#   require the variant stated.
# - Forbidden variant tokens still reject (6800 XT is not a 6800,
#   3060 Ti is not a 3060, ...).
# - More than one relaxed match = ambiguous or two parts named =
#   not a simple lookup (LLM route), never a guess.

# Category words a person may omit when the model itself is exact
# ("g502 hero price", "arctis nova 7 price", "650w gold price").
# A mandatory group made only of these words may be skipped.
_OMITTABLE_TOKENS = {
    "mouse", "gamingmouse",
    "headset", "headphone", "headphones", "gamingheadset",
    "psu", "powersupply", "powersupplyunit",
    "monitor", "display",
    "cooler",
}

# Short alpha tokens that must appear as a word (or glued to a
# console prefix, e.g. "ps5disc"), never as a substring of another
# word ("discount" is not PS5 Disc, "processor" is not PS4 Pro,
# "avoid" is not a Corsair Void headset).
_WORD_ONLY_TOKENS = {"disc", "disk", "pro", "void", "slim", "digital"}

# GPU family (id without the -<vram>gb suffix) -> VRAM variants.
_GPU_FAMILY_VRAMS: dict[str, set[int]] = {}
for _part in CATALOG:
    if _part.category == "gpu" and _part.vram_gb is not None:
        _family = re.sub(r"-\d+gb$", "", _part.id)
        _GPU_FAMILY_VRAMS.setdefault(_family, set()).add(_part.vram_gb)


def _gpu_family(part_id: str) -> str:
    return re.sub(r"-\d+gb$", "", part_id)


_BARE_NUMBER_RE = re.compile(
    r"^(\d+)(?:mhz|mt|hz|inch|in|w|percent|key)$")


def _word_boundaries(words_list: list[str]) -> tuple[set[int], set[int]]:
    """Word start/end offsets in the compact (joined-words) goal."""
    starts, ends, offset = set(), set(), 0
    for word in words_list:
        starts.add(offset)
        offset += len(word)
        ends.add(offset)
    return starts, ends


def _buried_in_number(token: str, squashed: str, index: int,
                      boundaries: tuple[set[int], set[int]]) -> bool:
    """Token occurrence buried inside a longer number in one word.

    "i5 4590" must not match RX 590 ("590" inside "4590"), and
    "14 pipe" is not a 4-pipe cooler — but a token spanning whole
    words ("arctis nova 7", "ddr4 16gb") is a real mention even
    though compacting joins digit-ending and digit-starting words.
    """
    starts, ends = boundaries
    before = squashed[index - 1] if index else ""
    after_index = index + len(token)
    after = squashed[after_index] if after_index < len(squashed) else ""
    return bool(
        (token[0].isdigit() and before.isdigit()
         and index not in starts)
        or (token[-1].isdigit() and after.isdigit()
            and after_index not in ends))


def _compact_token_present(
        token: str, squashed: str,
        boundaries: tuple[set[int], set[int]]) -> bool:
    start = 0
    while True:
        index = squashed.find(token, start)
        if index < 0:
            return False
        if not _buried_in_number(token, squashed, index, boundaries):
            return True
        start = index + 1


_KIT_TOKEN_RE = re.compile(r"^(\d+)x(\d+)$")
_BRAND_PREFIX_RE = re.compile(r"^(?:radeon|geforce|rtx|gtx|rx)(?=\d)")


def _token_satisfied(token: str, squashed: str, words: set[str],
                     boundaries: tuple[set[int], set[int]]) -> bool:
    """One mandatory catalog token, tolerantly, in the goal."""
    if token in _WORD_ONLY_TOKENS:
        if token in words:
            return True
        # Glued to a console prefix: "ps5disc", "ps4pro", ...
        return any(
            word.endswith(token)
            and word[: -len(token)] in ("ps4", "ps5",
                                        "playstation4", "playstation5")
            for word in words)
    if _compact_token_present(token, squashed, boundaries):
        return True
    # Brand prefix optional for GPUs: "6800 xt" / "3060 ti" /
    # "3070" without RX/RTX still name the exact model. A bare
    # model number that only appears inside a resolution word
    # ("1080p" monitor) is not a GPU mention.
    stripped = _BRAND_PREFIX_RE.sub("", token)
    if stripped != token and _compact_token_present(
            stripped, squashed, boundaries):
        if stripped in words or f"{stripped}p" not in words:
            return True
    # Bare number for speed / Hz / size / wattage / percent:
    # "ddr4 16gb 3200", "24in 1080p 144", "650 gold", "60 keyboard".
    bare = _BARE_NUMBER_RE.match(token)
    if bare and bare.group(1) in words:
        return True
    # RAM kit by total capacity: "ddr4 16gb kit" == 2x8 kit.
    kit = _KIT_TOKEN_RE.match(token)
    if kit and "kit" in words:
        total = int(kit.group(1)) * int(kit.group(2))
        if _compact_token_present(f"{total}gb", squashed, boundaries):
            return True
    return False


def _forbidden_present(token: str, squashed: str, words: set[str],
                       boundaries: tuple[set[int], set[int]]) -> bool:
    """Forbidden variant token, without substring false positives.

    "nova 7 price" squashes to "nova7price", which contains the
    forbidden "nova7p" only because "price" starts with p — that is
    the model plus the word price, not the Nova 7P variant. A real
    "nova 7p price" leaves "price" after the token, not "rice".
    Word-only tokens (disc/pro/void/...) likewise need a real word.
    """
    if token in _WORD_ONLY_TOKENS:
        return _token_satisfied(token, squashed, words, boundaries)
    # Bare-number form counts too: "60 keyboard" forbids the
    # full-size keyboard part (60percent), "650 gold" forbids the
    # other wattages, and so on.
    bare = _BARE_NUMBER_RE.match(token)
    if bare and bare.group(1) in words:
        return True
    start = 0
    while True:
        index = squashed.find(token, start)
        if index < 0:
            return False
        after = squashed[index + len(token):]
        if not _buried_in_number(token, squashed, index, boundaries) \
                and not after.startswith("rice"):
            return True
        start = index + 1


def _relaxed_matches(goal: str, ignore_vram: bool = False) -> list[str]:
    """Catalog parts a simple question plausibly names, tolerantly.

    Every non-omittable mandatory group must be satisfied, no
    forbidden token may appear, and the VRAM never-guess rule above
    applies. Callers treat != 1 match as "not a simple lookup".
    ``ignore_vram`` is only for two-part detection beside an alias
    hit, where a named model counts even if its variant differs
    from the VRAM stated for the other part.
    """
    squashed = compact(goal)
    words_list = _normalise(goal).split()
    words = set(words_list)
    boundaries = _word_boundaries(words_list)
    if any(_forbidden_present(token, squashed, words, boundaries)
           for token in GLOBAL_FORBIDDEN):
        return []
    stated_vram = stated_vram_gb(goal)
    hits: list[str] = []
    for part in CATALOG:
        if any(_forbidden_present(token, squashed, words, boundaries)
               for token in part.forbidden):
            continue
        if part.category == "ram":
            # "kit" never means a single stick and vice versa.
            if "kit" in words and "-kit-" not in part.id:
                continue
            if "single" in words and "-kit-" in part.id:
                continue
        if part.vram_gb is not None and not ignore_vram:
            if stated_vram is not None and stated_vram != part.vram_gb:
                continue
            if stated_vram is None and len(
                    _GPU_FAMILY_VRAMS.get(_gpu_family(part.id),
                                          {part.vram_gb})) > 1:
                continue  # variant not stated — never guess it
        # "G Pro X" alone is ambiguous (mouse vs headset): the
        # headset word may not be omitted for that one part.
        omittable_ok = part.id != "headset-logitech-g-pro-x"
        satisfied = 0
        ok = True
        for group in part.mandatory:
            if any(_token_satisfied(token, squashed, words, boundaries)
                   for token in group):
                satisfied += 1
            elif omittable_ok and all(
                    token in _OMITTABLE_TOKENS for token in group):
                continue
            else:
                ok = False
                break
        if ok and satisfied:
            hits.append(part.id)
    return hits


def identify_part(goal: str) -> str | None:
    """Exactly one confident part id for a goal, else None."""
    if not isinstance(goal, str) or not goal.strip():
        return None
    text = _normalise(goal)

    alias_hits: list[str] = []
    for pattern, part_id in _ALIASES:
        if re.search(pattern, text) and part_id not in alias_hits:
            alias_hits.append(part_id)
    if len(alias_hits) > 1:
        return None  # two parts named -> not a simple lookup
    if alias_hits:
        # A second, different catalog part also matching means the
        # goal names two parts (e.g. a bundle/compare) — not simple.
        # Relaxed matches count too (v9): "rx 580 8gb and 6800 xt"
        # names two parts even though only one exact-matches.
        others = {m.part_id for m in match_against_catalog(goal)}
        others.update(_relaxed_matches(goal, ignore_vram=True))
        others.discard(alias_hits[0])
        # Catalog matches that are the non-X/non-Ti sibling of the
        # alias hit are the same mention, not a second part.
        others = {o for o in others
                  if not alias_hits[0].startswith(o.rsplit("-", 1)[0])
                  and _gpu_family(o) != _gpu_family(alias_hits[0])
                  and o not in ("ryzen-5-2600", "gtx-1050-2gb")}
        if others:
            return None
        return alias_hits[0]

    # Relaxed catalog matching (v9): any catalog part named the way
    # people type it. Multi-VRAM families without the variant stated
    # produce no match here — the variant is never guessed.
    relaxed = _relaxed_matches(goal)
    if len(relaxed) == 1:
        return relaxed[0]
    if len(relaxed) > 1:
        return None  # ambiguous, or two parts named — not simple

    # Exact catalog matching is substring-based; do not let it
    # resurrect word-only false positives relaxed matching rejected
    # ("ps5 discount" is not PS5 Disc, "avoid headset" is not Void).
    squashed = compact(goal)
    words_list = text.split()
    words = set(words_list)
    boundaries = _word_boundaries(words_list)
    matches = []
    for match in match_against_catalog(goal):
        part = get_part(match.part_id)
        if all(
                any(_token_satisfied(token, squashed, words, boundaries)
                    or (token not in _WORD_ONLY_TOKENS
                        and _compact_token_present(
                            token, squashed, boundaries))
                    for token in group)
                for group in part.mandatory):
            matches.append(match)
    if len(matches) == 1:
        return matches[0].part_id
    # A literal part id typed in the goal, e.g. "rx-580-8gb price".
    id_hits = [pid for pid in _all_part_ids() if compact(pid) in squashed]
    if len(id_hits) == 1:
        return id_hits[0]
    return None


def _all_part_ids() -> list[str]:
    return [p.id for p in CATALOG]


def ambiguous_candidates(goal: str) -> list[str]:
    """Variant ids when a goal names one family, variant unstated.

    "tell me about rx 580" -> [rx-580-4gb, rx-580-8gb]. Only when
    every relaxed match belongs to the SAME GPU family; anything
    else (two parts, unrelated matches) returns [] — never a guess.
    """
    hits = _relaxed_matches(goal, ignore_vram=True)
    if len(hits) < 2:
        return []
    families = {_gpu_family(hit) for hit in hits}
    if len(families) != 1:
        return []
    # A stated VRAM that matches none of them ("6800 xt 8gb") is a
    # wrong variant, not an unstated one — do not offer choices.
    stated = stated_vram_gb(goal)
    if stated is not None and all(
            get_part(hit).vram_gb != stated for hit in hits):
        return []
    return sorted(hits, key=lambda hit: get_part(hit).vram_gb or 0)


def classify_goal(goal: str) -> dict:
    """Route a free-text goal: {"route": "fast"|"llm", "kind": ...}.

    Fast for a simple price query or a part-profile query naming
    exactly one part, and for an ambiguous-family profile query
    (kind "variant": ask which variant, never guess). Everything
    else keeps the existing LLM agent loop.
    """
    if not isinstance(goal, str) or not goal.strip():
        return {"route": "llm", "part_id": None, "kind": None,
                "reason": "empty goal"}
    if _COMPLEX_RE.search(goal):
        return {"route": "llm", "part_id": None, "kind": None,
                "reason": "complex/comparative goal — agent brain"}
    about = bool(_ABOUT_RE.search(goal))
    part_id = identify_part(goal)
    if part_id is None:
        if about:
            candidates = ambiguous_candidates(goal)
            if candidates:
                return {"route": "fast", "part_id": None,
                        "kind": "variant", "candidates": candidates,
                        "reason": "ambiguous family — ask variant, "
                                  "never guess"}
        return {"route": "llm", "part_id": None, "kind": None,
                "reason": "no single part confidently identified"}
    words = _normalise(goal).split()
    simple = bool(_SIMPLE_RE.search(goal))
    # Just the part name (plus filler) is also a price lookup here.
    bare = len([w for w in words if w not in _FILLER]) <= 4
    if simple:
        return {"route": "fast", "part_id": part_id, "kind": "price",
                "reason": "simple price query, one part"}
    if about:
        return {"route": "fast", "part_id": part_id, "kind": "profile",
                "reason": "part-profile query, one part"}
    if bare:
        return {"route": "fast", "part_id": part_id, "kind": "price",
                "reason": "simple price query, one part"}
    return {"route": "llm", "part_id": part_id, "kind": None,
            "reason": "part named but goal is not a simple price query"}


def _rs(value) -> str:
    if value is None:
        return "—"
    return f"Rs {float(value):,.0f}"


def _last_checked(store, part_id: str) -> str:
    rows = store.history_for(part_id)
    if not rows:
        return ""
    return str(rows[-1]["checked_at"] or "")[:10]


_CATEGORY_LABELS = {
    "cpu": "Processor (CPU)", "gpu": "Graphics card (GPU)",
    "motherboard": "Motherboard", "ram": "RAM",
    "cooler": "CPU cooler", "psu": "Power supply (PSU)",
    "case": "PC case", "monitor": "Monitor", "mouse": "Mouse",
    "headset": "Headset", "keyboard": "Keyboard", "chair": "Chair",
    "console": "Console / controller",
}


def _profile_lines(part) -> list[str]:
    """Catalog attributes only — no spec is invented (v10)."""
    lines = [f"## {part.name}",
             f"**Category:** "
             f"{_CATEGORY_LABELS.get(part.category, part.category)}"]
    if part.vram_gb is not None:
        lines.append(f"**VRAM:** {part.vram_gb}GB")
    if part.expected_conditions:
        lines.append(
            "**Usually found in Pakistan as:** "
            + " / ".join(part.expected_conditions))
    if part.notes:
        lines.append(f"**Catalog note:** {part.notes}")
    lines.append("**Saved prices:**")
    return lines


def compose_fast_answer(tools, store, part, mode: str,
                        checked: list[str],
                        failures: list[str],
                        kind: str = "price") -> str:
    """Deterministic answer text from saved offers only."""
    verdicts = tools.compare_prices(part.id).get("verdicts") or []
    lines = (_profile_lines(part) if kind == "profile"
             else [f"## {part.name} — price"])
    if not verdicts:
        lines.append(
            "No saved prices for this part yet, so no price is guessed.")
    for verdict in verdicts:
        bucket = f"{verdict.get('condition')} · {verdict.get('source')}"
        offers = [o for o in (verdict.get("offers") or [])
                  if o.get("in_stock")]
        offers.sort(key=lambda o: float(o.get("price_pkr") or 0))
        if verdict.get("status") == "ok" and offers:
            lowest = offers[0]
            band = verdict.get("lowest_band") or ""
            lines.append(
                f"**{bucket}:** lowest **{_rs(lowest.get('price_pkr'))}** "
                f"at {lowest.get('store') or 'unknown seller'}"
                + (f" ({band})" if band else "")
                + f" · median {_rs(verdict.get('median_pkr'))} "
                f"across {verdict.get('n_stores')} stores."
                + (f" Link: {lowest['url']}" if lowest.get("url") else ""))
        elif offers:
            lowest = offers[0]
            lines.append(
                f"**{bucket}:** lowest saved asking price "
                f"**{_rs(lowest.get('price_pkr'))}** at "
                f"{lowest.get('store') or 'unknown seller'} — "
                "insufficient data for a good-price verdict "
                f"({verdict.get('n_stores')} store(s), need 3+). "
                "No price guessed."
                + (f" Link: {lowest['url']}" if lowest.get("url") else ""))
        else:
            lines.append(
                f"**{bucket}:** no in-stock saved offers — "
                "insufficient data, no price guessed.")
    last = _last_checked(store, part.id)
    if last:
        lines.append(f"Last checked: {last}.")
    if checked:
        lines.append("Checked just now: " + "; ".join(checked) + ".")
    if failures:
        lines.append("Could not check: " + "; ".join(failures) + ".")
    if mode.endswith("-saved"):
        lines.append(
            "Fast answer from saved data — press **Sweep Stores** or "
            "**Check Community** for fresh prices.")
    if kind == "profile":
        lines.append(
            f"For a live price check ask **\"price of {part.name}\"** "
            "or press **Check Community** with this part selected.")
    elif not verdicts:
        # Honest next steps (v9): say exactly what is missing and
        # what Muhammad can do, instead of a vague "try again".
        failure_text = "; ".join(failures)
        if "no seed store pages" in failure_text:
            lines.append(
                "This part has no seed store pages yet, so the store "
                "sweep cannot check it automatically.")
        if "Exa" in failure_text or "Free mode" in failure_text:
            lines.append(
                "Community search is off in **Free mode** (no "
                "**EXA_API_KEY** and no hosted proxy) — no key is "
                "needed for store prices or paste-import. To unlock "
                "Facebook/community search, use **Unlock AI brain + "
                "Facebook search** at the top (hosted proxy = no key "
                "needed, or paste your own free key in the setup "
                "card), then press **Check Community**.")
        lines.append(
            f"Or select **{part.name}** in the Components picker "
            "and paste a PPG/FB/OLX post in **Import Post** — "
            "that works without any key. No price is guessed "
            "until a real listing is saved.")
    return "\n".join(lines)


def run_fast_price(tools, store, part_id: str,
                   kind: str = "price") -> dict:
    """Answer a price/profile query deterministically (no LLM).

    Saved offers -> instant answer. Nothing saved -> live store sweep
    (when seed URLs exist) + public community check (own Exa key or
    hosted proxy; skipped honestly in Free mode), run directly in
    Python, then the same composed answer.
    Profile queries (v10) reuse this live check, clearly labelled
    in the answer, with catalog attributes on top.
    """
    part = get_part(part_id)
    checked: list[str] = []
    failures: list[str] = []
    prefix = "fast-profile" if kind == "profile" else "fast"
    if store.latest_offers(part_id):
        mode = f"{prefix}-saved"
    else:
        mode = f"{prefix}-live"
        if seed_for(part_id, tools.seed_path):
            sweep = tools.sweep(part_id, dry_run=False, make_chart=False)
            if sweep.get("error"):
                failures.append(f"stores: {sweep['error']}")
            else:
                checked.append(
                    f"live store sweep ({sweep.get('checked', 0)} "
                    "seed page(s))")
                for failure in sweep.get("failures") or []:
                    failures.append(
                        f"{failure.get('store') or 'store'}: "
                        f"{failure.get('error') or 'fetch failed'}")
        else:
            failures.append("stores: no seed store pages for this part")
        if optional_key("EXA_API_KEY") or proxy_configured():
            community = tools.check_community_posts(part_id)
            if community.get("error"):
                failures.append(f"community: {community['error']}")
            else:
                checked.append(
                    "public community listings (OLX/Daraz/Reddit/"
                    "public FB/Insta)")
                for rejected in community.get("rejected") or []:
                    if rejected.get("error"):
                        failures.append(
                            f"community search: {rejected['error']}")
        else:
            failures.append(
                "community: Free mode (Exa key not set, no hosted "
                "proxy), public listings not searched")
    return {
        "answer": compose_fast_answer(tools, store, part, mode,
                                      checked, failures, kind=kind),
        "mode": mode,
        "kind": kind,
        "part_id": part.id,
        "part_name": part.name,
        "steps": 0,
        "stopped_reason": "fast_path",
        "tool_calls": [{"name": "fast_price_router",
                        "arguments": {"part_id": part.id, "mode": mode,
                                      "kind": kind}}],
        "usage_cost": 0.0,
        "checked": checked,
        "failures": failures,
    }


def run_fast_variant(tools, store, candidate_ids: list[str]) -> dict:
    """Ambiguous family: ask which variant — never guess (v10)."""
    parts = [get_part(pid) for pid in candidate_ids]
    lines = ["## Which variant?",
             "That name covers more than one catalog part, and the "
             "variant changes the price — so it is never guessed:"]
    for part in parts:
        saved = store.latest_offers(part.id)
        in_stock = [o for o in saved if o.in_stock]
        note = ""
        if in_stock:
            lowest = min(in_stock, key=lambda o: o.price_pkr)
            note = (f" — lowest saved **{_rs(lowest.price_pkr)}** "
                    f"({lowest.condition} · {lowest.source})")
        lines.append(
            f"- **{part.name}**{note} — ask "
            f"\"tell me about {part.name}\" or "
            f"\"price of {part.name}\"")
    return {
        "answer": "\n".join(lines),
        "mode": "fast-variant",
        "kind": "variant",
        "part_id": None,
        "part_name": None,
        "candidates": candidate_ids,
        "steps": 0,
        "stopped_reason": "fast_path",
        "tool_calls": [{"name": "fast_variant_router",
                        "arguments": {"candidates": candidate_ids}}],
        "usage_cost": 0.0,
        "checked": [],
        "failures": [],
    }


EMPTY_ANSWER_MESSAGE = (
    "The free model returned an empty answer. Try asking as a price "
    "question, e.g. 'price of RX 6800 XT', or press Check Community "
    "for the selected part.")


def empty_answer_fallback(tools, store, goal: str) -> dict:
    """Deterministic answer when the LLM returns blank (v10).

    Part identified -> its fast profile; ambiguous family -> variant
    question; otherwise an honest message. Mode is "fallback" so
    the UI never shows a raw empty answer again.
    """
    part_id = identify_part(goal)
    if part_id:
        payload = run_fast_price(tools, store, part_id, kind="profile")
        payload["answer"] = (
            "The free model returned an empty answer, so here is "
            "the deterministic part profile instead:\n\n"
            + payload["answer"])
    else:
        candidates = ambiguous_candidates(goal)
        if candidates:
            payload = run_fast_variant(tools, store, candidates)
            payload["answer"] = (
                "The free model returned an empty answer, so here "
                "is the deterministic answer instead:\n\n"
                + payload["answer"])
        else:
            payload = {
                "answer": EMPTY_ANSWER_MESSAGE,
                "part_id": None, "part_name": None, "steps": 0,
                "tool_calls": [], "usage_cost": 0.0,
                "checked": [], "failures": [],
            }
    payload["mode"] = "fallback"
    payload["kind"] = "fallback"
    payload["stopped_reason"] = "empty_answer_fallback"
    return payload


UNLOCK_HINT = (
    "Unlock the agent brain + Facebook search with **Unlock AI "
    "brain + Facebook search** at the top — hosted proxy needs no "
    "key at all, or paste your own free key in the setup card.")


def free_mode_fallback(tools, store, goal: str,
                       reason: str = "off") -> dict:
    """Deterministic answer for complex goals in Free mode (v15).

    The agent brain is off (no own key, no/reachable proxy), but the
    user still gets a real answer: part profile / variant question /
    honest guidance + one-line unlock hint. Never a dead error.
    """
    if reason == "proxy-down":
        head = ("The hosted proxy is unavailable right now, so here "
                "is the deterministic Free-mode answer instead:")
    else:
        head = ("**Free mode** — the agent brain is off (no keys "
                "needed for everything else), so here is the "
                "deterministic answer instead:")
    part_id = identify_part(goal)
    if part_id:
        payload = run_fast_price(tools, store, part_id, kind="profile")
        payload["answer"] = head + "\n\n" + payload["answer"]
    else:
        candidates = ambiguous_candidates(goal)
        if candidates:
            payload = run_fast_variant(tools, store, candidates)
            payload["answer"] = head + "\n\n" + payload["answer"]
        else:
            payload = {
                "answer": head + "\n\nTry a simple price question "
                          "like \"price of RX 580 8GB\" or \"tell me "
                          "about Ryzen 5 2600X\" — those answer "
                          "instantly in Free mode. Store sweep, "
                          "Starter Pack, paste-import and graphs "
                          "also work with no keys.",
                "part_id": None, "part_name": None, "steps": 0,
                "tool_calls": [], "usage_cost": 0.0,
                "checked": [], "failures": [],
            }
    payload["answer"] += "\n\n" + UNLOCK_HINT
    payload["mode"] = "fallback"
    payload["kind"] = "free-mode"
    payload["stopped_reason"] = "free_mode_fallback"
    return payload
