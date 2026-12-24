"""LLM interface (OpenRouter). Live agent loop lives in agent.py;

Planned role, strictly limited: adjudicate ambiguous title matches
and explain a verdict that deterministic Python already computed.
The LLM must never invent a price; every price is extracted verbatim
from a fetched page (see extract.py) and all maths is in pricing.py.

Free-tier reality (Dec 2026): 20 req/min, 50 req/day on :free models
(1,000/day after buying >= $10 credits). Pin a :free model with tool
calling + JSON-schema support; re-verify availability at build time.
"""

from __future__ import annotations

from .config import optional_key, require_key
from .pricing import Verdict
from .proxy import chat_available

DEFAULT_MODEL = "nvidia/nemotron-3.5-super-vl:free"


class LlmClient:
    def __init__(self, model: str | None = None) -> None:
        self.model = model or optional_key("OPENROUTER_MODEL") or DEFAULT_MODEL

    def is_configured(self) -> bool:
        return chat_available()  # own key or hosted proxy (v15)

    def explain_verdict(self, result: Verdict) -> str:
        require_key("OPENROUTER_API_KEY")  # clear "key not set" error first
        raise NotImplementedError(
            "Use agent.run_agent for live OpenRouter tool calling. The "
            "verdict message from pricing.py is already human-readable."
        )

    def adjudicate_match(self, title: str, part_name: str) -> bool:
        require_key("OPENROUTER_API_KEY")
        raise NotImplementedError(
            "Matching stays deterministic (match.py); ambiguous titles "
            "do not match and are reported, never guessed."
        )
