# Run 14's text, read by the shared parser. The excerpts in tests/fixtures/run14_parser
# are the sentences that produced that life's junk: "world is_a customarily",
# "machine is_a moderate", concepts named external/untrusted/source, and research
# topics such as "may specifically" and "Often these".
import json
from pathlib import Path

import pytest

from brain.cognition import concept_memory as cm
from brain.cognition import intrinsic_generators as ig
from brain.cognition import knowledge_graph as kg
from brain.cognition import knowledge_graph_core as kgc
from brain.cognition import world_model as wm
from brain.utils.nlp_model import get_nlp, parser_available

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "run14_parser"
needs_parser = pytest.mark.skipif(not parser_available(), reason="requires spaCy en_core_web_sm")
WRAPPER = {"external", "untrusted", "source", "external/untrusted", "wikipedia", "web_research"}
WEB = "https://example.org/a"


def _fixture(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


@pytest.fixture
def stores(tmp_path, monkeypatch):
    """Empty fact stores, and Run 14's memories as the long memory."""
    memory = tmp_path / "long_memory.json"
    memory.write_text(json.dumps(_fixture("long_memory_excerpts.json")), encoding="utf-8")
    monkeypatch.setattr(kgc, "KNOWLEDGE_GRAPH_FILE", tmp_path / "knowledge_graph.json")
    monkeypatch.setattr(wm, "LONG_MEMORY_FILE", memory)
    monkeypatch.setattr(wm, "SYMBOLIC_WORLD_MODEL", tmp_path / "symbolic_world_model.json")
    monkeypatch.setattr(wm, "WORLD_MODEL_BACKUP", tmp_path / "world_model_backup.json")
    monkeypatch.setattr(cm, "_CONCEPTS_PATH", tmp_path / "concepts.json")
    monkeypatch.setattr(wm, "CONCEPTS_FILE", tmp_path / "concepts.json", raising=False)
    monkeypatch.setattr("brain.paths.LONG_MEMORY_FILE", memory)
    try:
        from brain.cognition.language import known_names
        monkeypatch.setattr(known_names, "KNOWLEDGE_GRAPH_FILE", tmp_path / "knowledge_graph.json")
        monkeypatch.setattr(known_names, "CONCEPTS_FILE", tmp_path / "concepts.json")
    except ImportError:
        pass
    cm._invalidate()
    yield tmp_path
    cm._invalidate()


def _world(stores):
    return json.loads((stores / "symbolic_world_model.json").read_text())


def _graph(stores):
    return json.loads((stores / "knowledge_graph.json").read_text())


def _bad_object(phrase):
    """An is_a object that is not a noun phrase, judged in a plain sentence."""
    doc = get_nlp()(f"It is about {phrase}.")
    return not any(t.pos_ in ("NOUN", "PROPN") for t in doc[3:]) or \
        doc[3].pos_ in ("ADV", "DET", "PRON")


@needs_parser
def test_is_a_objects_are_things(stores):
    wm.update_world_model()
    kg.consolidate_from_long_memory()
    objects = [r["object"] for r in _world(stores)["relations"] if r["predicate"] == "is_a"]
    objects += [r["target_name"] for r in _graph(stores)["relations"]
                if r["relation"] == "is_a" and r["source"] != "bootstrap"]
    assert len(objects) >= 5
    assert [o for o in objects if _bad_object(o)] == []


def test_run14_junk_relations_do_not_come_back(stores):
    wm.update_world_model()
    now = {(r["subject"], r["object"]) for r in _world(stores)["relations"]
           if r["predicate"] == "is_a"}
    for pair in (("world", "customarily"), ("mechanics", "quantum"), ("spacetime", "directly"),
                 ("mathematics", "widely"), ("actually", "overdosing"), ("machine", "moderate")):
        assert pair not in now


@needs_parser
def test_typed_relations_outnumber_related_to(stores):
    # Run 14: 116 of 201 relations were the generic related_to.
    kg.consolidate_from_long_memory()
    rels = [r for r in _graph(stores)["relations"] if r["source"] != "bootstrap"]
    assert len(rels) >= 10
    assert sum(r["relation"] == "related_to" for r in rels) / len(rels) < 0.2


def test_wrapper_words_never_become_concepts(stores):
    wm.generate_concepts_from_memories()
    wm.update_world_model()
    names = json.loads((stores / "concepts.json").read_text())
    entities = _world(stores)["entities"]
    assert not WRAPPER & {str(n).lower() for n in names}
    assert not WRAPPER & {str(n).lower() for n in entities}


def test_a_wrapper_cut_in_half_leaves_nothing_behind():
    from brain.cognition.language.parse import clean_text
    text = "[EXTERNAL/UNTRUSTED source=https://example.org/long A cell is a small unit."
    assert clean_text(text) == "A cell is a small unit."


def test_both_concept_writers_share_one_file(stores):
    # Run 14: one writer saved a list, the other needed a dict, so nothing Ric
    # defined could be stored after the first concept pass.
    wm.generate_concepts_from_memories()
    cm.learn("inception", "Inception is a movie about dreams.", is_a=["movie"])
    wm.generate_concepts_from_memories()
    cm._invalidate()                                 # as after a restart
    assert cm.lookup("inception")["is_a"] == ["movie"]


def test_an_old_word_list_is_replaced(stores):
    (stores / "concepts.json").write_text('["external", "logic"]')
    cm.learn("tea", "Tea is a drink.", is_a=["drink"])
    assert cm.lookup("tea") and cm.lookup("external") is None


@pytest.fixture
def run14_claims(tmp_path, monkeypatch):
    for i, claims in enumerate(_fixture("claims.json")):
        d = tmp_path / "artifacts" / f"g_{i:02d}"
        d.mkdir(parents=True)
        (d / "claims.json").write_text(json.dumps(claims), encoding="utf-8")
    monkeypatch.setattr("brain.paths.GOALS_DIR", tmp_path)


@needs_parser
def test_neighbour_topics_start_with_a_real_word(run14_claims):
    topics = ig._neighbour_topics()
    assert len(topics) >= 5
    starts_badly = []
    for t in topics:
        first = get_nlp()(f"This page is about {t}.")[4]
        if first.pos_ in ("PRON", "DET", "AUX") or (
                first.pos_ == "VERB" and first.tag_ not in ("VBG", "VBN")):
            starts_badly.append(t)
    assert starts_badly == []


@pytest.mark.parametrize("fragment", [
    "study found that there", "may specifically", "Often these", "He repeatedly", "they",
    "Below", "All names", "attempts", "structures", "you end up showing", "subjective experiences which"])
def test_run14_fragments_are_not_topics(fragment):
    from brain.cognition.language.parse import topic_phrase
    assert topic_phrase(fragment) is None


@needs_parser
def test_leading_determiners_are_dropped():
    from brain.cognition.language.parse import topic_phrase
    assert topic_phrase("The gustatory cortex") == "gustatory cortex"
    assert topic_phrase("this quantum computer") == "quantum computer"
    assert topic_phrase("Make things") is None       # his own aspiration title


@needs_parser
def test_a_claim_is_about_its_subject():
    from goals.handlers.research_claims import _extract_claims
    from goals.model import Goal
    goal = Goal(id="g", title="Understand taste", kind="research", spec={"question": "What is taste?"})
    text = ("One 2010 study found that there is a taste receptor for fat. "
            "Often these are taste buds that people ignore. "
            "The gustatory cortex is the brain area for taste.")
    subjects = [r["subject"] for r in _extract_claims(goal, [("web", text)])["relations"]]
    assert subjects == ["gustatory cortex"]


# ── Without the model ─────────────────────────────────────────────────────────

@pytest.fixture
def no_model(monkeypatch):
    from brain.cognition.language import parse
    from brain.utils import nlp_model
    monkeypatch.setattr(nlp_model, "_nlp", None)
    monkeypatch.setattr(nlp_model, "_tried", True)
    parse._doc.cache_clear()
    yield
    parse._doc.cache_clear()


def test_without_the_model_he_finds_less_and_never_junk(stores, no_model):
    from brain.cognition.language.parse import parse_facts
    assert [(f.subject, f.object) for f in parse_facts("A cell is a small unit of life.")] == \
        [("cell", "small unit")]
    for junk in ("The world is customarily viewed as everything.", "Mathematics is widely used.",
                 "The host machine is moderate.", "This is a test.", "Is tea a drug?"):
        assert parse_facts(junk) == []
    wm.update_world_model()
    kg.consolidate_from_long_memory()
    for r in _world(stores)["relations"]:
        assert r["object"].split()[0] not in ("customarily", "quantum", "directly", "widely")


def test_a_name_that_opens_the_sentence_is_its_subject():
    """The tagger reads "Holly is a plant" as an adverb and a verb."""
    from brain.cognition.language.parse import parse_facts
    assert [(f.subject, f.object) for f in parse_facts("Holly is a genus of flowering plants.", "web:wikipedia")] \
        == [("Holly", "genus of flowering plants")]
    assert parse_facts("Here is a plant.", "web:wikipedia") == []
