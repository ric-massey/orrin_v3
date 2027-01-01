"""What a stored answer settles about a subject, and what it opens (BUGS #8, step 3).

His questions about a subject form a ladder: what it is, what about it he still does
not understand, what his notes are missing. A CONFIRMED answer closes one rung, so the
next ask climbs or moves on, and the things the answer mentions but he has no answer
for are the follow-ups.

Many stored answers are not answers: Run 14 filed a Rihanna album under "What actually
is talk". An answer is confirmed only when it is a sentence ABOUT the asked subject:
the subject, then a verb; and for "What actually is X", a definition ("X is a ...").
Everything downstream (research, predictions, replies) reads through this gate.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from brain.utils.failure_counter import record_failure
from brain.utils.subject_terms import SCAFFOLD_STOP, _forms, asked_subject, tokens
from brain.utils.topic_clean import _VAGUE, clean_topic, is_junk_topic

_RUNGS = (
    "What actually is {}, beyond the mentions I keep seeing?",
    "What about {} do I still not understand?",
    "What is there about {} that my earlier notes on it are missing?",
)
_RUNG_STARTS = (("what actually is",), ("what about",),
                ("what is there about", "what do i now know about", "what did i find about"))

_DET = frozenset({"a", "an", "the", "one", "any"})
_VERBS = frozenset("""is are was were has have had can means refers describes studies deals uses
involves consists contains includes comprises began became originated""".split())
_ALIAS_MAX = 6      # "X (also Y)", "X or Y", "X developed by Y" may stand before the verb

# Words that end a noun phrase in a definition's object, and heads that name no subject.
_BREAK = SCAFFOLD_STOP | _DET | _VERBS | frozenset("""of in on at by to as or be such each other through between
within without during after both used known called based concerned related considered often usually primarily
mainly generally also is particular certain various several two three four five first second third""".split())
_HEADS = _VAGUE | frozenset("""study branch field subfield type kind area school system process set group method
subset concept discipline class member collection series medication person place name word phrase idea
approach use practice science property condition state range number variety mechanisms""".split())
_FOLLOW_WORDS = 4


def _key(subject: str) -> str:
    words = tokens(subject)
    return " ".join(words[1:] if len(words) > 1 and words[0] in _DET else words)


def _rung(question: str) -> Optional[int]:
    q = " ".join(str(question or "").lower().split())
    return next((i for i, starts in enumerate(_RUNG_STARTS) if q.startswith(starts)), None)


def _plain(answer: str) -> str:
    """The answer's prose: no memo heading, no "Wikipedia/Title:" source label."""
    text = str(answer or "").strip()
    if text.startswith("#"):
        text = text.partition("\n")[2].strip()
    text = re.sub(r"^\w+/[^:\n]{2,60}:\s*", "", text)
    return " ".join(text.split())


def _reads_as(subject: str, answer: str) -> str:
    """'defines' ("X is a ..."), 'states' ("X was approved ..."), or '' when the sentence
    is not about X."""
    want = _key(subject).split()
    got = tokens(re.sub(r"\([^)]*\)", " ", _plain(answer)))
    if got and got[0] in _DET and (len(want) == 0 or got[0] != want[0]):
        got = got[1:]
    if not want or len(got) < len(want) + 3:
        return ""
    if not all(w == g or g in _forms(w) or w in _forms(g) for w, g in zip(want, got)):
        return ""
    rest = got[len(want):]
    if rest[0] in _VERBS:
        at = 0
    elif rest[0] in ("or", "also", "developed", "proposed", "introduced"):
        at = next((i for i, w in enumerate(rest[:_ALIAS_MAX + 1]) if w in ("is", "are")), -1)
        if at < 0:
            return ""
    else:
        return ""
    if rest[at] in ("is", "are") and len(rest) > at + 2 and rest[at + 1] in _DET:
        return "defines"
    return "states"


def _confirmed(row: Dict[str, Any]) -> Optional[Tuple[str, int]]:
    """(subject key, rung) when this row really answers one of his ladder questions."""
    question, answer = str(row.get("question") or ""), str(row.get("answer") or "")
    subject, rung = asked_subject(question), _rung(question)
    if rung is None or not subject or is_junk_topic(subject):
        return None
    how = _reads_as(subject, answer)
    return (_key(subject), rung) if how == "defines" or (how and rung > 0) else None


def _closed_rungs(rows: List[Dict[str, Any]]) -> Dict[Tuple[str, int], Dict[str, Any]]:
    """{(subject key, rung): newest confirmed row}."""
    out: Dict[Tuple[str, int], Dict[str, Any]] = {}
    for row in rows:
        at = _confirmed(row)
        if at:
            out[at] = row
    return out


def _stored() -> List[Dict[str, Any]]:
    from brain.cognition.answer_citation import _rows
    return _rows()


def _answer_on(subject: str, rows: Optional[List[Dict[str, Any]]] = None) -> Optional[Dict[str, Any]]:
    """The best confirmed row on exactly this subject: its definition, else the newest."""
    closed = _closed_rungs(_stored() if rows is None else rows)
    mine = [(rung, row) for (key, rung), row in closed.items() if key == _key(subject)]
    if not mine:
        return None
    for _rung_no, row in mine:
        if _reads_as(asked_subject(str(row["question"])), str(row["answer"])) == "defines":
            return row
    return max(mine, key=lambda r: float(r[1].get("ts") or 0.0))[1]


