# brain/cognition/topic_worth.py
#
# Which topic is worth looking into, or none. exploration_value.reach_value decides
# WHETHER to look outward; this decides WHAT. Each candidate's reasons for and against
# (topic_reasons.py) are weighed; the best is chosen only if its value beats the effort
# of looking. Every kind of reason has a weight that starts at 1 and moves with what
# the choices made for it led to: an answer, reuse, a decision informed, relief of the
# demand it was chosen for.
from __future__ import annotations

import time
from pathlib import Path
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from brain.cognition.decision_record import note_decision
from brain.cognition.findings import same_subject
from brain.cognition.topic_reasons import (
    AGAINST, FOR, LiveState, Reason, read_state, reasons_against, reasons_for,
)
from brain.paths import TOPIC_WORTH_FILE
from brain.utils.failure_counter import record_failure
from brain.utils.json_utils import load_json, modify_json
from brain.utils.subject_terms import asked_subject
from brain.utils.topic_clean import world_subject

KIND = "research_topic"
EFFORT = 0.5                    # what a topic must be worth before it is looked into
_STEP = 0.15                    # how far one fully clear outcome moves a weight
_WEIGHT_MIN, _WEIGHT_MAX = 0.2, 2.5
_FOLLOW_ON = 0.5                # later evidence (reuse, a decision informed) moves half as far
_MAX_CHOICES = 300
_OPEN_S = 7 * 86400.0           # a choice this old no longer learns


@dataclass
class Judged:
    subject: str
    origin: str
    pro: List[Reason] = field(default_factory=list)
    con: List[Reason] = field(default_factory=list)
    value: float = 0.0          # weighted reasons for, less weighted reasons against and effort

    def reasons(self) -> List[Dict[str, Any]]:
        return [{**asdict(r), "strength": round(r.strength, 3), "side": side}
                for side, rows in (("for", self.pro), ("against", self.con)) for r in rows]


def _load() -> Dict[str, Any]:
    data: Any = load_json(TOPIC_WORTH_FILE, default_type=dict)
    return data if isinstance(data, dict) else {}


def weights() -> Dict[str, float]:
    learned = _load().get("weights") or {}
    return {k: float(learned.get(k, 1.0)) for k in (*FOR, *AGAINST)}


def judge(subject: str, origin: str, state: LiveState, action: str,
          weight: Dict[str, float]) -> Judged:
    pro = sorted(reasons_for(subject, state, action), key=lambda r: -weight[r.kind] * r.strength)
    con = sorted(reasons_against(subject, state, action), key=lambda r: -weight[r.kind] * r.strength)
    value = (sum(weight[r.kind] * r.strength for r in pro)
             - sum(weight[r.kind] * r.strength for r in con) - EFFORT)
    return Judged(subject, origin, pro, con, round(value, 4))


# ── In plain words ────────────────────────────────────────────────────────────

