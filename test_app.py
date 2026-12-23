"""Click through the real Streamlit interface."""
import os

import pytest
from streamlit.testing.v1 import AppTest

import coach
import llm
from llm import LLMError
from mock import MockLLM

APP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.py")
VOLT = "Voltage is the electrical push, the potential difference in volts."


@pytest.fixture
def app(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr("time.sleep", lambda s: None)
    return AppTest.from_file(APP, default_timeout=30).run()


def start(at, quick=0):
    at.button(key=f"quick_{quick}").click().run()
    at.button(key="start").click().run()
    assert not at.exception
    return at


def bubbles(at):
    return [m.children[0].proto.body if hasattr(m.children[0].proto, "body") else "" for m in at.chat_message]


def test_ui_end_to_end(app):
    at = start(app)
    assert len(at.chat_message) == 1
    at.chat_input(key="chat").set_value(VOLT).run()
    assert not at.exception and len(at.chat_message) == 3
    at.button(key="finish").click().run()
    assert not at.exception
    assert any("Marking scheme" in m.value for m in at.markdown)
    assert sum("/100" in m.value for m in at.sidebar.markdown) == 1  # progress recorded
    at.button(key="reteach").click().run()
    s = at.session_state["session"]
    assert not at.exception and s.reteach and all(c.status == "not_covered" for c in s.concepts)
    at.chat_input(key="chat").set_value(VOLT).run()
    at.button(key="finish").click().run()
    rec = at.session_state["topics"]["ohm's law"]
    assert len(rec["marks"]) == 2 and rec["marks"][1][1] >= rec["marks"][0][1]  # one topic, two marks
    assert any(" → " in m.value for m in at.sidebar.markdown)
    at.button(key="new").click().run()
    assert not at.exception and at.button(key="start")


def test_start_without_a_topic_says_what_to_do(app):
    app.button(key="start").click().run()
    assert "Type a topic first" in app.warning[0].value


def test_teach_again_keeps_your_choices(app):
    app.radio(key="persona").set_value("skeptic").run()
    app.slider(key="rounds").set_value(9).run()
    at = start(app)
    at.chat_input(key="chat").set_value(VOLT).run()
    at.button(key="finish").click().run()
    at.button(key="again").click().run()
    s = at.session_state["session"]
    assert not at.exception and (s.persona, s.max_rounds, s.rounds_done) == ("skeptic", 9, 0)


def test_code_and_prices_show_exactly_as_typed(app):
    at = start(app)
    at.chat_input(key="chat").set_value("*p = 5 and *q = 6, <b>costs</b> $5 to $10").run()
    assert "<p>*p = 5 and *q = 6, &lt;b&gt;costs&lt;/b&gt; $5 to $10</p>" in "".join(bubbles(at))


def test_the_marking_scheme_never_shows_the_answers_early(app):
    at = start(app)
    page = "".join(m.value for m in at.markdown)
    assert "Not covered" in page
    for c in at.session_state["session"].concepts:
        assert c.description not in page


def test_when_the_ai_fails_you_can_carry_on(app, monkeypatch):
    at = start(app)
    real = coach.teacher_turn

    def boom(*a, **k):
        raise LLMError("Gemini is busy.")
    monkeypatch.setattr(coach, "teacher_turn", boom)
    at.chat_input(key="chat").set_value(VOLT).run()
    assert not at.exception
    assert "back in the box" in at.warning[0].value
    assert "back in the box" in at.toast[0].value             # also visible when scrolled down
    assert not at.chat_input(key="chat").disabled              # not locked out
    assert at.session_state["session"].rounds_done == 0
    monkeypatch.setattr(coach, "teacher_turn", real)
    at.chat_input(key="chat").set_value(VOLT).run()
    assert at.session_state["session"].rounds_done == 1 and not at.warning


def test_a_key_typed_in_the_sidebar_is_remembered(app):
    app.text_input(key="user_key").set_value("abc").run()
    app.run()
    app.run()
    assert app.session_state["user_key"] == "abc"
    assert any("Using your Gemini key" in x.value for x in app.sidebar.success)


def test_public_visitors_cant_change_the_model(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "the-app's-own-key")
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception and "model_name" not in [t.key for t in at.text_input]


def test_voice_comes_back_as_text_to_check(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k")

    class Fake(MockLLM):
        def __init__(self, *a): pass
        def transcribe(self, audio, mime, how): return "Voltage is the push"
    monkeypatch.setattr(llm, "GeminiLLM", Fake)
    at = start(AppTest.from_file(APP, default_timeout=30).run())
    at.session_state["pending_audio"] = (b"RIFF", "audio/wav", "")
    at.run()
    assert not at.exception
    assert "what I heard" in at.warning[0].value
    assert at.session_state["session"].rounds_done == 0        # nothing is marked until you send it
    assert at.session_state["pending_audio"] is None


def test_every_mark_shows_the_words_that_earned_it(app):
    at = start(app)
    at.chat_input(key="chat").set_value(VOLT).run()
    marked = [c for c in at.session_state["session"].concepts if c.evidence]
    page = "".join(m.value for m in at.markdown)
    assert marked and all(f"You said: “{c.evidence}”" in page for c in marked)


def test_the_page_keeps_its_shape_when_messages_come_and_go(app):
    at = start(app)  # this run also scrolls to the top
    before = [type(b).__name__ + b.type for b in at.main.children.values()]
    at.chat_input(key="chat").set_value(VOLT).run()
    assert [type(b).__name__ + b.type for b in at.main.children.values()] == before


def saved_topic(days_ago):
    import time

    import progress
    from engine import Concept, Session
    s = Session("Osmosis", "whyguy", "school", 5)
    s.concepts = [Concept("c1", "Membrane", "d", 2, "clear"), Concept("c2", "Direction", "d", 2)]
    store = {}
    progress.record_lesson(store, s, time.time() - days_ago * progress.DAY)
    return store


def test_a_saved_topic_comes_back_when_it_is_due(app):
    app.session_state["topics"] = saved_topic(0)
    app.run()
    assert not [b for b in app.button if b.key == "due_0"]
    app.session_state["topics"] = saved_topic(2)
    app.run()
    app.button(key="due_0").click().run()
    s = app.session_state["session"]
    assert not app.exception and (s.topic, s.persona, s.max_rounds) == ("Osmosis", "whyguy", 5)
    assert [c.name for c in s.concepts] == ["Membrane", "Direction"] and all(c.status == "not_covered" for c in s.concepts)


def test_an_unfinished_lesson_can_be_carried_on(app):
    at = start(app)
    at.chat_input(key="chat").set_value(VOLT).run()
    s = at.session_state["session"]
    fresh = AppTest.from_file(APP, default_timeout=30)
    fresh.session_state["unfinished"] = s
    fresh.run()
    fresh.button(key="resume").click().run()
    assert not fresh.exception and len(fresh.chat_message) == 3 and fresh.session_state["session"].rounds_done == 1


def test_stuck_asks_something_easier(app):
    at = start(app)
    at.button(key="stuck").click().run()
    assert not at.exception and len(at.chat_message) == 2
    assert at.session_state["session"].rounds_done == 0 and at.button(key="stuck").disabled


def test_clearing_progress_needs_a_tick_first(app):
    app.session_state["topics"] = saved_topic(0)
    app.run()
    clear = next(b for b in app.sidebar.button if "Clear" in b.label)
    assert clear.disabled
    app.checkbox(key="sure").check().run()
    next(b for b in app.sidebar.button if "Clear" in b.label).click().run()
    assert app.session_state["topics"] == {}


def test_too_many_messages_are_handed_back(app, monkeypatch):
    import limits
    at = start(app)
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(limits.Limiter, "wait", lambda self, *a, **k: 30)
    at.chat_input(key="chat").set_value(VOLT).run()
    assert not at.exception and "Wait 30 seconds" in at.warning[0].value
    assert at.session_state["session"].rounds_done == 0
