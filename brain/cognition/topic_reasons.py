# brain/cognition/topic_reasons.py
#
# The reasons for and against looking into a topic, each read from live state with a
# strength in [0, 1]. topic_worth.py weighs them, chooses or declines, and learns the
# weights. The strengths below are measurements; how much each KIND of reason counts
# is learned, not set here.
from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from brain.cognition.findings import same_subject, stored_facts
from brain.cognition.global_workspace import bound_goal
from brain.paths import (
    BODY_SENSE_FILE, CHAT_LOG_FILE, DATA_DIR, OPINIONS_FILE, THREADS_FILE,
)
from brain.utils.failure_counter import record_failure
from brain.utils.json_utils import load_json
from brain.utils.subject_terms import asked_subject, matched_terms, subject_terms
from brain.utils.topic_clean import world_subject

FOR = ("goal", "thread", "aspiration", "value", "drive", "opinion", "person",
       "opened", "little_known", "recurring", "curiosity", "stagnation")
# What makes a choice his rather than any curious process's (docs/NEXT_RUN_TESTS.md D3).
CARES = ("goal", "thread", "aspiration", "value", "drive", "opinion", "person")
AGAINST = ("already_answered", "recently_done", "past_failures", "ambiguous", "site_limited",
           "ask_instead", "strain")

_URGE = 0.38                     # substrate._URGE_THRESHOLD: below this a demand is not pressing
_USEFUL_RELIEF = 0.10            # an action expected to relieve a demand by this much counts in full
_OPENED = 0.6                    # an answer he confirmed explains itself with it: enough on its own
_MENTION_HALF_LIFE_S = 2 * 86400.0
_PRESENT_S = 15 * 60.0           # a person who wrote this recently can be asked
_CLAIM_FILES = 40
_WIKI = "https://en.wikipedia.org/"
_MAKE = "Make things — produce work that didn't exist before"
_CONTACT = "Be genuinely useful and connected to the people I talk to"
_SELF = "Understand my own mind and how I work"


@dataclass
class Reason:
    kind: str
    strength: float
    text: str
    demand: str = ""             # for kind "drive": which one


@dataclass
class LiveState:
    """What the reasons are read from, loaded once per choice."""
    goal: str = ""
    threads: List[str] = field(default_factory=list)
    values: List[Any] = field(default_factory=list)
    opinions: List[Dict[str, Any]] = field(default_factory=list)
    demands: Dict[str, float] = field(default_factory=dict)
    signals: Dict[str, float] = field(default_factory=dict)
    pressure: Dict[str, float] = field(default_factory=dict)
    backlog: List[str] = field(default_factory=list)
    chat: List[Tuple[float, str]] = field(default_factory=list)      # what people wrote
    curious: List[str] = field(default_factory=list)                 # words he asked about
    answered: List[Dict[str, Any]] = field(default_factory=list)
    opened: Dict[str, str] = field(default_factory=dict)             # topic -> the subject whose answer uses it
    claims: List[Dict[str, Any]] = field(default_factory=list)
    choices: List[Dict[str, Any]] = field(default_factory=list)
    person: str = "Ric"
    strain: float = 0.0
    now: float = 0.0


def _rows(path: Any) -> List[Dict[str, Any]]:
    data: Any = load_json(path, default_type=list)
    return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []


def _epoch(value: Any) -> float:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:  # intentional: an undated line counts as old
        return 0.0


def _claims() -> List[Dict[str, Any]]:
    from brain.paths import GOALS_DIR
    files = sorted((GOALS_DIR / "artifacts").glob("*/claims.json"),
                   key=lambda p: p.stat().st_mtime, reverse=True)[:_CLAIM_FILES]
    out = []
    for p in files:
        data = json.loads(p.read_text("utf-8", errors="replace"))
        if isinstance(data, dict) and data.get("relations"):
            out.append(data)
    return out


def _demands(context: Dict[str, Any]) -> Dict[str, float]:
    raw: Any = context.get("drive_state_raw")
    if not isinstance(raw, dict) or not raw:
        saved: Any = load_json(DATA_DIR / "motivation_state.json", default_type=dict)
        raw = saved.get("drives") if isinstance(saved, dict) else {}
    return {str(k): float(v) for k, v in (raw or {}).items()}


