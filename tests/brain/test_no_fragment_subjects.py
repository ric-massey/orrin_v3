# Run 14 researched "He repeatedly", "may specifically" and "you end up showing": clause
# fragments lifted from pages he had read. A real subject comes up again in the reading.
import json

import pytest

from brain.cognition import intrinsic_generators as ig
from brain.cognition import web_research as wr
from brain.cognition import wikipedia_search as ws
from brain.utils.topic_clean import is_junk_topic, world_subject
from goals.handlers.research_claims import _extract_claims
from goals.model import Goal

PAGE = ("Seneca wrote about stoicism. He repeatedly refers to the brevity of life in stoicism. "
        "Sisu is a Finnish word close to stoicism. Sisu has no direct translation. People admire sisu.")


def _claims(snippets):
    return _extract_claims(Goal(id="g", title="Understand stoicism more deeply", kind="research",
                                spec={}), snippets)


def test_claims_count_how_often_the_subject_is_named():
    named = {r["subject"]: r["named"] for r in _claims([("http://x/Seneca", PAGE)])["relations"]}
    assert named["Sisu"] == 3
    assert "He repeatedly" not in named      # the sentence parser refuses the fragment outright


def test_his_own_earlier_notes_do_not_count():
    prior = ("my prior claims [g0]", "Sisu is a kind of stoicism. " * 4)
    assert all(r["named"] == 0 for r in _claims([prior])["relations"])


def test_only_recurring_subjects_become_topics(tmp_path, monkeypatch):
    monkeypatch.setattr("brain.paths.GOALS_DIR", tmp_path)
    d = tmp_path / "artifacts" / "g"
    d.mkdir(parents=True)
    rows = [("Sisu", 3), ("may specifically", 1), ("Saltiness and sourness", 1), ("Midfielders", 22)]
    (d / "claims.json").write_text(json.dumps({"question": "stoicism", "relations": [
        {"subject": s, "predicate": "is a", "object": "x", "named": n} for s, n in rows]}))
    assert ig._neighbour_topics() == ["Sisu", "Midfielders"]


@pytest.mark.parametrize("name", ["they", "He repeatedly", "Often these", "all of which",
                                  "you end up showing", "Below", "the world", "work", "Structures"])
def test_junk(name):
    assert is_junk_topic(name)


@pytest.mark.parametrize("name", ["They Live", "The Prince", "World War II", "theory of mind", "Sisu",
                                  "singular they", "graph theory", "benzodiazepines"])
def test_real_subjects_are_kept(name):
    assert not is_junk_topic(name)


@pytest.mark.parametrize("text, subject", [
    ("Understand evolutionary biology more deeply — round 3", "evolutionary biology"),
    ("Answer: What is there about history that my earlier notes on it are missing? — round 4", "history"),
    ("how memory works in the brain", "how memory works in the brain"),
    ("World War I", "World War I"),
    ("💔 Goal failed: Answer: What actually is they, beyond the mentions I keep seeing", ""),
    ("Turn what I know about Aesthetics into a written synthesis", ""),
    ("Understand my own mind and how I work", ""),
    ("Understand the world more deeply", ""),
])
def test_what_he_looks_up(text, subject):
    assert world_subject(text) == subject


def test_wikipedia_search_moves_on_and_rests(monkeypatch):
    asked = []
    monkeypatch.setattr(wr, "_topic_cache", {})
    monkeypatch.setattr(wr, "_candidate_topics", lambda ctx: [("ocean tides", "thread"), ("ant colonies", "thread")])
    monkeypatch.setattr(ws, "_wiki_summary", lambda q: asked.append(q))
    monkeypatch.setattr(ws, "_LAST_WIKI_TS", 0.0)
    ws.wikipedia_search({"affect_state": {"core_signals": {"exploration_drive": 0.9}},
                         "self_model": {"core_values": ["growth, without suppressing routine"]}})
    assert ws.wikipedia_resting()
    monkeypatch.setattr(ws, "_LAST_WIKI_TS", 0.0)
    ws.wikipedia_search({"affect_state": {"core_signals": {"exploration_drive": 0.9}}})
    assert sorted(asked) == ["ant colonies", "ocean tides"]
