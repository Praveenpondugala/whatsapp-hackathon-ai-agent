"""LLM provider chain: fallback, total deadline and per-provider circuit breaker (no network calls)."""

import json

import pytest

from app import llm
from app.config import get_settings
from app.llm import chat_json  # the real one: conftest replaces llm.chat_json for the other tests

OK = json.dumps({"reply": "Hall A."})
MSGS = [{"role": "user", "content": "where?"}]


class FakeProvider:
    def __init__(self, name: str, outcomes: list):
        self.name, self.outcomes, self.timeouts = name, list(outcomes), []

    def complete(self, messages, timeout):
        self.timeouts.append(timeout)
        out = self.outcomes.pop(0) if self.outcomes else OK
        if isinstance(out, Exception):
            raise out
        return out

    def provider(self) -> llm.Provider:
        return llm.Provider(self.name, "model", self.complete)


@pytest.fixture
def providers(monkeypatch):
    llm.breaker.reset()
    chain: list[FakeProvider] = []
    monkeypatch.setattr(llm, "_providers", lambda: [f.provider() for f in chain])
    yield chain
    llm.breaker.reset()


def test_falls_back_to_next_provider(providers):
    a, b = FakeProvider("anthropic", [TimeoutError("slow")]), FakeProvider("openai", [OK])
    providers += [a, b]
    assert chat_json(MSGS).provider == "openai"


def test_breaker_skips_failing_provider_then_retries_after_cooldown(providers, monkeypatch):
    s = get_settings()
    a, b = FakeProvider("anthropic", [RuntimeError("down")] * s.llm_breaker_failures), FakeProvider("openai", [])
    providers += [a, b]
    for _ in range(s.llm_breaker_failures):
        assert chat_json(MSGS).provider == "openai"
    assert llm.breaker.open_providers() == ["anthropic"]
    chat_json(MSGS)
    assert len(a.timeouts) == s.llm_breaker_failures  # skipped while open

    now = llm.time.monotonic()
    monkeypatch.setattr(llm.time, "monotonic", lambda: now + s.llm_breaker_cooldown_seconds + 1)
    assert chat_json(MSGS).provider == "anthropic"  # half-open trial succeeds and closes the breaker
    assert llm.breaker.open_providers() == []


def test_bad_json_does_not_trip_breaker(providers):
    a = FakeProvider("anthropic", ["not json"] * (llm.JSON_ATTEMPTS * get_settings().llm_breaker_failures))
    providers.append(a)
    for _ in range(get_settings().llm_breaker_failures):
        assert chat_json(MSGS) is None
    assert llm.breaker.open_providers() == []


def test_deadline_caps_call_timeouts_and_stops_the_chain(providers, monkeypatch):
    s = get_settings()
    clock = [0.0]
    monkeypatch.setattr(llm.time, "monotonic", lambda: clock[0])

    class Slow(FakeProvider):
        def complete(self, messages, timeout):
            clock[0] += timeout  # the call uses all the time it is given, then times out
            return super().complete(messages, timeout)

    a = Slow("anthropic", [TimeoutError()])
    b = Slow("openai", [TimeoutError()])
    c = Slow("groq", [OK])
    providers += [a, b, c]
    assert chat_json(MSGS) is None
    assert a.timeouts == [s.llm_timeout_seconds]
    assert b.timeouts == [s.llm_deadline_seconds - s.llm_timeout_seconds]  # only the time left
    assert c.timeouts == []  # deadline reached before the third provider
