"""The grounding loop's live route (BUGS #8 step 1): probe_code_world practises on the
real interpreter, and what it learned decides whether later code is run."""
from __future__ import annotations

import json
import random

import pytest

from brain.behavior.tools.toolkit import execute_python_code
from brain.cognition.grounding import code_world as cw
from brain.utils import knowledge_decisions as kd
from brain.loop.cognition_reward import learned_or_shaped


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(cw, "GROUNDED_CONCEPTS_FILE", tmp_path / "grounded_concepts.json")
    monkeypatch.setattr(kd, "KNOWLEDGE_DECISIONS_FILE", tmp_path / "knowledge_decisions.jsonl")
    monkeypatch.setattr(cw, "_rng", random.Random(11))


def _fire(n=1):
    """Forced fire: run the act n times with its rest interval already served."""
    out = {}
    for _ in range(n):
        raw = json.loads(cw.GROUNDED_CONCEPTS_FILE.read_text()) if cw.GROUNDED_CONCEPTS_FILE.exists() else None
        if raw:
            raw[cw._CONCEPT]["last_run"] = 0.0
            cw.GROUNDED_CONCEPTS_FILE.write_text(json.dumps(raw))
        out = cw.probe_code_world({})
    return out


def _train(monkeypatch, episodes=250):
    """The state many probes reach, from the same generator, without the subprocesses."""
    st = cw._load()
    rng = random.Random(3)
    for i in range(episodes):
        cmd = cw._family(rng, 1, [f"name{i}"])[0]
        feats = cw.extract_features(cmd)
        try:
            exec(cmd, {"print": lambda *a: None})
            ok = True
        except (NameError, ZeroDivisionError):
            ok = False
        st["concept"].update(feats, ok)
    cw._save(st)


def test_probe_persists_reloads_and_grades_before_learning():
    first = _fire()
    st = cw._load()
    assert first["changed"] and st["concept"].episodes == cw._BATCH
    assert all(p == 0.5 for p, _ok in st["window"][:1])          # the first is graded untrained
    before = st["concept"].to_dict()
    assert cw._load()["concept"].to_dict() == before             # a fresh read is the same concept
    _fire(2)
    st = cw._load()
    assert st["concept"].episodes == 3 * cw._BATCH and st["runs"] == 3
    assert [h["run"] for h in st["history"]] == [1, 2, 3]


def test_practice_beats_chance_on_commands_never_run_before():
    out = _fire(14)
    held = out["held_out"]
    assert held["n"] == cw._WINDOW and held["accuracy"] > held["chance"] + 0.1


def test_probe_rests_and_leaves_the_pool(monkeypatch):
    from brain.think.think_utils.selection import candidates
    assert "probe_code_world" not in candidates._resting_now()
    _fire()
    assert "probe_code_world" in candidates._resting_now()
    again = cw.probe_code_world({})
    assert again["throttled"] and cw._load()["runs"] == 1


def test_probe_is_declared_and_dispatchable():
    from brain.think.think_utils.selection import candidates as c
    assert c._is_declared_cognition("probe_code_world") and c._is_selectable_name("probe_code_world")
    assert c._is_dispatchable("probe_code_world")


def test_ledger_row_is_world_domain_and_not_credited():
    from brain.agency import effect_ledger as el
    _fire()
    rows = [json.loads(x) for x in el.EFFECT_LEDGER_FILE.read_text().splitlines()]
    row = [r for r in rows if (r.get("metadata") or {}).get("source") == "probe_code_world"][-1]
    assert row["metadata"]["domain"] == "world" and "held_out_accuracy" in row["metadata"]
    assert not row.get("significance") and not row.get("goal_id")


def test_reward_is_the_gain_not_the_run():
    assert learned_or_shaped({"changed": True, "learning_gain": 0.0}, 0.9, False) == 0.0
    assert learned_or_shaped({"changed": True, "learning_gain": 0.05}, 0.1, False) == pytest.approx(0.5)
    assert learned_or_shaped({"changed": True}, 0.4, False) == 0.4
    assert learned_or_shaped({"changed": False}, 0.4, True) == 0.0


def test_reward_cannot_be_farmed_by_losing_and_regaining_accuracy():
    _fire(6)
    st = cw._load()
    st["best_score"] = 0.99
    st["window"] = [[0.5, 1]] * cw._WINDOW
    cw._save(st)
    assert _fire()["learning_gain"] == 0.0


def test_untrained_concept_never_skips():
    assert execute_python_code("print(undefined_thing)")["returncode"] == 1
    assert kd.read_decisions() == []


def test_confident_failure_prediction_changes_a_real_run_and_is_counted(monkeypatch):
    _train(monkeypatch)
    ran = []
    real = cw.run_python
    monkeypatch.setattr("brain.behavior.tools.toolkit.run_python",
                        lambda code, **k: ran.append(code) or real(code, timeout=5.0))
    res = execute_python_code("total = undefined_thing + 1")
    assert res["skipped"] and res["success"] is False and ran == []
    assert "references_unbound_name" in res["error"]
    row = kd.read_decisions()[-1]
    assert (row["route"], row["pick_with"], row["pick_without"], row["changed"]) == ("code_run", "skip", "run", True)
    assert row["outcome"] is None                                # not run, so not known
    # the caller insists: it runs once, and the skip is settled by the real exit code
    res = execute_python_code("total = undefined_thing + 1")
    assert res["returncode"] == 1 and len(ran) == 1
    first = kd.read_decisions()[0]
    assert first["outcome"]["better"] is True
    assert kd.route_counts(kd.read_decisions())["code_run"] == {
        "informed": 2, "changed": 1, "changed_better": 1, "changed_worse": 0}


def test_good_code_still_runs_after_training(monkeypatch):
    _train(monkeypatch)
    for code in ("print(2 + 2)", "import json\nprint(json.dumps({'a': 1}))",
                 "from math import *\nprint(sqrt(4))",
                 "match 3:\n    case n:\n        print(n)"):
        assert execute_python_code(code)["success"], code
    assert kd.read_decisions() == []


def test_a_wrong_belief_is_corrected_by_the_audit(monkeypatch):
    _train(monkeypatch)
    # exits 0: the unbound name is never reached
    codes = [f"def f{i}():\n    return missing_{i}\nprint('fine')" for i in range(60)]
    first = [execute_python_code(c) for c in codes[:4]]
    assert any(r.get("skipped") for r in first) and any(r["success"] for r in first)
    for c in codes[4:]:
        last = execute_python_code(c)
    assert last["success"]                                        # audits taught it these are fine


def test_changed_exactly_when_the_picks_differ():
    kd.record_decision("speech", "a", "x", "x")
    kd.record_decision("speech", "a", "x", "y")
    kd.record_decision("speech", "a", "", None)
    rows = kd.read_decisions()
    assert [r["changed"] for r in rows] == [r["pick_with"] != r["pick_without"] for r in rows] == [False, True, True]
