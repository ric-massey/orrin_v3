"""The labeling channel (BUGS #8 step 3, D4): what Ric says about an action becomes a
signed record that moves the selector, in the direction he said."""
from __future__ import annotations

import pytest

from brain.cognition import action_labels as al
from brain.cognition import answer_use as au
from brain.utils import knowledge_decisions as kd
from brain.think.think_utils import select_function as sf

STUCK = {"affect_state": {"core_signals": {"impasse_signal": 0.7}}}


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(al, "ACTION_LABELS_FILE", tmp_path / "action_labels.json")
    monkeypatch.setattr(kd, "KNOWLEDGE_DECISIONS_FILE", tmp_path / "knowledge_decisions.jsonl")


@pytest.mark.parametrize("text,action,condition,sign", [
    ("Reading helps when you're stuck.", "reading", "you're stuck", 1),
    ("reading doesn't help when you are tired", "reading", "you are tired", -1),
    ("Searching is a waste of time", "searching", "", -1),
    ("research_topic is costly", "research_topic", "", -1),
    ("I don't think leaving notes helps", "leaving notes", "", -1),
    ("writing code helps, but not when you're tired", "writing code", "you're tired", -1),
    ("stop writing desktop notes", "writing desktop notes", "", -1),
    ("when you're bored, looking around works well", "looking around", "you're bored", 1),
])
def test_statement_becomes_a_signed_record(text, action, condition, sign):
    row = al._note_statement(text)
    assert (row["action"], row["condition"], row["sign"], row["source"]) == (action, condition, sign, "user:ric")
    assert row["functions"] and al._rows() == [row]


@pytest.mark.parametrize("text", [
    "does reading help?", "reading helps me", "the code works", "that works great", "don't leave",
    "please read a book", "reading is good but slow", "music helps", "What is logic?", "hello"])
def test_what_is_not_a_label_is_not_filed(text):
    assert al._note_statement(text) is None and al._rows() == []


def test_a_newer_statement_replaces_the_older_one():
    al._note_statement("research helps")
    al._note_statement("research is costly")
    assert [r["sign"] for r in al._rows()] == [-1]


def test_terms_carry_the_sign_and_wait_for_the_condition():
    al._note_statement("reading helps when you're stuck")
    al._note_statement("searching wikipedia is a waste of time")
    pool = ["read_a_book", "wikipedia_search", "look_outward"]
    assert au._label_terms({}, pool)[0] == {"wikipedia_search": -1.0}
    assert au._label_terms(STUCK, pool)[0] == {"read_a_book": 1.0, "wikipedia_search": -1.0}


def _select(monkeypatch, ctx):
    pool = ["look_outward", "narrative_update", "read_a_book"]
    monkeypatch.setattr(sf, "_load_action_defs", lambda: (list(pool), {n: n for n in pool}))
    monkeypatch.setattr(sf, "_ensure_min_candidates", lambda a: a)
    monkeypatch.setattr(sf, "apply_exploration_and_reflex", lambda chosen, *a: chosen)
    monkeypatch.setattr(sf, "apply_antirepeat_and_metarut", lambda chosen, *a: (chosen, False, False))
    _fn, reason, _ = sf.select_function(dict(ctx), threat_detector_response=0.0)
    return _fn, {k: v["knowledge"] for k, v in reason["component_scores"].items()}


@pytest.mark.parametrize("verdict,direction", [("helps", 1), ("is a waste of time", -1)])
def test_a_label_moves_the_action_the_way_he_said(restore_session_data, monkeypatch, verdict, direction):
    before, parts = _select(monkeypatch, {})
    assert not any(parts.values())
    phrase = {"look_outward": "looking outward", "read_a_book": "reading",
              "narrative_update": "narrative_update"}[before]
    al._note_statement(f"{phrase} {verdict}")
    after, parts = _select(monkeypatch, {})
    assert parts[before] * direction > 0
    row = kd.read_decisions()[-1]
    assert row["route"] == "selector_label" and row["source"].startswith("label:")
    assert row["pick_without"] == before and row["pick_with"] == after
    assert row["changed"] == (after != before)
    if direction < 0:
        assert after != before             # the action Ric called a waste lost its place


def test_ric_saying_it_files_it(restore_session_data, monkeypatch):
    from brain.think.think_utils import user_input as ui
    monkeypatch.setattr(ui, "get_user_input", lambda: "reading helps when you're stuck")
    monkeypatch.setattr(ui, "log_user_input_once", lambda *_a: True)
    ui.handle_user_input({}, {"count": 1}, [], [], {})
    assert [r["condition"] for r in al._rows()] == ["you're stuck"]
