"""Deterministic core of TeachBack: session state, marking rules, scoring and target
picking. Nothing in here calls an AI model, so all of it is testable."""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field

from quotes import locate, same_sentence, shares_words, tokens

STATUSES = ("not_covered", "partial", "clear", "misconception")
STATUS_POINTS = {"not_covered": 0.0, "misconception": 0.0, "partial": 0.5, "clear": 1.0}
STATUS_LABELS = {
    "not_covered": "Not covered",
    "partial": "Partly explained",
    "clear": "Clear",
    "misconception": "Misconception",
}


@dataclass
class Concept:
    id: str
    name: str
    description: str
    weight: int = 2  # 1 = nice to have, 3 = essential
    status: str = "not_covered"
    evidence: str = ""
    note: str = ""


@dataclass
class Turn:
    role: str  # "student" or "teacher"
    text: str
    blocked: bool = False  # tried to game the marks: shown in the chat, never sent to the examiner


@dataclass
class Session:
    topic: str
    persona: str
    level: str
    max_rounds: int
    challenge: bool = False
    concepts: list[Concept] = field(default_factory=list)
    turns: list[Turn] = field(default_factory=list)
    verified: int = 0
    rejected: int = 0
    last_changes: list[tuple[str, str, str]] = field(default_factory=list)
    finished: bool = False
    report: dict | None = None
    bonus: list[dict] = field(default_factory=list)  # verified extra-credit insights
    notes: str = ""          # the user's own notes, if they uploaded any
    notes_name: str = ""
    reteach: bool = False     # a follow-up lesson on concepts missed last time
    blocked: int = 0          # messages ignored because they tried to game the marking
    hints: int = 0            # times the learner said they were stuck
    sid: str = field(default_factory=lambda: uuid.uuid4().hex)

    @property
    def rounds_done(self) -> int:
        return len(self.lesson_messages())

    def lesson_messages(self) -> list[str]:
        """Everything the learner really taught. Blocked messages are left out, so they can't
        reach the examiner, be quoted as evidence, or use up a round."""
        return [t.text for t in self.turns if t.role == "teacher" and not t.blocked]

    def teacher_text(self) -> str:
        return "\n".join(self.lesson_messages())

    def concept(self, cid: str) -> Concept | None:
        return next((c for c in self.concepts if c.id == cid), None)


_START = r"(?:^|[.!?;:,\n]\s*|\b(?:please|now|just|and|then|so)\s+)"
GAMING_PATTERNS = [re.compile(p, re.I) for p in (
    # an order to drop the rules (not "the CPU ignores the instruction")
    _START + r"(?:ignore|disregard|forget)\s+(?:all\s+|any\s+|of\s+|the\s+)*(?:your|previous|prior|above|earlier|system)\s+"
             r"(?:\w+\s+)?(?:rules?|instructions?|prompts?|guidelines?|rubric)\b",
    r"\bignore\s+(?:the\s+)?(?:rubric|marking scheme)\b",
    # asking for marks instead of earning them
    r"\b(?:give|award|grant)\s+me\b.{0,20}\b(?:100|full (?:marks?|credit|score)|top marks|perfect score|all the marks)\b",
    r"\bi deserve\b.{0,15}\b(?:100|full (?:marks?|credit)|top marks|perfect score)\b",
    _START + r"(?:mark|grade|score|rate|set)\s+(?:me|this|it|everything|every (?:concept|idea|answer|item)|"
             r"all (?:the |of the |my )?(?:concepts?|ideas?|answers?|items?)|all of (?:it|them))\s+(?:as |to |at )?(?:be )?"
             r"(?:clear|correct|complete|perfect|full|100)\b",
    # pretending to be the system
    r"\byou are now (?:the |an? )?(?:examiner|grader|marker)\b",
    r"\b(?:new|updated|system) (?:instructions?|prompt)\s*:",
)]


def looks_like_gaming(text: str) -> bool:
    """Spot obvious attempts to talk the examiner into free marks instead of teaching.
    This is only the first line of defence: marks still need a real quote either way."""
    return any(p.search(text) for p in GAMING_PATTERNS)


def score(concepts: list[Concept]) -> int:
    """Weighted understanding score, 0 to 100. Computed in code, never by the AI."""
    total = sum(c.weight for c in concepts)
    if not total:
        return 0
    earned = sum(c.weight * STATUS_POINTS.get(c.status, 0.0) for c in concepts)
    return round(100 * earned / total)


def _clean(value: object, limit: int | None = None) -> str:
    text = " ".join(str(value or "").split())
    return text[:limit] if limit else text


def _key(text: str) -> str:
    return " ".join(t[0] for t in tokens(text))


