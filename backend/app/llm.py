"""LLM client with provider fallback: Anthropic -> OpenAI -> Groq.

Callers pass OpenAI-style messages ({"role": "system"|"user"|"assistant", "content": str}).
Groq exposes an OpenAI-compatible API, so the OpenAI SDK covers both of those; Anthropic
messages are converted to the Messages API shape (system prompt passed separately).

Two guards keep a slow or failing provider from stalling participants' replies:
- a deadline (LLM_DEADLINE_SECONDS) for the whole chain: each call gets at most the time that is left, and
  when it runs out the caller falls back to the best document excerpt;
- a circuit breaker per provider: after LLM_BREAKER_FAILURES failures in a row the provider is skipped for
  LLM_BREAKER_COOLDOWN_SECONDS, then tried again with one call (closed again if that succeeds).
The SDKs don't retry on their own: the next provider is the retry.
"""

import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache

from anthropic import Anthropic
from openai import OpenAI

from .config import get_settings

log = logging.getLogger(__name__)

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
PROVIDER_NAMES = ("anthropic", "openai", "groq")  # also the `provider` stored on the messages they answered


@dataclass
class Provider:
    name: str
    model: str
    complete: Callable[[list[dict], float], str]  # (messages, timeout seconds) -> raw text (a JSON object)


@dataclass
class LLMResult:
    data: dict
    provider: str


# ---------- provider adapters ----------

def _openai_compatible(client: OpenAI, model: str) -> Callable[[list[dict], float], str]:
    def complete(messages: list[dict], timeout: float) -> str:
        resp = client.chat.completions.create(
            timeout=timeout,
            model=model,
            messages=messages,
            response_format={"type": "json_object"},
            temperature=0.3,
            # Includes reasoning tokens on reasoning models (Groq's gpt-oss), so keep the cap generous.
            max_completion_tokens=get_settings().llm_max_output_tokens,
        )
        return resp.choices[0].message.content or ""

    return complete


def _to_anthropic(messages: list[dict]) -> tuple[str, list[dict]]:
    """Split out system prompts and make the turns valid for the Messages API
    (must start with a user turn; consecutive same-role turns are merged)."""
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    turns: list[dict] = []
    for m in messages:
        if m["role"] not in ("user", "assistant") or not (m.get("content") or "").strip():
            continue
        if turns and turns[-1]["role"] == m["role"]:
            turns[-1]["content"] += "\n\n" + m["content"]
        else:
            turns.append({"role": m["role"], "content": m["content"]})
    if not turns or turns[0]["role"] != "user":
        turns.insert(0, {"role": "user", "content": "(conversation continues)"})
    return system, turns


def _anthropic(client: Anthropic, model: str) -> Callable[[list[dict], float], str]:
    def complete(messages: list[dict], timeout: float) -> str:
        system, turns = _to_anthropic(messages)
        resp = client.messages.create(
            timeout=timeout,
            model=model,
            max_tokens=get_settings().llm_max_output_tokens,
            system=system + "\n\nOutput only the JSON object: no code fences, no text before or after it.",
            messages=turns,
        )
        return "".join(b.text for b in resp.content if b.type == "text")

    return complete


@lru_cache(maxsize=1)
def _providers() -> list[Provider]:
    """Clients are created once per process (they hold connection pools)."""
    s = get_settings()
    t = s.llm_timeout_seconds
    providers: list[Provider] = []
    if s.anthropic_api_key:
        client = Anthropic(api_key=s.anthropic_api_key, timeout=t, max_retries=0)
        providers.append(Provider("anthropic", s.anthropic_model, _anthropic(client, s.anthropic_model)))
    if s.openai_api_key:
        client = OpenAI(api_key=s.openai_api_key, timeout=t, max_retries=0)
        providers.append(Provider("openai", s.openai_model, _openai_compatible(client, s.openai_model)))
    if s.groq_api_key:
        client = OpenAI(api_key=s.groq_api_key, base_url=GROQ_BASE_URL, timeout=t, max_retries=0)
        providers.append(Provider("groq", s.groq_model, _openai_compatible(client, s.groq_model)))
    return providers


