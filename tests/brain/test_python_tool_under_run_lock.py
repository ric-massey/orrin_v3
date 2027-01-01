# Run 14: execute_python_code failed 9 times out of 9 with "Permission denied:
# brain/tmpXXXX.py". It wrote its script into brain/, which orrin_run_lock.sh makes
# read-only while he is alive. The script must never touch the source tree.
import tempfile
from pathlib import Path

import pytest

from brain.agency.tool_runner import _pick_tool_from_context
from brain.behavior.tools.toolkit import execute_python_code
from brain.paths import ROOT_DIR
from brain.think import sandbox_runner

WHERE = "import os; print(os.path.abspath(__file__)); print(os.getcwd())"


@pytest.fixture
def locked_source_tree(monkeypatch):
    """Refuse temp files under brain/ the way the lock does. (chmod can't stand in for
    it: the suite may run as root, which ignores permission bits.)"""
    real = tempfile.NamedTemporaryFile

    def guarded(*args, dir=None, **kwargs):
        if dir and Path(dir).resolve().is_relative_to(ROOT_DIR.resolve()):
            raise PermissionError(13, "Permission denied", str(dir))
        return real(*args, dir=dir, **kwargs)

    monkeypatch.setattr(sandbox_runner.tempfile, "NamedTemporaryFile", guarded)


def test_the_tool_runs_while_the_source_tree_is_locked(locked_source_tree):
    res = execute_python_code(WHERE)
    assert res["success"], res["stderr"]
    script, cwd = (Path(line).resolve() for line in res["output"].splitlines())
    assert not script.is_relative_to(ROOT_DIR.resolve())
    assert not cwd.is_relative_to(ROOT_DIR.resolve())
    assert not script.parent.exists()   # scratch folder cleaned up


def test_an_explicit_cwd_is_where_it_runs_not_where_the_script_goes(locked_source_tree):
    res = execute_python_code(WHERE, cwd=str(ROOT_DIR))
    assert res["success"], res["stderr"]
    script, cwd = (Path(line).resolve() for line in res["output"].splitlines())
    assert cwd == ROOT_DIR.resolve() and not script.is_relative_to(cwd)


def test_a_goal_title_with_quotes_does_not_break_the_script():
    title = "Compute what's behind \"energy\""
    call = _pick_tool_from_context({"committed_goal": {"title": title}, "working_memory": []})
    assert call and call["tool"] == "execute_python_code"
    res = execute_python_code(call["args"])
    assert res["success"], res["stderr"]
    assert title in res["output"]
