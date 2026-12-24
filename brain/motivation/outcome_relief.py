"""Relieve a drive when its outcome is observed, not because a function ran (BUGS #2).

`_FN_SATISFIES` (substrate.py) says which drives a function is FOR. This module says
when one of those is met, per drive:

  world_mastery, novelty   something new was found (reach info gain) or a grounded
                           prediction got better (the probe's learning gain)
  competence               a milestone, a credited product, a verified artifact, or
                           a learning gain
  autonomy                 the chosen act actually changed something
  connection               a person wrote. An outward act waits for that.
  signal_stability         the negative signals were lower a cycle later

What each function really delivered (level before minus after, 0 when nothing came of
it) goes to `demand_expectations.record_outcome`; the selector reads the result.
"""
from __future__ import annotations

import time
from typing import Any, Callable, Dict, List, Tuple

from brain.eval.demand_expectations import get_expectation, record_outcome

CONTACT_RELIEF = 0.35        # one message from a person
REPLY_WINDOW_S = 1800.0      # an outward act nobody answered by then brought no contact
_SETTLE_MIN = 0.02           # a smaller fall in the negative signals is drift
_SETTLE_FULL = 0.10
_NEGATIVE = ("impasse_signal", "threat_level", "risk_estimate", "conflict_signal", "reward_negative")

Relief = Tuple[float, float]             # (how far the level fell, that minus what was expected)
Apply = Callable[[str, float], float]   # (drive, amount) -> how far the level really fell


def _negative_load(context: Dict[str, Any]) -> float:
    state = context.get("affect_state") or {}
    core = state.get("core_signals") or state
    return sum(float(core.get(k) or 0.0) for k in _NEGATIVE) / len(_NEGATIVE)


def outcome_strengths(context: Dict[str, Any]) -> Dict[str, float]:
    """How much of each drive's outcome this cycle showed, 0..1. Read from what the
    loop measured (reach outcome, milestones, ledger flags), never from the reward."""
    info = float(getattr(context.get("_last_reach_outcome"), "info_gain", 0.0) or 0.0)
    fn_out = context.get("_fn_outcome") or {}
    learned = float(fn_out.get("learning_gain") or 0.0) > 0.0
    made = bool(int(context.get("_milestones_ticked_this_cycle", 0) or 0) > 0
                or context.get("_production_effect_this_cycle")
                or context.get("_verified_artifact_this_cycle"))
    acted = bool(made or fn_out.get("changed") or context.get("_produced_this_cycle"))
    found = 1.0 if learned else (min(1.0, max(0.25, info)) if info > 0.0 else 0.0)
    return {"world_mastery": found, "novelty_exploration_drive": found,
            "competence": float(made or learned), "autonomy": float(acted)}


def expected_relief(action: str, drive: str) -> float:
    """What `action` has been worth to `drive` so far."""
    return get_expectation(action, drive)


def note_no_relief(action: str, drive: str) -> float:
    """`action` was chosen for `drive` and did not move it. Returns the prediction error."""
    return record_outcome(action, drive, 0.0)


class OutcomeRelief:
    """Holds the acts whose outcome can only be seen later."""

    def __init__(self) -> None:
        self._awaiting_reply: Dict[str, Tuple[float, float]] = {}      # fn -> (when, base)
        self._awaiting_settling: List[Tuple[str, float, float]] = []   # (fn, base, load before)

    def settle(self, fn: str, needs: List[Tuple[str, float]], context: Dict[str, Any],
               apply: Apply, now: float | None = None) -> Dict[str, Relief]:
        now = time.time() if now is None else now
        load = _negative_load(context)
        for past_fn, base, before in self._awaiting_settling:
            fell = before - load
            relief = apply("signal_stability", base * min(1.0, fell / _SETTLE_FULL)) if fell >= _SETTLE_MIN else 0.0
            record_outcome(past_fn, "signal_stability", relief, prior=base)
        self._awaiting_settling = []

        if context.get("latest_user_input"):           # set only on the message's first sighting
            relief = apply("connection", CONTACT_RELIEF)
            for past_fn, (_when, base) in self._awaiting_reply.items():
                record_outcome(past_fn, "connection", relief, prior=base)
            self._awaiting_reply = {}
        for past_fn, (when, base) in list(self._awaiting_reply.items()):
            if now - when > REPLY_WINDOW_S:
                del self._awaiting_reply[past_fn]
                record_outcome(past_fn, "connection", 0.0, prior=base)

        if (context.get("_fn_outcome") or {}).get("throttled"):
            return {}                                  # it rested; nothing was tried
        settled: Dict[str, Relief] = {}
        strengths = outcome_strengths(context)
        for drive, base in needs:
            if drive == "connection":
                self._awaiting_reply.setdefault(fn, (now, base))
            elif drive == "signal_stability":
                self._awaiting_settling.append((fn, base, load))
            else:
                s = strengths.get(drive, 0.0)
                relief = apply(drive, base * s) if s > 0.0 else 0.0
                settled[drive] = (relief, record_outcome(fn, drive, relief, prior=base))
        return settled
