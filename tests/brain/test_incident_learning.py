# Run 14: the Python tool failed nine times with one error, up to two hours apart, and
# nothing in Orrin read the incident log.
import json

import pytest

from brain.agency import tool_runner
from brain.behavior.tools import toolkit
from brain.cog_memory import long_memory, working_memory
from brain.cognition import incident_review as ir
from brain.control_signals.reward_signals import impossibility as imp
from brain.utils import error as err
from brain.utils.error_router import catch_and_route

TOOL = "execute_python_code"


@pytest.fixture
def seen(tmp_path, monkeypatch):
    monkeypatch.setattr(ir, "INCIDENTS_FILE", tmp_path / "incidents.jsonl")
    monkeypatch.setattr(err, "INCIDENTS_FILE", tmp_path / "incidents.jsonl")
    monkeypatch.setattr(ir, "_STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(imp, "_FILE", tmp_path / "impossible.json")
    monkeypatch.setattr(imp, "_tool_strikes", {})
    out = {"wm": [], "lm": [], "runs": 0}
    monkeypatch.setattr(working_memory, "update_working_memory", lambda e, **k: out["wm"].append(e))
    monkeypatch.setattr(tool_runner, "update_working_memory", lambda e, **k: out["wm"].append(e))
    monkeypatch.setattr(long_memory, "update_long_memory", lambda c, **k: out["lm"].append((c, k)))

    def broken(*a, **k):
        out["runs"] += 1
        raise PermissionError(13, "Permission denied", f"/x/brain/tmp{out['runs']}ab.py")

    monkeypatch.setattr(toolkit, "run_python", broken)
    return out


def test_a_tool_that_reports_failure_is_not_called_a_success(seen):
    r = tool_runner.dispatch(TOOL, "print(1)")
    assert r["success"] is False and "Permission denied" in r["output"]
    assert tool_runner.decide_to_run_code({})["changed"] is False


def test_the_second_identical_failure_rests_the_tool_and_he_is_told(seen):
    tool_runner.dispatch(TOOL, "print(1)")
    assert not imp.is_impossible(TOOL)
    tool_runner.dispatch(TOOL, "print(1)")
    assert imp.is_impossible(TOOL)
    assert any("keeps failing the same way" in str(e) for e in seen["wm"])
    out = tool_runner.decide_to_run_code({})
    assert seen["runs"] == 2 and out["impossible"] is True


def test_run_14s_nine_failures_would_have_been_four(seen, monkeypatch):
    minutes = [0, 15.6, 34.4, 77.3, 168.3, 203.6, 332.5, 346.2, 394.2]   # as they happened
    clock = [0.0]
    monkeypatch.setattr(imp.time, "time", lambda: 1e9 + clock[0])
    for m in minutes:
        clock[0] = m * 60
        tool_runner.dispatch(TOOL, "print(1)")
    assert seen["runs"] == 4


def test_a_repaired_tool_comes_back_and_the_count_restarts(seen, monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(imp.time, "time", lambda: 1e9 + clock[0])
    for _ in range(2):
        tool_runner.dispatch(TOOL, "print(1)")
    clock[0] = imp._TOOL_REPROBE_S + 1
    monkeypatch.setattr(toolkit, "run_python",
                        lambda *a, **k: {"ok": True, "stdout": "1", "stderr": "", "returncode": 0})
    assert tool_runner.dispatch(TOOL, "print(1)")["success"] is True
    assert not imp.is_impossible(TOOL) and TOOL not in imp._tool_strikes


def test_a_bad_path_he_asked_for_does_not_cost_him_the_tool(seen):
    @catch_and_route("tool", return_on_error=lambda e: {"success": False})
    def read_thing(path):
        return open(path).read()

    for _ in range(4):
        read_thing("/no/such/file.txt")
    assert not imp.is_impossible("read_thing")


def test_the_review_writes_one_memory_and_again_only_on_doubling(seen):
    def fail(n, start):
        with ir.INCIDENTS_FILE.open("a") as fh:
            for i in range(start, start + n):
                fh.write(json.dumps({"ts": f"2026-11-03T04:00:{i:02d}Z", "phase": "tool", "type": "PermissionError",
                                     "msg": f"[Errno 13] Permission denied: '/x/brain/tmp{i}qz.py'",
                                     "extra": {"fn": TOOL}}) + "\n")
    fail(1, 0)
    assert ir.review_incidents() == 0
    fail(1, 1)
    assert ir.review_incidents() == 1
    fail(1, 2)
    assert ir.review_incidents() == 0
    fail(1, 3)
    assert ir.review_incidents() == 1
    assert [("2 times" in seen["lm"][0][0]), ("4 times" in seen["lm"][1][0])] == [True, True]
    assert all(k["event_type"] == "failure_pattern" for _, k in seen["lm"])
