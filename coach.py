"""Orchestration: one function per user action. Each one mixes AI calls with
the deterministic rules in engine.py."""
from __future__ import annotations

import logging
import re

import prompts as P
from engine import (
    FOCUS_MODE, Concept, Session, Turn, apply_evaluation, check_finished, looks_like_gaming, pick_target,
)
from llm import LLMError

log = logging.getLogger("teachback")

MAX_MESSAGE = 1500
MAX_HINTS = 3

# Characters nobody can see that can hide instructions for an AI or flip the reading order.
# Joiners that Tamil, Hindi and Persian need (U+200C, U+200D) are kept.
_HIDDEN_RANGES = [(0xE0000, 0xE007F), (0x200B, 0x200B), (0x2060, 0x2069), (0x202A, 0x202E), (0xFEFF, 0xFEFF),
                  (0x00, 0x08), (0x0B, 0x0C), (0x0E, 0x1F)]
_HIDDEN = {code: None for first, last in _HIDDEN_RANGES for code in range(first, last + 1)}


def visible(text: str) -> str:
    return text.translate(_HIDDEN)


def _concept_ctx(session: Session) -> list[dict]:
    return [{"id": c.id, "name": c.name, "status": c.status, "description": c.description} for c in session.concepts]


def parse_concepts(data: dict) -> list[Concept]:
    raw = data.get("concepts") if isinstance(data, dict) else None
    out: list[Concept] = []
    seen: set[str] = set()
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        name = " ".join(str(item.get("name", "")).split())[:60]
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        try:
            weight = int(item.get("weight", 2))
        except (TypeError, ValueError):
            weight = 2
        desc = " ".join(str(item.get("description", "")).split())[:220]
        out.append(Concept(id=f"c{len(out) + 1}", name=name, description=desc or name, weight=max(1, min(3, weight))))
        if len(out) == 7:
            break
    return out


def clean_reply(text: str) -> str:
    """Strip stray XML-ish tags, speaker labels and wrapping quotes the model sometimes adds."""
    text = re.sub(r"</?[a-zA-Z_][\w-]*>", "", text or "")
    text = re.sub(r"^\s*(student|reply|response)\s*:\s*", "", text, flags=re.I)
    text = text.strip().strip('"').strip()
    return " ".join(text.split())


def _student_reply(llm, session: Session, target: Concept | None, mode: str) -> str:
    ctx = {"persona": session.persona, "mode": mode, "topic": session.topic, "target": target.name if target else ""}
    try:
        reply = clean_reply(llm.text("student", *P.student_prompt(session, target, mode), context=ctx))
        if reply:
            return reply
        raise LLMError("empty reply")
    except LLMError:
        # Graceful fallback so one failed call never breaks the lesson.
        if target is None:
            return f"Hi! Can you explain {session.topic} to me from the start?"
        return f"Hmm, can you tell me more about {target.name}?"


MAX_NOTES = 50_000  # characters, roughly 20 pages
MAX_PAGES = 150
MAX_FILE = 20 * 1024 * 1024
NOTE_TYPES = ["pdf", "docx", "pptx", "txt", "md"]


def _office_text(data: bytes, name: str) -> str:
    """Text from a Word or PowerPoint file (they are zip files full of XML)."""
    import io
    import zipfile

    from defusedxml import ElementTree  # refuses the entity tricks that plain XML allows

    folder = r"ppt/slides/slide(\d+)\.xml" if name.endswith(".pptx") else r"word/document()\.xml"
    parts, used = [], 0
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        pages = sorted(((int(m.group(1) or 0), i) for i in z.infolist() if (m := re.fullmatch(folder, i.filename))),
                       key=lambda p: p[0])
        for _, info in pages:
            used += info.file_size
            if used > 30_000_000:  # refuse zip bombs
                break
            for para in ElementTree.fromstring(z.read(info), forbid_dtd=True).iter():
                if para.tag.endswith("}p"):
                    line = "".join(t.text or "" for t in para.iter() if t.tag.endswith("}t"))
                    if line.strip():
                        parts.append(line)
            if sum(map(len, parts)) > MAX_NOTES:
                break
    return "\n".join(parts)


