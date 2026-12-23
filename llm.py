"""Gemini wrapper. Every call says which task it is for, so the offline demo
brain (mock.py) can stand in for Gemini with the same interface."""
from __future__ import annotations

import json
import logging
import re
import time

log = logging.getLogger("teachback")

DEFAULT_MODEL = "gemini-3.5-flash-lite"  # fast; falls back automatically if retired or busy

_RESOLVED: dict[str, tuple[str, float]] = {}  # wanted model -> (stand-in that worked, when)
STAND_IN_SECONDS = 600  # after this, try the wanted model again
_AVAILABLE: list[str] = []
_RESTING: dict[str, float] = {}  # model -> when to try it again, after it said its quota was used up
MAX_TRIES = 8  # free quotas are per model, so another model often still has some left
TIME_BUDGET = 40  # seconds: stop trying more models after this, so nobody stares at a spinner
RETRY_PAUSES = (2, 4, 7)  # seconds between tries when only Gemini will do
RETRYABLE = ("404", "NOT_FOUND", "429", "RESOURCE_EXHAUSTED", "500", "503", "UNAVAILABLE",
             "504", "DEADLINE", "timed out", "Timeout", "timeout")


class LLMError(Exception):
    """Its message is shown to the learner, so raw API errors only ever go to the log."""
    bad_key = False
    out_of_quota = False


def _friendly(e: Exception, busy: str) -> LLMError:
    text = str(e)
    if "API key" in text or "API_KEY" in text or "PERMISSION_DENIED" in text or "401" in text:
        err = LLMError("Gemini didn't accept the API key. Check it and try again.")
        err.bad_key = True  # trying again or using the backup would only hide this
        return err
    if "429" in text or "RESOURCE_EXHAUSTED" in text:
        err = LLMError("Gemini's free limit has been reached for now. Try again in a minute.")
        err.out_of_quota = True
        return err
    return LLMError(busy)


def parse_json(text: str) -> dict:
    t = (text or "").strip()
    t = re.sub(r"^```(?:json)?\s*", "", t)
    t = re.sub(r"\s*```$", "", t)
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", t, re.S)
        if m:
            return json.loads(m.group(0))
        raise


def _version(name: str) -> tuple[int, ...]:
    m = re.search(r"gemini-(\d+(?:\.\d+)*)", name)
    return tuple(int(x) for x in m.group(1).split(".")) if m else (0,)


SKIP = ("image", "tts", "audio", "live", "embedding", "thinking", "8b")


def usable_flash(available: list[str]) -> list[str]:
    """General-purpose Flash models, best first. Lite models answer in about a second and are
    rarely overloaded, so they come first; then newest; then stable over preview."""
    flash = [n for n in available if "flash" in n and not any(s in n for s in SKIP)]
    return sorted(flash, key=lambda n: ("lite" in n, _version(n), "preview" not in n and "exp" not in n), reverse=True)


def pick_model(available: list[str], wanted: str) -> str:
    """Use the requested model if it exists, else the best general-purpose Flash."""
    if wanted in available:
        return wanted
    flash = usable_flash(available)
    return flash[0] if flash else wanted


