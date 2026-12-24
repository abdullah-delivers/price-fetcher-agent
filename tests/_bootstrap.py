"""Make `price_agent` importable under plain unittest without install."""

import os
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

os.environ.setdefault("PRICE_DIRECT_FETCH", "0")
os.environ.setdefault("PRICE_STORE_SEARCH", "0")
