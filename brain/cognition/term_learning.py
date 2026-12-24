"""
cognition/term_learning.py — asking what an unfamiliar word means, and keeping the answer.

When a person mentions something that is in neither the knowledge graph nor concept
memory, the speech planner can ask "What's X?" instead of saying it has no view. The
next message is then read as a possible answer ("a movie about dreams") and stored
as a trusted fact with `source=user:<id>`. The word also becomes a research question.

`prepare_turn` runs once per message, before the reply is planned. It is safe to call
again for the same message: the fast reply and the main cycle both do.
"""
from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Optional

from brain.cognition.fact_trust import usable, user_source
from brain.cognition.language.casual import normalize_casual
from brain.cognition.language.parse import is_noun_phrase, noun_phrases, parse_facts
from brain.core.runtime_log import get_logger
from brain.paths import SPEECH_LOG_FILE, TERM_QUESTIONS_FILE
from brain.utils.failure_counter import record_failure
from brain.utils.json_utils import load_json, modify_json
from brain.utils.log import log_activity

_log = get_logger(__name__)

ASK_GAP_S = 300.0                  # between any two such questions
ASK_AGAIN_S = 7 * 86400.0          # before asking about the same word again
ANSWER_WINDOW_S = 30 * 60.0        # a later message is no longer an answer
QUEUE_S = 86400.0                  # a question saved for the next message lapses after this
ANSWER_TURNS = 2                   # messages to wait through ("one sec")
CONTEXT_WINDOW_S = 15 * 60.0       # how long "it" can point at the previous message
_MAX_ASKED = 200
_MAX_CURIOUS = 40

# Words nobody needs explained; asking about them is noise.
_EVERYDAY = frozenset(
    "day today tomorrow yesterday night morning evening week month year time minute hour "
    "man woman guy guys dude bro buddy friend friends human humans person people everyone kid "
    "kids mom dad family brother sister home house room work job school money food water "
    "car door phone computer screen name word words question answer idea thought thoughts "
    "stuff thing things way lot bit kind sort part side end start problem reason point "
    "help thanks luck fun chat message reply text conversation talk vocals voice view "
    "preference opinion feeling feelings mood mind life world movie show book song music "
    "game dog cat baby weather place city country hand head eye eyes face hello morning".split())
# Asking for a definition: "What's a quark?" back would only echo the question.
_WANTS_DEFINITION_RE = re.compile(
    r"^\s*(?:(?:what|who)(?:'s|s|\s+is|\s+are|\s+was|\s+were|\s+does)\b|tell me|explain|define|describe|"
    r"do you know (?:what|who|about)|have you heard of)", re.IGNORECASE)
_GREETING_RE = re.compile(r"^\s*(?:hey|hi|hello|yo|sup|howdy|hiya)\b", re.IGNORECASE)
_NOT_AN_ANSWER_RE = re.compile(
    r"^\s*(?:i don't know|not sure|never ?mind|forget it|nothing|yes|yeah|yep|no|nope|nah|ok|okay|"
    r"sure|cool|nice|thanks|lol|why|what|who|how|when|where|really|good|great|bad)(?!\s+(?:you|they|people|the|an?|something|someone)\b)\b", re.IGNORECASE)


# ── What he knows ─────────────────────────────────────────────────────────────

def knows(term: str) -> bool:
    """Is there anything usable stored about `term`, beyond having seen the word?"""
    from brain.cognition.concept_memory import lookup
    from brain.cognition.knowledge_graph_core import _entity_id, _load_graph
    if lookup(term):
        return True
    graph = _load_graph()
    eid = _entity_id(term)
    ent = graph["entities"].get(eid)
    if not usable(ent):
        return False
    if ent.get("source") == "bootstrap" or any(
            k in (ent.get("properties") or {}) for k in ("is_a", "means")):
        return True
    return any(usable(r) and eid in (r.get("source_id"), r.get("target_id"))
               for r in graph["relations"])


def _unknown_term(text: str, context: Dict[str, Any]) -> str:
    if _GREETING_RE.match(text) or _WANTS_DEFINITION_RE.match(text):
        return ""
    for term in noun_phrases(text, source=user_source(context), names_only=True):
        words = term.lower().split()
        if len(term) < 3 or len(words) > 4 or all(w in _EVERYDAY for w in words):
            continue
        if words[-1] in _EVERYDAY and len(words) > 1:
            continue
        if term.lower() in ("orrin", "ric") or knows(term):
            continue
        return term
    return ""


def _known_definition(text: str, source: str) -> str:
    """What he has stored about X, when the message is "what is X?"."""
    from brain.cognition.concept_memory import lookup
    if not _WANTS_DEFINITION_RE.match(text):
        return ""
    for term in noun_phrases(text, source=source):
        hit = lookup(term)
        if hit and hit.get("definition"):
            return str(hit["definition"])
    return ""


