# docs/BUGS.md #7: in Run 14 "growth" became "growth, without suppressing routine" with
# the clause repeated 12 times. Contentment scored as conflict, "growth" was picked for
# being first in the list, and nothing noticed the clause was already there.
import importlib.util
from pathlib import Path

import pytest

from brain.cognition.goal_competition import compute_conflicts, is_real_opposition
from brain.cognition.self_state import value_evolution as ve, value_matching as vm
from brain.utils.self_model import _BOOTSTRAP_CORE_VALUES, get_self_model, save_self_model


def _seeds():
    return [dict(v) for v in _BOOTSTRAP_CORE_VALUES]


def _conflict(a, b, sa, sb):
    return next(c for c in compute_conflicts({a: sa, b: sb}) if set(c["drives"]) == {a, b})


CONTENT = _conflict("usefulness", "stability", 0.80, 0.95)      # a typical Run 14 cycle
CURIOUS_VS_DOING = _conflict("exploration_drive", "usefulness", 0.85, 0.85)


def test_being_settled_and_motivated_is_not_opposition():
    assert CONTENT["intensity"] >= 0.75
    assert not is_real_opposition(CONTENT)
    assert is_real_opposition(_conflict("usefulness", "stability", 0.80, 0.40))
    assert is_real_opposition(CURIOUS_VS_DOING)


@pytest.mark.parametrize("drives,expected", [
    (["usefulness", "stability"], "usefulness"),
    (["exploration_drive"], "curiosity"),
    (["identity_consistency"], "honesty"),
    (["stability"], None),
    (["survival"], None),
])
def test_a_value_is_matched_by_meaning_never_by_position(drives, expected):
    for values in (_seeds(), _seeds()[::-1]):
        if expected == "honesty":   # "grow" is also an identity hint: growth ties
            assert vm.match_value_to_drives(values, drives) in ("honesty", "growth")
        else:
            assert vm.match_value_to_drives(values, drives) == expected


def test_related_words_match_and_lookalikes_do_not():
    assert vm.same_root("useful", "usefulness") and vm.same_root("curious", "curiosity")
    assert not vm.same_root("think", "thing") and not vm.same_root("act", "actual")
    assert not vm.same_root("connect", "consistent")


def test_the_clause_names_the_side_that_opposes_the_value():
    values = _seeds()
    drives, label = ["exploration_drive", "usefulness"], "wondering vs. doing"
    assert vm.counterpart_of(values, "curiosity", drives, label) == "doing"
    assert vm.counterpart_of(values, "usefulness", drives, label) == "wondering"


def _live(monkeypatch, conflicts, rounds=5):
    model = get_self_model() or {}
    model["core_values"] = _seeds()
    save_self_model(model)
    ve.save_json(ve.VALUE_REVISIONS, [])
    monkeypatch.setattr(ve, "_COOLDOWN_S", -1)
    context = {"_drive_conflicts": conflicts}
    results = [ve.propose_value_revision(context) for _ in range(rounds)]
    return (get_self_model() or {})["core_values"], results


def test_a_content_life_leaves_his_values_alone(monkeypatch):
    values, _ = _live(monkeypatch, [CONTENT])
    assert [v["value"] for v in values] == [v["value"] for v in _seeds()]


def test_real_opposition_revises_once_and_then_affirms(monkeypatch):
    values, _ = _live(monkeypatch, [CONTENT, CURIOUS_VS_DOING])
    texts = [v["value"] for v in values]
    assert texts == ["growth", "curiosity, without suppressing doing", "honesty", "usefulness"]
    assert values[1]["description"] == _seeds()[1]["description"]


@pytest.mark.parametrize("source", ["drive_conflict", "formative_tension"])
def test_an_already_qualified_value_is_not_qualified_again(source):
    held = [{"value": "growth, without suppressing routine"}]
    out = ve._symbolic_deliberation(held, {
        "source": source, "target_value": held[0]["value"], "intensity": 0.9,
        "label": "urgency vs. routine", "drives": ["usefulness", "stability"]})
    assert out["decision"] == "keep"


def test_evidence_that_touches_no_value_changes_and_affirms_nothing(monkeypatch):
    out = ve._symbolic_deliberation(_seeds(), {"source": "formative_tension", "evidence": "x"})
    assert (out["decision"], out["affected_value"]) == ("keep", "")
    written = []
    monkeypatch.setattr(ve, "update_long_memory", lambda *a, **k: written.append(a))
    ve._apply_decision({}, _seeds(), "keep", "", None, None, "nothing related", {})
    assert written == []


def test_without_the_llm_no_new_value_is_minted(monkeypatch):
    from brain.cognition.reflection import reflect_on_self_belief as rsb
    monkeypatch.setattr(rsb, "llm_callable_by", lambda caller: False)
    model = {"core_values": _seeds()}
    rsb.evolve_core_value(model)
    assert model["core_values"] == _seeds()


def _cleaner():
    path = Path(__file__).resolve().parents[2] / "scripts" / "clean_core_values.py"
    spec = importlib.util.spec_from_file_location("clean_core_values", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_cleanup_repairs_run_14s_values():
    damaged = [
        {"value": "growth" + ", without suppressing routine" * 12, "description": ""},
        *_seeds()[1:],
        {"value": "metacog pattern-driven chunk", "description": ""},
        {"value": "look outward-driven impasse signal rises", "description": ""},
        {"value": "patience", "description": "Learned lesson"},
    ]
    cleaned = _cleaner().clean_values(damaged, _seeds())
    assert cleaned == _seeds() + [{"value": "patience", "description": "Learned lesson"}]
    assert _cleaner().clean_values(cleaned, _seeds()) == cleaned



def test_the_cleanup_backup_leaves_the_tree_clean(tmp_path, monkeypatch):
    # run_orrin.sh refuses a dirty tree, so the backup goes where git ignores it.
    import json
    import brain.paths as paths
    import runtime.single_instance as si
    data = tmp_path / "brain" / "data"
    data.mkdir(parents=True)
    model = data / "identity_state.json"
    model.write_text(json.dumps({"core_values": [
        {"value": "growth" + ", without suppressing routine" * 3, "description": ""}, *_seeds()[1:]]}))
    monkeypatch.setattr(paths, "SELF_MODEL_FILE", model)
    monkeypatch.setattr(si, "acquire", lambda *a, **k: None)
    assert _cleaner().main(apply=True) == 0
    assert sorted(p.name for p in data.iterdir() if not p.name.endswith(".lock")) == [
        "_archive", "identity_state.json"]
    assert len(list((data / "_archive").glob("identity_state.json.before-clean-*"))) == 1
    assert json.loads(model.read_text())["core_values"] == _seeds()
