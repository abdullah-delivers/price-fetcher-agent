"""The agent brain: LLM + tools + memory + chart output.

Muhammad's clarification (24 Dec 2026): we are building an AGENT,
not a script/site. The model plans and calls tools; Python tools
validate everything and decide verdicts. The model can never save
or state a price that did not come verbatim from a fetched page or
a pasted community post (see tools.py evidence guardrail).

Model: OpenRouter, pinned free tools model by default
(nvidia/nemotron-3.5-super-vl:free, verified in 24 Dec analysis),
override with OPENROUTER_MODEL in local .env. Priority (v15):
user's own key in local .env > optional hosted proxy (keys
server-side, proxy/worker.js) > Free mode (deterministic fallback,
no dead error). Keys never hardcoded, never in chat. Free tier:
20 req/min, 50/day; loop is step-capped and 429s back off.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from .config import MissingKeyError, optional_key, require_key
from .llm import DEFAULT_MODEL
from .proxy import ProxyError, chat_available, chat_via, chat_via_proxy
from .tools import TOOL_SCHEMAS, AgentTools

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

SYSTEM_PROMPT = """You are Muhammad's PC price agent for the Pakistan market.
Goal: check the market for the SAME component and decide what price is good.

Rules you must follow:
- Use tools for every fact. Never invent a price, store, or stock state.
- A price is only real if extract_offer or import_community_post returned
  it verbatim; save it with save_history(evidence_id) before comparing.
- Separate buckets always: new/tray/used/refurbished, and store vs
  dealer vs community. Present each verdict separately with evidence URLs.
- compare_prices numbers are computed by Python — present them unchanged.
  If status is insufficient_data, say so honestly; do not guess a price.
- Exact match only: RX 580 8GB is not 4GB, 1050 Ti is not 1050.
- Finish with: verdict per bucket, lowest offer + link, and chart path
  from make_chart when history exists.
- Community data: check_community_posts only reads publicly indexed
  OLX/Daraz/Reddit/public FB/public Insta snippets. PPG and private
  FB/Insta/WhatsApp groups are paste-import via the inbox — never
  claim you read a private group, never scrape one. Platform tags
  (community-fb/olx/...) share one community bucket per condition;
  show the platform/group in the evidence. Asking != sold; stale
  (>30 days) posts are evidence only.
- If a tool returns an error (missing key, blocked domain, robots),
  report it plainly and use the seed registry / saved history instead.
