# brain/cognition/planning/note_goals.py
#
# "Leave Ric a note about X" is done when a note about X has been left, and by
# nothing else. In Run 14 ten of these closed and none had left a note: two closed on
# a sandbox maths check (the topic word made them "verifiable") and eight on a
# learned-note summary filed only in the ledger. The evidence read here is the outbox,
# not ledger credit: a real note is usually too short for the ledger to credit.
from __future__ import annotations

import re
from typing import Any, Dict

from brain.utils.failure_counter import record_failure
from brain.utils.subject_terms import matched_terms, subject_terms

_NOTE_TITLE_RE = re.compile(
    r"^\s*(?:pursue:\s*)?(?:leave|write)\s+\w+\s+a\s+note\s+about\s+(.+?)\s*$", re.I | re.S)


def note_topic(goal: Any) -> str:
    """The X of a "Leave Ric a note about X" goal; "" for any other goal."""
    if not isinstance(goal, dict):
        return ""
    m = _NOTE_TITLE_RE.match(str(goal.get("title") or goal.get("name") or ""))
    return m.group(1).strip(" .") if m else ""


def is_note_goal(goal: Any) -> bool:
    return bool(note_topic(goal))


def is_about(text: str, topic: str) -> bool:
    """`text` names the topic: at least two of its content words (one, if it has one)."""
    terms = subject_terms(topic)
    if not terms:
        return bool(topic) and topic.lower() in str(text or "").lower()
    return len(matched_terms(terms, text)) >= min(2, len(terms))


def note_delivered(goal: Dict[str, Any]) -> bool:
    """A note written for this goal, about its topic, reached the outbox."""
    topic = note_topic(goal)
    ids = {str(goal.get(k)) for k in ("id", "title", "name") if goal.get(k)} if topic else set()
    if not ids:
        return False
    try:
        from brain.paths import NOTES_FILE
        from brain.utils.json_utils import load_json
        for note in load_json(NOTES_FILE, default_type=list) or []:
            if not isinstance(note, dict) or not note.get("delivered"):
                continue
            motive = note.get("motive")
            if (isinstance(motive, dict) and str(motive.get("goal_id") or "") in ids
                    and is_about(str(note.get("text") or ""), topic)):
                return True
    except Exception as exc:
        record_failure("note_goals.note_delivered", exc)
    return False
