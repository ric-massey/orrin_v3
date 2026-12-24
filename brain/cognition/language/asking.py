# brain/cognition/language/asking.py
#
# Asking the person what a thing is — and keeping the answer.
#
# Run 14: Ric typed "inception?" and Orrin said "Don't have a strong view on
# inception yet". He had nothing on it, and the honest move is to ask: "What's
# inception?" When the next message answers, the answer is filed in the symbolic
# dictionary (so the speech planner's dictionary lookup can use it the next time
# the word comes up) and told in the diary ("I asked what inception is. I was told
# …"), which makes it a practice sentence for the native organ.
#
# Symbolic and offline: the question is a template, the answer is the person's
# own words.
from __future__ import annotations

import re
import time
from typing import List, Optional, Tuple

from brain.paths import DATA_DIR
from brain.utils.failure_counter import record_failure
from brain.utils.json_utils import load_json, save_json

_PENDING_FILE = DATA_DIR / "language" / "asked_pending.json"
_ANSWER_WINDOW_S = 1800.0      # an answer must come within 30 min of the question

# Words that are never the thing being asked about.
_NOT_TOPICS = {
    "that", "this", "what", "thing", "things", "something", "anything", "stuff",
    "think", "know", "like", "maybe", "really", "about", "there", "here", "your",
    "yours", "mine", "just", "okay", "yeah", "sure", "well", "though", "thanks",
    "please", "sorry", "today", "tonight", "now", "then", "good", "bad", "fine",
    "orrin", "buddy", "hello", "doing", "going", "feel", "feeling", "mean",
}
_WORD = re.compile(r"^[a-z][a-z'-]*$")
_ANSWER_LEAD = re.compile(
    r"^(?:it'?s|it is|its|that'?s|that is|they'?re|they are|well,?|so,?|oh,?|"
    r"um+,?|uh+,?)\s+", re.I)


def askable_topic(topics: List[str]) -> str:
    """The topic worth asking about, or '' when there isn't a real one. A topic
    is 1–3 plain words, at least one of them a content word of 4+ letters."""
    for t in topics or []:
        words = str(t or "").lower().strip(" ?.!,").split()
        if not (1 <= len(words) <= 3):
            continue
        if not all(_WORD.match(w) for w in words):
            continue
        if any(len(w) >= 4 and w not in _NOT_TOPICS for w in words):
            return " ".join(words)
    return ""


def note_asked(topic: str) -> None:
    """Remember that he asked what `topic` is, and tell it in the diary."""
    if not topic:
        return
    try:
        save_json(_PENDING_FILE, {"topic": topic, "ts": time.time()})
    except Exception as exc:
        record_failure("asking.note_asked", exc)
    try:
        from brain.cognition.language.diary import note_event
        note_event("asked", topic=topic)
    except Exception as exc:
        record_failure("asking.note_asked.diary", exc)


def pending_topic(now: Optional[float] = None) -> str:
    rec = load_json(_PENDING_FILE, default_type=dict) or {}
    if not isinstance(rec, dict) or not rec.get("topic"):
        return ""
    now = time.time() if now is None else now
    if now - float(rec.get("ts") or 0) > _ANSWER_WINDOW_S:
        return ""
    return str(rec["topic"])


def _clear() -> None:
    try:
        save_json(_PENDING_FILE, {})
    except Exception as exc:
        record_failure("asking._clear", exc)


def _as_answer(text: str) -> str:
    """The user's message as a definition, or '' if it doesn't read as one
    (a question back, "idk", a one-word shrug)."""
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    if not s or s.endswith("?"):
        return ""
    low = s.lower()
    if low.startswith(("idk", "i don't know", "i dont know", "no idea", "dunno",
                       "never mind", "nevermind", "forget it")):
        return ""
    s = _ANSWER_LEAD.sub("", s).strip()
    s = re.split(r"(?<=[.!?])\s", s)[0].rstrip(" .!")
    if len(s.split()) < 3 or len(s) > 240:
        return ""
    return s


def take_answer(user_input: str, now: Optional[float] = None) -> Optional[Tuple[str, str]]:
    """If he has an open question and this message answers it, file the answer
    and return (topic, answer). Otherwise None (the question stays open until it
    times out)."""
    topic = pending_topic(now)
    if not topic:
        return None
    answer = _as_answer(user_input)
    if not answer:
        return None
    _clear()
    try:
        from brain.symbolic.symbolic_dictionary import add_word
        add_word(topic, answer, examples=[user_input.strip()[:200]], source="user_taught")
    except Exception as exc:
        record_failure("asking.take_answer.dictionary", exc)
    try:
        from brain.cognition.language.diary import note_event
        note_event("taught", topic=topic, answer=answer)
    except Exception as exc:
        record_failure("asking.take_answer.diary", exc)
    return topic, answer


_LOWER_OPENERS = {"a", "an", "the", "it", "this", "that", "kind", "sort", "like", "some"}


def thanks_line(topic: str, answer: str) -> str:
    """What he says back once told — repeating it is how he checks he has it."""
    first = answer.split()[0] if answer.split() else ""
    a = answer[0].lower() + answer[1:] if first.lower() in _LOWER_OPENERS else answer
    if a.lower().startswith(topic.lower()):
        return f"Got it — {a}."
    return f"Got it — {topic} is {a}."
