"""Single source of truth for whether a cycle produced goal-relevant action."""
from __future__ import annotations
from brain.cognition.global_workspace import bound_goal

from typing import Any, Dict


def mark_consequential_cognition(
    context: Dict[str, Any],
    *,
    env_r: float | None,
    ticked_n: int,
    is_failure: bool,
    info_gain: float | None = None,
) -> bool:
    """Credit cognition only when it changed the environment or produced healthy learning."""
    from brain.cognition.reward_rate import is_stagnating

    external = (not is_failure) and (
        int(ticked_n or 0) > 0
        or (env_r is not None and float(env_r) > 0.5)
    )
    internal = (
        (not is_failure)
        and info_gain is not None
        and float(info_gain) > 0.0
    )
    produced = external or (internal and not is_stagnating(context))
    context["_produced_this_cycle"] = bool(produced)
    if produced and bound_goal(context):
        context["_consequential_cognition_this_cycle"] = True
        context["__acted_this_tick__"] = True
        # P1 reward split: tag the credit KIND so finalize can pay production more
        # than intake. A cycle only counts as production when a durable external
        # effect was actually recorded (effect_ledger returned a non-dedupe row);
        # consequential cognition (info-gain, milestone tick, env touch) is intake.
        # We do NOT stop crediting info-gain as progress — the phantom-action-debt
        # fix stays intact; we only stop paying it the *production* rate.
        if context.get("_production_effect_this_cycle"):
            context["_action_kind"] = "production"
        else:
            context["_action_kind"] = "intake"
    return bool(produced)


def is_noop_result(result: Any) -> bool:
    """B7 (Run 13): an explicit {"changed": False} result did nothing — no reward,
    not consequential, and its streak ends the avoidance breaker's goal-service
    exemption. A throttle ({"throttled": True}) is the action resting, not a no-op
    (smoke life 2026-10-08: scoring throttles as no-ops starved research_topic)."""
    return (isinstance(result, dict) and result.get("changed") is False
            and not result.get("throttled") and not result.get("declined"))


def is_declined(result: Any) -> bool:
    """The function weighed its options and none was worth doing. Not a failure and not
    an action: no learner is told anything about it."""
    return isinstance(result, dict) and result.get("declined") is True


def note_if_declined(context: Dict[str, Any], fn_name: str, result: Any) -> bool:
    """Mark the cycle as one in which nothing ran, when `result` is a decline."""
    if not is_declined(result):
        return False
    from brain.utils.log import log_private
    context["_declined_this_cycle"] = True
    context["_reward_rate_updated_this_cycle"] = True
    log_private(f"decision: {fn_name} — declined: {str(result.get('reason'))[:200]}")
    return True


def _note_fn_result(context: Dict[str, Any], result: Any) -> bool:
    """Keep what the function reported about its own effect (the drives' outcome
    check reads it), and say whether it was a no-op."""
    if isinstance(result, dict):
        context["_fn_outcome"] = {k: result.get(k) for k in ("changed", "throttled", "learning_gain")}
    return is_noop_result(result)


def cycle_produced_goal_action(context: Dict[str, Any]) -> bool:
    """Return the authoritative goal-action result for the current cycle."""
    if not bound_goal(context):
        return False
    if context.get("__acted_this_tick__"):
        return True
    if int(context.get("_milestones_ticked_this_cycle", 0) or 0) > 0:
        return True
    return bool(context.get("_consequential_cognition_this_cycle"))


def reset_cycle_action_flags(context: Dict[str, Any]) -> None:
    """Clear transient accounting state at the start of a cycle."""
    context["_milestones_ticked_this_cycle"] = 0
    context.pop("_consequential_cognition_this_cycle", None)
    context.pop("_last_reach_outcome", None)
    context.pop("_reward_rate_updated_this_cycle", None)
    # P1 reward-split per-cycle flags (set by the effect ledger wire-ins and read
    # by finalize's three-tier reward); must not leak across cycles.
    context.pop("_production_effect_this_cycle", None)
    context.pop("_effect_rows_this_cycle", None)
    context.pop("_action_kind", None)
    context.pop("_verified_artifact_this_cycle", None)
    context.pop("_produced_this_cycle", None)
    context.pop("_fn_outcome", None)


def _record_step_outcome(context: Dict[str, Any], fn_name: str, reward: Any) -> None:
    """F2 (learning investigation, 2026-10-17): stamp what was EXECUTED this cycle
    with the reward it earned, so learners never pair one function's outcome with
    another function's name.

    think()'s finalizer runs before the loop dispatches the function it picked, so
    the outcome it consumes is the previous cycle's. It used to file that reward
    under the NEW pick (cognition history, replay, the deliberation discount) and
    under `last_function_chosen`, which is the selector's pick even when a
    setpoint override ran something else. This record names the function that
    actually ran and whether it advanced the goal.
    """
    try:
        r = float(reward)
    except (TypeError, ValueError):
        return
    if not fn_name:
        return
    context["_step_outcome"] = {
        "fn": str(fn_name),
        "reward": r,
        "produced": cycle_produced_goal_action(context),
        "cycle": context.get("_cycle_index"),
    }


def _take_step_outcome(context: Dict[str, Any]) -> Dict[str, Any] | None:
    """Pop the last executed step's outcome (see _record_step_outcome)."""
    out = context.pop("_step_outcome", None)
    return out if isinstance(out, dict) and out.get("fn") else None
