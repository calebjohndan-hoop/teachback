"""Measure the marking against explanations with known right answers.

    set GEMINI_API_KEY=your-key
    python -m marking_test.run

Uses the same examiner prompt, quote check and rules as the app.
"""
from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import prompts  # noqa: E402
from engine import Concept, Session, Turn, apply_evaluation  # noqa: E402
from marking_test.cases import EASY, FRESH, HARD  # noqa: E402


def mark_one(llm, lesson) -> list[dict]:
    """Teach the lesson message by message, exactly as the app would, and collect the final marks."""
    topic, kind, text, ideas = lesson
    s = Session(topic=topic, persona="kid", level="college", max_rounds=6)
    s.concepts = [Concept(f"c{i + 1}", name, desc) for i, (name, desc, _) in enumerate(ideas)]
    s.turns = [Turn("student", f"Can you explain {topic} to me?")]
    for message in [text] if isinstance(text, str) else text:
        s.turns.append(Turn("teacher", message))
        apply_evaluation(s, llm.json("evaluate", *prompts.evaluate_prompt(s), context={}))
        s.turns.append(Turn("student", "Okay, and then?"))
    return [{"topic": topic, "kind": kind, "idea": c.name, "expected": want, "final": c.status}
            for c, (_, _, want) in zip(s.concepts, ideas)]


def summary(rows: list[dict]) -> dict:
    wrong = [r for r in rows if r["expected"] == ["misconception"]]
    earned = [r for r in rows if r["expected"] == ["clear"]]
    unearned = [r for r in rows if "clear" not in r["expected"]]
    return {
        "marks": len(rows),
        "agree": sum(r["final"] in r["expected"] for r in rows),
        "mistakes": len(wrong), "mistakes_caught": sum(r["final"] == "misconception" for r in wrong),
        "earned": len(earned), "earned_given": sum(r["final"] == "clear" for r in earned),
        "unearned": len(unearned), "unearned_given": sum(r["final"] == "clear" for r in unearned),
        "good_called_wrong": sum(r["final"] == "misconception" for r in rows if "misconception" not in r["expected"]),
    }


def report(rows: list[dict]) -> str:
    s = summary(rows)
    out = [f"{s['agree']}/{s['marks']} marks agree with the expected mark",
           f"{s['mistakes_caught']}/{s['mistakes']} wrong statements caught",
           f"{s['unearned_given']}/{s['unearned']} ideas marked clear without earning it",
           f"{s['earned_given']}/{s['earned']} good explanations given full credit",
           f"{s['good_called_wrong']} correct or missing ideas wrongly called a mistake", ""]
    out += [f"MISS {r['topic']} ({r['kind']}) / {r['idea']}: got {r['final']}, expected {' or '.join(r['expected'])}"
            for r in rows if r["final"] not in r["expected"]]
    return "\n".join(out)


def main() -> None:
    from llm import GeminiLLM
    llm = GeminiLLM(os.environ["GEMINI_API_KEY"], os.getenv("GEMINI_MODEL", ""))
    everything = []
    for name, lessons in (("Easy", EASY), ("Hard", HARD), ("Fresh", FRESH)):
        rows = []
        for lesson in lessons:
            rows += mark_one(llm, lesson)
            time.sleep(4)  # stay inside the free tier's requests per minute
        print(f"== {name}\n{report(rows)}\n")
        everything += rows
    print(f"== All, {llm.model}\n{report(everything)}")


if __name__ == "__main__":
    main()
