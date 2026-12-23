# brain/cognition/self_state/value_matching.py
#
# Which core value a conflict or a piece of evidence is about, decided by meaning.
# Used by value_evolution.py, which decides what to do with that value.
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

# Demand names → semantic tokens that overlap with core value phrases.
# Used to route a conflict to the most relevant value.
_DRIVE_VALUE_HINTS: Dict[str, List[str]] = {
    "exploration_drive":    ["think", "curious", "explore", "myself", "learn", "wonder"],
    "identity_consistency": ["honest", "consistent", "grow", "integrity", "self", "truth"],
    "usefulness":           ["act", "deliberate", "help", "useful", "contribute", "do"],
    "autonomy":             ["independent", "choose", "own", "act", "self", "direction"],
    "mastery":              ["grow", "learn", "skill", "improve", "master", "capability"],
    "social":               ["connect", "relate", "care", "others", "together"],
    "survival":             ["persist", "continue", "exist", "endure"],
}

# Clauses value_evolution._symbolic_deliberation appends to a value. A value carries at most one: a
# second pass over the same friction has nothing new to say, so the value is affirmed.
COUNTERPART_CLAUSE = ", without suppressing "
TENSION_CLAUSE = ", specifically in moments of tension"


def is_qualified(value: str) -> bool:
    return COUNTERPART_CLAUSE in value or TENSION_CLAUSE in value


def value_text(v: Any) -> str:
    return str(v.get("value", "") if isinstance(v, dict) else v)


def same_root(a: str, b: str) -> bool:
    """Whether two words share a root: 'useful'/'usefulness', 'curious'/'curiosity'.
    Words under four letters match only exactly."""
    if a == b:
        return True
    short, long_ = sorted((a, b), key=len)
    if len(short) < 4:
        return False
    if long_.startswith(short):
        return True
    shared = 0
    for x, y in zip(short, long_):
        if x != y:
            break
        shared += 1
    return shared >= 5 and shared >= 0.7 * len(short)


def match_value_to_drives(values: List, drives: List[str]) -> Optional[str]:
    """The core value most related to the given drives (or evidence words), or None
    when nothing is related. Never falls back to a value by position: that is how
    "growth", merely first in the list, took every revision of Run 14."""
    hints: set = set()
    for d in drives:
        hints.update(_DRIVE_VALUE_HINTS.get(d, [d]))
    best_v, best_score = None, 0
    for v in values:
        v_str = value_text(v)
        base = v_str.split(COUNTERPART_CLAUSE)[0].split(TENSION_CLAUSE)[0]
        tokens = set(re.findall(r"[a-z]+", base.lower()))
        score = sum(1 for t in tokens if any(same_root(t, h) for h in hints))
        if score > best_score:
            best_score, best_v = score, v_str
    return best_v


def counterpart_of(values: List, value: str, drives: List[str], label: str) -> str:
    """The side of a conflict label that pulls AGAINST `value`. Labels read
    "<first drive> vs. <second drive>", so a value belonging to the second drive is
    opposed by the first side."""
    if " vs. " not in label:
        return "competing needs"
    first, second = (side.strip() for side in label.split(" vs. ", 1))
    if len(drives) == 2 and match_value_to_drives([value], [drives[0]]) is None:
        return first
    return second
