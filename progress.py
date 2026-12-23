"""Saved progress and the re-teaching timetable.

Everything lives in the learner's own browser, never on a server. That means this file has
to treat what it loads as untrusted: it could be old, damaged or edited by hand. Nothing
is used until it has been checked, and a saved lesson's marks are re-proved from its messages.
"""
from __future__ import annotations

import json
import time

from engine import STATUSES, Concept, Session, Turn, score
from quotes import locate

DAY = 86_400
# Days until the next re-teach. A good mark moves a topic one step along, a weak one sends it back.
INTERVALS = (1, 3, 7, 14, 30)
GOOD_MARK = 85
MAX_TOPICS, MAX_MARKS = 50, 20
MAX_SAVED = 400_000  # characters
LESSON_HOURS = 48    # an unfinished lesson older than this isn't offered again

Store = dict[str, dict]


def topic_key(topic: str) -> str:
    return " ".join(topic.casefold().split())


def concepts_of(record: dict) -> list[Concept]:
    return [Concept(id=f"c{i + 1}", name=n, description=d, weight=w, status=s)
            for i, (n, d, w, s) in enumerate(record["concepts"])]


def mastery(record: dict) -> int:
    """How much of the whole topic is clear now, counting what re-teaching fixed."""
    return score(concepts_of(record))


def record_lesson(store: Store, s: Session, now: float | None = None) -> dict:
    """Add a finished lesson. A re-teach updates only the ideas it covered."""
    now = time.time() if now is None else now
    key, old = topic_key(s.topic), store.get(topic_key(s.topic))
    rows = [[c.name, c.description, c.weight, c.status] for c in s.concepts]
    if old and s.reteach:
        new = {r[0]: r for r in rows}
        rows = [new.pop(r[0], r) for r in old["concepts"]] + list(new.values())
    rec = {"topic": s.topic, "persona": s.persona, "level": s.level, "rounds": s.max_rounds,
           "concepts": rows[:12], "marks": list(old["marks"]) if old else [], "step": old["step"] if old else 0,
           "last": now}
    mark = mastery(rec)
    if old and now - old["last"] > DAY / 2:  # a second go on the same day isn't spaced practice
        rec["step"] = min(old["step"] + 1, len(INTERVALS) - 1) if mark >= GOOD_MARK else 0
    rec["marks"] = (rec["marks"] + [[now, mark]])[-MAX_MARKS:]
    store[key] = rec
    while len(store) > MAX_TOPICS:
        del store[min(store, key=lambda k: store[k]["last"])]
    return rec


