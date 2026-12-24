"""What was learned from outcomes, as selector terms — each with its counterfactual.

A route is a small signed boost map (ScoreInputs.knowledge[route] = {action: term}).
After scoring, `counterfactuals` scores the same decision again without each route;
`record` writes what was really chosen next to what would have been, in the shared
record (brain/utils/knowledge_decisions.py), and `settle` adds the outcome once the
chosen function has run.
"""
from __future__ import annotations

import dataclasses
from statistics import mean
from typing import Any, Dict, List, Optional

from brain.control_signals.reward_signals.action_reward_ema import get_expected
from brain.utils.knowledge_decisions import record_decision, record_outcome
from brain.think.think_utils.selection.score_actions import ScoreInputs, score_candidates
from brain.utils.failure_counter import record_failure

_W_EXPECT = 0.6
_EXPECT_CAP = 0.10        # smaller than the goal and affect weights: a tilt, not a decider
_EXPECT_MIN = 0.01        # below this the term says nothing
_W_LABEL = 0.35           # what Ric said outweighs one usual term, not a goal and an affect together


def _expectation_terms(context: Dict[str, Any], actions: List[str]) -> Dict[str, float]:
    """Lift the actions whose observed relief for a pressing drive is above the average
    of those tried for it, and lower the ones below. Untried actions are untouched, and
    a drive with one tried action has nothing to compare."""
    drives = context.get("drive_state_raw") or {}
    if not drives:
        return {}
    from brain.eval.demand_expectations import learned_expectations
    pool = set(actions)
    raw: Dict[str, float] = {}
    for drive, by_action in learned_expectations().items():
        level = float(drives.get(drive) or 0.0)
        if level <= 0.0 or len(by_action) < 2:
            continue
        average = mean(by_action.values())
        for action, expected in by_action.items():
            if action in pool:
                raw[action] = raw.get(action, 0.0) + _W_EXPECT * level * (expected - average)
    return {a: max(-_EXPECT_CAP, min(_EXPECT_CAP, v)) for a, v in raw.items() if abs(v) >= _EXPECT_MIN}


def knowledge_terms(context: Dict[str, Any], actions: List[str]) -> Dict[str, Dict[str, float]]:
    """{route: {action: signed term}}; a route that says nothing now is absent."""
    out: Dict[str, Dict[str, float]] = {}
    try:
        out["selector_expectation"] = _expectation_terms(context, actions)
    except Exception as exc:
        record_failure("knowledge_terms.expectation", exc)
    try:
        from brain.cognition.answer_use import _label_terms
        labels, ids = _label_terms(context, actions)
        out["selector_label"] = {a: _W_LABEL * v for a, v in labels.items()}
        context["_labels_in_play"] = ids
    except Exception as exc:
        record_failure("knowledge_terms.label", exc)
    return {route: terms for route, terms in out.items() if terms}


def counterfactuals(actions: List[str], defs: Dict[str, str], si: ScoreInputs,
                    context: Dict[str, Any]) -> Dict[str, str]:
    """{route: the top pick of the same decision scored without that route}."""
    out: Dict[str, str] = {}
    for route in si.knowledge:
        rest = {r: t for r, t in si.knowledge.items() if r != route}
        without = score_candidates(actions, defs, dataclasses.replace(si, knowledge=rest), context)
        if without:
            out[route] = max(without, key=lambda t: t[1])[0]
    return out


def record(context: Dict[str, Any], si: ScoreInputs, top: str, chosen: str,
           without: Dict[str, str], answer_use: Optional[Dict[str, Any]] = None) -> None:
    """Write one row per route that had a say. A later stage of selection (exploration,
    reflex, rut breaker) may replace the scorer's pick; then no route changed what he
    did, and the row says so."""
    pending: List[Dict[str, Any]] = []
    sources = {r: "expectation" for r in si.knowledge}
    sources["selector_label"] = "label:" + ",".join(context.get("_labels_in_play") or [])
    said = {r: set(t) for r, t in si.knowledge.items()}
    tops = dict(without)
    if answer_use:
        tops["selector_answer"] = str(answer_use.get("pick_without") or "")
        said["selector_answer"] = set(answer_use.get("boost") or {})
        sources["selector_answer"] = f"answer:{answer_use.get('question', '')}"
    for route, other in tops.items():
        kept = chosen == top
        if not said[route] & {top, other}:
            continue                        # it spoke only about actions that were not in play
        did = record_decision(route, sources[route], chosen, other if kept else chosen)
        if did and kept and other != chosen:
            pending.append({"id": did, "fn": chosen, "other": other,
                            "other_expected": round(get_expected(context, other), 4)})
    context["_knowledge_pending"] = pending


def settle(context: Dict[str, Any]) -> None:
    """After the function ran: was its reward above what the other pick usually earns?
    Unknown when a later override ran something else."""
    pending = context.pop("_knowledge_pending", None) or []
    ran = context.get("_step_outcome")
    ran = ran if isinstance(ran, dict) and ran.get("cycle") == context.get("_cycle_index") else {}
    for p in pending:
        if ran.get("fn") != p["fn"]:
            record_outcome(p["id"], None, f"{ran.get('fn') or 'nothing'} ran instead")
            continue
        got = float(ran.get("reward") or 0.0)
        record_outcome(p["id"], got > p["other_expected"],
                       f"earned {got:.3f}; {p['other']} usually earns {p['other_expected']:.3f}")
