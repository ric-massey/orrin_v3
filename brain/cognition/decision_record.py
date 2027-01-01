# brain/cognition/decision_record.py
#
# The shared record of decisions and the reasons given for them, one JSON row each:
#   {ts, kind, verdict: "chose"|"declined"|"dropped", subject, text, reasons, ...}
# `text` is the plain sentence the diary prints. Any part of the runtime that makes a
# choice worth explaining writes here; nothing reads it back to make decisions.
from __future__ import annotations

import json
import threading
import time
from typing import Any, Dict, List, Optional

from brain.paths import DECISION_RECORD_FILE
from brain.utils.failure_counter import record_failure
from brain.utils.log import log_activity

_MAX_ROWS = 5000
_REPEAT_S = 3600.0        # the same decline, for the same reasons, is written once an hour
_lock = threading.Lock()
_recent: Dict[str, float] = {}


def note_decision(kind: str, verdict: str, subject: str, text: str,
                  reasons: List[Dict[str, Any]], **extra: Any) -> None:
    """Append one decision. Never raises."""
    now = time.time()
    with _lock:
        if verdict == "declined":
            key = f"{kind}|{text}"
            if now - _recent.get(key, 0.0) < _REPEAT_S:
                return
            for old in [k for k, t in _recent.items() if now - t >= _REPEAT_S]:
                del _recent[old]
            _recent[key] = now
        row = {"ts": round(now, 1), "kind": kind, "verdict": verdict, "subject": subject,
               "text": text, "reasons": reasons, **extra}
        try:
            DECISION_RECORD_FILE.parent.mkdir(parents=True, exist_ok=True)
            with DECISION_RECORD_FILE.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
            if DECISION_RECORD_FILE.stat().st_size > _MAX_ROWS * 1000:
                lines = DECISION_RECORD_FILE.read_text("utf-8").splitlines()[-_MAX_ROWS // 2:]
                DECISION_RECORD_FILE.write_text("\n".join(lines) + "\n", "utf-8")
        except Exception as exc:
            record_failure("decision_record.note_decision", exc)
    log_activity(f"[decision] {text}")


def recent_decisions(kind: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
    """The latest decisions, oldest first."""
    if not DECISION_RECORD_FILE.exists():
        return []
    out: List[Dict[str, Any]] = []
    for line in DECISION_RECORD_FILE.read_text("utf-8", errors="replace").splitlines():
        try:
            row = json.loads(line)
        except ValueError:  # intentional: skip a torn line
            continue
        if isinstance(row, dict) and (kind is None or row.get("kind") == kind):
            out.append(row)
    return out[-limit:]