def days_left(record: dict, now: float | None = None) -> int:
    """Days until this topic should be taught again. 0 means now."""
    now = time.time() if now is None else now
    due = record["last"] + INTERVALS[record["step"]] * DAY - DAY / 4  # "tomorrow" shouldn't mean 24h to the second
    return max(0, -int(-(due - now) // DAY)) if due > now else 0


def due_topics(store: Store, now: float | None = None) -> list[dict]:
    """Topics to teach again now, weakest first."""
    return sorted((r for r in store.values() if days_left(r, now) == 0), key=mastery)


# ---------- saving and loading ----------
def dump(store: Store) -> str:
    return json.dumps({"v": 1, "topics": store}, ensure_ascii=False, separators=(",", ":"))


def _text(value: object, limit: int) -> str:
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def _number(value: object, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise ValueError("number out of range")
    return value


def _record(raw: dict, now: float) -> dict:
    concepts = []
    for name, desc, weight, status in raw["concepts"][:12]:
        name = _text(name, 60)
        if not name or status not in STATUSES:
            raise ValueError("bad concept")
        concepts.append([name, _text(desc, 220) or name, int(_number(weight, 1, 3)), status])
    topic = _text(raw["topic"], 80)
    if not topic or not concepts:
        raise ValueError("empty record")
    soon = now + DAY  # allow for clocks that are a little off, not for dates in the far future
    return {"topic": topic, "persona": _text(raw["persona"], 20), "level": _text(raw["level"], 20),
            "rounds": int(_number(raw["rounds"], 3, 10)), "concepts": concepts,
            "marks": [[_number(t, 0, soon), int(_number(m, 0, 100))] for t, m in raw["marks"][-MAX_MARKS:]],
            "step": int(_number(raw["step"], 0, len(INTERVALS) - 1)), "last": _number(raw["last"], 0, soon)}


def load(text: str, personas=(), levels=(), now: float | None = None) -> Store:
    """Read saved progress. Damaged topics are skipped, good ones are kept."""
    now = time.time() if now is None else now
    if not text or len(text) > MAX_SAVED:
        return {}
    try:
        topics = json.loads(text)["topics"]
        items = list(topics.values())[:MAX_TOPICS]
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return {}
    out: Store = {}
    for raw in items:
        try:
            rec = _record(raw, now)
        except (ValueError, TypeError, KeyError):
            continue
        if (personas and rec["persona"] not in personas) or (levels and rec["level"] not in levels):
            continue
        out[topic_key(rec["topic"])] = rec
    return out


def merge(mine: Store, other: Store) -> Store:
    """Keep the newer record of each topic."""
    out = dict(mine)
    for k, rec in other.items():
        if k not in out or rec["last"] > out[k]["last"]:
            out[k] = rec
    return out


# ---------- an unfinished lesson ----------
def dump_lesson(s: Session, now: float | None = None) -> str:
    return json.dumps({
        "v": 1, "at": time.time() if now is None else now, "sid": s.sid, "topic": s.topic, "persona": s.persona,
        "level": s.level, "rounds": s.max_rounds, "challenge": s.challenge, "reteach": s.reteach,
        "notes_name": s.notes_name, "hints": s.hints,
        "concepts": [[c.name, c.description, c.weight, c.status, c.evidence, c.note] for c in s.concepts],
        "turns": [[t.role, t.text, t.blocked] for t in s.turns], "bonus": s.bonus,
    }, ensure_ascii=False, separators=(",", ":"))


def load_lesson(text: str, personas, levels, max_message: int, now: float | None = None) -> Session | None:
    """Rebuild an unfinished lesson. Any mark whose quote isn't in the messages is dropped, so
    editing the saved copy can't create a mark."""
    now = time.time() if now is None else now
    if not text or len(text) > MAX_SAVED:
        return None
    try:
        raw = json.loads(text)
        if not 0 <= now - _number(raw["at"], 0, now + DAY) + 60 <= LESSON_HOURS * 3600:
            return None
        if raw["persona"] not in personas or raw["level"] not in levels:
            return None
        s = Session(topic=_text(raw["topic"], 80), persona=raw["persona"], level=raw["level"],
                    max_rounds=int(_number(raw["rounds"], 1, 10)), challenge=raw["challenge"] is True,
                    reteach=raw["reteach"] is True, notes_name=_text(raw["notes_name"], 120),
                    hints=int(_number(raw["hints"], 0, 99)))
        s.sid = _text(raw["sid"], 40) or s.sid
        for role, said, blocked in raw["turns"][:80]:
            if role not in ("student", "teacher") or not isinstance(said, str) or not said.strip():
                return None
            s.turns.append(Turn(role, said[:max_message * 2], blocked is True))
        s.blocked = sum(t.blocked for t in s.turns)
        messages = s.lesson_messages()
        for i, (name, desc, weight, status, evidence, note) in enumerate(raw["concepts"][:7]):
            c = Concept(id=f"c{i + 1}", name=_text(name, 60), description=_text(desc, 220), weight=int(_number(weight, 1, 3)))
            hit = locate(evidence, messages) if isinstance(evidence, str) and evidence else None
            if status in STATUSES and hit:
                c.status, c.evidence, c.note = status, hit[1], _text(note, 160)
                s.verified += 1
            s.concepts.append(c)
        for b in raw["bonus"][:5]:
            hit = locate(b["evidence"], messages) if isinstance(b["evidence"], str) else None
            if hit and _text(b["insight"], 90):
                s.bonus.append({"insight": _text(b["insight"], 90), "evidence": hit[1]})
                s.verified += 1
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return None
    if not s.topic or not s.concepts or not s.turns or not all(c.name for c in s.concepts):
        return None
    return s