def _joined(parts: Sequence[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def chosen_line(j: Judged, action: str) -> str:
    lead = "Set out to look into" if action == "research_goal" else "Looked into"
    return f"{lead} {j.subject}: {_joined([r.text for r in j.pro[:3]])}."


def declined_line(j: Judged) -> str:
    pointing = [r for r in j.pro if r.kind not in ("little_known", "curiosity", "stagnation")]
    parts = [r.text for r in j.con[:2]]
    if not pointing:
        parts.append("nothing new points at it" if j.con else "nothing I am doing points at it")
    elif not parts:
        parts.append(f"{pointing[0].text}, but that is not reason enough")
    return f"Didn't look into {j.subject}: {_joined(parts)}."


# ── Choosing ──────────────────────────────────────────────────────────────────

def rank(candidates: Sequence[Tuple[str, str]], context: Dict[str, Any], action: str,
         answers: bool = True) -> List[Judged]:
    """(subject, origin) candidates, best first."""
    if not candidates:
        return []
    data = _load()
    state = read_state(context, list(data.get("choices") or []), answers)
    weight = weights()
    seen: Dict[str, Judged] = {}
    for subject, origin in candidates:
        if subject.lower() not in seen:
            seen[subject.lower()] = judge(subject, origin, state, action, weight)
    return sorted(seen.values(), key=lambda j: -j.value)


def note_choice(j: Judged, context: Dict[str, Any], action: str, considered: Sequence[Judged] = ()) -> str:
    """Record a choice and its reasons, so that what comes of it can be learned from."""
    now = time.time()
    line = chosen_line(j, action)
    demand = next((r.demand for r in j.pro if r.kind == "drive"), "")
    row = {"id": f"{int(now * 1000)}-{j.subject[:40]}", "ts": round(now, 1), "subject": j.subject,
           "action": action, "for": {r.kind: round(r.strength, 3) for r in j.pro},
           "against": {r.kind: round(r.strength, 3) for r in j.con}, "demand": demand}
    with modify_json(TOPIC_WORTH_FILE, default_type=dict) as data:
        data["choices"] = ([*(data.get("choices") or []), row])[-_MAX_CHOICES:]
    note_decision(KIND, "chose", j.subject, line, j.reasons(), value=j.value, action=action,
                  origin=j.origin, considered=[[o.subject, o.value] for o in considered if o is not j][:8])
    return line


def note_decline(j: Judged, action: str, considered: Sequence[Judged] = ()) -> str:
    line = declined_line(j)
    note_decision(KIND, "declined", j.subject, line, j.reasons(), value=j.value, action=action,
                  origin=j.origin, considered=[[o.subject, o.value] for o in considered if o is not j][:8])
    ask = next((r for r in j.con if r.kind == "ask_instead"), None)
    if ask is not None:
        from brain.cognition.term_learning import queue_ask
        queue_ask(j.subject)
    return line


def choose(candidates: Sequence[Tuple[str, str]], context: Dict[str, Any],
           action: str) -> Tuple[Optional[Judged], str]:
    """(the topic worth looking into or None, the plain sentence saying why)."""
    ranked = rank(candidates, context, action)
    if not ranked:
        line = "Didn't look anything up: nothing in my goals, notes or conversations names a topic."
        note_decision(KIND, "declined", "", line, [], action=action)
        return None, line
    # A word worth asking about is asked about, even when another topic is looked up.
    for j in ranked:
        if j.value <= 0 and any(r.kind == "ask_instead" for r in j.con):
            note_decline(j, action)
            break
    best = ranked[0]
    if best.value <= 0:
        return None, note_decline(best, action, ranked)
    return best, note_choice(best, context, action, ranked)


# ── Learning from what came of it ─────────────────────────────────────────────

def _move(data: Dict[str, Any], choice: Dict[str, Any], payoff: float, scale: float = 1.0,
          only: str = "") -> None:
    """Move the weight of every reason the choice was made on. `payoff` runs from -1
    (came to nothing) to 1; a reason against that proved wrong loses weight."""
    learned = data.setdefault("weights", {})
    for side, sign in (("for", 1.0), ("against", -1.0)):
        for kind, strength in (choice.get(side) or {}).items():
            if only and kind != only:
                continue
            w = float(learned.get(kind, 1.0)) + sign * scale * _STEP * payoff * float(strength)
            learned[kind] = round(min(_WEIGHT_MAX, max(_WEIGHT_MIN, w)), 4)


def _open_choice(data: Dict[str, Any], subject: str, mark: str,
                 actions: Sequence[str] = ()) -> Optional[Dict[str, Any]]:
    """The latest choice about `subject` that has no `mark` yet."""
    now = time.time()
    for c in reversed(data.get("choices") or []):
        if now - float(c.get("ts") or 0.0) > _OPEN_S:
            return None
        if mark not in c and (not actions or c.get("action") in actions) and (
                same_subject(subject, str(c.get("subject") or ""))
                or same_subject(str(c.get("subject") or ""), subject)):
            return c  # type: ignore[no-any-return]
    return None


def _learn(subject: str, mark: str, value: Any, payoff: float, scale: float = 1.0,
           actions: Sequence[str] = ()) -> bool:
    if not subject:
        return False
    try:
        if _open_choice(_load(), subject, mark, actions) is None:
            return False
        with modify_json(TOPIC_WORTH_FILE, default_type=dict) as data:
            choice = _open_choice(data, subject, mark, actions)
            if choice is None:
                return False
            choice[mark] = value
            _move(data, choice, payoff, scale)
        return True
    except Exception as exc:
        record_failure(f"topic_worth.learn.{mark}", exc)
        return False


def note_answer(subject: str, answered: bool, actions: Sequence[str] = ()) -> bool:
    """The research on `subject` ended: did what it found answer the question?"""
    return _learn(subject, "answered", bool(answered), 1.0 if answered else -1.0, actions=actions)


def note_goal_closed(goal: Dict[str, Any], answered: bool) -> bool:
    question = str(goal.get("question") or "")
    subject = asked_subject(question) or world_subject(str(goal.get("title") or goal.get("name") or ""))
    return note_answer(subject, answered, actions=("research_goal",))


def note_informed(question: str) -> bool:
    """An answer he found took part in choosing an action (cognition/answer_use.py)."""
    return _learn(asked_subject(question) or question, "informed", True, 1.0, _FOLLOW_ON)


def note_reused(topic: str) -> bool:
    """A finding was built on by later work."""
    return _learn(asked_subject(topic) or world_subject(topic) or topic, "reused", True, 1.0, _FOLLOW_ON)


def note_reused_file(path: Any) -> bool:
    """`note_reused` for a research file: its question, or the memo's own heading."""
    p = Path(str(path))
    claims = p if p.name == "claims.json" else p.with_name("claims.json")
    topic = ""
    if claims.exists():
        data: Any = load_json(claims, default_type=dict)
        topic = str(data.get("question") or "") if isinstance(data, dict) else ""
    elif p.suffix == ".md" and p.exists():
        head = p.read_text("utf-8", errors="replace").split("\n", 1)[0]
        topic = head.partition("Research memo:")[2].strip()
    return note_reused(topic) if topic else False


def withdraw(subject: str, why: str) -> None:
    """The lookup never happened (the site refused): nothing to learn from it."""
    with modify_json(TOPIC_WORTH_FILE, default_type=dict) as data:
        rows = data.get("choices") or []
        if rows and rows[-1].get("subject") == subject and "answered" not in rows[-1]:
            data["choices"] = rows[:-1]
    note_decision(KIND, "dropped", subject, f"Didn't get to look into {subject}: {why}.", [])


def note_relief(ran: str, relief: Dict[str, Tuple[float, float]]) -> None:
    """`ran` finished and its outcome moved these demands by (fall, fall minus expected),
    already learned by brain/eval/demand_expectations.py. When a lookup was chosen for
    one of them, that moves the weight of "it fits a demand"."""
    from brain.motivation.outcome_relief import note_no_relief
    try:
        if ran not in ("research_topic", "wikipedia_search", "look_outward"):
            return
        last = (_load().get("choices") or [None])[-1]
        if (not last or "relief" in last or not last.get("demand")
                or last.get("action") == "research_goal" or time.time() - float(last["ts"]) > 600):
            return
        demand = str(last["demand"])
        # A demand the action is not for did not move: that is an outcome too.
        fell, gap = relief[demand] if demand in relief else (0.0, note_no_relief(ran, demand))
        with modify_json(TOPIC_WORTH_FILE, default_type=dict) as data:
            for c in data.get("choices") or []:
                if c.get("id") == last["id"]:
                    c["relief"] = round(fell, 4)
                    _move(data, c, max(-1.0, min(1.0, gap / 0.1)), only="drive")
    except Exception as exc:
        record_failure("topic_worth.note_relief", exc)
