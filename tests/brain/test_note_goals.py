# Run 14: ten "Leave Ric a note about X" goals completed and none had left a note.
# Two closed on a sandbox maths check, eight on a summary filed only in the ledger.
import json

import pytest

from brain import paths
from brain.agency import effect_ledger
from brain.cognition import leave_note as ln
from brain.cognition import produce_and_check as pc
from brain.cognition.planning import goal_satiety, note_goals
from brain.cognition.planning.env_snapshot import apply_milestone_updates
from brain.cognition.planning.goal_comprehension import hydrate_goal_model
from brain.cognition.planning.goal_outcomes import mark_goal_completed
from brain.cognition.planning.satiety_note import write_learned_note
from brain.cognition.planning.step_execution import _result_is_real, execute_step_action

MATHS = ("[world_perception] From searching 'mathematics': Mathematics is a field of study that "
         "discovers and organizes methods, theories and theorems")
RELATIVITY = ("[world_perception] From searching 'general relativity': General relativity describes "
              "gravity as the curvature of spacetime by mass and energy")


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Private outbox, ledger and long memory; returns a setter for the memory."""
    monkeypatch.setattr(paths, "NOTES_FILE", tmp_path / "notes.json")
    monkeypatch.setattr(paths, "LONG_MEMORY_FILE", tmp_path / "long_memory.json")
    monkeypatch.setattr(effect_ledger, "EFFECT_LEDGER_FILE", tmp_path / "ledger.jsonl")
    monkeypatch.setattr(ln, "recent_claims_finding", lambda scan=12, about="": None)
    effect_ledger.reset_for_tests()

    def remember(*texts):
        paths.LONG_MEMORY_FILE.write_text(json.dumps([{"content": t} for t in texts]))

    remember()
    yield remember
    effect_ledger.reset_for_tests()


def _goal(topic="mathematics", gid="g_note"):
    # What commitment.py's re-mint leaves behind: a title, no description or flags.
    return hydrate_goal_model({"id": gid, "title": f"Leave Ric a note about {topic}",
                               "source": "commitment", "driven_by": "will", "status": "pending"})


def test_a_reminted_title_alone_plans_the_note():
    g = _goal()
    assert g["requires_artifact"] is True
    assert [s["action"]["function"] for s in g["plan"]] == ["leave_note"]
    assert [m["text"] for m in g["milestones"]] == ["A note about 'mathematics' was left for Ric."]


def test_a_sandbox_check_does_not_touch_a_note_goal(world):
    g = _goal()
    assert not pc.is_verifiable_goal(g)
    assert pc.produce_and_check({"committed_goal": g})["changed"] is False
    # Even with a check already on its record, as in Run 14.
    effect_ledger.record_effect("tool_run_effect", "[produce_and_check goal=g_note :math]\n" + "\n".join(
        f"assert sum(range({n})) == {n * (n - 1) // 2}, 'triangular number {n}'" for n in range(5, 15))
        + "\nprint('CHECK_PASS')", goal_id="g_note")
    assert effect_ledger.has_effect_kind("g_note", "tool_run_effect")
    assert goal_satiety.is_sated(g) == (False, "awaiting_note")
    mark_goal_completed(g, context={"committed_goal": g}, satiety_close=True)
    assert g["status"] == "pending"


def test_a_ledger_summary_is_not_a_note(world):
    g = _goal("taste")
    ctx = {"committed_goal": g, "working_memory": [
        {"content": f"[research] taste fact number {i}: taste buds sense sweet and bitter"} for i in range(3)]}
    assert write_learned_note(g, ctx) is False
    mark_goal_completed(g, context=ctx, satiety_close=True)
    assert g["status"] == "pending"


def test_a_delivered_note_about_the_topic_closes_it(world):
    world(MATHS, RELATIVITY)   # the newest finding is about something else
    g = _goal()
    ctx = {"committed_goal": g}
    assert ln.leave_note(ctx).startswith("Left a note")
    note = json.loads(paths.NOTES_FILE.read_text())[-1]
    assert "mathematics" in note["text"].lower() and "relativity" not in note["text"].lower()
    assert goal_satiety.is_sated(g) == (True, "note_delivered")
    assert apply_milestone_updates(ctx) == 1
    mark_goal_completed(g, context=ctx, satiety_close=True)
    assert g["status"] == "completed"


def test_the_plan_step_leaves_the_note(world):
    world(MATHS)
    from brain.registry.cognition_registry import COGNITIVE_FUNCTIONS
    COGNITIVE_FUNCTIONS.setdefault("leave_note", {"function": ln.leave_note, "is_cognition": True})
    g = _goal()
    done, _ = execute_step_action("leave_note", {"committed_goal": g}, step_text=g["plan"][0]["step"], goal=g)
    assert done and note_goals.note_delivered(g)


def test_nothing_known_about_the_topic_means_no_note_and_no_close(world):
    world(RELATIVITY)
    g = _goal()
    out = ln.leave_note({"committed_goal": g})
    assert out.startswith("Nothing worth noting") and not _result_is_real(out)
    assert not paths.NOTES_FILE.exists() and not note_goals.note_delivered(g)


@pytest.mark.parametrize("change", [
    {"motive": {"goal_id": "g_other"}}, {"delivered": False},
    {"text": "something I found out about general relativity: gravity curves spacetime"},
])
def test_someone_elses_undelivered_or_off_topic_note_does_not_count(world, change):
    note = {"text": "something I found out about mathematics: it studies structure",
            "motive": {"goal_id": "g_note"}, "delivered": True}
    paths.NOTES_FILE.write_text(json.dumps([note]))
    assert note_goals.note_delivered(_goal())
    paths.NOTES_FILE.write_text(json.dumps([{**note, **change}]))
    assert not note_goals.note_delivered(_goal())


def test_other_goals_are_unaffected():
    assert not note_goals.is_note_goal({"title": "Understand mathematics more deeply"})
    assert pc.is_verifiable_goal({"title": "Understand mathematics more deeply"})
