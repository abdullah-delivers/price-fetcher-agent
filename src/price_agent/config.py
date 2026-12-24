"""Environment config. Keys come from the environment or a local .env.

Keys are created by Muhammad himself and kept in his local .env only —
never hardcoded, never shared in chat, never committed (.gitignore
protects .env*). v1 commands (catalog/demo/check/tests) need no keys.
"""

from __future__ import annotations

import os
from pathlib import Path


class MissingKeyError(RuntimeError):
    """Raised when a required API key is not set, with setup guidance."""


def _load_dotenv(path: Path) -> None:
    """Minimal stdlib .env loader (KEY=value lines); real env wins."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and value and key not in os.environ:
            os.environ[key] = value


def load_env(project_root: Path | None = None) -> None:
    if project_root is not None:
        _load_dotenv(project_root / ".env")
        return
    _load_dotenv(Path.cwd() / ".env")
    # Also the project root (src/price_agent -> repo root), so the
    # agent finds Muhammad's local .env whatever directory he runs from.
    _load_dotenv(Path(__file__).resolve().parents[2] / ".env")


def require_key(name: str) -> str:
    load_env()
    value = os.environ.get(name, "").strip()
    if not value:
        raise MissingKeyError(
            f"{name} is not set. Copy .env.example to .env in the project "
            f"root and put your own {name} there (never commit .env, "
            f"never share the key in chat). "
            f"Note: catalog/demo/check/tests work without any key."
        )
    return value


def optional_key(name: str) -> str:
    load_env()
    return os.environ.get(name, "").strip()
