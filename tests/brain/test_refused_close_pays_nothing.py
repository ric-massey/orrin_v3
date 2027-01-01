# Run 14: 40 goal closes were refused after the completion signal had been released.
from brain.cognition.planning import goal_closure as gc
from brain.cognition.planning import goals as goals_mod
from brain.control_signals.reward_signals import reward_signals


def _close(monkeypatch, completes):
    paid = []
    monkeypatch.setattr(reward_signals, "release_reward_signal",
                        lambda ctx, **k: paid.append(k["signal_type"]))
    monkeypatch.setattr(goals_mod, "mark_goal_completed",
                        lambda g, **k: g.update(status="completed") if completes else None)
    from brain.cognition.planning import goal_arbiter
    monkeypatch.setattr(goal_arbiter, "apply", lambda *a, **k: None)
    goal = {"id": f"g_pay_{completes}", "title": "Understand tides", "status": "in_progress"}
    gc._finalize_goal_completion(goal, goal["title"], {"committed_goal": goal}, reason="plan complete")
    return paid


def test_a_refused_close_is_not_rewarded(monkeypatch):
    assert _close(monkeypatch, completes=False) == []


def test_a_real_close_is_rewarded_once(monkeypatch):
    assert _close(monkeypatch, completes=True) == ["completion_signal"]
