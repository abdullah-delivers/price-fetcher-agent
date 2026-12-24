"""Canonical catalog (v2 expansion, 24 Dec 2026).

Starter direction (Muhammad, 24 Dec 2026): start from the basics most
users start from — Intel i5 4th gen, GTX 1050 / 1050 Ti, RX 570 / 580,
H81 motherboard, AMD Ryzen 5 2600 / 2600X — and include RTX 5060 Ti
in the list as well.

Expansion direction (Muhammad, 24 Dec 2026 night): RAM DDR3/DDR4/DDR5,
coolers 2/3/4/8-pipe (6-pipe also included — it exists in his
FrameForge catalog too), PSU 450-850W Bronze/Gold/Platinum, GTX 10
series, RTX 20/30 series, AMD RX 500 series, "6 series" (= RX 6000)
and "700 series" (= RX 7000), ATX/Micro-ATX stock and gaming cases,
monitors 22/24/27/32 inch at 1080p/1440p/4K and 60/75/100/144Hz,
Corsair/Logitech mice, SteelSeries/Logitech/Corsair headsets,
mechanical / semi-mechanical / non-mechanical keyboards, and chairs.

TODO(muhammad): you also wrote "csb" in the starter list. We did not
guess what it means and did not invent a part for it. Tell us what
"csb" is and it will be added here.

Matching model
--------------
Titles are normalised to a compact form (lowercase, all non-alphanumeric
characters removed), so "GTX 1050 Ti", "GTX1050Ti" and "gtx-1050-ti"
all become "gtx1050ti". Tokens below are written in that compact form.

- ``mandatory``: tuple of token groups; every group must match, and a
  group matches if ANY of its tokens appears in the compact title.
- ``forbidden``: if any of these tokens appears, it is a different
  part (e.g. 1050 Ti is not a 1050, 2600X is not a 2600).
- ``vram_gb``: for GPUs the VRAM in the title must equal this exactly;
  a title that does not state VRAM is ambiguous and does not match.

Exact-SKU parts (CPUs, GPUs, mice, headsets) compare like-for-like.
Attribute-level parts (coolers by pipe count, PSUs by wattage+tier,
cases by form factor+style, monitors by size+resolution+Hz, keyboards
by switch type+connection+size, chairs by type) compare any brand with
the same attributes; the exact brand/model is recorded on each offer.
Attribute titles that do not state the attributes do not match — they
are ambiguous, never guessed.

Condition expectations: i5 4th gen / H81 / RX 570/580 / GTX 1050 are
mostly a USED market in Pakistan; RTX 5060 Ti is new. Conditions are
recorded per offer and never mixed in one median (see pricing.py).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Part:
    id: str
    name: str
    # cpu | gpu | motherboard | ram | cooler | psu | case | monitor |
    # mouse | headset | keyboard | chair | console
    category: str
    mandatory: tuple[tuple[str, ...], ...]
    forbidden: tuple[str, ...] = ()
    vram_gb: int | None = None
    # Conditions this part is realistically found in (Pakistan market).
    expected_conditions: tuple[str, ...] = ("used",)
    # Search strings for discovery against Pakistan stores (later step).
    search_queries: tuple[str, ...] = ()
    notes: str = ""


def _queries(name: str, extra: str = "") -> tuple[str, ...]:
    queries = [f"{name} price in Pakistan"]
    if extra:
        queries.append(extra)
    return tuple(queries)


# ---------------------------------------------------------------- CPUs

def _i5(model: str) -> Part:
    return Part(
        id=f"i5-{model}",
        name=f"Intel Core i5-{model} (4th gen)",
        category="cpu",
        mandatory=(("i5",), (model,)),
        # K/T/S are different SKUs; exact model only.
        forbidden=(f"{model}k", f"{model}t", f"{model}s", "laptop", "mobile"),
        expected_conditions=("used", "tray"),
        search_queries=(
            f"Intel Core i5 {model} price in Pakistan",
            f"i5 {model} processor Pakistan used",
        ),
        notes="LGA1150, pairs with H81. Mostly used/tray in Pakistan.",
    )


_STARTER_CPUS = (
    _i5("4570"),
    _i5("4590"),
    _i5("4690"),
    Part(
        id="ryzen-5-2600",
        name="AMD Ryzen 5 2600",
        category="cpu",
        mandatory=(("ryzen", "r5"), ("2600",)),
        forbidden=("2600x", "2600g", "laptop", "mobile"),
        expected_conditions=("used", "tray"),
        search_queries=(
            "Ryzen 5 2600 price in Pakistan",
            "AMD Ryzen 5 2600 processor Pakistan",
        ),
        notes="Non-X only; 2600X/2600G are different SKUs.",
    ),
    Part(
        id="ryzen-5-2600x",
        name="AMD Ryzen 5 2600X",
        category="cpu",
        mandatory=(("ryzen", "r5"), ("2600x",)),
        forbidden=("laptop", "mobile"),
        expected_conditions=("used", "tray"),
        search_queries=(
            "Ryzen 5 2600X price in Pakistan",
            "AMD Ryzen 5 2600X processor Pakistan",
        ),
    ),
)

_STARTER_MOTHERBOARD = (
    Part(
        id="h81-motherboard",
        name="Intel H81 motherboard (LGA1150)",
        category="motherboard",
        # Chipset-level part: H81 and H81M are the same chipset family
        # (M = micro-ATX form factor), so both match; the exact board
        # model is recorded on the offer. Other 8/9-series chipsets are
        # different parts.
        mandatory=(("h81",),),
        forbidden=("b85", "h87", "z87", "h97", "z97", "b75", "h61"),
        expected_conditions=("used", "refurbished"),
        search_queries=(
            "H81 motherboard price in Pakistan",
            "H81M motherboard LGA1150 Pakistan",
        ),
        notes="Chipset-level comparison; exact board model kept on each offer.",
    ),
)


# v20: motherboard chipsets users actually buy in Pakistan
# (Muhammad screenshot: "price of 5 2600 with a320 gigabyte" —
# A320 was not in the catalog at all, so the agent invented the
# part_id 'gigabyte-a320m' and died). Chipset-level parts, brand
# optional: Gigabyte/MSI/ASUS/ASRock are aliases on the offer,
# the chipset is the comparison unit (like H81).
_CHIPSETS = (
    # chip, platform, socket, conditions
    ("A320", "AMD", "AM4", ("used", "new")),
    ("B350", "AMD", "AM4", ("used",)),
    ("B450", "AMD", "AM4", ("used", "new")),
    ("B550", "AMD", "AM4", ("new", "used")),
    ("X470", "AMD", "AM4", ("used",)),
    ("X570", "AMD", "AM4", ("new", "used")),
    ("H110", "Intel", "LGA1151", ("used",)),
    ("H310", "Intel", "LGA1151", ("used", "new")),
    ("B360", "Intel", "LGA1151", ("used",)),
    ("B460", "Intel", "LGA1200", ("used", "new")),
    ("B560", "Intel", "LGA1200", ("new", "used")),
    ("H510", "Intel", "LGA1200", ("new", "used")),
    ("H610", "Intel", "LGA1700", ("new", "used")),
    ("B660", "Intel", "LGA1700", ("new", "used")),
)
_ALL_CHIP_TOKENS = tuple(c[0].lower() for c in _CHIPSETS) + (
    "h81", "b85", "h87", "z87", "h97", "z97", "b75", "h61",
    "a520", "b650", "x670", "z690", "z790", "h670", "b760")


def _board(chip, platform, socket, conditions):
    token = chip.lower()
    return Part(
        id=f"{token}-motherboard",
        name=f"{platform} {chip} motherboard ({socket})",
        category="motherboard",
        mandatory=((token,),),
        forbidden=tuple(t for t in _ALL_CHIP_TOKENS if t != token)
        + ("laptop", "mobile"),
        expected_conditions=conditions,
        search_queries=(
            f"{chip} motherboard price in Pakistan",
            f"Gigabyte {chip}M motherboard Pakistan",
            f"MSI ASUS ASRock {chip} motherboard Pakistan",
        ),
        notes=(f"Chipset-level comparison ({socket}); Gigabyte/MSI/"
               "ASUS/ASRock brand + exact model kept on each offer."),
    )


_MOTHERBOARDS = _STARTER_MOTHERBOARD + tuple(
    _board(*c) for c in _CHIPSETS)


# ---------------------------------------------------------------- GPUs

_GPU_FORBIDDEN = ("laptop", "mobile", "maxq", "miningonly", "cmpcard", "nooutputs")


def _gpu(
    part_id: str,
    name: str,
    model_tokens: tuple[str, ...],
    vram_gb: int,
    conditions: tuple[str, ...],
    forbidden: tuple[str, ...] = (),
    notes: str = "",
) -> Part:
    return Part(
        id=part_id,
        name=name,
        category="gpu",
        mandatory=(model_tokens,),
        forbidden=forbidden + _GPU_FORBIDDEN,
        vram_gb=vram_gb,
        expected_conditions=conditions,
        search_queries=_queries(name, f"{name} used Pakistan" if "used" in conditions else ""),
        notes=notes,
    )


def _nvidia(series: str, model: str, vram: int, conditions, forbidden=(), notes="") -> Part:
    # model is compact, e.g. "1060", "1050ti", "2060super".
    label = model.replace("ti", " Ti").replace("super", " Super")
    name = f"NVIDIA GeForce {series} {label} {vram}GB"
    part_id = f"{series.lower()}-{model.replace('super', '-super').replace('ti', '-ti')}-{vram}gb"
    return _gpu(part_id, name, (f"{series.lower()}{model}",), vram, conditions, forbidden, notes)


def _radeon(model: str, vram: int, conditions, forbidden=(), notes="") -> Part:
    # model is compact, e.g. "580", "6600xt", "7900gre", "7900xtx".
    label = (
        model.replace("xtx", " XTX").replace("xt", " XT").replace("gre", " GRE")
    )
    name = f"AMD Radeon RX {label} {vram}GB"
    slug = model.replace("xtx", "-xtx").replace("gre", "-gre")
    if slug == model:  # plain XT suffix, e.g. 6600xt -> 6600-xt
        slug = model.replace("xt", "-xt")
    part_id = f"rx-{slug}-{vram}gb"
    return _gpu(
        part_id, name, (f"rx{model}", f"radeon{model}"), vram, conditions, forbidden, notes
    )


_USED = ("used",)
_USED_REFURB = ("used", "refurbished")
_USED_NEW = ("used", "new")
_NEW_USED = ("new", "used")

_GPUS = (
    # --- starter GPUs (kept exactly as v1) ---
    Part(
        id="gtx-1050-2gb",
        name="NVIDIA GeForce GTX 1050 2GB",
        category="gpu",
        mandatory=(("1050",),),
        forbidden=("1050ti", "laptop", "mobile", "maxq"),
        vram_gb=2,
        expected_conditions=("used",),
        search_queries=(
            "GTX 1050 2GB price in Pakistan",
            "GeForce GTX 1050 2GB used Pakistan",
        ),
        notes="Non-Ti only; a 1050 Ti listing must never match this.",
    ),
    Part(
        id="gtx-1050-ti-4gb",
        name="NVIDIA GeForce GTX 1050 Ti 4GB",
        category="gpu",
        mandatory=(("1050ti",),),
        forbidden=("laptop", "mobile", "maxq"),
        vram_gb=4,
        expected_conditions=("used",),
        search_queries=(
            "GTX 1050 Ti 4GB price in Pakistan",
            "GeForce GTX 1050 Ti used Pakistan",
        ),
    ),
    _radeon("570", 4, _USED_REFURB, ("5700", "590"),
            "Mining-era card: check condition/refurbished bucket carefully."),
    _radeon("570", 8, _USED_REFURB, ("5700", "590")),
    _radeon("580", 4, _USED_REFURB, ("590", "5700")),
    _radeon("580", 8, _USED_REFURB, ("590", "5700"),
            "Very common starter GPU in Pakistan; 2048SP variants exist — record exact SKU in offer title."),
    _nvidia("RTX", "5060ti", 8, ("new",), (),
            "New card; non-Ti 5060 must never match (mandatory token is rtx5060ti)."),
    _nvidia("RTX", "5060ti", 16, ("new",)),
    # --- GTX 10 series ---
    _nvidia("GTX", "1060", 3, _USED),
    _nvidia("GTX", "1060", 6, _USED),
    _nvidia("GTX", "1070", 8, _USED, ("1070ti",)),
    _nvidia("GTX", "1070ti", 8, _USED),
    _nvidia("GTX", "1080", 8, _USED, ("1080ti",)),
    _nvidia("GTX", "1080ti", 11, _USED),
    # --- RTX 20 series ---
    _nvidia("RTX", "2060", 6, _USED, ("2060super",)),
    _nvidia("RTX", "2060", 12, _USED, ("2060super",),
            "12GB refresh variant; rarer than 6GB, kept separate by VRAM."),
    _nvidia("RTX", "2060super", 8, _USED),
    _nvidia("RTX", "2070", 8, _USED, ("2070super",)),
    _nvidia("RTX", "2070super", 8, _USED),
    _nvidia("RTX", "2080", 8, _USED, ("2080super", "2080ti")),
    _nvidia("RTX", "2080super", 8, _USED),
    _nvidia("RTX", "2080ti", 11, _USED),
    # --- RTX 30 series (mining-era: ex-mining used is common; CMP
    # mining-only cards with no display outputs are forbidden) ---
    _nvidia("RTX", "3050", 6, _USED_NEW, ("3050ti",)),
    _nvidia("RTX", "3050", 8, _USED_NEW, ("3050ti",)),
    _nvidia("RTX", "3060", 8, _USED_NEW, ("3060ti",)),
    _nvidia("RTX", "3060", 12, _USED_NEW, ("3060ti",)),
    _nvidia("RTX", "3060ti", 8, _USED),
    _nvidia("RTX", "3070", 8, _USED, ("3070ti",)),
    _nvidia("RTX", "3070ti", 8, _USED),
    _nvidia("RTX", "3080", 10, _USED, ("3080ti",)),
    _nvidia("RTX", "3080", 12, _USED, ("3080ti",)),
    _nvidia("RTX", "3080ti", 12, _USED),
    _nvidia("RTX", "3090", 24, _USED, ("3090ti",)),
    # --- AMD RX 500 series ---
    _radeon("550", 2, _USED, ("5500",)),
    _radeon("550", 4, _USED, ("5500",)),
    _radeon("560", 4, _USED, ("5600", "560d")),
    _radeon("590", 8, _USED_REFURB, ("5900",)),
    # --- AMD RX 6000 series ("6 series") ---
    _radeon("6400", 4, _USED_NEW),
    _radeon("6500xt", 4, _USED_NEW),
    _radeon("6600", 8, _USED_NEW, ("6600xt",)),
    _radeon("6600xt", 8, _USED),
    _radeon("6650xt", 8, _USED),
    _radeon("6700xt", 12, _USED),
    _radeon("6750xt", 12, _USED),
    _radeon("6800", 16, _USED, ("6800xt",)),
    _radeon("6800xt", 16, _USED),
    _radeon("6900xt", 16, _USED, ("6950xt",)),
    # --- AMD RX 7000 series ("700 series") ---
    _radeon("7600", 8, _NEW_USED, ("7600xt",)),
    _radeon("7600xt", 16, _NEW_USED),
    _radeon("7700xt", 12, _NEW_USED),
    _radeon("7800xt", 16, _NEW_USED),
    _radeon("7900gre", 16, _NEW_USED),
    _radeon("7900xt", 20, _NEW_USED, ("7900xtx",)),
    _radeon("7900xtx", 24, _NEW_USED),
)


# ----------------------------------------------------------------- RAM

_RAM_SPEEDS = {
    "DDR3": (1333, 1600),
    "DDR4": (2666, 3200, 3600),
    "DDR5": (4800, 5200, 5600, 6000),
}
_RAM_FORBIDDEN = (
    "sodimm", "laptop", "notebook", "ecc", "server", "registered",
    "rdimm", "gddr", "graphicscard",
)


def _ram_single(gen: str, capacity_gb: int, speed: int, conditions) -> Part:
    name = f"{gen} {capacity_gb}GB {speed}MHz Desktop RAM (single stick)"
    forbidden = _RAM_FORBIDDEN + ("2x8", "2x16", "2x4", "kitof2", "dualchannelkit") + tuple(
        f"{other}mhz" for other in _RAM_SPEEDS[gen] if other != speed
    )
    if gen == "DDR3":
        forbidden += ("ddr3l", "ddr4", "ddr5")
    elif gen == "DDR4":
        forbidden += ("ddr3", "ddr5")
    else:
        forbidden += ("ddr3", "ddr4")
    return Part(
        id=f"ram-{gen.lower()}-{capacity_gb}gb-{speed}",
        name=name,
        category="ram",
        mandatory=((gen.lower(),), (f"{capacity_gb}gb",), (f"{speed}mhz", f"{speed}mt")),
        forbidden=forbidden,
        expected_conditions=conditions,
        search_queries=_queries(f"{gen} {capacity_gb}GB {speed}MHz RAM",
                                f"{gen} {capacity_gb}GB {speed} desktop RAM Pakistan"),
        notes="Desktop DIMM single stick; SODIMM/laptop/ECC/server excluded. "
              "Kit (2-stick) listings are separate parts. Speed must be stated "
              "with MHz/MT (bare numbers are ambiguous in compact form).",
    )


def _ram_kit(gen: str, sticks: int, each_gb: int, speed: int, conditions) -> Part:
    total = sticks * each_gb
    name = f"{gen} {total}GB Kit ({sticks}x{each_gb}GB) {speed}MHz Desktop RAM"
    forbidden = _RAM_FORBIDDEN + tuple(
        f"2x{other}" for other in (4, 8, 16, 32) if other != each_gb
    ) + tuple(f"{other}mhz" for other in _RAM_SPEEDS[gen] if other != speed)
    if gen == "DDR4":
        forbidden += ("ddr3", "ddr5")
    else:
        forbidden += ("ddr3", "ddr4")
    return Part(
        id=f"ram-{gen.lower()}-{total}gb-kit-{sticks}x{each_gb}-{speed}",
        name=name,
        category="ram",
        mandatory=((gen.lower(),), (f"{sticks}x{each_gb}",), (f"{speed}mhz", f"{speed}mt")),
        forbidden=forbidden,
        expected_conditions=conditions,
        search_queries=_queries(f"{gen} {total}GB {sticks}x{each_gb} {speed}MHz RAM kit"),
        notes="Desktop DIMM kit; total capacity is sticks x each. "
              "Single-stick listings of the same total are separate parts.",
    )


_RAM = (
    *(_ram_single("DDR3", cap, speed, _USED_REFURB)
      for cap in (4, 8) for speed in (1333, 1600)),
    *(_ram_single("DDR4", cap, speed, _USED_NEW)
      for cap in (8, 16) for speed in (2666, 3200, 3600)),
    *(_ram_kit("DDR4", 2, 8, speed, _USED_NEW) for speed in (3200, 3600)),
    *(_ram_kit("DDR4", 2, 16, speed, _USED_NEW) for speed in (3200, 3600)),
    *(_ram_single("DDR5", 16, speed, _NEW_USED)
      for speed in (4800, 5200, 5600, 6000)),
    *(_ram_kit("DDR5", 2, 16, speed, _NEW_USED)
      for speed in (4800, 5200, 5600, 6000)),
)


# -------------------------------------------------------------- Coolers

_PIPE_COUNTS = (2, 3, 4, 6, 8)


def _pipe_tokens(count: int) -> tuple[str, ...]:
    return (f"{count}pipe", f"{count}heatpipe", f"{count}heatpipes")


def _cooler_pipes(count: int) -> Part:
    name = f"{count}-Pipe Air Tower CPU Cooler (any brand)"
    forbidden = tuple(
        token for other in _PIPE_COUNTS if other != count
        for token in _pipe_tokens(other)
    ) + ("aio", "liquid", "watercool", "waterblock", "radiator")
    return Part(
        id=f"cooler-air-{count}pipe",
        name=name,
        category="cooler",
        mandatory=(_pipe_tokens(count), ("cooler",)),
        forbidden=forbidden,
        expected_conditions=_NEW_USED,
        search_queries=_queries(f"{count} heat pipe CPU cooler",
                                f"{count} pipe air cooler Pakistan"),
        notes="Attribute-level (any brand); exact model recorded on offer. "
              "AIO/liquid coolers never match air parts."
              + (" 6-pipe added alongside Muhammad's 2/3/4/8 list (also in FrameForge)."
                 if count == 6 else ""),
    )


_COOLERS = (
    Part(
        id="cooler-stock",
        name="Stock CPU Cooler (Intel/AMD box cooler, any brand)",
        category="cooler",
        mandatory=(("stockcooler", "boxcooler", "intelstock", "amdstock",
                    "stockcpucooler", "stockfan"),),
        forbidden=tuple(
            token for count in _PIPE_COUNTS for token in _pipe_tokens(count)
        ) + ("aio", "liquid", "tower"),
        expected_conditions=_USED,
        search_queries=_queries("Intel stock cooler", "AMD stock cooler Pakistan"),
        notes="Attribute-level; tower/AIO coolers are different parts.",
    ),
    *(_cooler_pipes(count) for count in _PIPE_COUNTS),
)


# ------------------------------------------------------------------ PSU

_PSU_WATTS = (450, 500, 550, 600, 650, 700, 750, 800, 850)
# Realistic wattage x tier combos actually sold in Pakistan. Skipped:
# 450W Gold/Platinum and 500-600W Platinum (rare SFX/premium), 800/850W
# Bronze (barely sold; market jumps to Gold there).
_PSU_TIERS = {
    "bronze": (450, 500, 550, 600, 650, 700, 750),
    "gold": (500, 550, 600, 650, 700, 750, 800, 850),
    "platinum": (650, 700, 750, 800, 850),
}
_PSU_TIER_TOKENS = {
    "bronze": ("80plusbronze", "80bronze", "bronze"),
    "gold": ("80plusgold", "80gold", "gold"),
    "platinum": ("80plusplatinum", "80platinum", "platinum"),
}


def _psu(watts: int, tier: str) -> Part:
    name = f"{watts}W 80+ {tier.capitalize()} Power Supply (any brand)"
    other_tiers = tuple(
        token for other, tokens in _PSU_TIER_TOKENS.items() if other != tier
        for token in (other,)  # bare tier word is enough to reject
    )
    other_watts = tuple(f"{w}w" for w in _PSU_WATTS if w != watts)
    return Part(
        id=f"psu-{watts}w-{tier}",
        name=name,
        category="psu",
        mandatory=((f"{watts}w",), _PSU_TIER_TOKENS[tier],
                   ("psu", "powersupply", "powersupplyunit")),
        forbidden=other_tiers + other_watts + (
            "silver", "titanium", "sfx", "tfx", "flexatx", "serverpsu",
        ),
        expected_conditions=_NEW_USED if tier != "bronze" else _USED_NEW,
        search_queries=_queries(f"{watts}W 80 Plus {tier.capitalize()} PSU"),
        notes="Attribute-level (any brand, standard ATX); wattage and "
              "efficiency tier must both match exactly. Modular type and "
              "exact model recorded on offer.",
    )


_PSUS = tuple(
    _psu(watts, tier)
    for tier, watt_list in _PSU_TIERS.items() for watts in watt_list
)


# ---------------------------------------------------------------- Cases

_CASE_WORDS = ("case", "casing", "chassis", "cabinet")
_CASE_STYLE_FORBIDDEN = ("gaming", "rgb", "temperedglass", "glasspanel")


def _case(part_id: str, name: str, form_tokens, forbidden, notes="") -> Part:
    return Part(
        id=part_id,
        name=name,
        category="case",
        mandatory=(form_tokens, _CASE_WORDS),
        forbidden=forbidden,
        expected_conditions=_NEW_USED,
        search_queries=_queries(name.replace(" (any brand)", "")),
        notes=notes or "Attribute-level (any brand); exact model recorded on offer.",
    )


_CASES = (
    # "microatx" contains "atx", so plain-ATX parts must forbid the
    # micro/mini tokens explicitly. Cases listing multi-form-factor
    # support (e.g. "ATX/Micro-ATX") match neither — ambiguous, not guessed.
    _case("case-atx-stock", "ATX Stock/Office PC Case (any brand)",
          ("atx",), ("microatx", "matx", "miniitx", "itx") + _CASE_STYLE_FORBIDDEN,
          "Plain ATX case with no gaming/RGB/glass claim. Attribute-level."),
    _case("case-matx-stock", "Micro-ATX Stock/Office PC Case (any brand)",
          ("microatx", "matx"), ("miniitx",) + _CASE_STYLE_FORBIDDEN),
    _case("case-mini-itx", "Mini-ITX PC Case (any brand)",
          ("miniitx", "itx"), ("microatx", "matx")),
    # Gaming cases: form factor AND gaming are separate mandatory groups.

    Part(
        id="case-atx-gaming",
        name="ATX Gaming PC Case (any brand)",
        category="case",
        mandatory=(("atx",), ("gaming",), _CASE_WORDS),
        forbidden=("microatx", "matx", "miniitx", "itx"),
        expected_conditions=_NEW_USED,
        search_queries=_queries("ATX gaming PC case RGB"),
        notes="ATX case sold as gaming (RGB/glass style). Attribute-level.",
    ),
    Part(
        id="case-matx-gaming",
        name="Micro-ATX Gaming PC Case (any brand)",
        category="case",
        mandatory=(("microatx", "matx"), ("gaming",), _CASE_WORDS),
        forbidden=("miniitx",),
        expected_conditions=_NEW_USED,
        search_queries=_queries("Micro ATX gaming PC case RGB"),
        notes="Micro-ATX case sold as gaming (RGB/glass style). Attribute-level.",
    ),
)


# ------------------------------------------------------------- Monitors

_MONITOR_COMBOS = (
    # (size_inch, resolution, hz) — realistic Pakistan-market combos only.
    (22, "1080p", 60), (22, "1080p", 75), (22, "1080p", 100),
    (24, "1080p", 60), (24, "1080p", 75), (24, "1080p", 100),
    (24, "1080p", 144), (24, "1440p", 144),
    (27, "1080p", 144), (27, "1440p", 60), (27, "1440p", 100),
    (27, "1440p", 144), (27, "4k", 60),
    (32, "1440p", 144), (32, "4k", 60), (32, "4k", 144),
)
_RES_TOKENS = {
    "1080p": ("1080p", "1920x1080", "fhd", "fullhd"),
    "1440p": ("1440p", "2560x1440", "qhd"),
    "4k": ("4k", "3840x2160", "uhd"),
}
_RES_LABEL = {"1080p": "1080p", "1440p": "1440p", "4k": "4K"}
_ALL_HZ = (60, 75, 100, 120, 144, 165, 180, 240)
_ALL_SIZES = (19, 20, 21, 22, 24, 25, 27, 28, 32, 34)


def _monitor(size: int, res: str, hz: int) -> Part:
    name = f'{size}" {_RES_LABEL[res]} {hz}Hz Monitor (any brand)'
    forbidden = (
        tuple(f"{s}inch" for s in _ALL_SIZES if s != size)
        + tuple(f"{h}hz" for h in _ALL_HZ if h != hz)
        + tuple(tok for other, toks in _RES_TOKENS.items() if other != res
                for tok in (toks[0],))
        + ("tv", "television", "smarttv", "ultrawide", "curvedtv")
    )
    return Part(
        id=f"monitor-{size}in-{res}-{hz}hz",
        name=name,
        category="monitor",
        mandatory=(
            (f"{size}inch", f"{size}in"),
            _RES_TOKENS[res],
            (f"{hz}hz",),
            ("monitor", "display"),
        ),
        forbidden=forbidden,
        expected_conditions=_NEW_USED,
        search_queries=_queries(f"{size} inch {_RES_LABEL[res]} {hz}Hz monitor"),
        notes="Attribute-level (any brand); size, resolution and Hz must "
              "all match exactly. Panel type (IPS/VA/TN) and exact model "
              "recorded on offer. TVs never match.",
    )


_MONITORS = tuple(_monitor(size, res, hz) for size, res, hz in _MONITOR_COMBOS)


# ----------------------------------------------------------------- Mice

def _mouse(part_id, name, model_tokens, forbidden=(), notes="") -> Part:
    return Part(
        id=part_id,
        name=name,
        category="mouse",
        mandatory=(model_tokens, ("mouse", "gamingmouse")),
        forbidden=forbidden + ("keyboard", "headset", "mousepad"),
        expected_conditions=_NEW_USED,
        search_queries=_queries(name),
        notes=notes,
    )


_MICE = (
    _mouse("mouse-logitech-g102", "Logitech G102 Gaming Mouse (wired)",
           ("g102",), ("wireless",),
           "Includes G102 Lightsync revision (same model line)."),
    _mouse("mouse-logitech-g304", "Logitech G304 Wireless Gaming Mouse",
           ("g304",), ("g305",),
           "G305 is the same mouse under another region name; kept exact to G304."),
    _mouse("mouse-logitech-g402", "Logitech G402 Hyperion Fury Gaming Mouse (wired)",
           ("g402",), ("wireless",)),
    _mouse("mouse-logitech-g502-hero", "Logitech G502 Hero Gaming Mouse (wired)",
           ("g502hero", "g502"), ("wireless", "lightspeed", "g502x", "g502lightspeed")),
    _mouse("mouse-logitech-g-pro-x-superlight",
           "Logitech G Pro X Superlight Wireless Gaming Mouse",
           ("gproxsuperlight", "proxsuperlight", "superlight"),
           ("superlight2", "headset")),
    _mouse("mouse-corsair-harpoon", "Corsair Harpoon RGB Gaming Mouse (wired)",
           ("harpoon",), ("wireless", "harpoonwireless")),
    _mouse("mouse-corsair-harpoon-wireless", "Corsair Harpoon RGB Wireless Gaming Mouse",
           ("harpoonwireless", "harpoon"), (),
           "Wireless variant; title must say wireless (checked via mandatory below)."),
    _mouse("mouse-corsair-katar-pro", "Corsair Katar Pro Gaming Mouse (wired)",
           ("katarpro", "katar"), ("wireless", "katarprowireless")),
    _mouse("mouse-corsair-m65", "Corsair M65 RGB Elite Gaming Mouse (wired)",
           ("m65",), ("wireless", "m65ultra", "m65wireless")),
    _mouse("mouse-corsair-dark-core", "Corsair Dark Core RGB Pro Wireless Gaming Mouse",
           ("darkcore",), ()),
)
# Harpoon Wireless needs a wireless token group; rebuild explicitly.
_MICE = _MICE[:6] + (
    Part(
        id="mouse-corsair-harpoon-wireless",
        name="Corsair Harpoon RGB Wireless Gaming Mouse",
        category="mouse",
        mandatory=(("harpoon",), ("wireless",), ("mouse", "gamingmouse")),
        forbidden=("keyboard", "headset", "mousepad"),
        expected_conditions=_NEW_USED,
        search_queries=_queries("Corsair Harpoon RGB Wireless Gaming Mouse"),
        notes="Wireless variant, distinguished from wired Harpoon.",
    ),
) + _MICE[7:]


# ------------------------------------------------------------- Headsets

def _headset(part_id, name, model_tokens, forbidden=(), notes="") -> Part:
    return Part(
        id=part_id,
        name=name,
        category="headset",
        mandatory=(model_tokens, ("headset", "headphone", "headphones", "gamingheadset")),
        forbidden=forbidden + ("mouse", "keyboard", "earbuds", "earphones"),
        expected_conditions=_NEW_USED,
        search_queries=_queries(name),
        notes=notes,
    )


_HEADSETS = (
    _headset("headset-steelseries-arctis-1", "SteelSeries Arctis 1 Gaming Headset",
             ("arctis1",), ("arctisnova",)),
    _headset("headset-steelseries-arctis-3", "SteelSeries Arctis 3 Gaming Headset",
             ("arctis3",), ("arctisnova",)),
    _headset("headset-steelseries-arctis-5", "SteelSeries Arctis 5 Gaming Headset",
             ("arctis5",), ("arctisnova",)),
    _headset("headset-steelseries-arctis-7", "SteelSeries Arctis 7 Gaming Headset",
             ("arctis7",), ("arctisnova", "arctis7p", "arctis7x", "arctis7plus")),
    _headset("headset-steelseries-arctis-nova-1", "SteelSeries Arctis Nova 1 Gaming Headset",
             ("arctisnova1", "nova1")),
    _headset("headset-steelseries-arctis-nova-3", "SteelSeries Arctis Nova 3 Gaming Headset",
             ("arctisnova3", "nova3")),
    _headset("headset-steelseries-arctis-nova-7", "SteelSeries Arctis Nova 7 Gaming Headset",
             ("arctisnova7", "nova7"), ("nova7p", "nova7x")),
    _headset("headset-logitech-g331", "Logitech G331 Gaming Headset", ("g331",)),
    _headset("headset-logitech-g335", "Logitech G335 Gaming Headset", ("g335",)),
    _headset("headset-logitech-g431", "Logitech G431 Gaming Headset", ("g431",)),
    _headset("headset-logitech-g435", "Logitech G435 Wireless Gaming Headset", ("g435",)),
    _headset("headset-logitech-g733", "Logitech G733 Wireless Gaming Headset", ("g733",)),
    _headset("headset-logitech-g-pro-x", "Logitech G Pro X Gaming Headset (wired)",
             ("gprox",), ("superlight", "prox2", "wireless", "lightspeed"),
             "Wired Pro X; Pro X Wireless / Pro X 2 are different parts. "
             "Superlight is the mouse, never this headset."),
    _headset("headset-corsair-hs35", "Corsair HS35 Gaming Headset",
             ("hs35",), ("hs35v2",)),
    _headset("headset-corsair-hs50", "Corsair HS50 Gaming Headset",
             ("hs50",), ("hs50pro",)),
    _headset("headset-corsair-hs55", "Corsair HS55 Gaming Headset", ("hs55",)),
    _headset("headset-corsair-hs65", "Corsair HS65 Gaming Headset", ("hs65",)),
    _headset("headset-corsair-hs80", "Corsair HS80 Gaming Headset", ("hs80",)),
    _headset("headset-corsair-void", "Corsair Void Gaming Headset",
             ("void",), ("voidelite", "voidpro")),
)


# ------------------------------------------------------------ Keyboards

def _keyboard(switch: str, connection: str, size: str) -> Part:
    switch_label = {
        "mechanical": "Mechanical",
        "semi": "Semi-Mechanical (mem-chanical)",
        "membrane": "Non-Mechanical (membrane)",
    }[switch]
    size_label = {"full": "Full-Size", "tkl": "TKL", "60": "60%"}[size]
    name = f"{switch_label} {size_label} {connection.capitalize()} Keyboard (any brand)"

    if switch == "mechanical":
        # "semimechanical" contains "mechanical", so semi/membrane
        # wording must be forbidden or semi titles would cross-match.
        switch_groups = (("mechanical",),)
        switch_forbidden = ("semimechanical", "memchanical", "membrane",
                            "nonmechanical")
    elif switch == "semi":
        switch_groups = (("semimechanical", "memchanical"),)
        switch_forbidden = ()
    else:  # membrane / non-mechanical
        # "nonmechanical" contains "mechanical"; do not forbid the bare
        # word or genuine non-mechanical titles would be rejected.
        switch_groups = (("membrane", "nonmechanical"),)
        switch_forbidden = ("semimechanical", "memchanical",
                            "mechanicalswitch", "hotswappable")

    if connection == "wireless":
        conn_groups = (("wireless", "bluetooth", "24ghz", "trimode", "triplemode"),)
        conn_forbidden: tuple[str, ...] = ()
    else:
        conn_groups = ()
        conn_forbidden = ("wireless", "bluetooth", "24ghz", "trimode", "triplemode")

    if size == "tkl":
        size_groups = (("tkl", "tenkeyless", "87key"),)
        size_forbidden = ("60percent", "61key")
    elif size == "60":
        size_groups = (("60percent", "61key", "60layout"),)
        size_forbidden = ("tkl", "tenkeyless")
    else:  # full: no TKL/60 claim; size token optional in real titles
        size_groups = ()
        size_forbidden = ("tkl", "tenkeyless", "87key", "60percent",
                          "61key", "65percent", "75percent")

    return Part(
        id=f"keyboard-{switch}-{connection}-{size}",
        name=name,
        category="keyboard",
        mandatory=switch_groups + conn_groups + size_groups + (("keyboard",),),
        forbidden=switch_forbidden + conn_forbidden + size_forbidden
        + ("mouse", "headset", "keycapsonly", "switchesonly"),
        expected_conditions=_NEW_USED,
        search_queries=_queries(name.replace(" (any brand)", "")),
        notes="Attribute-level (any brand); switch type must match exactly — "
              "semi-mechanical never counts as mechanical and vice versa. "
              "Exact model recorded on offer.",
    )


_KEYBOARDS = (
    *(_keyboard("mechanical", conn, size)
      for conn in ("wired", "wireless") for size in ("full", "tkl", "60")),
    _keyboard("semi", "wired", "full"),
    _keyboard("semi", "wired", "tkl"),
    _keyboard("semi", "wireless", "full"),
    _keyboard("membrane", "wired", "full"),
    _keyboard("membrane", "wired", "tkl"),
    _keyboard("membrane", "wireless", "full"),
)


# --------------------------------------------------------------- Chairs

_CHAIRS = (
    Part(
        id="chair-gaming",
        name="Gaming Chair (any brand)",
        category="chair",
        mandatory=(("gamingchair",),),
        forbidden=("officechair", "ergonomic", "meshchair", "chaircover",
                   "chairmat", "armrestonly"),
        expected_conditions=_NEW_USED,
        search_queries=_queries("gaming chair", "gaming chair price Pakistan"),
        notes="Attribute-level (any brand); exact model recorded on offer.",
    ),
    Part(
        id="chair-office",
        name="Office Chair (any brand)",
        category="chair",
        mandatory=(("officechair",),),
        forbidden=("gaming", "ergonomic", "mesh", "chaircover", "chairmat"),
        expected_conditions=_NEW_USED,
        search_queries=_queries("office chair", "office chair price Pakistan"),
        notes="Plain office chair; gaming and ergonomic/mesh chairs are "
              "separate parts. Attribute-level.",
    ),
    Part(
        id="chair-ergonomic-mesh",
        name="Ergonomic / Mesh Chair (any brand)",
        category="chair",
        mandatory=(("ergonomic", "mesh"), ("chair",)),
        forbidden=("gaming", "chaircover", "chairmat"),
        expected_conditions=_NEW_USED,
        search_queries=_queries("ergonomic mesh chair",
                                "ergonomic office chair Pakistan"),
        notes="Attribute-level (any brand); exact model recorded on offer.",
    ),
)


# --------------------------------------------------------------- Consoles
# Muhammad (24 Dec 2026 night): keep community data coming from console
# groups too. Exact variant only: PS5 disc != digital != Slim != Pro,
# Series S != Series X, Switch OLED != Lite. Bundles that include extra
# controllers/games are a different price and do not match console-only
# parts (controller token forbidden on consoles); storage size is
# recorded on the offer title.

def _console(part_id, name, mandatory, forbidden=(), notes=""):
    return Part(
        id=part_id, name=name, category="console",
        mandatory=mandatory,
        forbidden=forbidden + ("faulty", "forparts", "repaironly",
                               "emptybox", "boxonly"),
        expected_conditions=("used", "new"),
        search_queries=_queries(name, f"{name} used price Pakistan OLX"),
        notes=notes,
    )


_CONSOLES = (
    _console("console-ps4-slim", "Sony PlayStation 4 Slim (PS4 Slim)",
             (("ps4", "playstation4"), ("slim",)),
             ("pro", "ps5", "controller", "dualshock"),
             "Storage (500GB/1TB) recorded on offer; bundle excluded."),
    _console("console-ps4-pro", "Sony PlayStation 4 Pro (PS4 Pro)",
             (("ps4", "playstation4"), ("pro",)),
             ("slim", "ps5", "controller", "dualshock"),
             "1TB/2TB recorded on offer; bundle excluded."),
    _console("console-ps5-disc", "Sony PlayStation 5 Disc Edition (PS5 Disc)",
             (("ps5", "playstation5"), ("disc", "disk", "bluray", "cdversion")),
             ("digital", "slim", "pro", "controller", "dualsense"),
             "Original disc model; PS5 Slim/Pro are different parts."),
    _console("console-ps5-digital",
             "Sony PlayStation 5 Digital Edition (PS5 Digital)",
             (("ps5", "playstation5"), ("digital",)),
             ("disc", "disk", "bluray", "slim", "pro", "controller",
              "dualsense"),
             "Original digital model; PS5 Slim/Pro are different parts."),
    _console("console-ps5-controller",
             "Sony DualSense PS5 Controller",
             (("dualsense", "ps5controller", "playstation5controller"),),
             ("console", "edge", "chargingdock", "dockonly"),
             "DualSense only; DualSense Edge is a different part."),
    _console("console-xbox-series-s", "Microsoft Xbox Series S",
             (("xboxseriess",),),
             ("seriesx", "controller", "xboxone"),
             "512GB/1TB recorded on offer; bundle excluded."),
    _console("console-xbox-series-x", "Microsoft Xbox Series X",
             (("xboxseriesx",),),
             ("seriess", "controller", "xboxone"),
             "Bundle excluded; controller-only posts do not match."),
    _console("console-xbox-controller",
             "Microsoft Xbox Wireless Controller (Series X|S)",
             (("xboxcontroller", "xboxwirelesscontroller",
               "xboxseriescontroller", "seriesxcontroller",
               "seriesscontroller"),),
             ("console", "elite", "xbox360", "xboxone"),
             "Series X|S controller; Elite / Xbox One / 360 excluded."),
    _console("console-switch-oled", "Nintendo Switch OLED",
             (("switcholed",),),
             ("switchlite", "switch2", "controller", "joycononly"),
             "OLED model only; bundle excluded."),
    _console("console-switch-lite", "Nintendo Switch Lite",
             (("switchlite",),),
             ("switcholed", "switch2", "controller"),
             "Lite only; OLED is a different part."),
)


# -------------------------------------------------------------- Catalog

CATALOG: tuple[Part, ...] = (
    *_STARTER_CPUS,
    *_MOTHERBOARDS,
    *_GPUS,
    *_RAM,
    *_COOLERS,
    *_PSUS,
    *_CASES,
    *_MONITORS,
    *_MICE,
    *_HEADSETS,
    *_KEYBOARDS,
    *_CHAIRS,
    *_CONSOLES,
    # TODO(muhammad): "csb" — unclear, intentionally not added. See module docstring.
)

PARTS_BY_ID: dict[str, Part] = {part.id: part for part in CATALOG}

# Category display order for CLI/README grouping.
CATEGORY_ORDER: tuple[str, ...] = (
    "cpu", "motherboard", "gpu", "ram", "cooler", "psu", "case",
    "monitor", "mouse", "headset", "keyboard", "chair", "console",
)


def get_part(part_id: str) -> Part:
    try:
        return PARTS_BY_ID[part_id]
    except KeyError:
        known = ", ".join(sorted(PARTS_BY_ID))
        raise KeyError(f"Unknown part id {part_id!r}. Known: {known}") from None


def catalog_counts() -> dict[str, int]:
    """Part count per category, in display order."""
    counts = {category: 0 for category in CATEGORY_ORDER}
    for part in CATALOG:
        counts[part.category] = counts.get(part.category, 0) + 1
    return counts