def _strain(context: Dict[str, Any]) -> float:
    from brain.cognition.intrinsic_goals import _LOAD_STRESS_STATES
    body: Any = context.get("body_sense") or load_json(BODY_SENSE_FILE, default_type=dict)
    states = set(body.get("body_states") or []) if isinstance(body, dict) else set()
    deficit = float((context.get("affect_state") or {}).get("resource_deficit") or 0.0)
    return min(1.0, max(deficit, 0.8 if states & _LOAD_STRESS_STATES else 0.0))


def _values(context: Dict[str, Any]) -> List[Any]:
    from brain.utils.self_model import get_self_model
    model: Any = context.get("self_model") or get_self_model()
    return list(model.get("core_values") or [])


def _pressure(context: Dict[str, Any]) -> Dict[str, float]:
    from brain.cognition.intrinsic_objectives import objective_pressure
    return objective_pressure(context)


def _backlog() -> List[str]:
    from brain.cognition.intrinsic_generators import _MAKING_BACKLOG_FILE
    return [str(r.get("topic") or "") for r in _rows(_MAKING_BACKLOG_FILE)]


def _curious() -> List[str]:
    from brain.cognition.term_learning import curious_terms
    return curious_terms()


def _answered() -> List[Dict[str, Any]]:
    """Only answers that really are about what was asked (answer_topics._confirmed)."""
    from brain.cognition.answer_topics import _confirmed, _stored
    return [r for r in _stored() if _confirmed(r)]


def _opened() -> Dict[str, str]:
    from brain.cognition.answer_topics import _followups, _key
    return {_key(t): asked_subject(str(row.get("question") or "")) for t, row in _followups()}


def read_state(context: Dict[str, Any], choices: List[Dict[str, Any]], answers: bool = True) -> LiveState:
    """Every source is optional: one that cannot be read gives no reasons. `answers=False`
    leaves out his stored answers, to judge what he would have picked without them."""
    def got(name: str, load: Any, empty: Any) -> Any:
        try:
            return load()
        except Exception as exc:
            record_failure(f"topic_reasons.read_state.{name}", exc)
            return empty

    goal: Any = bound_goal(context) or {}
    state = LiveState(now=time.time(), choices=choices)
    state.goal = str(goal.get("title") or goal.get("name") or "") if isinstance(goal, dict) else str(goal)
    core: Any = (context.get("affect_state") or {}).get("core_signals") or {}
    state.signals = {str(k): float(v) for k, v in core.items() if isinstance(v, (int, float))}
    state.threads = got("threads", lambda: [
        str(t.get("title") or "") for t in _rows(THREADS_FILE) if t.get("status") == "alive"], [])
    state.values = got("values", lambda: _values(context), [])
    state.opinions = got("opinions", lambda: _rows(OPINIONS_FILE), [])
    state.demands = got("demands", lambda: _demands(context), {})
    state.pressure = got("pressure", lambda: _pressure(context), {})
    state.backlog = got("backlog", _backlog, [])
    state.chat = got("chat", lambda: [
        (_epoch(r.get("timestamp") or r.get("ts")), str(r.get("content") or ""))
        for r in _rows(CHAT_LOG_FILE)[-200:] if r.get("role") == "user"], [])
    live = str(context.get("latest_user_input") or "").strip()
    if live and all(live != text for _, text in state.chat[-3:]):
        state.chat.append((state.now, live))
    state.curious = got("curious", _curious, [])
    if answers:
        state.answered = got("answered", _answered, [])
        state.opened = got("opened", _opened, {})
    state.claims = got("claims", _claims, [])
    state.person = str(context.get("current_person_display_name") or "") or "Ric"
    state.strain = got("strain", lambda: _strain(context), 0.0)
    return state


# ── Links between the topic and his state ─────────────────────────────────────

def _overlap(topic: str, text: str) -> float:
    """Share of the topic's words that `text` names."""
    terms = subject_terms(topic)
    return len(matched_terms(terms, text)) / len(terms) if terms else 0.0


def _asked_about(topic: str, question: str) -> bool:
    subject = asked_subject(question) or question
    return same_subject(topic, subject) or same_subject(subject, topic)


def _quoted(text: str) -> str:
    s = world_subject(text) or " ".join(text.split())
    return s if len(s) <= 60 else s[:60].rsplit(" ", 1)[0] + "…"


