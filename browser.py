"""The two small pieces of browser code: saving in this browser, and reading questions aloud."""
from __future__ import annotations

import streamlit as st

# Reads what was saved once, then only writes. Topics saved by another open tab are kept if newer.
_STORE_JS = """
export default function ({ data, setStateValue }) {
  const P = 'teachback.progress.v1', L = 'teachback.lesson.v1';
  const get = k => { try { return localStorage.getItem(k) || ''; } catch { return ''; } };
  const set = (k, v) => { try { v ? localStorage.setItem(k, v) : localStorage.removeItem(k); } catch {} };
  if (data.load) { setStateValue('saved', JSON.stringify([get(P), get(L), Date.now()])); return; }
  if (!data.seq || window.__teachbackSeq === data.seq) return;
  window.__teachbackSeq = data.seq;
  let progress = data.progress;
  if (!data.replace) {
    try {
      const mine = JSON.parse(progress), old = JSON.parse(get(P) || '{"topics":{}}');
      for (const [k, r] of Object.entries(old.topics || {}))
        if (!mine.topics[k] || r.last > mine.topics[k].last) mine.topics[k] = r;
      progress = JSON.stringify(mine);
    } catch {}
  }
  set(P, progress); set(L, data.lesson);
}
"""

_SPEAK_JS = """
export default function ({ data, parentElement }) {
  const button = parentElement.querySelector('button'), note = parentElement.querySelector('span');
  const synth = window.speechSynthesis;
  if (!synth) { button.hidden = true; return; }
  const speak = () => {
    synth.cancel(); note.textContent = '';
    const u = new SpeechSynthesisUtterance(data.text);
    if (data.lang) {
      u.lang = data.lang;
      const voices = synth.getVoices(), v = voices.find(x => x.lang.replace('_', '-').startsWith(data.lang.slice(0, 2)));
      if (v) u.voice = v; else if (voices.length) { note.textContent = "Your device has no voice for this language."; return; }
    }
    u.pitch = data.pitch; u.rate = data.rate;
    u.onstart = () => { button.textContent = '\\u23F9 Stop'; };
    u.onend = u.onerror = () => { button.textContent = '\\uD83D\\uDD0A Hear the question'; };
    synth.speak(u);
  };
  button.onclick = () => { synth.speaking ? synth.cancel() : speak(); };
  if (window.__teachbackSaid === undefined) window.__teachbackSaid = data.auto ? null : data.id;
  if (window.__teachbackSaid !== data.id) { window.__teachbackSaid = data.id; synth.cancel(); if (data.auto) speak(); }
  return () => synth.cancel();
}
"""

_SPEAK_CSS = """
button {font: inherit; font-size: .9rem; color: var(--st-text-color); background: var(--st-background-color);
  border: 1px solid var(--st-border-color); border-radius: .5rem; min-height: 2.5rem; padding: .3rem .8rem; cursor: pointer; width: 100%;}
button:hover {border-color: var(--st-primary-color); color: var(--st-primary-color);}
button:focus-visible {outline: 3px solid var(--st-primary-color); outline-offset: 2px;}
span {font-size: .8rem; color: var(--st-text-color);}
"""

VOICES = {"kid": (1.35, 1.05), "skeptic": (0.85, 0.95), "whyguy": (1.05, 1.05)}  # pitch, speed
SCRIPTS = [("\u0b80", "\u0bff", "ta-IN"), ("\u0900", "\u097f", "hi-IN"), ("\u0c00", "\u0c7f", "te-IN"),
           ("\u0d00", "\u0d7f", "ml-IN"), ("\u0c80", "\u0cff", "kn-IN"), ("\u0980", "\u09ff", "bn-IN"),
           ("\u0600", "\u06ff", "ar-SA"), ("\u3040", "\u30ff", "ja-JP"), ("\uac00", "\ud7af", "ko-KR"),
           ("\u4e00", "\u9fff", "zh-CN"), ("\u0400", "\u04ff", "ru-RU")]


def script_language(text: str) -> str:
    """The language to read this in, judged by its alphabet. Empty means let the device decide."""
    letters = [c for c in text if c.isalpha()]
    for low, high, lang in SCRIPTS:
        if letters and sum(low <= c <= high for c in letters) * 3 > len(letters):
            return lang
    return ""


def storage(load: bool, seq: str, progress: str, lesson: str, replace: bool, on_load) -> None:
    draw = st.components.v2.component("teachback_storage", html="<i hidden></i>", js=_STORE_JS)
    draw(key="tbstore", data={"load": load, "seq": seq, "progress": progress, "lesson": lesson, "replace": replace},
         default={"saved": None}, on_saved_change=on_load, height=1)


def speaker(text: str, message_id: str, persona: str, auto: bool) -> None:
    pitch, rate = VOICES.get(persona, (1.0, 1.0))
    draw = st.components.v2.component(
        "teachback_speaker", html='<button type="button">\U0001f50a Hear the question</button><span role="status"></span>',
        css=_SPEAK_CSS, js=_SPEAK_JS)
    draw(key="tbspeak", data={"text": text.replace("`", ""), "id": message_id, "lang": script_language(text),
                              "pitch": pitch, "rate": rate, "auto": auto})
