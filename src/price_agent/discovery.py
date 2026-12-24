"""Discovery: find retailer product-page URLs for a part.

Live implementation is tools.AgentTools.search_web (Exa). The planned provider
order (24 Dec analysis): Exa primary (~2,500 free searches/mo),
Tavily fallback (1,000/mo), domain-filtered to Pakistan retailers,
plus a URL registry so known part x store pages are re-checked with
zero search credits. Keys are read from the environment only.
"""

from __future__ import annotations

from dataclasses import dataclass

from .config import MissingKeyError, optional_key
from .proxy import search_available

# Pakistan retailer domains discovery will be filtered to (later step).
RETAILER_DOMAINS: tuple[str, ...] = (
    "czone.com.pk",
    "galaxy.com.pk",
    "paklap.pk",
    "techmatched.pk",
    "shophive.com",
    "zahcomputers.pk",
    "rbtechngames.com",
    "daraz.pk",
)


@dataclass(frozen=True)
class SearchResult:
    title: str
    url: str
    snippet: str = ""


class DiscoveryClient:
    """Thin wrapper kept for compatibility; prefer tools.search_web."""

    def __init__(self, provider: str = "exa") -> None:
        if provider not in ("exa", "tavily"):
            raise ValueError("provider must be 'exa' or 'tavily'")
        self.provider = provider

    @property
    def _key_name(self) -> str:
        return "EXA_API_KEY" if self.provider == "exa" else "TAVILY_API_KEY"

    def search(self, query: str, max_results: int = 8) -> list[SearchResult]:
        # v15: own key OR hosted proxy; tools.search_web reports
        # Free-mode skip honestly when neither is available.
        from .store import PriceStore
        from .tools import AgentTools
        with PriceStore(":memory:") as store:
            result = AgentTools(store).search_web(query, max_results=max_results)
        if "error" in result:
            if result.get("skipped"):
                raise MissingKeyError(result["error"])
            raise RuntimeError(result["error"])
        return [SearchResult(r["title"], r["url"], r["snippet"])
                for r in result["results"]]

    def is_configured(self) -> bool:
        return search_available()  # own key or hosted proxy (v15)