def _quote_from_last_reply(term: str) -> str:
    """The few words around `term` in his previous reply, when it was his word."""
    log: Any = load_json(SPEECH_LOG_FILE, default_type=list)
    last = next((e for e in reversed(log if isinstance(log, list) else [])
                 if isinstance(e, dict) and e.get("reply") and not e.get("is_seed")), None)
    if last is None:
        return ""
    reply = " ".join(str(last["reply"]).split())
    m = re.search(rf"(?:\S+\s+){{0,3}}\S*\b{re.escape(term)}\b\S*(?:\s+\S+){{0,2}}", reply, re.IGNORECASE)
    return m.group(0).strip(" .,;:—-\"'") if m else ""


# ── Reading the answer ────────────────────────────────────────────────────────

def _as_answer(term: str, text: str, source: str) -> str:
    """`text` rewritten as a statement about `term`, or "" when it is not one."""
    if any(f.subject.lower() == term.lower() for f in parse_facts(text, source, antecedent=term)):
        return text
    first = re.split(r"(?<=[.!?])\s+", normalize_casual(text))[0].strip()
    if not first or first.endswith("?") or len(first.split()) > 15 or _NOT_AN_ANSWER_RE.match(first):
        return ""
    fragment = first.rstrip(" .!")
    fragment = fragment[:1].lower() + fragment[1:]
    if not (is_noun_phrase(fragment) or re.match(r"(?:when|where|how)\b", fragment)):
        return ""               # a sentence of its own ("my sister made a quiche")
    article = "" if re.match(r"(?:an?|the|part of|when|where|how)\b", fragment, re.IGNORECASE) else "a "
    statement = f"{term} is {article}{fragment}."
    facts = parse_facts(statement, source)
    return statement if any(f.subject.lower() == term.lower() for f in facts) else ""


def _store(text: str, source: str, antecedent: str, context: Dict[str, Any]) -> None:
    from brain.cognition.concept_memory import learn_from_text
    from brain.cognition.knowledge_graph import observe
    from brain.cognition.world_model import learn_statement
    for label, save in (
        ("graph", lambda: observe(text, source, context, antecedent=antecedent)),
        ("concepts", lambda: learn_from_text(text, source, antecedent=antecedent)),
        ("world_model", lambda: learn_statement(text, source, antecedent)),
    ):
        try:
            save()
        except Exception as exc:  # one store failing must not lose the others
            record_failure(f"term_learning.store.{label}", exc)


def _tell(term: str, meaning: str = "", said: str = "") -> None:
    """Put the question, or the answer it got, in the diary he speaks and practises from;
    an answer also goes in the symbolic dictionary."""
    try:
        from brain.cognition.language.diary import note_event
        if not meaning:
            note_event("asked", topic=term)
            return
        note_event("taught", topic=term, answer=meaning)
        from brain.symbolic.symbolic_dictionary import add_word
        add_word(term, meaning, examples=[said[:200]], source="user_taught")
    except Exception as exc:  # the fact itself is already stored
        record_failure("term_learning.tell", exc)


# ── One message ───────────────────────────────────────────────────────────────

def prepare_turn(text: str, context: Dict[str, Any]) -> Dict[str, Any]:
    """Learn from one message and decide whether to ask about a word in it.

    Returns {"confirm": what was just explained, "ask": unknown word, "quote": his own
    earlier words containing it, "known": the stored answer to "what is X?"}, any of
    which may be empty.
    """
    text = str(text or "").strip()
    cycle = context.get("cycle_count")
    count = cycle.get("count") if isinstance(cycle, dict) else cycle
    stamp = (text, str(context.get("person_id") or ""), str(count or 0))
    done = context.get("_term_turn")
    if isinstance(done, dict) and done.get("stamp") == stamp:
        return done
    turn: Dict[str, Any] = {"stamp": stamp, "confirm": "", "ask": "", "quote": "", "known": ""}
    context["_term_turn"] = turn
    if not any(c.isalnum() for c in text):
        return turn
    try:
        _run_turn(text, context, turn)
    except Exception as exc:  # the reply still goes out without this
        record_failure("term_learning.prepare_turn", exc)
    return turn


