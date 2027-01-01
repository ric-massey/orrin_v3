# Run 14: Orrin's own line said "since its inception"; Ric asked "inception?" and got
# "Don't have a strong view on inception yet". And "i like star wars. its a tv show"
# taught him nothing. The lines below are that chat, from run14_parser/chat_user_lines.json.
import json
from pathlib import Path

import pytest

from brain.behavior import face_bridge
from brain.behavior import speech_gate
from brain.cognition import concept_memory as cm
from brain.cognition import intrinsic_generators as ig
from brain.cognition import knowledge_graph_core as kgc
from brain.cognition import term_learning as tl
from brain.cognition import world_model as wm
from brain.cognition.language import known_names
from brain.think import speech_log
from brain.utils.nlp_model import parser_available

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "run14_parser"
CHAT = [r["content"] for r in json.loads((FIX / "chat_user_lines.json").read_text())]
STAR_WARS = next(c for c in CHAT if "star wars" in c)
pytestmark = pytest.mark.skipif(not parser_available(), reason="requires spaCy en_core_web_sm")


@pytest.fixture
def clock(monkeypatch):
    t = [1_800_000_000.0]
    monkeypatch.setattr(tl.time, "time", lambda: t[0])
    return t


@pytest.fixture
def chat(tmp_path, monkeypatch, clock):
    """Say something to Orrin through the same door the Face uses."""
    kg = tmp_path / "knowledge_graph.json"
    monkeypatch.setattr(kgc, "KNOWLEDGE_GRAPH_FILE", kg)
    monkeypatch.setattr(wm, "SYMBOLIC_WORLD_MODEL", tmp_path / "symbolic_world_model.json")
    monkeypatch.setattr(wm, "WORLD_MODEL_BACKUP", tmp_path / "backup.json")
    monkeypatch.setattr(cm, "_CONCEPTS_PATH", tmp_path / "concepts.json")
    monkeypatch.setattr(known_names, "KNOWLEDGE_GRAPH_FILE", kg)
    monkeypatch.setattr(known_names, "CONCEPTS_FILE", tmp_path / "concepts.json")
    monkeypatch.setattr(tl, "TERM_QUESTIONS_FILE", tmp_path / "term_questions.json")
    monkeypatch.setattr(tl, "SPEECH_LOG_FILE", tmp_path / "speech_log.json")
    monkeypatch.setattr(speech_log, "SPEECH_LOG_FILE", tmp_path / "speech_log.json")
    cm._invalidate()
    context = {"person_id": "ric", "user_id": "ric", "affect_state": {"core_signals": {}},
               "cycle_count": {"count": 0}}
    sent = []
    monkeypatch.setattr(face_bridge, "has_pending", lambda: True)
    monkeypatch.setattr(face_bridge, "deliver_reply", lambda text, **k: sent.append(text))

    def say(text, *, wait=0.0):
        clock[0] += wait
        context["latest_user_input"] = text
        context["cycle_count"]["count"] += 1
        face_bridge.force_reply(context)
        tl.prepare_turn(text, context)          # the main cycle's call, later the same cycle
        return sent[-1]

    say.context = context
    say.dir = tmp_path
    yield say
    cm._invalidate()


def _relations(chat):
    return json.loads((chat.dir / "knowledge_graph.json").read_text())["relations"]


def _fact(chat, subject):
    return next((r for r in _relations(chat)
                 if r["source_name"].lower() == subject and r["relation"] == "is_a"), None)


def test_star_wars_is_stored_with_who_said_it(chat):
    chat(STAR_WARS)
    fact = _fact(chat, "star wars")
    assert fact["target_name"] == "tv show"
    assert fact["source"] == "user:ric" and fact["confidence"] >= 0.9
    world = json.loads((chat.dir / "symbolic_world_model.json").read_text())["relations"]
    assert [(r["subject"], r["object"], r["source"]) for r in world if r["predicate"] == "is_a"] == \
        [("star wars", "tv show", "user:ric")]
    assert cm.lookup("star wars")["is_a"] == ["tv show"]


def test_it_reaches_back_to_the_previous_message(chat):
    chat("i really like star wars")
    chat("its a tv show", wait=20)
    assert _fact(chat, "star wars")["target_name"] == "tv show"


def test_inception_gets_a_question_that_owns_the_word(chat):
    speech_log.log_reply("", "Since its inception the lab has built tools for farmers.", {}, {})
    reply = chat("inception?")
    assert "What's inception?" in reply
    assert "its inception" in reply
    assert "strong view" not in reply


@pytest.mark.parametrize("answer", ["a movie about dreams", "its a movie about dreams", "a movie",
                                    "oh, inception is a movie"])
def test_the_answer_becomes_a_trusted_fact(chat, answer):
    chat("inception?")
    reply = chat(answer, wait=15)
    fact = _fact(chat, "inception")
    assert fact["target_name"] == "movie"
    assert fact["source"] == "user:ric" and fact["confidence"] >= 0.9
    assert "inception is" in reply and "movie" in reply
    assert tl.knows("inception")


def test_a_meaning_is_an_answer_too(chat):
    chat("inception?")
    chat("it means the beginning of something", wait=15)
    assert "beginning of something" in cm.lookup("inception")["definition"]


@pytest.mark.parametrize("brush_off", ["never mind", "idk", "yeah", "cool", "what?", "how are you",
                                       "my sister made a quiche yesterday", "i have a meeting"])
def test_a_brush_off_is_not_stored_as_the_meaning(chat, brush_off):
    chat("inception?")
    chat(brush_off, wait=15)
    assert not tl.knows("inception")