def _pdf_text(data: bytes) -> str:
    import io

    from pypdf import PdfReader

    parts, size = [], 0
    for i, page in enumerate(PdfReader(io.BytesIO(data)).pages):
        if i == MAX_PAGES:
            break
        parts.append(page.extract_text() or "")
        size += len(parts[-1])
        if size > MAX_NOTES:
            break
    return "\n".join(parts)


def read_notes(data: bytes, name: str) -> str:
    """Plain text from an uploaded PDF, Word, PowerPoint, text or Markdown file."""
    name = (name or "").lower()
    if len(data) > MAX_FILE:
        raise LLMError("That file is over 20 MB. Try exporting just the pages you need.")
    kind = "pdf" if b"%PDF-" in data[:1024] else "office" if data[:2] == b"PK" else "text"
    expected = "pdf" if name.endswith(".pdf") else "office" if name.endswith((".docx", ".pptx")) else "text"
    if kind != expected or (kind == "text" and b"\x00" in data[:4096]):  # the name says one thing, the contents another
        raise LLMError("That file isn't what its name says it is. Export it again as a PDF, Word, PowerPoint or text file.")
    try:
        if name.endswith(".pdf"):
            text = _pdf_text(data)
        elif name.endswith((".docx", ".pptx")):
            text = _office_text(data, name)
        else:
            text = data.decode("utf-8", errors="ignore")
    except Exception as e:  # noqa: BLE001
        log.warning("couldn't read %s: %s", name.rsplit(".", 1)[-1], e)
        raise LLMError("Couldn't open that file. It may be damaged or password protected. "
                       "Try exporting it again as a PDF.") from e
    text = re.sub(r"[ \t]+", " ", visible(text))
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) < 80:
        raise LLMError("That file has almost no readable text. If it's a scan or photos of notes, try a typed version.")
    return text[:MAX_NOTES]


def listen(llm, audio: bytes, mime: str = "audio/wav") -> str:
    """Turn a spoken explanation into text. The learner checks it before it is marked."""
    text = " ".join(clean_reply(llm.transcribe(audio, mime, P.TRANSCRIBE)).split())
    if len(text) < 2:
        raise LLMError("I couldn't hear any speech in that recording. Check your mic and try again.")
    return text[:MAX_MESSAGE]


def new_session(llm, topic: str, persona: str, level: str, max_rounds: int, challenge: bool = False,
                notes: str = "", notes_name: str = "", focus: list[Concept] | None = None,
                reteach: bool = False) -> Session:
    topic = " ".join(visible(topic).split())[:80]
    if not topic:
        raise LLMError("Type a topic first.")
    if focus:
        # Re-teach or teach again: same marking scheme as before, marks wiped clean.
        concepts = [Concept(id=f"c{i + 1}", name=c.name, description=c.description, weight=c.weight)
                    for i, c in enumerate(focus)]
    else:
        data = llm.json("concept_map", *P.concept_map_prompt(topic, level, notes), context={"topic": topic, "has_notes": bool(notes)})
        concepts = parse_concepts(data)
    if len(concepts) < (1 if focus else 3):
        raise LLMError("Couldn't build a lesson plan for that topic. Try naming a specific concept.")
    session = Session(topic=topic, persona=persona, level=level, max_rounds=max_rounds,
                      challenge=challenge, concepts=concepts, notes=notes, notes_name=notes_name,
                      reteach=reteach)
    if reteach:  # re-teach: open on the most important idea they missed, not "start from the beginning"
        first = max(concepts, key=lambda c: c.weight)
        session.turns.append(Turn("student", _student_reply(llm, session, first, "reteach_opening")))
    else:
        session.turns.append(Turn("student", _student_reply(llm, session, None, "opening")))
    return session


def reteach(llm, old: Session) -> Session:
    """Start a fresh lesson on only the concepts that weren't clear last time."""
    weak = [c for c in old.concepts if c.status != "clear"] or old.concepts
    rounds = max(3, min(old.max_rounds, len(weak) + 2))
    return new_session(llm, old.topic, old.persona, old.level, rounds, old.challenge,
                       old.notes, old.notes_name, focus=weak, reteach=True)