def _run_turn(text: str, context: Dict[str, Any], turn: Dict[str, Any]) -> None:
    now = time.time()
    source = user_source(context)
    unknown = _unknown_term(text, context)      # before learning adds the word itself
    with modify_json(TERM_QUESTIONS_FILE, default_type=dict) as state:
        pending = state.get("pending") or {}
        if pending and (pending.get("source") != source
                        or now - float(pending.get("ts") or 0) > ANSWER_WINDOW_S):
            pending = {}
        last = state.get("last_named") or {}
        antecedent = str(last.get("term") or "") if (
            last.get("source") == source and now - float(last.get("ts") or 0) < CONTEXT_WINDOW_S) else ""
        statement = text
        if pending:
            term = str(pending["term"])
            antecedent = term
            answer = _as_answer(term, text, source)
            if answer:
                statement = answer
                facts = [f for f in parse_facts(answer, source, antecedent=term)
                         if f.subject.lower() == term.lower()]
                verb = "means" if facts[0].relation == "means" else "is"
                meaning = str(facts[0].gloss or facts[0].object)
                turn["confirm"] = f"{term} {verb} {meaning}"
                _tell(term, meaning, text)
                for row in state.get("asked") or []:
                    if row.get("term", "").lower() == term.lower():
                        row["answered"] = now
                pending = {}
                log_activity(f"[term_learning] answer stored: {turn['confirm'][:120]} ({source})")
            else:
                pending["turns"] = int(pending.get("turns") or 0) + 1
                if pending["turns"] >= ANSWER_TURNS:
                    pending = {}
        state["pending"] = pending
        queued = _queued(state, now)
        named = noun_phrases(text, source=source)
        if named:
            facts_here = parse_facts(text, source, antecedent=antecedent)
            topic = facts_here[-1].subject if facts_here else named[-1]
            state["last_named"] = {"term": topic, "source": source, "ts": now}
    _store(statement, source, antecedent, context)
    turn["known"] = _known_definition(text, source)
    if not unknown and queued and "?" not in text and not _GREETING_RE.match(text):
        unknown = queued
    if unknown and not turn["confirm"] and not knows(unknown):
        turn["ask"] = unknown
        turn["quote"] = _quote_from_last_reply(unknown)


def _queued(state: Dict[str, Any], now: float) -> str:
    row = state.get("queued") or {}
    return str(row.get("term") or "") if now - float(row.get("ts") or 0) < QUEUE_S else ""


def can_ask(term: str) -> bool:
    """Has this word not been asked about lately? (When to ask is may_ask's business.)"""
    state: Any = load_json(TERM_QUESTIONS_FILE, default_type=dict)
    rows = (state.get("asked") or []) if isinstance(state, dict) else []
    return not any(r.get("term", "").lower() == term.lower()
                   and time.time() - float(r.get("ts") or 0) < ASK_AGAIN_S for r in rows)


def queue_ask(term: str) -> None:
    """Ask about `term` at the next message that leaves room for it, instead of
    looking it up (cognition/topic_worth.py)."""
    with modify_json(TERM_QUESTIONS_FILE, default_type=dict) as state:
        state["queued"] = {"term": term, "ts": time.time()}


def may_ask(term: str) -> bool:
    """The rate limit: one question at a time, spaced out, never the same word twice."""
    state: Any = load_json(TERM_QUESTIONS_FILE, default_type=dict)
    if not isinstance(state, dict):
        return True
    now = time.time()
    for row in state.get("asked") or []:
        age = now - float(row.get("ts") or 0)
        if age < ASK_GAP_S or (age < ASK_AGAIN_S and row.get("term", "").lower() == term.lower()):
            return False
    return True


def note_asked(term: str, context: Dict[str, Any]) -> None:
    """The question went out: wait for the answer, and stay curious about the word."""
    now = time.time()
    with modify_json(TERM_QUESTIONS_FILE, default_type=dict) as state:
        state["pending"] = {"term": term, "source": user_source(context), "ts": now, "turns": 0}
        state["asked"] = ([*(state.get("asked") or []), {"term": term, "ts": now}])[-_MAX_ASKED:]
        if (state.get("queued") or {}).get("term", "").lower() == term.lower():
            state["queued"] = {}
    note_curious(term)
    _tell(term)
    log_activity(f"[term_learning] asked about '{term}'")


def note_curious(term: str) -> None:
    with modify_json(TERM_QUESTIONS_FILE, default_type=dict) as state:
        rest = [r for r in state.get("curious") or [] if r.get("term", "").lower() != term.lower()]
        state["curious"] = ([*rest, {"term": term, "ts": time.time()}])[-_MAX_CURIOUS:]


def curious_terms() -> List[str]:
    """Words he met in conversation and did not know, newest first."""
    state: Any = load_json(TERM_QUESTIONS_FILE, default_type=dict)
    rows = state.get("curious") if isinstance(state, dict) else None
    return [str(r["term"]) for r in reversed(rows or []) if isinstance(r, dict) and r.get("term")]


def ask_line(term: str, quote: Optional[str]) -> str:
    if quote:
        return f'That was my line, "{quote}", but I can\'t say what it means. What\'s {term}?'
    return f"That one's new to me. What's {term}?"