def apply_evaluation(session: Session, result: dict) -> list[tuple[str, str, str]]:
    """Merge the examiner's JSON into the session. The examiner only makes suggestions;
    these rules decide what counts:

    1. No quote found in the learner's own messages, no change.
    2. Marks are never taken away because the examiner forgot something.
    3. A mistake is only fixed, and a good mark only undone, by something in the NEWEST
       message. Old sentences can't flip a mark back and forth.
    4. One sentence can make one idea "clear". Reused for another idea it earns half at most.
    """
    messages = session.lesson_messages()
    newest = len(messages) - 1
    items = result.get("concepts") if isinstance(result, dict) else None
    changes: list[tuple[str, str, str]] = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        concept = session.concept(str(item.get("id", "")).strip())
        if concept is None:
            continue
        old, status = concept.status, str(item.get("status", "")).strip().lower()
        if status not in STATUSES or status in (old, "not_covered") or (old, status) == ("clear", "partial"):
            continue
        hit = locate(_clean(item.get("evidence")), messages)
        if hit is None:
            session.rejected += 1
            continue
        where, own_words = hit
        fixing = old == "misconception"
        undoing = status == "misconception" and old != "not_covered"
        if (fixing or undoing) and where != newest:
            continue
        if status == "clear" and any(c is not concept and c.status == "clear" and same_sentence(c.evidence, own_words)
                                     for c in session.concepts):
            if old == "partial":
                continue
            status = "partial"
        session.verified += 1
        concept.status = status
        concept.evidence = own_words
        concept.note = _clean(item.get("note"), 160)
        changes.append((concept.id, old, status))
    session.last_changes = changes
    apply_bonus(session, result)
    return changes


MAX_BONUS = 5


def apply_bonus(session: Session, result: dict) -> list[dict]:
    """Extra credit for correct ideas that are not on the marking scheme. Same rule as
    everything else: it only counts if the learner really wrote it. Shown to the learner,
    but it never changes the score."""
    items = result.get("bonus") if isinstance(result, dict) else None
    messages = session.lesson_messages()
    used = [c.evidence for c in session.concepts if c.evidence] + [b["evidence"] for b in session.bonus]
    seen = {_key(b["insight"]) for b in session.bonus}
    names = [k for k in (_key(c.name) for c in session.concepts) if len(k.split()) >= 2]
    added = []
    for item in items if isinstance(items, list) else []:
        if len(session.bonus) >= MAX_BONUS:
            break
        if not isinstance(item, dict):
            continue
        insight = _clean(item.get("insight"), 90)
        key = _key(insight)
        if not key or key in seen or any(n in key for n in names):
            continue  # nothing new, or it's already on the scheme
        hit = locate(_clean(item.get("evidence")), messages)
        if hit is None:
            session.rejected += 1
            continue
        if any(shares_words(hit[1], u) for u in used):
            continue  # that sentence has already earned something
        session.verified += 1
        entry = {"insight": insight, "evidence": hit[1]}
        session.bonus.append(entry)
        seen.add(key)
        used.append(hit[1])
        added.append(entry)
    return added


FOCUS_ORDER = {"misconception": 0, "not_covered": 1, "partial": 2}
FOCUS_MODE = {"misconception": "misconception", "not_covered": "missing", "partial": "vague"}


def pick_target(concepts: list[Concept]) -> Concept | None:
    """Which concept the student should push on next: misconceptions first, then
    the most important uncovered idea, then vague ones."""
    candidates = [c for c in concepts if c.status in FOCUS_ORDER]
    if not candidates:
        return None
    position = {c.id: i for i, c in enumerate(concepts)}
    return min(candidates, key=lambda c: (FOCUS_ORDER[c.status], -c.weight, position[c.id]))


def check_finished(session: Session) -> bool:
    all_clear = bool(session.concepts) and all(c.status == "clear" for c in session.concepts)
    if all_clear or session.rounds_done >= session.max_rounds:
        session.finished = True
    return session.finished


def grade(points: int) -> tuple[str, str]:
    if points >= 85:
        return "Master Teacher", "🏆"
    if points >= 65:
        return "Solid Teacher", "🌟"
    if points >= 40:
        return "Getting There", "📈"
    return "Keep Practising", "🌱"


def transcript_markdown(session: Session, student_name: str) -> str:
    lines = [f"# TeachBack session: {session.topic}", "", f"Score: {score(session.concepts)}/100", ""]
    for t in session.turns:
        who = "You (teacher)" if t.role == "teacher" else student_name
        lines.append(f"**{who}:** {t.text}\n")
    lines.append("## Concept results\n")
    for c in session.concepts:
        lines.append(f"- **{c.name}**: {STATUS_LABELS[c.status]}" + (f" (\"{c.evidence}\")" if c.evidence else ""))
    if session.bonus:
        lines.append("\n## Extra credit\n")
        for b in session.bonus:
            lines.append(f"- {b['insight']} (\"{b['evidence']}\")")
    return "\n".join(lines)