def configured_providers() -> list[str]:
    return [p.name for p in _providers()]


# ---------- circuit breaker ----------

class Breaker:
    """Consecutive failures per provider (in memory: per backend process). Open = skip until the cooldown ends."""

    def __init__(self):
        self._failures: dict[str, int] = {}
        self._open_until: dict[str, float] = {}
        self._lock = threading.Lock()

    def allow(self, name: str) -> bool:
        with self._lock:
            until = self._open_until.get(name)
            if until is None:
                return True
            if time.monotonic() < until:
                return False
            # Half-open: let one call through; it re-opens the breaker straight away if it fails.
            self._open_until.pop(name)
            self._failures[name] = get_settings().llm_breaker_failures - 1
            return True

    def success(self, name: str) -> None:
        with self._lock:
            self._failures.pop(name, None)

    def failure(self, name: str) -> None:
        s = get_settings()
        with self._lock:
            n = self._failures.get(name, 0) + 1
            self._failures[name] = n
            if s.llm_breaker_failures > 0 and n >= s.llm_breaker_failures:
                self._open_until[name] = time.monotonic() + s.llm_breaker_cooldown_seconds
                log.warning("LLM provider %s failed %d times in a row: skipped for %ss", name, n, s.llm_breaker_cooldown_seconds)

    def open_providers(self) -> list[str]:
        now = time.monotonic()
        with self._lock:
            return [n for n, until in self._open_until.items() if until > now]

    def reset(self) -> None:
        with self._lock:
            self._failures.clear()
            self._open_until.clear()


breaker = Breaker()


# ---------- JSON handling ----------

class MalformedJSON(ValueError):
    pass


JSON_ATTEMPTS = 2  # models occasionally emit invalid JSON; retry once before falling back


def _is_json_error(exc: Exception) -> bool:
    # Our own parse/shape check, or the provider's JSON-mode validator (Groq: "json_validate_failed").
    return isinstance(exc, MalformedJSON) or "json_validate_failed" in str(exc)


def _parse(content: str) -> dict:
    text = content.strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        # Tolerate code fences or stray prose around the object (no JSON mode on Anthropic).
        start, end = text.find("{"), text.rfind("}")
        try:
            data = json.loads(text[start : end + 1]) if 0 <= start < end else None
        except json.JSONDecodeError:
            data = None
        if data is None:
            raise MalformedJSON(f"invalid JSON ({len(content)} chars)") from None  # no model output in logs
    if not isinstance(data, dict) or not isinstance(data.get("reply"), str):
        raise MalformedJSON(f"unexpected LLM payload ({len(content)} chars)")
    return data


MIN_CALL_SECONDS = 2.0  # less time than this left before the deadline: don't start another call


def chat_json(messages: list[dict]) -> LLMResult | None:
    """Ask each provider in turn for a JSON object, within the deadline. Returns None if all fail."""
    s = get_settings()
    deadline = time.monotonic() + s.llm_deadline_seconds
    for p in _providers():
        if not breaker.allow(p.name):
            continue
        for attempt in range(1, JSON_ATTEMPTS + 1):
            left = deadline - time.monotonic()
            if left < MIN_CALL_SECONDS:
                log.warning("LLM deadline of %ss reached; answering without the LLM", s.llm_deadline_seconds)
                return None
            try:
                result = LLMResult(data=_parse(p.complete(messages, min(s.llm_timeout_seconds, left))), provider=p.name)
            except Exception as exc:  # noqa: BLE001 - any failure moves on to the next provider
                json_error = _is_json_error(exc)
                retry = json_error and attempt < JSON_ATTEMPTS
                log.warning("LLM provider %s failed (attempt %d)%s: %s",
                            p.name, attempt, ", retrying" if retry else "", str(exc)[:300])
                if retry:
                    continue
                if not json_error:  # bad output isn't an outage: only timeouts / API errors trip the breaker
                    breaker.failure(p.name)
                break
            breaker.success(p.name)
            return result
    return None
