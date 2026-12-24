"""scripts/score_life.py reports knowledge-changed decisions per route (BUGS #8 step 4)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from brain.utils import knowledge_decisions as kd

REPO = Path(__file__).resolve().parents[2]


def test_changed_is_true_exactly_when_the_picks_differ(tmp_path, monkeypatch):
    monkeypatch.setattr(kd, "KNOWLEDGE_DECISIONS_FILE", tmp_path / "k.jsonl")
    for route in kd.ROUTES:
        kd.record_decision(route, "s", "a", "b")
        kd.record_decision(route, "s", "a", "a")
    rows = kd.read_decisions()
    assert len(rows) == 2 * len(kd.ROUTES)
    assert all(r["changed"] == (r["pick_with"] != r["pick_without"]) for r in rows)


def test_the_life_score_counts_each_route(tmp_path, monkeypatch):
    data, wal = tmp_path / "data", tmp_path / "state" / "goals"
    data.mkdir()
    wal.mkdir(parents=True)
    (wal / "wal.log").write_text("")
    (data / "activity_log.txt").write_text("")
    monkeypatch.setattr(kd, "KNOWLEDGE_DECISIONS_FILE", data / "knowledge_decisions.jsonl")
    kd.record_outcome(kd.record_decision("code_run", "concept:x", "skip", "run"), True)
    kd.record_decision("speech", "answer:q", "same", "same")
    q = "What actually is Logic, beyond the mentions I keep seeing?"
    (data / "comp_goals.json").write_text(json.dumps([
        {"question": q, "answered": True, "answer": "Logic is the study of correct reasoning"}, {"question": q}]))
    (data / "drive_expectations.json").write_text(json.dumps({"look_outward:novelty": 0.2}))
    (data / "decision_stats.json").write_text(json.dumps({"probe_code_world": {"count": 1}, "look_outward": {"count": 9}}))
    run = subprocess.run([sys.executable, str(REPO / "scripts" / "score_life.py"), str(tmp_path)],
                         capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stderr[-2000:]
    out = json.loads(run.stdout)
    assert out["K_routes"]["code_run"] == {"informed": 1, "changed": 1, "changed_better": 1, "changed_worse": 0}
    assert out["K_routes"]["speech"]["changed"] == 0
    assert out["K_changed_all_routes"] == 1
    assert out["K_reasks_of_a_confirmed_answer"] == "1 of 2"
    assert out["K_demand_expectation_rows"] == 1
    assert out["K_probe"]["share_of_picks"] == 0.1
