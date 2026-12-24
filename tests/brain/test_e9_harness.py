"""E9/E6 harness (brain/eval/e9_experience.py): tests of the TEST, not of Orrin.

Orrin's result is what scripts/run_e9.py reports and is not asserted here. What is
asserted: the pass rule can fail, the arms differ only in what he learned, scoring
teaches nothing, and no held-out situation is among the experiences."""
from __future__ import annotations

import pytest

from brain.eval import e9_experience as e9


def _arms(**by_arm):
    return {a: {f: {f"u{i}": by_arm.get(a, 0.3) for i in range(12)} for f in e9.FAMILIES} for a in e9.ARMS}


def _judge(arms, other=0.3):
    return e9.judge(arms, dict.fromkeys(arms["pre"]["reading"], other))


@pytest.fixture
def small():
    sit = e9.situations("dev")
    return {**sit, "topics": sit["topics"][:4], "programs": sit["programs"][:4]}


def test_the_pass_rule():
    assert _judge(_arms(learned=0.9, restart=0.9))["verdict"] == "PASS"
    assert _judge(_arms())["verdict"] == "FAIL"
    assert _judge(_arms(learned=0.9, restart=0.9, frozen=0.9))["verdict"] == "FAIL"   # practice alone did it
    assert _judge(_arms(learned=0.9))["verdict"] == "FAIL"                            # lost at the restart
    assert _judge(_arms(learned=0.9, restart=0.9, removed=0.9))["verdict"] == "FAIL"  # not in the learned state
    assert _judge(_arms(learned=0.9, restart=0.9), other=0.9)["verdict"] == "PARTIAL"  # any answer would do
    one = _arms(learned=0.9, restart=0.9)
    for a in e9.ARMS:
        one[a]["reading"] = dict.fromkeys(one[a]["reading"], 0.3)
    assert _judge(one)["verdict"] == "PARTIAL"


def test_e6_needs_the_cost_cut_and_equal_correctness():
    def runs(c, ok=True):
        return [{f"p{i}": (c, ok) for i in range(10)}]
    acc = {"n": 40, "accuracy": 0.8, "baseline": 0.6}
    assert e9.judge_e6({"no_prediction": runs(4), "frozen": runs(4), "learned": runs(2)}, acc)["verdict"] == "PASS"
    assert e9.judge_e6({"no_prediction": runs(4), "frozen": runs(4), "learned": runs(4)}, acc)["verdict"] == "FAIL"
    assert e9.judge_e6({"no_prediction": runs(4), "frozen": runs(4), "learned": runs(2, False)}, acc)["verdict"] == "FAIL"
    assert e9.judge_e6({"no_prediction": runs(4), "frozen": runs(4), "learned": runs(2)},
                       {**acc, "accuracy": 0.6})["verdict"] == "FAIL"


def test_the_situations_are_split_and_not_in_the_experience():
    dev, held = e9.situations("dev"), e9.situations("heldout")
    for part in ("topics", "programs"):
        assert dev[part] and len(held[part]) >= 15
        assert not {r["id"] for r in dev[part]} & {r["id"] for r in held[part]}
    assert not {r["topic"].lower() for r in held["topics"]} & {r["topic"].lower() for r in held["warmup"]}
    assert all(any(v["exits"] == 0 for v in p["versions"]) for p in held["programs"])


def test_scoring_teaches_nothing(restore_session_data, small):
    from brain.paths import GROUNDED_CONCEPTS_FILE
    e9._birth(small)
    e9._experience(small, 0, 3)
    before = GROUNDED_CONCEPTS_FILE.read_text()
    first = e9.score(small, 0)
    assert e9.score(small, 0) == first and GROUNDED_CONCEPTS_FILE.read_text() == before


def test_the_frozen_arm_practises_but_keeps_nothing(restore_session_data, small):
    from brain.cognition import answer_citation
    from brain.cognition.grounding import code_world
    e9._birth(small)
    before = e9.score(small, 0)
    with e9._learning_off():
        e9._experience(small, 0, 3)
    st = code_world._load()
    assert st["runs"] == 3 and st["concept"].episodes == 0
    assert answer_citation._rows() == [] and e9.score(small, 0) == before
    e9._experience(small, 0, 3)
    assert code_world._load()["concept"].episodes == 24 and answer_citation._rows()