def test_a_meaning_given_as_a_clause(chat):
    chat("photosynthesis is how plants make food")
    assert "how plants make food" in cm.lookup("photosynthesis")["definition"]
    chat("inception?")
    chat("its when something starts", wait=15)
    assert "when something starts" in cm.lookup("inception")["definition"]


def test_what_he_was_told_is_what_he_answers(chat):
    chat(STAR_WARS)
    assert "tv show" in chat("what is star wars?", wait=30)


def test_a_late_message_is_not_an_answer(chat):
    chat("inception?")
    chat("a sandwich", wait=2 * 3600)
    assert not tl.knows("inception")


def test_he_does_not_keep_asking(chat):
    assert "What's inception?" in chat("inception?")
    assert "What's" not in chat("have you tried kombucha?", wait=30)      # too soon
    assert "What's inception?" not in chat("inception?", wait=3600)       # already asked
    assert "What's kombucha?" in chat("have you tried kombucha?", wait=3600)


@pytest.mark.parametrize("line", ["hey buddy", "how are you", "what does?", "what is a quark?",
                                  "i have a meeting with the dentist", "did you finish the memo?",
                                  "maybe im not sure if thats a preference"])
def test_no_question_about_ordinary_talk(chat, line):
    assert "What's" not in chat(line).replace("What's your take", "")
    assert tl.curious_terms() == []


def test_a_word_he_knows_is_not_asked_about(chat):
    chat("inception is a movie")
    assert "What's inception?" not in chat("inception?", wait=3600)


def test_the_word_becomes_a_research_question(chat, monkeypatch):
    chat("inception?")
    goals = ig._met_in_conversation_goals()
    assert [g["title"] for g in goals] == ["Understand inception more deeply"]
    assert goals[0]["kind"] == "research"
    # Asked as a rung of the ladder, so the answer it finds is confirmed and used.
    from brain.cognition.answer_topics import _confirmed
    answer = "Inception is a 2010 science fiction film directed by Christopher Nolan."
    assert _confirmed({"question": goals[0]["question"], "answer": answer}) == ("inception", 0)
    pool = ig._build_symbolic_pool(chat.context, [])
    assert any(g["title"] == goals[0]["title"] for g in pool)


def test_the_normal_reply_path_leaves_the_question_alone(chat, monkeypatch):
    from brain.behavior.speak import OrrinSpeaker
    chat.context["latest_user_input"] = "inception?"
    text = speech_gate.build_speech("inception?", chat.context, chat.context["affect_state"])
    speaker = OrrinSpeaker({})
    monkeypatch.setattr(speaker, "autobiographical_hook", lambda *a, **k: "Reminds me of a thing.")
    said = speaker.speak_final(text, {"tone": "warm"}, chat.context)
    assert " ".join(said.split()) == text


def test_lowercase_names_are_found_once_known(chat):
    from brain.cognition.language.parse import noun_phrases, parse_facts
    watched, show = "we saw get out yesterday", "breaking bad is a show"
    assert "get out" not in noun_phrases(watched, source="user:ric")
    assert parse_facts(show, "user:ric") == []
    cm.learn("Get Out", "Get Out is a film.", is_a=["film"])
    cm.learn("Breaking Bad", "Breaking Bad is a series.", is_a=["series"])
    assert "get out" in noun_phrases(watched, source="user:ric")
    assert [(f.subject, f.object) for f in parse_facts(show, "user:ric")] == [("breaking bad", "show")]


# ── Trust ─────────────────────────────────────────────────────────────────────

def _graph_rows(chat, subject):
    return {r["target_name"]: r for r in _relations(chat)
            if r["source_name"].lower() == subject and r["relation"] == "is_a"}


def test_one_offhand_web_mention_is_kept_but_not_used(chat):
    from brain.cognition.knowledge_graph import get_neighbors, observe
    text = "In that year the company was a subsidiary."
    observe(text, source="web:https://a.org/1")
    assert _graph_rows(chat, "company")["subsidiary"]["confidence"] < 0.5
    assert get_neighbors("company") == []
    observe(text, source="web:https://a.org/2")              # same site: still one source
    assert get_neighbors("company") == []
    observe(text, source="web:https://b.net/x")              # a second, independent one
    assert [n["entity"]["name"] for n in get_neighbors("company")] == ["subsidiary"]


def test_his_own_notes_never_confirm_anything(chat):
    from brain.cognition.knowledge_graph import get_neighbors, observe
    for _ in range(20):
        observe("Tea is a mineral.", source="long_memory_heuristic")
    assert get_neighbors("tea") == []


def test_a_contradiction_is_flagged_and_does_not_replace_what_he_was_told(chat):
    from brain.cognition.knowledge_graph import get_neighbors, observe
    chat("star wars is a tv show")
    observe("Star Wars is a village in Kent.", source="web:https://a.org/1")
    rows = _graph_rows(chat, "star wars")
    assert rows["tv show"]["confidence"] >= 0.9
    assert rows["village"]["clash"] == "star wars is_a tv show"
    assert [n["entity"]["name"] for n in get_neighbors("star wars")] == ["tv show"]


def test_a_person_confirms_a_weak_fact(chat):
    from brain.cognition.knowledge_graph import observe
    observe("In that year the panda was a symbol.", source="web:https://a.org/1")
    chat("the panda is a symbol")
    row = _graph_rows(chat, "panda")["symbol"]
    assert row["source"] == "user:ric" and row["confidence"] >= 0.9
