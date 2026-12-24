"""A stored answer reaches a prediction and a reply, each beside its counterfactual
(BUGS #8 step 3)."""
from __future__ import annotations

import pytest

from brain.behavior import answer_reply as ar
from brain.behavior import speech_pipeline as sp
from brain.cognition import answer_citation as ac
from brain.cognition import answer_predictions as ap
from brain.cognition import prediction as pm
from brain.cognition import web_research as wr
from brain.utils import knowledge_decisions as kd
from brain.utils.json_utils import load_json

LOGIC = "What actually is Logic, beyond the mentions I keep seeing?"
ANSWER = "Logic is the study of correct reasoning"


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(ac, "_FILE", tmp_path / "answered_questions.json")
    monkeypatch.setattr(kd, "KNOWLEDGE_DECISIONS_FILE", tmp_path / "knowledge_decisions.jsonl")
    for mod in (ap, pm):
        monkeypatch.setattr(mod, "PREDICTIONS_FILE", tmp_path / "predictions.json")
    monkeypatch.setattr(ap, "READING_TERMS_FILE", tmp_path / "reading_terms.json")
    monkeypatch.setattr(wr, "_topic_cache", {})


def _read_some():
    for i in range(6):
        ap._note_reading(f"subject {i}", "The history of this river includes several large cities.")


def _predict(monkeypatch):
    monkeypatch.setattr(wr, "_candidate_topics", lambda c: [("correct reasoning", "thread")])
    preds = ap._next_prediction({})
    pm.save_predictions(preds)
    return preds


def test_no_prediction_without_an_answer_that_bears_on_it(monkeypatch):
    _read_some()
    assert _predict(monkeypatch) == [] and kd.read_decisions() == []


@pytest.mark.parametrize("text,better,correct", [
    ("Deductive arguments are the study of logic as such.", True, True),
    ("The history of large cities includes a river.", False, False),
])
def test_the_answer_is_scored_against_the_same_prediction_without_it(monkeypatch, text, better, correct):
    _read_some()
    ac.note_answered(LOGIC, ANSWER, None)
    (pred,) = _predict(monkeypatch)
    assert "logic" in pred["source_data"]["terms"]
    assert "logic" not in pred["source_data"]["usual"]
    pm.check_predictions({})
    assert load_json(ap.PREDICTIONS_FILE)[0]["status"] == "pending"      # no text yet
    ap._note_reading("correct reasoning", text)
    pm.check_predictions({})
    done = load_json(ap.PREDICTIONS_FILE)[0]
    assert (done["status"], done["correct"]) == ("evaluated", correct)
    row = kd.read_decisions()[-1]
    assert row["route"] == "prediction" and row["changed"] and row["outcome"]["better"] is better


def test_rereading_the_answers_own_sentence_is_not_a_hit(monkeypatch):
    _read_some()
    ac.note_answered(LOGIC, ANSWER, None)
    _predict(monkeypatch)
    ap._note_reading("correct reasoning", ANSWER + ". Nothing else here.")
    assert load_json(ap.PREDICTIONS_FILE)[0]["source_data"]["seen"]["hits"] == 0


def test_a_waiting_prediction_is_not_pushed_out(monkeypatch):
    _read_some()
    ac.note_answered(LOGIC, ANSWER, None)
    _predict(monkeypatch)
    pm.save_predictions([pm._make_pred(f"p{i}", "x", 0.5, "short", "PLANNING", "frequency", {}) for i in range(200)])
    assert load_json(ap.PREDICTIONS_FILE)[0]["basis"] == ap._BASIS


# ── speech ───────────────────────────────────────────────────────────────────

def _ask(text, context=None):
    ctx = context if context is not None else {}
    return sp.build_response(text, ctx, {"core_signals": {}}), ctx


@pytest.mark.parametrize("text", ["What is logic?", "what do you think about logic?", "Tell me about logic", "do you know anything about logic"])
def test_a_stored_answer_is_used_in_the_reply(text):
    ac.note_answered(LOGIC, ANSWER, None)
    reply, _ = _ask(text)
    assert "correct reasoning" in reply.lower()
    row = kd.read_decisions()[-1]
    assert row["route"] == "speech" and row["changed"] and "correct reasoning" not in row["pick_without"]


def test_without_the_answer_the_reply_does_not_have_it():
    reply, _ = _ask("What is logic?")
    assert "correct reasoning" not in reply.lower() and kd.read_decisions() == []


@pytest.mark.parametrize("text", ["What is the logic behind this change?", "How are you?", "Fix the logic bug"])
def test_a_message_not_about_the_subject_does_not_pull_it(text):
    ac.note_answered(LOGIC, ANSWER, None)
    assert ar.find_answer(text, {"intent": "question"}) is None


def test_a_fragment_is_not_said_as_an_answer():
    ac.note_answered("What actually is talk, beyond the mentions I keep seeing?",
                     "Talk That Talk is the sixth studio album by Barbadian singer Rihanna", None)
    assert ar.find_answer("What is talk?", {"intent": "question"}) is None


def test_a_strong_signal_does_not_hide_the_answer(monkeypatch):
    from brain.behavior import speech_gate as sg
    ac.note_answered(LOGIC, ANSWER, None)
    monkeypatch.setattr(sg, "_should_react", lambda *a: True)
    monkeypatch.setattr(sg, "_suppress_reason", lambda *a: None)
    assert "correct reasoning" in sg.build_speech("What is logic?", {}, {"core_signals": {}}).lower()


def test_the_next_message_settles_the_reply(monkeypatch):
    from brain.utils import json_utils
    ac.note_answered(LOGIC, ANSWER, None)
    _, ctx = _ask("What is logic?")
    other = ctx["_answer_reply"]["other_type"]
    monkeypatch.setattr(json_utils, "load_json",
                        lambda *a, **k: [{"response_type": other, "quality_score": 0.3}] * 3)
    ar.settle_reply(ctx, 0.7)
    assert kd.read_decisions()[-1]["outcome"]["better"] is True
