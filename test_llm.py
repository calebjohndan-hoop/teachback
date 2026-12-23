"""Choosing a Gemini model and coping when one is busy (no network needed)."""
from types import SimpleNamespace

import pytest

import llm
from llm import GeminiLLM, LLMError, usable_flash


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(llm, "_AVAILABLE", [])
    monkeypatch.setattr(llm, "_RESOLVED", {})
    monkeypatch.setattr(llm, "_RESTING", {})


def gemini(models, answers):
    """A GeminiLLM whose network is replaced: answers maps model name -> text or an Exception."""
    g = GeminiLLM("fake-key", "gemini-3.5-flash-lite")
    calls = []

    def generate(model, contents, config):
        calls.append(model)
        a = answers.get(model, RuntimeError("404 NOT_FOUND"))
        if isinstance(a, Exception):
            raise a
        return SimpleNamespace(text=a)

    def listing(**k):
        if isinstance(models, Exception):
            raise models
        return [SimpleNamespace(name=f"models/{m}", supported_actions=["generateContent"]) for m in models]
    g._client = SimpleNamespace(models=SimpleNamespace(generate_content=generate, list=listing))
    g.calls = calls
    return g


def test_lite_then_newest_then_stable():
    got = usable_flash(["gemini-3.5-flash", "gemini-3.10-flash-lite", "gemini-3.9-flash-lite", "gemini-4-flash-image",
                        "gemini-3.10-flash-lite-preview", "gemini-4-pro"])
    assert got == ["gemini-3.10-flash-lite", "gemini-3.10-flash-lite-preview", "gemini-3.9-flash-lite", "gemini-3.5-flash"]


def test_busy_model_is_swapped_and_later_retried(monkeypatch):
    models = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]
    g = gemini(models, {models[0]: RuntimeError("503 UNAVAILABLE"), models[1]: '{"ok": 1}'})
    assert g.json("evaluate", "s", "p") == {"ok": 1} and g.calls == models
    assert GeminiLLM("k", models[0]).model == models[1]          # remembers the stand-in...
    now = llm.time.time()
    monkeypatch.setattr(llm.time, "time", lambda: now + llm.STAND_IN_SECONDS + 1)
    assert GeminiLLM("k", models[0]).model == models[0]          # ...but not for ever


def test_a_failed_model_list_is_asked_for_again():
    assert gemini(RuntimeError("blip"), {})._available() == []
    assert gemini(["gemini-3.5-flash-lite"], {})._available() == ["gemini-3.5-flash-lite"]


def test_unreadable_json_is_retried_once_then_reported():
    g = gemini(["gemini-3.5-flash-lite"], {"gemini-3.5-flash-lite": "sorry, no"})
    with pytest.raises(LLMError):
        g.json("evaluate", "s", "p")
    assert len(g.calls) == 2


def test_audio_is_sent_as_audio():
    g = gemini(["gemini-3.5-flash-lite"], {"gemini-3.5-flash-lite": " hello "})
    assert g.transcribe(b"RIFF", "audio/wav", "write it down") == "hello"


def test_a_short_overload_is_waited_out(monkeypatch):
    from llm import FallbackLLM
    from mock import MockLLM
    naps = []
    monkeypatch.setattr(llm.time, "sleep", naps.append)

    class Flaky:
        left = 3

        def json(self, *a, **k):
            Flaky.left -= 1
            if Flaky.left >= 0:
                raise LLMError("busy")
            return {"concepts": []}
    assert FallbackLLM(Flaky(), MockLLM()).json("evaluate", "s", "p") == {"concepts": []}
    assert naps == [2, 4, 7]
    Flaky.left = 9
    with pytest.raises(LLMError, match="wasn't marked"):
        FallbackLLM(Flaky(), MockLLM()).json("evaluate", "s", "p")


def test_a_model_with_no_quota_left_is_skipped_next_time():
    models = [f"gemini-3.{n}-flash-lite" for n in (5, 4, 3, 2, 1)] + ["gemini-3.5-flash", "gemini-3-flash"]
    spent = RuntimeError("429 RESOURCE_EXHAUSTED GenerateRequestsPerDayPerProjectPerModel-FreeTier")
    g = gemini(models, {**{m: spent for m in models}, "gemini-3-flash": '{"ok": 1}'})
    assert g.json("evaluate", "s", "p") == {"ok": 1} and len(g.calls) == 7   # got there in the end
    g.calls.clear()
    g.model = models[0]
    assert g.json("evaluate", "s", "p") == {"ok": 1} and g.calls == ["gemini-3-flash"]  # straight there


def test_running_out_of_quota_is_said_plainly():
    g = gemini(["gemini-3.5-flash-lite"], {"gemini-3.5-flash-lite": RuntimeError("429 RESOURCE_EXHAUSTED")})
    with pytest.raises(LLMError, match="free limit"):
        g.json("evaluate", "s", "p")