class GeminiLLM:
    def __init__(self, api_key: str, model: str = DEFAULT_MODEL):
        from google import genai
        from google.genai import types

        self._types = types
        self._client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=15_000))
        wanted = model or DEFAULT_MODEL
        stand_in, since = _RESOLVED.get(wanted, (wanted, 0.0))
        self.model = stand_in if time.time() - since < STAND_IN_SECONDS else wanted
        self._wanted = wanted
        self._no_thinking_cfg = False

    def _available(self) -> list[str]:
        global _AVAILABLE
        if not _AVAILABLE:  # an empty list means the lookup failed: ask again next time
            names = []
            try:
                for m in self._client.models.list(config={"page_size": 100}):
                    actions = getattr(m, "supported_actions", None) or []
                    if actions and "generateContent" not in actions:
                        continue
                    names.append((m.name or "").removeprefix("models/"))
            except Exception as e:  # noqa: BLE001
                log.warning("model list failed: %s", e)
            _AVAILABLE = names
        return _AVAILABLE

    def _candidates(self) -> list[str]:
        """Current model first, then other usable Flash models."""
        names = self._available()
        first = pick_model(names, self.model) if names else self.model
        others = [n for n in usable_flash(names) if n != first]
        return sorted([first] + others, key=lambda n: _RESTING.get(n, 0) > time.time())  # rested ones first

    def _thinking(self):
        """Keep reasoning short: TeachBack needs quick, simple replies."""
        if self._no_thinking_cfg:
            return None
        lvl = "MINIMAL" if "MINIMAL" in self._types.ThinkingLevel.__members__ else "LOW"
        return self._types.ThinkingConfig(thinking_level=lvl)

    def _once(self, model: str, system: str, prompt, temperature: float, as_json: bool) -> str:
        config = self._types.GenerateContentConfig(
            system_instruction=system,
            temperature=temperature,
            response_mime_type="application/json" if as_json else "text/plain",
            thinking_config=self._thinking(),
        )
        try:
            return self._client.models.generate_content(model=model, contents=prompt, config=config).text or ""
        except Exception as e:  # noqa: BLE001
            if "thinking" in str(e).lower() and not self._no_thinking_cfg:
                self._no_thinking_cfg = True
                config.thinking_config = None
                return self._client.models.generate_content(model=model, contents=prompt, config=config).text or ""
            raise

    def _call(self, system: str, prompt, temperature: float, as_json: bool) -> str:
        """Try the current model; if it is missing, overloaded or too slow, fall back."""
        tried: list[str] = []
        last: Exception | None = None
        resting = _RESTING.get(self.model, 0) > time.time()
        try_list = self._candidates() if resting else [self.model]
        started = time.time()
        while try_list:
            model = try_list.pop(0)
            if model in tried:
                continue
            tried.append(model)
            t0 = time.time()
            try:
                out = self._once(model, system, prompt, temperature, as_json)
                log.warning("gemini %s ok in %.1fs", model, time.time() - t0)
                if model != self.model:
                    self.model = model
                    _RESOLVED[self._wanted] = (model, time.time())
                return out
            except Exception as e:  # noqa: BLE001
                msg = str(e)
                log.warning("gemini %s failed after %.1fs: %s", model, time.time() - t0, msg[:200])
                last = e
                if "429" in msg or "RESOURCE_EXHAUSTED" in msg:
                    _RESTING[model] = time.time() + (1800 if "PerDay" in msg else 60)
                if not any(s in msg for s in RETRYABLE) or len(tried) >= MAX_TRIES \
                        or time.time() - started > TIME_BUDGET:
                    break
                if len(tried) == 1 and not resting:
                    try_list = [m for m in self._candidates() if m not in tried]
        raise last if last else LLMError("no model available")

    def json(self, task: str, system: str, prompt: str, context: dict | None = None, temperature: float = 0.2) -> dict:
        last: Exception | None = None
        for _ in range(2):  # one retry, only for malformed JSON
            try:
                raw = self._call(system, prompt, temperature, True)
            except Exception as e:  # noqa: BLE001
                raise _friendly(e, "Gemini is busy right now. Try again in a few seconds.") from e
            try:
                data = parse_json(raw)
                if isinstance(data, dict):
                    return data
                last = ValueError("model returned non-object JSON")
            except Exception as e:  # noqa: BLE001
                last = e
        log.warning("unreadable output on %s: %s", task, str(last)[:120])
        raise LLMError("Gemini's answer came back garbled. Try again.")

    def text(self, task: str, system: str, prompt: str, context: dict | None = None, temperature: float = 0.8) -> str:
        try:
            out = self._call(system, prompt, temperature, False).strip()
        except Exception as e:  # noqa: BLE001
            raise _friendly(e, "Gemini is busy right now. Try again in a few seconds.") from e
        if not out:
            raise LLMError("Gemini's answer came back empty. Try again.")
        return out

    def transcribe(self, audio: bytes, mime: str, instruction: str) -> str:
        """Speech to text, so learners can teach out loud."""
        part = self._types.Part.from_bytes(data=audio, mime_type=mime)
        try:
            return self._call(instruction, [part, "Transcribe this recording."], 0.0, False).strip()
        except Exception as e:  # noqa: BLE001
            raise LLMError("Couldn't turn that recording into text just now. Try again, or type it instead.") from e


class FallbackLLM:
    """Use Gemini, but if every Gemini model is down or rate-limited, switch to the offline
    brain for the student's questions and the setup so the lesson keeps going. Marking is
    the exception: it never falls back, so a busy Gemini can't inflate (or sink) a score."""

    def __init__(self, primary, backup):
        self.primary = primary
        self.backup = backup
        self.degraded = False

    # Marks must only ever come from the real examiner. The offline brain can keep the
    # conversation going, but it is never allowed to change a score.
    NEVER_FALL_BACK = {"evaluate"}

    def json(self, task: str, system: str, prompt: str, context: dict | None = None, temperature: float = 0.2) -> dict:
        started = time.time()
        try:
            return self.primary.json(task, system, prompt, context=context, temperature=temperature)
        except LLMError as e:
            if e.bad_key:
                raise
            notes = task == "concept_map" and (context or {}).get("has_notes")
            if task in self.NEVER_FALL_BACK or notes:  # worth waiting for: overloads usually pass in seconds
                for pause in RETRY_PAUSES:
                    time.sleep(pause)
                    try:
                        return self.primary.json(task, system, prompt, context=context, temperature=temperature)
                    except LLMError as again:
                        log.warning("%s still unavailable: %s", task, str(again)[:120])
                    if time.time() - started > TIME_BUDGET:
                        break
                # The backup can't mark, and it can't read notes. Pretending it did would be a lie.
                why, wait = ("has reached its free limit", "a minute") if e.out_of_quota else ("is busy", "a few seconds")
                raise LLMError(f"Gemini {why}, so " + ("your notes couldn't be read just now. Try again in " if notes else
                                                       "this message wasn't marked. Send it again in ") + wait + ".") from e
            log.warning("falling back to offline brain for %s: %s", task, str(e)[:120])
            self.degraded = True
            return self.backup.json(task, system, prompt, context=context, temperature=temperature)

    def text(self, task: str, system: str, prompt: str, context: dict | None = None, temperature: float = 0.8) -> str:
        try:
            return self.primary.text(task, system, prompt, context=context, temperature=temperature)
        except LLMError as e:
            log.warning("falling back to offline brain for %s: %s", task, str(e)[:120])
            self.degraded = True
            return self.backup.text(task, system, prompt, context=context, temperature=temperature)

    def transcribe(self, audio: bytes, mime: str, instruction: str) -> str:
        return self.primary.transcribe(audio, mime, instruction)