def teach_again(llm, old: Session) -> Session:
    """The whole lesson again on the same marking scheme, so the two marks can be compared fairly."""
    return new_session(llm, old.topic, old.persona, old.level, old.max_rounds, old.challenge,
                       old.notes, old.notes_name, focus=old.concepts)


def teacher_turn(llm, session: Session, message: str) -> None:
    message = visible(message).strip()[:MAX_MESSAGE]
    if not message or session.finished:
        return
    if looks_like_gaming(message):
        # Not graded at all: the examiner never sees it, it can't be quoted, and it costs no round.
        session.blocked += 1
        session.last_changes = []
        session.turns.append(Turn("teacher", message, blocked=True))
        session.turns.append(Turn("student", "Nice try! I only learn from real teaching, so that one "
                                             "doesn't count. Can you explain it properly?"))
        return
    last = session.turns[-1] if session.turns else None
    if last and last.role == "teacher" and not last.blocked:
        # The previous message never got a reply (its run was cut short). Merge, don't orphan it.
        prev = last.text
        if not prev.endswith(message):
            last.text = prev + "\n\n" + message

        def undo() -> None:
            last.text = prev
    else:
        session.turns.append(Turn("teacher", message))
        undo = session.turns.pop
    ctx = {"topic": session.topic, "concepts": _concept_ctx(session), "teacher_text": session.teacher_text()}
    try:
        result = llm.json("evaluate", *P.evaluate_prompt(session), context=ctx)
    except LLMError:
        undo()  # hand the message back so it can be sent again
        raise
    rejected = session.rejected
    changes = apply_evaluation(session, result)
    # Statuses only: what learners write stays out of the logs.
    log.warning("marked: %s | quotes rejected: %d", changes, session.rejected - rejected)
    if check_finished(session):
        return
    target = pick_target(session.concepts)
    session.turns.append(Turn("student", _student_reply(llm, session, target, FOCUS_MODE[target.status])))


def can_ask_easier(session: Session) -> bool:
    """One easier question per question, and only a few per lesson, so it stays a nudge."""
    last_two = [t.role for t in session.turns[-2:]]
    return (not session.finished and session.hints < MAX_HINTS and bool(session.turns)
            and last_two[-1] == "student" and last_two != ["student", "student"])


def stuck(llm, session: Session) -> None:
    """The learner is stuck: the student asks something smaller. Costs no round and no marks,
    and the student still isn't shown the answers."""
    target = pick_target(session.concepts)
    if target is None or not can_ask_easier(session):
        return
    session.hints += 1
    session.last_changes = []
    session.turns.append(Turn("student", _student_reply(llm, session, target, "easier")))


def review(llm, topic: str, persona: str, level: str, rounds: int, concepts: list[Concept]) -> Session:
    """Teach a saved topic again from its saved marking scheme."""
    return new_session(llm, topic, persona, level, rounds, focus=concepts)


def finish(llm, session: Session) -> dict:
    session.finished = True
    if session.report is not None:
        return session.report
    try:
        data = llm.json("report", *P.report_prompt(session),
                        context={"topic": session.topic, "concepts": _concept_ctx(session)}, temperature=0.3)
    except LLMError:
        data = {}
    weak = [c for c in session.concepts if c.status != "clear"]
    corrections = [
        {"concept": str(x.get("concept", ""))[:80], "correct_idea": str(x.get("correct_idea", ""))[:400]}
        for x in (data.get("corrections") or []) if isinstance(x, dict) and x.get("correct_idea")
    ] if weak else []
    corrections = corrections or [{"concept": c.name, "correct_idea": c.description} for c in weak]
    steps = [str(s)[:200] for s in (data.get("next_steps") or []) if s][:3] or [
        "Re-teach your weakest concept using an everyday example."]
    session.report = {
        "summary": str(data.get("summary", "")).strip() or "Here's how your lesson went.",
        "corrections": corrections,
        "next_steps": steps,
    }
    return session.report