def _person_reason(topic: str, state: LiveState) -> Optional[Reason]:
    best = 0.0
    asked = False
    for ts, text in state.chat:
        if _overlap(topic, text) < 1.0:
            continue
        question = text.rstrip().endswith("?")
        s = (0.9 if question else 0.7) * 0.5 ** (max(0.0, state.now - ts) / _MENTION_HALF_LIFE_S)
        if s > best:
            best, asked = s, question
    if any(same_subject(topic, t, part=1.0) for t in state.curious):
        best = max(best, 0.7)
    if best < 0.05:
        return None
    return Reason("person", best, f"{state.person} {'asked about' if asked else 'mentioned'} it")


def _value_reason(topic: str, state: LiveState) -> Optional[Reason]:
    from brain.cognition.self_state.value_matching import (
        COUNTERPART_CLAUSE, TENSION_CLAUSE, match_value_to_drives)
    value = match_value_to_drives(state.values, subject_terms(topic))
    if not value:
        return None
    name = value.split(COUNTERPART_CLAUSE)[0].split(TENSION_CLAUSE)[0]
    return Reason("value", 0.5, f"it bears on something I value, {name}")


def _aspiration_reason(topic: str, state: LiveState, person: Optional[Reason]) -> Optional[Reason]:
    """An aspiration this topic in particular serves. "Understand the world" is served by
    every topic, so it is a reason for none."""
    from brain.cognition.intrinsic_objectives import content_aspiration
    serves = []
    if any(same_subject(topic, b) for b in state.backlog):
        serves.append(_MAKE)
    if person is not None:
        serves.append(_CONTACT)
    if content_aspiration({"title": topic}) == _SELF:
        serves.append(_SELF)
    best = max(serves, key=lambda a: state.pressure.get(a, 0.0), default="")
    strength = state.pressure.get(best, 0.0)
    if strength < 0.05:
        return None
    return Reason("aspiration", strength, f"it serves an aspiration short of progress, “{best.split(' — ')[0]}”")


def _drive_reason(topic: str, state: LiveState, known: float, action: str,
                  person: Optional[Reason], goal: Optional[Reason]) -> Optional[Reason]:
    """The pressing demand this topic fits best, scaled by how much `action` has
    actually relieved that demand (eval/demand_expectations.py)."""
    from brain.motivation.outcome_relief import expected_relief
    fit = {"novelty_exploration_drive": 1.0 - known,                    # something unfamiliar
           "world_mastery": max(0.0, 1.0 - abs(known - 0.4) / 0.4),     # known in part
           "connection": person.strength if person else 0.0,
           "competence": goal.strength if goal else 0.0}
    best: Optional[Reason] = None
    for demand, match in fit.items():
        level = state.demands.get(demand, 0.0)
        if level < _URGE:
            continue
        s = level * match * min(1.0, max(0.0, expected_relief(action, demand)) / _USEFUL_RELIEF)
        if s >= 0.05 and (best is None or s > best.strength):
            name = demand.replace("_exploration_drive", "").replace("_", " ")
            best = Reason("drive", s, f"it fits a demand that is high now, {name} ({level:.2f})", demand)
    return best


def _senses(topic: str) -> List[str]:
    """Distinct things the stored facts say the word is, unless a person settled it."""
    from brain.cognition.fact_trust import _head, is_user
    facts = [f for f in stored_facts(topic) if f["relation"] == "is_a"]
    if any(is_user(f["source"]) for f in facts):
        return []
    objects = {str(f["object"] or "").lower() for f in facts}
    parents = {str(p["object"] or "").lower() for o in objects for p in stored_facts(o)
               if p["relation"] == "is_a"}
    return sorted({_head(o) for o in objects - parents})


def how_much_is_known(topic: str, state: LiveState) -> Tuple[float, int]:
    """(0-1, notes): graph relations, a concept entry, answered questions, earlier claims."""
    from brain.cognition.concept_memory import lookup
    answers = sum(1 for r in state.answered if _asked_about(topic, str(r.get("question") or "")))
    claims = sum(1 for c in state.claims if _asked_about(topic, str(c.get("question") or "")))
    evidence = len(stored_facts(topic)) + (1 if lookup(topic) else 0) + 2 * answers + claims
    return 1.0 - math.exp(-evidence / 2.5), answers + claims


def _times_seen(topic: str, state: LiveState) -> int:
    from brain.cognition.knowledge_graph_core import _entity_id, _load_graph
    entity = _load_graph()["entities"].get(_entity_id(topic)) or {}
    return int(entity.get("mentions") or 0) + sum(
        1 for _, text in state.chat if _overlap(topic, text) >= 1.0)


