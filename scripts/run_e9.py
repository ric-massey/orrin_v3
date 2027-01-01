#!/usr/bin/env python3
"""Run E9 (does experience make him better on held-out situations?) and E6.

    .venv/bin/python scripts/run_e9.py [--split heldout|dev] [--seeds 5] [--out report.json]

Runs in a scratch data dir (never brain/data). Tune on dev only. See
brain/eval/e9_experience.py for the arms and the pass rule.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

_scratch = Path(tempfile.mkdtemp(prefix="orrin-e9-"))
for k in ("DATA", "LOGS", "THINK", "STATE"):
    os.environ[f"ORRIN_{k}_DIR"] = str(_scratch / k.lower())
os.environ.setdefault("ORRIN_KEYRING", "0")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from brain.eval import e9_experience as e9  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="heldout", choices=("heldout", "dev"))
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--out")
    a = ap.parse_args()
    report = e9.run(split=a.split, seeds=a.seeds)
    print(e9.summary(report))
    if a.out:
        Path(a.out).write_text(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
