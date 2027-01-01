"""Drives fall on outcomes, not on activity (BUGS #2), and what each action really
relieved is learned and reaches the selector with a counterfactual (BUGS #8 step 2)."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from brain.eval import demand_expectations as de
from brain.utils import knowledge_decisions as kd
from brain.motivation import substrate as sub
from brain.think.think_utils.selection import knowledge_terms as kt


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(de, "_EXPECTATIONS_FILE", tmp_path / "drive_expectations.json")
    monkeypatch.setattr(de, "_cache", None)
    monkeypatch.setattr(kd, "KNOWLEDGE_DECISIONS_FILE", tmp_path / "knowledge_decisions.jsonl")
    yield
    de._cache = None


@pytest.fixture
def eng():
    e = sub._MotivationEngine()          # not started: no background dynamics
    for d in e._drives:
        e._drives[d] = 0.6
    return e


def _ctx(neg=0.0, **kw):
    return {"affect_state": {"core_signals": {"impasse_signal": neg, "threat_level": neg, "risk_estimate": neg,
                                              "conflict_signal": neg, "reward_negative": neg}}, **kw}


def _rows():
    return json.loads(de._EXPECTATIONS_FILE.read_text()) if de._EXPECTATIONS_FILE.exists() else {}


def test_running_without_an_outcome_leaves_the_drive_up(eng):
    eng.outcome_satisfy("research_topic", _ctx())
    assert eng._drives["world_mastery"] == 0.6 and eng._drives["competence"] == 0.6
    assert _rows()["research_topic:world_mastery"] < 0.25        # and that is what is learned


def test_the_outcome_relieves_and_the_measured_drop_is_recorded(eng, monkeypatch):
    seen = []
    monkeypatch.setattr("brain.motivation.outcome_relief.record_outcome",
                        lambda fn, drive, relief, prior: seen.append((fn, drive, round(relief, 4))))
    eng.outcome_satisfy("research_topic", _ctx(_last_reach_outcome=SimpleNamespace(info_gain=1.0)))
    assert eng._drives["world_mastery"] == pytest.approx(0.35)
    assert ("research_topic", "world_mastery", 0.25) in seen
    assert ("research_topic", "competence", 0.0) in seen         # finding is not making


def test_a_note_relieves_connection_only_when_someone_writes(eng):
    eng.outcome_satisfy("leave_note", _ctx())
    for _ in range(5):
        eng.outcome_satisfy("look_around", _ctx())
    assert eng._drives["connection"] == 0.6
    assert "leave_note:connection" not in _rows()                 # not known yet
    eng.outcome_satisfy("look_around", _ctx(latest_user_input="hello"))
    assert eng._drives["connection"] == pytest.approx(0.25)
    assert _rows()["leave_note:connection"] > 0.10


def test_an_unanswered_note_is_learned_as_no_contact(eng):
    eng.outcome_satisfy("leave_note", _ctx())
    fn, (when, base) = next(iter(eng._outcomes._awaiting_reply.items()))
    eng._outcomes._awaiting_reply[fn] = (when - 7200, base)
    eng.outcome_satisfy("look_around", _ctx())
    assert eng._drives["connection"] == 0.6 and _rows()["leave_note:connection"] < 0.10


def test_stability_is_relieved_only_if_the_signals_settled(eng):
    eng.outcome_satisfy("narrative_update", _ctx(neg=0.5))
    eng.outcome_satisfy("look_around", _ctx(neg=0.5))
    assert eng._drives["signal_stability"] == 0.6
    eng.outcome_satisfy("narrative_update", _ctx(neg=0.5))
    eng.outcome_satisfy("look_around", _ctx(neg=0.3))
    assert eng._drives["signal_stability"] == pytest.approx(0.4)


def test_a_resting_function_learns_nothing(eng):
    eng.outcome_satisfy("research_topic", _ctx(_fn_outcome={"throttled": True, "changed": False}))
    assert _rows() == {}


def test_the_error_signal_fades_once_no_relief_is_expected(monkeypatch):
    bumps = []
    monkeypatch.setattr(de, "_bump_signal_file", lambda name, amt: bumps.append(name))
    for _ in range(60):
        de.record_outcome("leave_note", "connection", 0.0, prior=0.10)
        de.record_outcome("speak", "connection", 0.0, prior=0.35)
    n = len(bumps)
    for _ in range(20):
        de.record_outcome("speak", "connection", 0.0, prior=0.35)
    assert n > 0 and len(bumps) == n


def test_the_live_cycle_reaches_record_outcome(monkeypatch):
    """The seam finalize_cycle calls."""
    e = sub._MotivationEngine()
    monkeypatch.setattr(sub, "_engine", e)
    sub.evaluate_cycle_satisfaction("research_topic", _ctx())
    assert "research_topic:world_mastery" in _rows()


# ── the selector term ────────────────────────────────────────────────────────

def _learn():
    for _ in range(20):
        de.record_outcome("look_outward", "world_mastery", 0.30, prior=0.30)
        de.record_outcome("generate_concepts_from_memories", "world_mastery", 0.0, prior=0.20)


def test_expectation_terms_are_signed_bounded_and_need_a_pressing_drive():
    _learn()
    pool = ["look_outward", "generate_concepts_from_memories", "narrative_update"]
    t = kt._expectation_terms({"drive_state_raw": {"world_mastery": 0.9}}, pool)
    assert t["look_outward"] > 0 > t["generate_concepts_from_memories"] and "narrative_update" not in t
    assert all(abs(v) <= kt._EXPECT_CAP for v in t.values())
    assert kt._expectation_terms({"drive_state_raw": {"world_mastery": 0.0}}, pool) == {}


def test_selector_records_the_counterfactual_and_its_outcome(restore_session_data, monkeypatch):
    import brain.think.think_utils.select_function as sf
    actions, defs = ["look_outward", "narrative_update"], {"look_outward": "x", "narrative_update": "y"}
    monkeypatch.setattr(sf, "_load_action_defs", lambda: (list(actions), dict(defs)))
    monkeypatch.setattr(sf, "_ensure_min_candidates", lambda a: a)
    monkeypatch.setattr(sf, "apply_exploration_and_reflex", lambda chosen, *a: chosen)
    monkeypatch.setattr(sf, "apply_antirepeat_and_metarut", lambda chosen, *a: (chosen, False, False))
    ctx = {"_cycle_index": 4}
    base = sf.select_function(dict(ctx))
    other = next(a for a in actions if a != base)
    assert kd.read_decisions() == []                              # nothing learned, nothing recorded
    monkeypatch.setattr(kt, "_expectation_terms", lambda c, a: {other: 5.0})
    assert sf.select_function(ctx) == other
    row = kd.read_decisions()[-1]
    assert (row["route"], row["pick_with"], row["pick_without"], row["changed"]) == \
        ("selector_expectation", other, base, True)
    ctx["_step_outcome"] = {"fn": other, "reward": 0.9, "cycle": 4}
    kt.settle(ctx)
    assert kd.read_decisions()[-1]["outcome"]["better"] is True


def test_outcome_is_unknown_when_something_else_ran():
    did = kd.record_decision("selector_expectation", "expectation", "a", "b")
    ctx = {"_cycle_index": 1, "_knowledge_pending": [{"id": did, "fn": "a", "other": "b", "other_expected": 0.5}],
           "_step_outcome": {"fn": "c", "reward": 1.0, "cycle": 1}}
    kt.settle(ctx)
    row = kd.read_decisions()[-1]
    assert row["outcome"]["better"] is None and kd.route_counts([row])["selector_expectation"]["changed_better"] == 0
