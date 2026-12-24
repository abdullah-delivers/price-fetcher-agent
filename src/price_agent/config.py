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


_LOADED_PATHS: set[Path] = set()


def _load_dotenv(path: Path) -> None:
    """Minimal stdlib .env loader (KEY=value lines); real env wins.

    Each file loads once per process, so a key removed from the
    environment is not resurrected from .env on the next lookup.
    save_keys() updates os.environ directly for live changes.
    """
    path = path.resolve()
    if path in _LOADED_PATHS or not path.is_file():
        return
    _LOADED_PATHS.add(path)
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and value and key not in os.environ:
            os.environ[key] = value


def project_root() -> Path:
    """Folder holding .env / data/.

    Normal install runs from the project folder with PYTHONPATH=src,
    so src/price_agent -> repo root. If the package was pip-installed
    elsewhere, fall back to the current folder when it looks like the
    project folder (has data/ or .env.example).
    """
    root = Path(__file__).resolve().parents[2]
    if (root / "data").is_dir() or (root / ".env.example").is_file():
        return root
    cwd = Path.cwd()
    if (cwd / "data").is_dir() or (cwd / ".env.example").is_file():
        return cwd
    return root


def load_env(root: Path | None = None) -> None:
    if root is not None:
        _load_dotenv(root / ".env")
        return
    _load_dotenv(Path.cwd() / ".env")
    _load_dotenv(project_root() / ".env")


# Keys the first-run setup card may save. Nothing else is writable
# through the UI.
SAVABLE_KEYS = ("OPENROUTER_API_KEY", "EXA_API_KEY")


def save_keys(values: dict[str, str]) -> dict[str, bool]:
    """Write keys to the local .env only; return set/not-set booleans.

    Preserves every other .env line, never logs or returns a value,
    and updates os.environ so the running UI uses the new keys
    without a restart.
    """
    clean = {k: v.strip() for k, v in values.items()
             if k in SAVABLE_KEYS and v and v.strip()}
    if not clean:
        raise ValueError("no key provided")
    env_path = project_root() / ".env"
    lines: list[str] = []
    if env_path.is_file():
        lines = env_path.read_text(encoding="utf-8").splitlines()
    seen: set[str] = set()
    out: list[str] = []
    for line in lines:
        key = line.split("=", 1)[0].strip() if "=" in line else ""
        if key in clean:
            out.append(f"{key}={clean[key]}")
            seen.add(key)
        else:
            out.append(line)
    for key, value in clean.items():
        if key not in seen:
            out.append(f"{key}={value}")
    env_path.write_text("\n".join(out) + "\n", encoding="utf-8")
    for key, value in clean.items():
        os.environ[key] = value
    return {k: bool(os.environ.get(k, "").strip()) for k in SAVABLE_KEYS}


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
