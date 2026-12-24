"""An answer bears on a prediction: what the next text on a subject will talk about
(BUGS #8, step 3).

Before he reads about a subject, he predicts four words the text will use. With an
answer that bears on it, they come from the answer ("Logic is the study of correct
reasoning" says a text on correct reasoning will mention logic). Without one, the best
he can do is the words his readings use most. Both are fixed before the reading and
scored on it, so the answer is credited only for what it adds.

The sentence the answer was taken from is removed first: finding it again on the same
page is not a hit.
"""
from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Optional

from brain.paths import PREDICTIONS_FILE, READING_TERMS_FILE
from brain.utils.failure_counter import record_failure
from brain.utils.json_utils import load_json, save_json
from brain.utils.subject_terms import _forms, matched_terms, subject_terms, tokens

_BASIS = "world_answer"
_K = 4
_MIN_READINGS = 5        # fewer give no base rate to compare with
_MAX_PENDING = 3
_EXPIRE_H = 48.0
_MAX_TERMS = 3000
_KEEP = 150
_COMMON = frozenset("""other such like many most some more than very also including include based related different same
often important part parts well make made over them these those because however first among while when especially
special studies called examines covers deals""".split())


def _content(text: str) -> List[str]:
    """The words that say something about a subject. Function words and the furniture of
    a definition ("branch", "type", "concerned") turn up in any text, so predicting one
    predicts nothing; they are left out with and without an answer alike."""
    from brain.cognition.answer_topics import _BREAK, _HEADS
    return [w for w in subject_terms(re.sub(r"\([^)]*\)", " ", text))
            if len(w) > 3 and not w.isdigit() and w not in _BREAK and w not in _HEADS and w not in _COMMON]


def _about(topic: str) -> set:
    return {f for w in tokens(topic) for f in _forms(w)}


def _readings() -> Dict[str, Any]:
    d = load_json(READING_TERMS_FILE, default_type=dict)
    return d if isinstance(d, dict) and isinstance(d.get("in"), dict) else {"n": 0, "in": {}}


def _usual_terms(topic: str) -> List[str]:
    """What a reading on `topic` would be expected to mention knowing nothing about it."""
    seen, own = _readings(), _about(topic)
    ranked = sorted(seen["in"].items(), key=lambda kv: (-kv[1], kv[0]))
    return [w for w, _n in ranked if w not in own][:_K]


def _bearing_row(topic: str) -> Optional[Dict[str, Any]]:
    """The confirmed answer on this subject, or the one that names it."""
    from brain.cognition.answer_topics import _answer_on, _closed_rungs, _plain, _stored
    rows = _stored()
    own = _answer_on(topic, rows)
    if own:
        return own
    words = subject_terms(topic)
    for row in reversed(list(_closed_rungs(rows).values())):
        if words and len(matched_terms(words, _plain(str(row["answer"])))) == len(words):
            return row
    return None


def _answer_terms(row: Dict[str, Any], topic: str) -> List[str]:
    """The words this answer says a text on `topic` will use: of what it says, the words
    his readings use most, since a rare word seldom comes up whatever the subject."""
    from brain.cognition.answer_topics import _plain
    from brain.utils.subject_terms import asked_subject
    own = _about(topic)
    said = _content(f"{asked_subject(str(row['question']))} {_plain(str(row['answer']))}")
    seen = _readings()["in"]
    return sorted((w for w in said if w not in own), key=lambda w: -int(seen.get(w, 0)))[:_K]


def _prediction_for(topic: str) -> Optional[Dict[str, Any]]:
    """A pending prediction for the next reading on `topic`, or None when no answer
    bears on it or there is no base rate yet."""
    from brain.cognition.answer_topics import _plain
    row = _bearing_row(topic) if topic else None
    if row is None or int(_readings()["n"]) < _MIN_READINGS:
        return None
    terms = _answer_terms(row, topic)
    usual = _usual_terms(topic)[:len(terms)]
    if not terms or len(usual) < len(terms):
        return None
    from brain.cognition.prediction import _make_pred
    from brain.utils.knowledge_decisions import record_decision
    did = record_decision("prediction", f"answer:{row['question']}", ", ".join(terms), ", ".join(usual),
                          f"words of the next text on {topic}")
    return _make_pred(f"{_BASIS}:{topic.lower()}", f"The next text on {topic} will mention {', '.join(terms)}",
                      confidence=0.6, horizon="long", domain="WORLD", basis=_BASIS,
                      source_data={"topic": topic, "terms": terms, "usual": usual, "decision": did,
                                   "answer": _plain(str(row["answer"])), "at": time.time()})


