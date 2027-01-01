# The diary translates records he already keeps. It must not invent, repeat itself, or
# feed back into him.
import json
import re
from pathlib import Path

from brain.cognition import diary

H = 3600.0
T0 = 1_800_000_000 - 1_800_000_000 % H


def _life(d: Path) -> Path:
    def w(name, rows):
        (d / name).write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    w("voice_transcript.jsonl", [
        {"kind": "intent", "text": "Understand tides", "ts": T0 + 60},
        {"kind": "intent", "text": "Make things", "ts": T0 + 1860},
        {"kind": "closeout", "text": "Answered: What actually is Tide, beyond the mentions I keep seeing? — the rise and fall of sea levels", "ts": T0 + 300},
        {"kind": "speech", "text": "tides follow the moon", "ts": T0 + 400},
        {"kind": "speech", "text": "tides follow the moon", "ts": T0 + 500},
        {"kind": "felt", "text": "a strong sense of curiosity", "ts": T0 + 100}])
    w("incidents.jsonl", [{"ts": T0 + 900, "phase": "tool", "type": "PermissionError",
                           "msg": "[Errno 13] Permission denied: '/x/brain/tmpab12.py'",
                           "extra": {"fn": "execute_python_code"}}])
    w("failures.jsonl", [{"ts": T0 + 2 * H + 5, "site": "goal_failure", "title": "Understand sand", "reason": "ran out of tries"}])
    w("resource_history.jsonl", [{"ts": T0 + i, "states": ["clear"], "last_fn": "look_outward"} for i in range(5)])
    (d / "comp_goals.json").write_text(json.dumps([{"title": "Understand tides", "completed_timestamp": "2027-01-15T08:00:00Z"}]))
    return d


def test_an_hour_reads_as_what_happened(tmp_path):
    text = diary.write_hour(diary.Records(_life(tmp_path)), T0, T0 + H)
    assert "“Understand tides” (30 min)" in text and "“Make things” (29 min)" in text
    assert "Tide — the rise and fall of sea levels" in text
    assert text.count("tides follow the moon") == 1 and "(×2)" in text
    assert "execute_python_code: PermissionError: Permission denied" in text
    assert "look outward (5)" in text


def test_an_empty_hour_says_so_and_a_failure_keeps_its_reason(tmp_path):
    rec = diary.Records(_life(tmp_path))
    # Hour 4: nothing at all was recorded.
    assert "No records" in diary.write_hour(rec, T0 + 3 * H, T0 + 4 * H)
    assert "Understand sand — ran out of tries" in diary.write_hour(rec, T0 + 2 * H, T0 + 3 * H)


def test_a_goal_is_not_held_after_his_last_record(tmp_path):
    (tmp_path / "voice_transcript.jsonl").write_text(json.dumps({"kind": "intent", "text": "Understand tides", "ts": T0}))
    (tmp_path / "resource_history.jsonl").write_text(json.dumps({"ts": T0 + 120, "states": ["clear"], "last_fn": "x"}))
    assert "“Understand tides” (2 min)" in diary.write_life(tmp_path)


def test_each_finished_hour_is_written_once(tmp_path, monkeypatch):
    _life(tmp_path)
    monkeypatch.setattr(diary, "DATA_DIR", tmp_path)
    monkeypatch.setattr(diary, "DIARY_FILE", tmp_path / "diary.txt")
    monkeypatch.setattr(diary, "_STATE_FILE", tmp_path / "diary_state.json")
    assert diary.write_due_entries(now=T0 + 0.5 * H) == 0     # hour not over yet
    assert diary.write_due_entries(now=T0 + 1.1 * H) == 1
    assert diary.write_due_entries(now=T0 + 1.5 * H) == 0
    assert diary.write_due_entries(now=T0 + 3.2 * H) == 2
    text = (tmp_path / "diary.txt").read_text()
    assert text.count("Translated from his own records") == 1
    assert len(re.findall(r"–\d\d:\d\d$", text, re.M)) == 3


def test_a_damaged_record_does_not_stop_the_rest(tmp_path):
    _life(tmp_path)
    (tmp_path / "comp_goals.json").write_text("{not json")
    with (tmp_path / "voice_transcript.jsonl").open("a") as fh:
        fh.write('{"kind": "speech", "te')
    assert "Tide —" in diary.write_life(tmp_path)


def test_nothing_in_orrin_reads_the_diary_back():
    brain = Path(diary.__file__).resolve().parents[1]
    readers = {str(p.relative_to(brain)) for p in brain.rglob("*.py")
               if "cognition.diary" in p.read_text(encoding="utf-8", errors="replace")}
    assert readers == {"loop/maintenance.py"}


def test_a_daemon_finished_goal_is_dated_and_reaches_the_diary(tmp_path, monkeypatch):
    # Run 14 archived 84 daemon-finished research goals with no completion time, so the
    # diary (and the evaluator) never saw them finish.
    import time
    from types import SimpleNamespace
    import brain.goal_io as gio
    import brain.paths as paths
    from brain.cognition import epistemic_closeout as ec
    monkeypatch.setattr(paths, "COMPLETED_GOALS_FILE", tmp_path / "comp_goals.json")
    monkeypatch.setattr(gio, "_DAEMON_STAMPED", type(gio._DAEMON_STAMPED)(maxlen=10))
    goal = SimpleNamespace(id="g1", title="Understand tides more deeply", kind="research",
                           spec={"question": "What actually is Tide, beyond the mentions I keep seeing?"})
    monkeypatch.setattr(gio, "_api_ref", SimpleNamespace(get_goal=lambda gid: goal))
    monkeypatch.setattr(ec, "_is_understanding_goal", lambda g: True)
    monkeypatch.setattr(ec, "stamp_closeout", lambda g: True)
    before = time.time()
    gio._stamp_daemon_completion({"goal_id": "g1"})
    rec = json.loads((tmp_path / "comp_goals.json").read_text())[-1]
    assert rec["completed_timestamp"]
    rows = diary.Records(tmp_path).completed
    assert len(rows) == 1 and rows[0][0] >= before - 1
    start = rows[0][0] - rows[0][0] % H
    assert "Understand tides more deeply" in diary.write_hour(diary.Records(tmp_path), start, start + H)
