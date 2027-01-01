# What he read in an earlier life is kept through a reset and read again, once, at birth,
# by the same parser a live page read uses. A full knowledge graph must not crash it.
import json

import pytest

from brain.cognition import knowledge_graph_core as kgc
from brain.cognition import past_reading as pr

PAGE = ("Tide - Wikipedia Jump to content From Wikipedia, the free encyclopedia "
        "For other uses, see Tide (disambiguation). This article needs additional citations "
        "for verification. Tides are the rise and fall of sea levels caused by the Moon [ 1 ]. "
        "A tide is a periodic change in water level. {{Infobox ocean |wt=}} The Moon pulls on "
        "the oceans and the water follows it around the planet every day.")
LIST = "Mercury - Wikipedia Jump to content Mercury may refer to: Mercury (planet), Mercury (element)."


@pytest.fixture()
def life(tmp_path, monkeypatch):
    monkeypatch.setattr(pr, "PAST_READING_FILE", tmp_path / "carried" / "past_reading.jsonl")
    monkeypatch.setattr(pr, "_DONE_FILE", tmp_path / "past_reading_read.json")
    monkeypatch.setattr(kgc, "KNOWLEDGE_GRAPH_FILE", tmp_path / "knowledge_graph.json")
    art = tmp_path / "artifacts"
    for goal, docs in {"g1": [("https://en.wikipedia.org/wiki/Tide", PAGE),
                              ("https://en.wikipedia.org/wiki/Mercury", LIST)],
                       "g2": [("https://en.wikipedia.org/wiki/Tide", PAGE)]}.items():
        (art / goal).mkdir(parents=True)
        listing = []
        for n, (url, text) in enumerate(docs, 1):
            (art / goal / f"doc_{n:02d}.txt").write_text(text)
            listing.append({"url": url, "path": f"/elsewhere/{goal}/doc_{n:02d}.txt"})
        (art / goal / "s_x_docs.json").write_text(json.dumps({"docs": listing}))
    return tmp_path


def test_a_page_is_kept_once_without_its_furniture(life):
    assert pr.save(life / "artifacts") == 1                         # Tide; Mercury is a list
    assert pr.save(life / "artifacts") == 0
    rows = [json.loads(line) for line in pr.PAST_READING_FILE.read_text().splitlines()]
    assert [r["title"] for r in rows] == ["Tide"]
    text = rows[0]["text"]
    assert text.startswith("Tides are the rise and fall of sea levels caused by the Moon")
    for junk in ("see Tide", "citations", "{{", "[ 1 ]", "Jump to content"):
        assert junk not in text


def test_it_is_read_into_the_graph_once_per_life(life):
    pr.save(life / "artifacts")
    assert pr.reread() == 1
    assert pr.reread() == 0
    names = {e["name"].lower() for e in kgc._load_graph()["entities"].values()}
    assert "tide" in names or "tides" in names
    pr._DONE_FILE.write_text("{}")                                  # what reset leaves
    assert pr.reread() == 1


def test_a_full_graph_keeps_the_fact_it_just_added():
    # Run 14 never filled the graph; re-reading 950 pages did, and 184 of them crashed
    # when a new weak entity was evicted by its own arrival.
    g = {"entities": {}, "relations": []}
    for i in range(kgc._ENTITY_CAP):
        kgc._add_entity_inplace(g, f"Settled thing {i}", confidence=0.9)
    eid = kgc._add_entity_inplace(g, "Brand new idea", confidence=0.2)
    assert eid in g["entities"]
    assert len(g["entities"]) <= kgc._ENTITY_CAP


def test_reset_keeps_what_is_carried():
    import reset_orrin
    path = reset_orrin.DATA_DIR / "carried" / "past_reading.jsonl"
    assert reset_orrin._is_recognized(path, hard=True)