def _next_prediction(context: Dict[str, Any]) -> List[Dict[str, Any]]:
    """[one prediction] on the subject he will most likely look up next, if an answer
    bears on it and no prediction on it is waiting."""
    try:
        from brain.cognition.answer_topics import _closed_rungs, _stored
        if not _closed_rungs(_stored()):
            return []
        waiting = [p for p in load_json(PREDICTIONS_FILE, default_type=list) or []
                   if p.get("basis") == _BASIS and p.get("status") == "pending"]
        if len(waiting) >= _MAX_PENDING:
            return []
        from brain.cognition.web_research import _candidate_topics, _topic_recently_tried, _with_answers
        topics = [t for t, _o in _with_answers(_candidate_topics(context))[0] if not _topic_recently_tried(t)]
        taken = {str((p.get("source_data") or {}).get("topic")).lower() for p in waiting}
        if not topics or topics[0].lower() in taken:
            return []
        pred = _prediction_for(topics[0])
        return [pred] if pred else []
    except Exception as exc:
        record_failure("answer_predictions.next", exc)
        return []


def _note_reading(topic: str, text: str) -> None:
    """A text on `topic` arrived: score what was predicted about it, then add its words
    to the base rate (in that order, so the text never helps predict itself)."""
    try:
        from brain.cognition.answer_topics import _key
        preds = load_json(PREDICTIONS_FILE, default_type=list) or []
        scored = False
        for p in preds:
            sd = p.get("source_data") or {}
            if p.get("basis") != _BASIS or p.get("status") != "pending" or sd.get("seen") \
                    or _key(str(sd.get("topic"))) != _key(topic):
                continue
            body = _without_sentence(text, str(sd.get("answer") or ""))
            sd["seen"] = {"hits": len(matched_terms(sd["terms"], body)), "usual_hits": len(matched_terms(sd["usual"], body)),
                          "of": len(sd["terms"])}
            scored = True
        if scored:
            save_json(PREDICTIONS_FILE, preds)
        seen = _readings()
        seen["n"] = int(seen["n"]) + 1
        for w in set(_content(text)):
            seen["in"][w] = int(seen["in"].get(w, 0)) + 1
        if len(seen["in"]) > _MAX_TERMS:
            seen["in"] = dict(sorted(seen["in"].items(), key=lambda kv: -kv[1])[: _MAX_TERMS // 2])
        save_json(READING_TERMS_FILE, seen)
    except Exception as exc:
        record_failure("answer_predictions.note_reading", exc)


def _without_sentence(text: str, answer: str) -> str:
    want = set(tokens(answer))
    kept = [s for s in re.split(r"(?<=[.!?])\s+|\n+", text)
            if not want or len(want & set(tokens(s))) < 0.8 * len(want)]
    return " ".join(kept)


def _verdict(pred: Dict[str, Any]) -> Optional[tuple]:
    """(came true, mismatch) once the text arrived; None while waiting. A prediction
    whose text never came is marked expired and counts for nothing."""
    sd = pred.get("source_data") or {}
    seen = sd.get("seen")
    if not seen:
        if time.time() - float(sd.get("at") or 0.0) > _EXPIRE_H * 3600:
            pred["status"] = "expired"
        return None
    from brain.utils.knowledge_decisions import record_outcome
    hits, usual, of = int(seen["hits"]), int(seen["usual_hits"]), max(1, int(seen["of"]))
    record_outcome(sd.get("decision"), None if hits == usual else hits > usual,
                   f"{hits} of {of} words came up; {usual} of {of} without the answer")
    return hits * 2 >= of, round(1 - hits / of, 3)


def _kept(preds: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The newest rows, plus older reading predictions still waiting: they wait hours,
    and the short ones would push them out within minutes."""
    waiting = [p for p in preds[:-_KEEP] if p.get("basis") == _BASIS and p.get("status") == "pending"]
    return waiting + preds[-_KEEP:]
