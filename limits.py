"""Usage limits, so one visitor (or one script) can't use up the shared Gemini key.

Counts are kept in memory only. Addresses are hashed with a random salt that changes every
time the app restarts, so nothing here can be traced back to a person.
"""
from __future__ import annotations

import hashlib
import math
import secrets
import threading
import time
from collections import defaultdict, deque

MINUTE, HOUR, DAY = 60, 3600, 86_400

# (how many actions, in how many seconds). An action is one message, lesson start or recording.
# The address limit is loose on purpose: a whole classroom can share one address.
RULES = {
    "visitor": [(10, MINUTE), (150, HOUR)],
    "address": [(90, MINUTE), (900, HOUR)],
    "everyone": [(150, MINUTE), (5000, DAY)],
}


class Limiter:
    def __init__(self, rules: dict | None = None):
        self._rules = rules or RULES
        self._salt = secrets.token_bytes(16)
        self._lock = threading.Lock()
        self._hits: dict[str, deque] = defaultdict(deque)

    def _name(self, kind: str, who: str) -> str:
        return kind + hashlib.sha256(self._salt + who.encode()).hexdigest()[:16]

    def wait(self, visitor: str, address: str | None = None, now: float | None = None) -> int:
        """0 if this action may go ahead (and count it), otherwise the seconds to wait."""
        now = time.time() if now is None else now
        who = [("visitor", self._name("v", visitor)), ("everyone", "all")]
        if address:
            who.append(("address", self._name("a", address)))
        with self._lock:
            longest = 0.0
            for kind, name in who:
                hits, rules = self._hits[name], self._rules[kind]
                while hits and hits[0] <= now - max(span for _, span in rules):
                    hits.popleft()
                for most, span in rules:
                    if len(hits) >= most and hits[-most] > now - span:
                        longest = max(longest, hits[-most] + span - now)
            if longest:
                return math.ceil(longest)
            for _, name in who:
                self._hits[name].append(now)
            if len(self._hits) > 5000:  # forget visitors who left
                for name in [n for n, h in self._hits.items() if not h or h[-1] < now - HOUR]:
                    del self._hits[name]
            return 0


def explain(seconds: int) -> str:
    if seconds < 90:
        return f"That's a lot in a short time. Wait {seconds} seconds, then try again."
    minutes = math.ceil(seconds / 60)
    if minutes < 90:
        return f"TeachBack has hit its limit for now. Try again in about {minutes} minutes."
    return "TeachBack has used up today's free AI limit. Come back tomorrow, or run it with your own Gemini key."