def reasons_for(topic: str, state: LiveState, action: str) -> List[Reason]:
    out: List[Reason] = []
    known, _ = how_much_is_known(topic, state)
    goal_fit = _overlap(topic, state.goal) if state.goal else 0.0
    goal = Reason("goal", goal_fit, f"it ties to my goal “{_quoted(state.goal)}”") if goal_fit >= 0.5 else None
    if goal:
        out.append(goal)
    thread = max(state.threads, key=lambda t: _overlap(topic, t), default="")
    if thread and _overlap(topic, thread) >= 0.5:
        out.append(Reason("thread", 0.8 * _overlap(topic, thread), f"it runs through my open thread “{_quoted(thread)}”"))
    person = _person_reason(topic, state)
    opinion = max((o for o in state.opinions if same_subject(topic, str(o.get("topic") or ""))),
                  key=lambda o: float(o.get("confidence") or 0.0), default=None)
    if opinion is not None:
        out.append(Reason("opinion", float(opinion.get("confidence") or 0.0), "I hold a view on it"))
    for r in (person, _value_reason(topic, state), _aspiration_reason(topic, state, person),
              _drive_reason(topic, state, known, action, person, goal)):
        if r is not None:
            out.append(r)
    from brain.cognition.answer_topics import _key
    source = state.opened.get(_key(topic), "")
    if source:
        out.append(Reason("opened", _OPENED, f"my answer on {source} rests on it"))
    # Knowing little is true of most words, and curiosity is about none in particular:
    # together they reach the effort only when the exploration signal is high.
    if known < 0.9:
        out.append(Reason("little_known", 0.3 * (1.0 - known),
                          "I have almost nothing on it" if known < 0.35 else "my notes on it are thin"))
    seen = _times_seen(topic, state)
    if seen > 2 and known < 0.9:
        out.append(Reason("recurring", min(1.0, math.log(seen) / math.log(50)) * (1.0 - known),
                          f"it keeps coming up ({seen} times)"))
    curious = max(state.signals.get("exploration_drive", 0.0), state.signals.get("novelty_signal", 0.0))
    if curious >= 0.2:
        out.append(Reason("curiosity", 0.3 * curious * (1.0 - known), f"the exploration signal is at {curious:.2f}"))
    stagnant = state.signals.get("stagnation_signal", 0.0)
    if stagnant >= 0.2:
        out.append(Reason("stagnation", 0.5 * stagnant * (1.0 - known), "little new has come in lately"))
    return [r for r in out if r.strength >= 0.03]


def reasons_against(topic: str, state: LiveState, action: str) -> List[Reason]:
    from brain.cognition.intrinsic_helpers import topic_appetite
    from brain.cognition.term_learning import can_ask, knows
    from brain.utils.polite_http import wait_s
    out: List[Reason] = []
    known, notes = how_much_is_known(topic, state)
    if notes:
        out.append(Reason("already_answered", known, "I already have notes"))
    elif known >= 0.75:
        out.append(Reason("already_answered", known, "I already know it well"))
    quenched = 1.0 - topic_appetite(f"Understand {topic} more deeply")
    if quenched >= 0.1:
        out.append(Reason("recently_done", quenched, "I finished work on it recently"))
    failed = sum(1 for c in state.choices if c.get("answered") is False
                 and same_subject(topic, str(c.get("subject") or ""), part=1.0))
    if failed:
        out.append(Reason("past_failures", min(1.0, failed / 3), f"looking it up went nowhere {failed}×"))
    senses = _senses(topic)
    if len(senses) > 1:
        out.append(Reason("ambiguous", min(1.0, (len(senses) - 1) / 3),
                          f"the word has more than one sense in what I read ({', '.join(senses[:3])})"))
    wait = wait_s(_WIKI)
    if wait > 0:
        # A goal can wait for the site; a lookup now cannot.
        scale = 0.3 if action == "research_goal" else 1.0
        out.append(Reason("site_limited", scale * min(1.0, 0.3 + wait / 300), "the site is refusing requests"))
    last_heard = max((ts for ts, _ in state.chat), default=0.0)
    named = any(_overlap(topic, text) >= 1.0 for _, text in state.chat)
    if named and state.now - last_heard < _PRESENT_S and can_ask(topic) and not knows(topic):
        out.append(Reason("ask_instead", 1.0, f"asking {state.person} what it is would be quicker"))
    if state.strain >= 0.3:
        out.append(Reason("strain", state.strain * (1.0 if action == "research_goal" else 0.6),
                          "the machine is under strain"))
    return out
