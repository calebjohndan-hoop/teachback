"""Quote checking: is this sentence really in what the learner wrote?

This is the part that keeps the AI examiner honest, so it is deliberately strict:

* The match is word by word. A single changed word that could change the meaning
  ("not", "increases" for "decreases", 0.3 for 0.7) makes the quote fail.
* Only harmless copying slips are forgiven: capitals, punctuation, small joining words
  such as "the", and a one-letter typo in a longer word.
* What gets stored and shown is the learner's OWN text at that spot, never the AI's copy.
* It works in any language, not just English.
"""
from __future__ import annotations

import re
import unicodedata

Token = tuple[str, int, int]  # (normalised word, start, end) with offsets into the original text

ELLIPSIS = re.compile(r"\.{3,}|\u2026|\[\s*\.{3}\s*\]")
FILLER = {"a", "an", "the", "and", "so", "that", "which", "then"}
# One letter apart, but different things. Never treat these as typos of each other.
NOT_TYPOS = {frozenset(p) for p in [("proton", "photon"), ("anion", "anon"), ("intra", "inter")]}
COMPARE = {"≠", "≤", "≥", "≈", "∝", "+", "<", ">"}


def _is_cjk(ch: str) -> bool:
    o = ord(ch)
    return 0x3040 <= o <= 0x30FF or 0x3400 <= o <= 0x9FFF or 0x0E00 <= o <= 0x0E7F


def tokens(text: str) -> list[Token]:
    """Split text into normalised words, remembering where each one came from."""
    out: list[Token] = []
    word, start = "", 0

    def flush(end: int) -> None:
        nonlocal word
        if word:
            out.append((word, start, end))
        word = ""

    n = len(text)
    for i, ch in enumerate(text):
        nxt = text[i + 1] if i + 1 < n else " "
        prev = text[i - 1] if i else " "
        if ch in "'\u2019\u02bc" and word and nxt.isalpha():
            continue  # doesn't -> doesnt
        if ch == "." and word and word[-1].isdigit() and nxt.isdigit():
            word += "."  # keep 0.7 as one number
            continue
        if ch == "," and word and word[-1].isdigit() and nxt.isdigit():
            continue  # 1,000 -> 1000
        if ch == "!" and nxt == "=":
            flush(i)
            out.append(("≠", i, i + 2))
            continue
        if ch in COMPARE:
            flush(i)
            # x < y and x<y are comparisons; the brackets in <stdio.h> are not.
            if (ch not in "<>" or nxt == "=" or nxt.isdigit() or (prev == nxt == " ")
                    or (prev.isalnum() and nxt.isalnum())):
                out.append(({"<": "≤", ">": "≥"}.get(ch, ch) if nxt == "=" else ch, i, i + 1))
            continue
        norm = "".join(c for c in unicodedata.normalize("NFKC", ch).casefold()
                       if unicodedata.category(c)[0] in "LNM")
        if not norm:
            flush(i)
        elif _is_cjk(ch):
            flush(i)
            out.append((norm, i, i + 1))
        else:
            if not word:
                start = i
            word += norm
    flush(n)
    return out


def _one_edit(a: str, b: str) -> bool:
    """True if a becomes b by adding, dropping, changing or swapping one letter."""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    if len(a) < len(b):
        return a[i:] == b[i + 1:]
    return a[i + 1:] == b[i + 1:] or (a[i:i + 2] == b[i:i + 2][::-1] and a[i + 2:] == b[i + 2:])


def _typo(a: str, b: str) -> bool:
    if min(len(a), len(b)) >= 3 and (a + "s" == b or b + "s" == a):
        return True  # make / makes, electron / electrons
    return (min(len(a), len(b)) >= 5 and a[0] == b[0] and not re.search(r"\d", a + b)
            and frozenset((a, b)) not in NOT_TYPOS and _one_edit(a, b))


