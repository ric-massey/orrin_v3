# Run 14: 211 notes sent, 26 different. Each finding goes to Ric once.
import json

import pytest

from brain import paths
from brain.cognition import intrinsic_generators as ig
from brain.cognition import leave_note as ln

ANTS = "[world_perception] From searching 'ant colonies': Ants coordinate through pheromone trails, not central control"
TIDES = "[world_perception] From searching 'ocean tides': Tides are driven by the gravity of the moon and the sun"


@pytest.fixture
def memory(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "NOTES_FILE", tmp_path / "notes.json")
    monkeypatch.setattr(paths, "LONG_MEMORY_FILE", tmp_path / "lm.json")
    monkeypatch.setattr(ln, "recent_claims_finding", lambda scan=12, about="": None)

    def remember(*texts):
        paths.LONG_MEMORY_FILE.write_text(json.dumps([{"content": t} for t in texts]))
    return remember


def _sent():
    return [n["text"] for n in json.loads(paths.NOTES_FILE.read_text())]


def test_he_moves_on_to_the_next_finding_then_stops(memory):
    memory(TIDES, ANTS)
    outs = [ln.leave_note({}) for _ in range(4)]
    assert [o.startswith("Left a note") for o in outs] == [True, True, False, False]
    assert "pheromone" in _sent()[0] and "gravity" in _sent()[1]


def test_a_new_finding_goes_out_again(memory):
    memory(ANTS)
    ln.leave_note({})
    memory(ANTS, TIDES)
    assert ln.leave_note({}).startswith("Left a note")
    assert len(_sent()) == 2


def test_the_same_finding_cut_shorter_is_still_the_same():
    a = "something I found out about formal logic: theorems are two theorems of mathematical logic that are concerned with the limits of provability in formal"
    b = "something I found out about formal logic: theorems are two theorems of mathematical logic that are concerned with the li"
    assert ln._finding_key(a) == ln._finding_key(b)
    assert ln._finding_key(a) != ln._finding_key("something I found out about formal logic: it is the study of valid inference")


def test_an_undelivered_note_can_be_tried_again(memory):
    memory(ANTS)
    ln.leave_note({})
    notes = json.loads(paths.NOTES_FILE.read_text())
    paths.NOTES_FILE.write_text(json.dumps([{**n, "delivered": False} for n in notes]))
    assert ln.leave_note({}).startswith("Left a note")


def test_no_note_goal_for_something_already_told(memory):
    memory(ANTS)
    lm = [{"content": ANTS}]
    assert ig._contact_goals({}, lm)[0]["title"].startswith("Leave Ric a note")
    ln.leave_note({})
    assert ig._contact_goals({}, lm) == []
