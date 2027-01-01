# The sentence model is a separate download. Run 14 left no record of whether it was
# loaded, so its absence must be loud: a boot log line, a status file, a push reminder.
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from brain.utils import nlp_model
from brain.utils.json_utils import load_json

ROOT = Path(__file__).resolve().parents[2]
HOOK = ROOT / ".githooks" / "pre-push"


@pytest.fixture
def status_file(tmp_path, monkeypatch):
    p = tmp_path / "parser_status.json"
    monkeypatch.setattr(nlp_model, "PARSER_STATUS_FILE", p)
    return p


def test_a_missing_model_is_logged_and_recorded(status_file, monkeypatch):
    from brain.utils import log
    lines = []
    monkeypatch.setattr(log, "log_error", lambda m, *a, **k: lines.append(m))
    monkeypatch.setattr(nlp_model, "_nlp", None)
    monkeypatch.setattr(nlp_model, "_tried", False)
    monkeypatch.setattr(nlp_model, "_error", "")
    monkeypatch.setattr(nlp_model, "MODEL_NAME", "no_such_model")
    nlp_model.check_and_record()
    assert load_json(status_file, default_type=dict)["loaded"] is False
    assert any("PARSER MISSING" in x and "spacy download" in x for x in lines)


@pytest.mark.skipif(not nlp_model.parser_available(), reason="requires spaCy en_core_web_sm")
def test_a_loaded_model_is_recorded(status_file):
    nlp_model.check_and_record()
    assert load_json(status_file, default_type=dict)["loaded"] is True


def test_boot_runs_the_check(monkeypatch):
    from brain.loop import boot_checks
    seen = []
    monkeypatch.setattr(nlp_model, "check_and_record", lambda: seen.append(1))
    boot_checks._validate_boot_files()
    assert seen


@pytest.mark.skipif(shutil.which("bash") is None, reason="requires bash")
@pytest.mark.parametrize("present", [True, False])
def test_the_push_hook_warns_and_never_blocks(tmp_path, present):
    fake = tmp_path / ".venv" / "bin" / "python"
    fake.parent.mkdir(parents=True)
    fake.write_text(f"#!/bin/sh\nexit {0 if present else 1}\n")
    fake.chmod(0o755)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    r = subprocess.run(["bash", str(HOOK)], cwd=tmp_path, env=env, capture_output=True, text=True)
    assert r.returncode == 0
    assert ("spacy download en_core_web_sm" in r.stderr) is (not present)
