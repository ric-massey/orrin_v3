"""A stored answer reaches the reply when Ric asks about its subject (BUGS #8, step 3).

The answer goes in as the top memory, so the planner answers from it instead of
"Don't have a strong view on X". The plan the same turn would have had without it is the
counterfactual. A reply counts as changed only if the answer is really in it.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from brain.utils.failure_counter import record_failure
from brain.utils.subject_terms import SCAFFOLD_STOP, asked_subject, matched_terms, tokens

# Words of asking. A question left with other content after its subject is about more
# than the subject ("the logic behind this change"), and a definition would miss it.
_ASKING = SCAFFOLD_STOP | frozenset("""orrin anything something much really tell think thought view opinion heard mean means meaning define
definition describe description idea talk discuss please maybe give today currently work works far else
interesting interested curious hey hello hi let me us ask want like read reading studied studying""".split())


def find_answer(user_input: str, comprehension: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The stored row whose subject this question is about, or None."""
    text = str(user_input or "")
    if comprehension.get("intent") not in ("question", "opinion_request") and "?" not in text \
            and not text.lower().lstrip().startswith(("tell me", "what", "explain", "describe", "do you", "have you")):
        return None
    from brain.cognition.answer_topics import _key, _reads_as, _stored
    from brain.utils.topic_clean import is_junk_topic
    said = " ".join(tokens(text))
    best: Optional[Dict[str, Any]] = None
    best_rank = (0, 0, 0.0)
    for row in _stored():
        subject = asked_subject(str(row.get("question") or ""))
        words = _key(subject).split()
        how = _reads_as(subject, str(row.get("answer") or "")) if words and not is_junk_topic(subject) else ""
        if not how or len(matched_terms(words, said)) < len(words):
            continue
        extra = [w for w in tokens(text) if len(w) > 2 and w not in _ASKING and not matched_terms([w], " ".join(words))
                 and not matched_terms(words, w)]
        if extra:
            continue
        rank = (len(words), int(how == "defines"), float(row.get("ts") or 0.0))
        if rank > best_rank:
            best, best_rank = row, rank
    return best


def as_memory(row: Dict[str, Any]) -> Dict[str, Any]:
    from brain.cognition.answer_topics import _plain
    text = _plain(str(row.get("answer") or "")).rstrip(" .")
    text = text[:1].upper() + text[1:] + "."
    return {"content": text, "type": "stored_answer", "importance": 4, "_relevance": 0.95, "_excerpt": text[:200]}


def _said(plan: Dict[str, Any]) -> str:
    return f"{plan.get('response_type')}: {plan.get('primary') or ''}"


def record_reply(row: Dict[str, Any], reply: str, comprehension: Dict[str, Any], without: List[Dict],
                 inner: str, affect_state: Dict[str, Any], context: Dict[str, Any], register: str) -> None:
    """Record the plan he spoke from next to the plan without the answer."""
    try:
        from brain.cognition.global_workspace import bound_goal
        from brain.utils.knowledge_decisions import record_decision
        from brain.think import speech_planner as sp
        used_templates = dict(sp._template_last_used)
        try:
            plain = sp.plan_response(comprehension, without, inner, affect_state, bound_goal(context) or {},
                                     theory_of_mind=context.get("theory_of_mind") or None, register=register)
        finally:                          # a plan nobody hears must not use up a template
            sp._template_last_used.clear()
            sp._template_last_used.update(used_templates)
        plan = context.get("_last_speech_plan") or {}
        answer = [w for w in tokens(as_memory(row)["_excerpt"]) if len(w) > 3]
        in_reply = len(matched_terms(answer, reply)) >= 0.6 * len(answer)
        did = record_decision("speech", f"answer:{row.get('question')}",
                              _said(plan) if in_reply else _said(plain), _said(plain), f"reply: {reply}")
        if in_reply and did and _said(plan) != _said(plain):
            context["_answer_reply"] = {"id": did, "other_type": str(plain.get("response_type"))}
    except Exception as exc:
        record_failure("answer_reply.record", exc)


def settle_reply(context: Dict[str, Any], quality: Optional[float]) -> None:
    """Ric's next message scored the reply. Better means above what he has scored
    replies of the other kind; with fewer than three of those it is not comparable."""
    pending = context.pop("_answer_reply", None)
    if not pending or quality is None:
        return
    from brain.utils.knowledge_decisions import record_outcome
    from brain.paths import SPEECH_LOG_FILE
    from brain.utils.json_utils import load_json
    log = load_json(SPEECH_LOG_FILE, default_type=list) or []
    past = [float(e["quality_score"]) for e in log if isinstance(e, dict)
            and e.get("response_type") == pending["other_type"] and e.get("quality_score") is not None]
    usual = sum(past) / len(past) if len(past) >= 3 else None
    record_outcome(pending["id"], None if usual is None else quality > usual,
                   f"scored {quality:.2f}; {pending['other_type']} replies "
                   + (f"average {usual:.2f}" if usual is not None else "have too few scores"))
