"""Check the marking test itself, using an examiner that always gives the right answer."""
from marking_test.cases import LESSONS
from marking_test.run import mark_one, summary


class Perfect:
    def __init__(self, lesson): self.lesson = lesson

    def json(self, *a, **k):
        _, _, text, ideas = self.lesson
        words = text.split()
        size = max(2, len(words) // len(ideas))
        return {"concepts": [{"id": f"c{i + 1}", "status": want[0], "evidence": " ".join(words[i * size:(i + 1) * size])}
                             for i, (_, _, want) in enumerate(ideas)]}


def test_a_perfect_examiner_scores_full_marks():
    rows = [r for lesson in LESSONS for r in mark_one(Perfect(lesson), lesson)]
    s = summary(rows)
    assert s["agree"] == s["marks"] == len(rows) >= 50
    assert s["mistakes_caught"] == s["mistakes"] >= 10 and s["unearned_given"] == 0