def _align(q: list[str], s: list[str], i: int, j: int, budget: int) -> int | None:
    """Match q[i:] against s from s[j], spending at most `budget` small slips.
    Returns the index just past the match. The first word must match."""
    while i < len(q) and j < len(s) and q[i] == s[j]:
        i, j = i + 1, j + 1
    if i == len(q):
        return j
    if not budget:
        return None
    if j < len(s) and _typo(q[i], s[j]):
        end = _align(q, s, i + 1, j + 1, budget - 1)
        if end is not None:
            return end
    if i and j < len(s) and s[j] in FILLER:  # the examiner left out a small word
        end = _align(q, s, i, j + 1, budget - 1)
        if end is not None:
            return end
    if i and q[i] in FILLER:  # the examiner added one
        return _align(q, s, i + 1, j, budget - 1)
    return None


def _find(q: list[str], src: list[Token], begin: int = 0) -> tuple[int, int] | None:
    words = [t[0] for t in src]
    for budget in (0, max(1, len(q) // 6)):  # exact first, then forgiving
        for j in range(begin, len(words)):
            end = _align(q, words, 0, j, budget)
            if end is not None:
                return j, end
    return None


def _long_enough(q: list[str]) -> bool:
    """"V = IR" is real evidence. A single short word is not."""
    size = sum(len(w) for w in q)
    return (len(q) >= 2 and size >= 3) or (len(q) == 1 and size >= 6)


def _own_text(source: str, first: Token, last: Token) -> str:
    """The learner's text between two words, keeping symbols that belong to it: *p, &x, -5, 50%, (a + i)."""
    a, b = first[1], last[2]
    while a and source[a - 1] in "*&-+~!#$@^=\u2212\u00b1":
        a -= 1
    # "& gives the address": a lone symbol just before the first word.
    if a >= 2 and source[a - 1] == " " and source[a - 2] in "*&%" and (a == 2 or source[a - 3] == " "):
        a -= 2
    while b < len(source) and source[b] in "%\u00b0\u2032+*":
        b += 1
    inside = source[a:b]
    if inside.count("(") > inside.count(")") and source[b:b + 1] == ")":
        b += 1
    if inside.count(")") > inside.count("(") and source[a - 1:a] == "(":
        a -= 1
    if inside.count("[") > inside.count("]") and source[b:b + 1] == "]":
        b += 1
    return " ".join(source[a:b].split())


def find_quote(quote: str, source: str) -> str | None:
    """The learner's own words matching this quote, or None if they never said it."""
    src = tokens(source)
    q = [t[0] for t in tokens(quote)]
    if not src or not _long_enough(q):
        return None
    hit = _find(q, src)
    if hit:
        return _own_text(source, src[hit[0]], src[hit[1] - 1])
    # "first part ... second part": every piece must be real, in order, and more than one word.
    pieces = [[t[0] for t in tokens(p)] for p in ELLIPSIS.split(quote)]
    pieces = [p for p in pieces if p]
    if not 2 <= len(pieces) <= 3 or any(len(p) < 2 for p in pieces):
        return None
    found, at = [], 0
    for p in pieces:
        hit = _find(p, src, at)
        if not hit:
            return None
        found.append(_own_text(source, src[hit[0]], src[hit[1] - 1]))
        at = hit[1]
    return " … ".join(found)


def verify_quote(quote: str, source: str) -> bool:
    return find_quote(quote, source) is not None


def locate(quote: str, messages: list[str]) -> tuple[int, str] | None:
    """Which message a quote came from (newest first) and the learner's own words there.
    Messages are searched one at a time, so the end of one can't be glued to the start of another."""
    for i in range(len(messages) - 1, -1, -1):
        span = find_quote(quote, messages[i])
        if span:
            return i, span
    return None


def same_sentence(a: str, b: str) -> bool:
    """Do two quotes point at basically the same words? A long quote that merely contains
    a short one doesn't count, so one sweeping quote can't block every other mark."""
    x, y = [t[0] for t in tokens(a)], [t[0] for t in tokens(b)]
    if not x or not y:
        return False
    if len(x) > len(y):
        x, y = y, x
    inside = f" {' '.join(x)} " in f" {' '.join(y)} "
    return inside and len(y) <= 2 * len(x)


def shares_words(a: str, b: str) -> bool:
    """Is one quote inside the other, however long it is? Used for extra credit, which has to
    come from something that hasn't earned anything yet."""
    x, y = (" ".join(t[0] for t in tokens(q)) for q in (a, b))
    return bool(x and y) and (f" {x} " in f" {y} " or f" {y} " in f" {x} ")
