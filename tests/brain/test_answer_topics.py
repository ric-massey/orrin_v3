"""A confirmed answer changes what he researches next (BUGS #8 step 3): the answered
question is not asked again at its rung, and what the answer opened goes first."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from brain.cognition import answer_citation as ac
from brain.cognition import answer_topics as at
from brain.cognition import intrinsic_generators as ig
from brain.cognition import decision_record as dr
from brain.cognition import topic_worth as tw
from brain.cognition import web_research as wr
from brain.utils import knowledge_decisions as kd

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "run13" / "answered_questions.json"
LOGIC = "What actually is Logic, beyond the mentions I keep seeing?"


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(ac, "_FILE", tmp_path / "answered_questions.json")
    monkeypatch.setattr(kd, "KNOWLEDGE_DECISIONS_FILE", tmp_path / "knowledge_decisions.jsonl")
    monkeypatch.setattr(wr, "_topic_cache", {})
    monkeypatch.setattr(tw, "TOPIC_WORTH_FILE", tmp_path / "topic_worth.json")
    monkeypatch.setattr(dr, "DECISION_RECORD_FILE", tmp_path / "decision_record.jsonl")
    monkeypatch.setattr(dr, "_recent", {})


def _curious():
    """Curious enough that any topic he knows little about is worth a look."""
    return {"affect_state": {"core_signals": {"exploration_drive": 0.95}}}


def _goal(subject, rung=0):
    return ig._mk_goal(f"Understand {subject} more deeply", "d", driven_by="world_knowledge",
                       milestones=["m"], kind="research", question=at._RUNGS[rung].format(subject))


@pytest.mark.parametrize("subject,answer,how", [
    ("Logic", "Logic is the study of correct reasoning", "defines"),
    ("Febuxostat", "Febuxostat was approved for medical use in the European Union in 2008", "states"),
    ("Probability theory", "# Research memo: Probability theory\n\nWikipedia/Probability theory: Probability "
     "theory or probability calculus is the branch of mathematics concerned with probability.", "defines"),
    ("talk", "Talk That Talk is the sixth studio album by Barbadian singer Rihanna", ""),
    ("evolutionary biology", "Evolutionary economics is a school of economic thought", ""),
    ("theory", "which is opposed to theory", ""),
])
def test_an_answer_counts_only_if_it_is_about_the_subject(subject, answer, how):
    assert at._reads_as(subject, answer) == how


def test_run13_answers_are_mostly_not_confirmed():
    rows = json.loads(FIX.read_text())
    assert [at._confirmed(r) for r in rows if at._confirmed(r)] == [("mathematics", 2)]


def test_an_answered_rung_climbs_and_the_top_ends():
    rows = [{"question": at._RUNGS[0].format("Logic"), "answer": "Logic is the study of correct reasoning"}]
    closed = at._closed_rungs(rows)
    assert at._next_question(LOGIC, closed) == at._RUNGS[1].format("Logic")
    assert at._next_question(at._RUNGS[0].format("Sisu"), closed) == at._RUNGS[0].format("Sisu")
    full = at._closed_rungs([{"question": q.format("Logic"), "answer": rows[0]["answer"]} for q in at._RUNGS])
    assert at._next_question(LOGIC, full) is None


def _pool(monkeypatch, goals):
    for name in ("_concept_deepening_goals", "_causal_frontier_goals", "_characterization_goals",
                 "_neighbour_topic_goals", "_autobiographical_continuity_goals"):
        monkeypatch.setattr(ig, name, lambda *a, **k: [])
    for name in ("_open_question_goals", "_tension_goals", "_making_goals", "_contact_goals"):
        monkeypatch.setattr(ig, name, lambda *a, **k: [])
    monkeypatch.setattr(ig, "_goal_from_recent_research", lambda *a: None)
    monkeypatch.setattr(ig, "_concept_deepening_goals", lambda *a, **k: goals)
    monkeypatch.setattr(ig, "_title_respawn_blocked", lambda *a: False)
    monkeypatch.setattr(ig, "_active_goal_titles", lambda: set())
    return ig._varied_symbolic_goals(_curious(), [], research_only=True)


def test_a_confirmed_answer_stops_the_reask_and_promotes_the_followup(monkeypatch):
    goals = [_goal("Logic"), _goal("Sisu")]
    assert _pool(monkeypatch, goals)[0]["question"] == LOGIC
    assert kd.read_decisions() == []
    ac.note_answered(LOGIC, "Logic is the study of correct reasoning", None)
    batch = _pool(monkeypatch, goals)
    asked = [g["question"] for g in batch]
    assert asked[0] == at._RUNGS[0].format("correct reasoning") and LOGIC not in asked
    row = kd.read_decisions()[-1]
    assert (row["route"], row["pick_with"], row["pick_without"], row["changed"]) == \
        ("research_topic", asked[0], LOGIC, True)


def test_the_changed_question_is_settled_when_its_goal_closes(monkeypatch):
    ac.note_answered(LOGIC, "Logic is the study of correct reasoning", None)
    q = _pool(monkeypatch, [_goal("Logic")])[0]["question"]
    at._settle_research(q, True)
    assert kd.route_counts(kd.read_decisions())["research_topic"]["changed_better"] == 1


def test_a_fragment_never_changes_the_question(monkeypatch):
    ac.note_answered(LOGIC, "which is opposed to logic in most cases", None)
    assert _pool(monkeypatch, [_goal("Logic")])[0]["question"] == LOGIC
    assert kd.read_decisions() == []


def test_research_topic_looks_up_the_followup_not_the_answered_subject(monkeypatch):
    monkeypatch.setattr(wr, "_candidate_topics", lambda c: [("Logic", "knowledge_graph"), ("Sisu", "thread")])
    ctx = _curious()
    assert wr._pick_topic(ctx) == "Logic"
    ac.note_answered(LOGIC, "Logic is the study of correct reasoning", None)
    assert wr._pick_topic(ctx) == "correct reasoning" and ctx["_topic_origin"] == "answer_followup"
    wr._settle_topic(ctx, 0.4)
    row = kd.read_decisions()[-1]
    assert (row["pick_with"], row["pick_without"], row["outcome"]["better"]) == ("correct reasoning", "Logic", True)
    wr._record_topic_attempt("correct reasoning", success=True)
    assert wr._pick_topic(ctx) == "Sisu"


def test_a_fragment_does_not_replace_a_confirmed_answer():
    ac.note_answered(LOGIC, "Logic is the study of correct reasoning", None)
    ac.note_answered(LOGIC, "about logic and other matters", None)
    assert ac._rows()[0]["answer"] == "Logic is the study of correct reasoning"


def test_reasks_are_counted_from_the_closed_goals():
    done = {"question": LOGIC, "answered": True, "answer": "Logic is the study of correct reasoning"}
    assert at._reasks([done, {"question": LOGIC}, _goal("Sisu"), {"question": "Why?"}]) == (1, 3)
