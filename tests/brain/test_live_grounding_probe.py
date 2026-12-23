# The grounding loop scored 100% on unseen commands in its own experiment and nothing in
# a running life called it. probe_code_world is that call.
import json
import shutil
from pathlib import Path

import pytest

import brain
from brain.agency import effect_ledger
from brain.cognition.grounding import live_probe as lp


@pytest.fixture
def probe(tmp_path, monkeypatch):
    rows = []
    monkeypatch.setattr(lp, "GROUNDED_CONCEPT_FILE", tmp_path / "grounded_concept.json")
    monkeypatch.setattr(lp, "MIN_GAP_S", 0.0)
    monkeypatch.setattr(lp, "_last_probe", 0.0)
    monkeypatch.setattr(effect_ledger, "record_effect", lambda kind, text, **k: rows.append((kind, text, k)))

    def run():
        return lp.probe_code_world({})

    run.rows = rows
    run.state = lambda: json.loads((tmp_path / "grounded_concept.json").read_text())
    return run


def test_it_beats_chance_on_commands_it_has_never_run(probe, monkeypatch):
    rng = lp.random.Random(11)
    monkeypatch.setattr(lp.random, "Random", lambda: rng)
    for _ in range(20):
        out = probe()
    state = probe.state()
    assert state["commands_run"] == 120
    assert len(set(state["seen"])) == 120                 # every one was new
    assert out["accuracy"] - out["chance"] >= lp.TRANSFER_MARGIN
    assert state["signature"]["references_unbound_name"]["weight"] < 0
    assert [h["commands_run"] for h in state["history"]] == list(range(6, 121, 6))


def test_the_concept_is_kept_between_runs(probe):
    probe()
    first = probe.state()["concept"]
    probe()
    assert probe.state()["concept"]["episodes"] > first["episodes"] > 0


def test_outcomes_go_on_the_ledger_as_facts_about_the_world(probe):
    probe()
    kind, text, kwargs = probe.rows[0]
    assert kind == "tool_run_effect" and kwargs["metadata"]["domain"] == "world"
    assert "exit code" in text
    assert "goal_id" not in kwargs


def test_a_command_he_can_already_call_earns_almost_nothing(probe, monkeypatch):
    monkeypatch.setattr(lp, "_command", lambda rng: f"print({rng.randint(1, 10**6)} + 1)")
    for _ in range(8):
        probe()
    pay = [k["novelty"] for _, _, k in probe.rows]
    assert pay[0] > 0.2 and pay[-1] < 0.05


def test_a_sandbox_that_will_not_start_teaches_nothing(probe, monkeypatch):
    monkeypatch.setattr(lp, "query_world", lambda c, timeout: {
        "features": {"trivial"}, "observables": {"exit_success": False}, "returncode": -2})
    assert probe()["changed"] is False
    assert not lp.GROUNDED_CONCEPT_FILE.exists()


def test_it_stops_when_the_budget_is_spent_without_beating_chance(probe, monkeypatch):
    monkeypatch.setattr(lp, "MAX_EPISODES", 12)
    monkeypatch.setattr(lp, "_command", lambda rng: f"print([1][{rng.randint(1, 10**6)}])")
    probe(), probe()                    # always fails, so the commoner guess is always right
    assert probe.state()["verdict"] == "no_transfer"
    assert "budget spent" in probe()["reason"]


def test_the_act_can_be_picked_and_dispatched(restore_session_data):
    from brain.paths import COGNITIVE_FUNCTIONS_LIST_FILE
    from brain.registry.cognition_registry import COGNITIVE_FUNCTIONS
    from brain.think.think_utils.selection.candidates import _load_action_defs
    _load_action_defs()
    shutil.copy(Path(brain.__file__).parent / "data" / "cognitive_functions.json",
                COGNITIVE_FUNCTIONS_LIST_FILE)
    pool = set(_load_action_defs()[0])
    assert {"probe_code_world", "find_unexpected_link", "assess_innovation_outcomes"} <= pool
    assert COGNITIVE_FUNCTIONS["probe_code_world"]["function"] is lp.probe_code_world