"""


@dataclass
class AgentResult:
    answer: str
    steps: int
    tool_calls: list[dict] = field(default_factory=list)
    usage: list[dict] = field(default_factory=list)
    stopped_reason: str = "final_answer"


class OpenRouterClient:
    """Minimal OpenAI-compatible chat client over stdlib urllib."""

    def __init__(self, model: str | None = None, sleep=time.sleep) -> None:
        self.model = model or optional_key("OPENROUTER_MODEL") or DEFAULT_MODEL
        self._sleep = sleep
        # Per-step cap (v18): one free-model call may never eat the
        # whole budget. run_agent tightens this to time remaining.
        self.timeout = 20.0

    def __call__(self, messages: list[dict], tools: list[dict]) -> dict:
        body = {
            "model": self.model, "messages": messages, "tools": tools,
            # 700 (was 1200): shorter answers, faster free-model calls.
            # Tool schemas stay full — trimming them risks breakage.
            "max_tokens": 700, "temperature": 0.2,
        }
        if not optional_key("OPENROUTER_API_KEY") and \
                chat_via() == "proxy":
            try:
                return chat_via_proxy(body, timeout=self.timeout)
            except ProxyError as exc:
                raise RuntimeError(str(exc)) from exc
        key = require_key("OPENROUTER_API_KEY")
        payload = json.dumps(body).encode()
        delay = 2.0
        for attempt in range(4):
            request = urllib.request.Request(
                OPENROUTER_URL, data=payload,
                headers={"Content-Type": "application/json",
                         "Authorization": f"Bearer {key}",
                         "X-Title": "Price Fetcher Agent"})
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as resp:
                    return json.loads(resp.read().decode("utf-8", "replace"))
            except urllib.error.HTTPError as exc:
                if exc.code == 429 and attempt < 3:
                    retry_after = exc.headers.get("Retry-After") if exc.headers else None
                    self._sleep(float(retry_after) if retry_after else delay)
                    delay *= 2
                    continue
                raise RuntimeError(
                    f"OpenRouter HTTP {exc.code} (free tier is 20/min, "
                    "50/day — wait and retry)") from exc
        raise RuntimeError("OpenRouter rate-limited after retries")


def _rs(value) -> str:
    return "—" if value is None else f"Rs {float(value):,.0f}"


def synthesize_partial_answer(goal: str, tool_calls: list[dict],
                              reason: str = "step_limit") -> str:
    """Deterministic final answer from gathered tool results (v18).

    Muhammad's screenshot: "xbox prices" waited 80.3s and got only
    a raw step-limit message. That string must never be the whole
    answer again — whatever the tools gathered is summarised here
    as a table (parts checked, offers saved, lowest per bucket),
    with errors named plainly and a concrete next step.
    """
    from .catalog import get_part
    parts: list[str] = []
    verdict_rows: list[tuple[str, dict]] = []
    offers_saved = 0
    errors: list[str] = []
    chart_path = ""
    for call in tool_calls or []:
        result = call.get("result") or {}
        args = call.get("arguments") or {}
        pid = result.get("part_id") or args.get("part_id")
        if pid and pid not in parts:
            parts.append(pid)
        if result.get("saved_offer_id"):
            offers_saved += 1
        diag = result.get("diagnostics") or {}
        for row in (diag.get("per_source") or {}).values():
            offers_saved += int(row.get("saved") or 0)
        if isinstance(result.get("saved"), int):
            offers_saved += result["saved"]
        for verdict in result.get("verdicts") or []:
            verdict_rows.append((pid or "", verdict))
        if result.get("chart_path"):
            chart_path = str(result["chart_path"])
        if result.get("error"):
            errors.append(str(result["error"]))
    budget = ("time budget" if reason == "time_budget"
              else "step budget")
    lines = ["## What I found so far",
             f"The agent reached its {budget}, so here is everything "
             "gathered — summarised by Python, no price invented."]
    if parts:
        names = []
        for pid in parts:
            try:
                names.append(get_part(pid).name)
            except KeyError:
                names.append(pid)
        lines.append("**Parts checked:** " + ", ".join(names) + ".")
    lines.append(f"**Offers saved this run:** {offers_saved}.")
    # v20: show the actual saved offers (price + link) even when
    # no verdict was reached — "offers saved: 3" alone is useless.
    saved_rows: list[str] = []
    for call in tool_calls or []:
        result = call.get("result") or {}
        for verdict in result.get("verdicts") or []:
            for offer in verdict.get("offers") or []:
                if offer.get("price_pkr") is not None:
                    saved_rows.append(
                        f"- {_rs(offer.get('price_pkr'))} "
                        f"({verdict.get('condition')} · "
                        f"{verdict.get('source')}) at "
                        f"{offer.get('display_store') or offer.get('store') or 'listing'}"
                        + (f" — {offer['url']}" if offer.get("url") else ""))
        offer = result.get("offer") or {}
        if offer.get("price_pkr") is not None:
            saved_rows.append(
                f"- {_rs(offer.get('price_pkr'))} "
                f"({offer.get('condition')} · {offer.get('source')}) "
                f"at {offer.get('store') or 'listing'}"
                + (f" — {offer['url']}" if offer.get("url") else ""))
    if saved_rows:
        lines.append("**Saved offers:**")
        lines += list(dict.fromkeys(saved_rows))[:10]
    usable = [(pid, v) for pid, v in verdict_rows
              if v.get("lowest_pkr") is not None]
    if usable:
        lines += ["", "| Part | Bucket | Lowest | Range / Median | Verdict |",
                  "|---|---|---|---|---|"]
        seen = set()
        for pid, v in usable:
            key = (pid, v.get("condition"), v.get("source"))
            if key in seen:
                continue
            seen.add(key)
            try:
                name = get_part(pid).name if pid else "—"
            except KeyError:
                name = pid
            if v.get("status") == "ok":
                verdict = v.get("lowest_band") or "verdict"
                spread = _rs(v.get("median_pkr"))
            elif (v.get("n_offers") or v.get("n_stores") or 0) >= 2:
                verdict = "only 2 offers — low confidence"
                spread = (f"{_rs(v.get('range_low_pkr'))}–"
                          f"{_rs(v.get('range_high_pkr'))}")
            else:
                verdict = "single offer, no verdict yet"
                spread = "single offer"
            lines.append(
                f"| {name} | {v.get('condition')} · {v.get('source')} "
                f"| **{_rs(v.get('lowest_pkr'))}** "
                f"({v.get('lowest_store') or 'unknown seller'}) "
                f"| {spread} | {verdict} |")
    elif verdict_rows:
        lines.append("No in-stock offers in the buckets checked — "
                     "insufficient data, no price guessed.")
    else:
        lines.append("No price verdict was reached yet — the tools "
                     "above are as far as it got.")
    if chart_path:
        lines.append(f"Chart: {chart_path}")
    unique_errors = list(dict.fromkeys(errors))[:3]
    if unique_errors:
        lines.append("**Blocked by:** " + " ".join(unique_errors))
    known = [pid for pid in parts
             if pid in __import__("price_agent.catalog",
                                  fromlist=["PARTS_BY_ID"]).PARTS_BY_ID]
    if known:
        names = []
        for pid in known:
            try:
                names.append(get_part(pid).name)
            except KeyError:
                pass
        lines.append(
            "Next step: press **Sweep Stores** / **Check Community** "
            "for " + " + ".join(names)
            + ", or ask \"price of " + " with ".join(names)
            + "\" — that answers deterministically in seconds.")
    else:
        lines.append("Next step: ask a narrower price question like "
                     "\"price of RX 580 8GB\" or \"xbox prices\" — "
                     "those answer deterministically in seconds.")
    return "\n".join(lines)


def run_agent(goal: str, tools: AgentTools, client=None,
              max_steps: int = 4, time_budget_s: float = 35.0,
              clock=time.monotonic) -> AgentResult:
    """Tool-calling loop. `client` is injectable for mock tests."""
    if client is None:
        client = OpenRouterClient()
        if not optional_key("OPENROUTER_API_KEY") and not chat_available():
            raise MissingKeyError(
                "Free mode: the agent brain is off (no "
                "OPENROUTER_API_KEY and no hosted proxy). Everything "
                "else works without keys — sweep, Starter Pack, fast "
                "price answers, paste-import, graphs. Unlock the "
                "brain via the setup card (own free key) or the "
                "hosted proxy (no key needed).")
    messages: list[dict] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": goal},
    ]
    result = AgentResult(answer="", steps=0)
    empty_retried = False
    step = 0
    started = clock()
    while step < max_steps:
        remaining = time_budget_s - (clock() - started)
        if remaining <= 0:
            result.answer = synthesize_partial_answer(
                goal, result.tool_calls, reason="time_budget")
            result.stopped_reason = "time_budget"
            return result
        if hasattr(client, "timeout"):
            client.timeout = max(1.0, min(20.0, remaining))
        step += 1
        result.steps = step
        response = client(messages, TOOL_SCHEMAS)
        if isinstance(response, dict) and response.get("usage"):
            result.usage.append(response["usage"])
        try:
            message = response["choices"][0]["message"]
        except (KeyError, IndexError, TypeError):
            result.answer = synthesize_partial_answer(
                goal, result.tool_calls, reason="bad_model_response")
            result.stopped_reason = "bad_model_response"
            return result
        tool_calls = message.get("tool_calls") or []
        if not tool_calls:
            content = message.get("content") or ""
            if content.strip():
                result.answer = content
                return result
            # Empty final answer (v10: "tell me about RX 6800xt"
            # waited 27.5s for a blank reply). Retry ONCE with a
            # nudge without consuming a step, so max_steps /
            # max_tokens behaviour is otherwise unchanged; a second
            # blank stops as empty_answer and the caller substitutes
            # a deterministic fallback — a raw blank answer is
            # never shown to Muhammad.
            if empty_retried:
                result.answer = (
                    "The free model returned an empty answer. Try "
                    "asking as a price question, e.g. 'price of "
                    "RX 6800 XT', or press Check Community for the "
                    "selected part.")
                result.stopped_reason = "empty_answer"
                return result
            empty_retried = True
            step -= 1  # the nudge retry re-runs this step
            messages.append({
                "role": "user",
                "content": "Your previous reply was empty. Answer "
                           "the goal now, using tools if needed; "
                           "if data is insufficient, say so "
                           "honestly in one short paragraph."})
            continue
        messages.append({"role": "assistant",
                         "content": message.get("content"),
                         "tool_calls": tool_calls})
        for call in tool_calls:
            fn = call.get("function", {})
            name = fn.get("name", "")
            raw_args = fn.get("arguments") or "{}"
            try:
                arguments = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
            except json.JSONDecodeError:
                arguments = None
            if not isinstance(arguments, dict):
                tool_result = {"error": "tool arguments were not a JSON object"}
            else:
                tool_result = tools.dispatch(name, arguments)
            result.tool_calls.append(
                {"name": name, "arguments": arguments, "result": tool_result})
            messages.append({
                "role": "tool", "tool_call_id": call.get("id", name),
                "content": json.dumps(tool_result, default=str)[:8000],
            })
    result.answer = synthesize_partial_answer(
        goal, result.tool_calls, reason="step_limit")
    result.stopped_reason = "step_limit"
    return result