def _next_question(question: str, closed: Dict[Tuple[str, int], Dict[str, Any]]) -> Optional[str]:
    """`question` if its rung is open, the next open rung up, or None past the top.
    A question off the ladder is returned unchanged."""
    subject, rung = asked_subject(question), _rung(question)
    if rung is None or not subject:
        return question
    if (_key(subject), rung) not in closed:
        return question
    for up in range(rung + 1, len(_RUNGS)):
        if (_key(subject), up) not in closed:
            return _RUNGS[up].format(subject)
    return None


def _opened_terms(row: Dict[str, Any]) -> List[str]:
    """The noun phrases a definition explains its subject with, most specific first:
    "Logic is the study of correct reasoning" -> correct reasoning."""
    subject = asked_subject(str(row.get("question") or ""))
    if _reads_as(subject, str(row.get("answer") or "")) != "defines":
        return []
    words = re.findall(r"[A-Za-z][A-Za-z'-]*|\d+|[,;:.()]", _plain(str(row["answer"])))
    low = [w.lower() for w in words]
    start = next((i for i, w in enumerate(low) if w in ("is", "are")), len(low)) + 1
    if {"his", "her", "their", "its"} & set(low[start:start + 4]):
        return []                                   # "one of his most enduring contributions"
    chunks: List[List[str]] = []
    now: List[str] = []
    skip = False
    for w, lw in zip(words[start:], low[start:]):
        if lw in ("that", "which", "who", "whose", "where"):
            break                                   # a clause: its verb looks like a noun here
        if skip or lw in _BREAK or not lw[0].isalpha() or (lw.endswith("ed") and len(lw) > 4):
            if now:
                chunks.append(now)
            now = []
            skip = lw == "to" and not skip          # "used to decrease": the verb goes too
            continue
        now.append(w)
    if now:
        chunks.append(now)
    about = set(tokens(subject))
    out = []
    for c in chunks:
        c = c[-_FOLLOW_WORDS:]
        name = " ".join(c)
        if (len(c) == 1 and (c[0].lower() in _HEADS or len(c[0]) < 5)) or set(tokens(name)) <= about:
            continue
        clean = clean_topic(name, strict=True)
        if clean and clean not in out:
            out.append(clean)
    return sorted(out, key=lambda t: -min(2, len(t.split())))


def _followups(rows: Optional[List[Dict[str, Any]]] = None, scan: int = 10) -> List[Tuple[str, Dict[str, Any]]]:
    """[(topic, the row that opened it)] from the newest confirmed answers: first what
    the answer explains itself with, then what that goal's own reading kept defining.
    Subjects he already has an answer on are not open."""
    from brain.cognition.intrinsic_generators import _neighbour_topics
    rows = _stored() if rows is None else rows
    closed = _closed_rungs(rows)
    have = {key for key, _r in closed}
    newest = sorted(closed.values(), key=lambda r: float(r.get("ts") or 0.0), reverse=True)[:scan]
    out: List[Tuple[str, Dict[str, Any]]] = []
    seen = set(have)
    for row in newest:
        near = _neighbour_topics(goal_id=str(row.get("goal_id") or "")) if row.get("goal_id") else []
        for topic in _opened_terms(row) + near[:2]:
            if _key(topic) not in seen:
                seen.add(_key(topic))
                out.append((topic, row))
    return out


def _settle_research(question: str, answered: bool) -> None:
    """A research goal closed. If the answers had chosen its question, was that better
    than the question asked without them? A re-ask of a closed rung can only return what
    he already had, so an answer now is better and none is not; any other pair of
    questions is not comparable."""
    try:
        from brain.utils.knowledge_decisions import read_decisions, record_outcome
        mine = next((r for r in reversed(read_decisions())
                     if r["route"] == "research_topic" and r["pick_with"] == question
                     and r["changed"] and r["outcome"] is None), None)
        if mine is None:
            return
        other = mine["pick_without"]
        repeat = (_key(asked_subject(other)), _rung(other)) in _closed_rungs(_stored())
        record_outcome(mine["id"], answered if repeat else None,
                       f"the goal closed {'answered' if answered else 'unanswered'}")
    except Exception as exc:
        record_failure("answer_topics.settle_research", exc)


def _reasks(closed_goals: List[Dict[str, Any]]) -> Tuple[int, int]:
    """(goals that asked a question already confirmed at that rung, ladder goals) over
    closed goals in order. scripts/score_life.py reports it."""
    have, again, asked = set(), 0, 0
    for g in closed_goals:
        q = str(g.get("question") or "")
        at = (_key(asked_subject(q)), _rung(q))
        if at[1] is None or not at[0]:
            continue
        asked += 1
        again += at in have
        if g.get("answered") and _confirmed({"question": q, "answer": g.get("answer")}):
            have.add(at)
    return again, asked
