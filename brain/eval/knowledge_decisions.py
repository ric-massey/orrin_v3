"""The shared record of decisions that something learned had a say in (BUGS #8).

Every knowledge -> action route writes here, so "informed", "changed" and "changed,
and better" mean the same thing for all of them. `pick_with` is what was done with
the knowledge, `pick_without` what the same code would have done without it, and
`changed` is computed from the two rather than claimed by the caller.

Append-only: an outcome that becomes known later is its own line and is joined on
read. `better` compares with the counterfactual (True / False), or is None when the
outcome was seen but cannot be compared.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from brain.paths import KNOWLEDGE_DECISIONS_FILE
from brain.utils.failure_counter import record_failure
from brain.utils.json_utils import cap_jsonl

ROUTES = ("code_run", "selector_answer", "selector_label", "selector_expectation",
          "research_topic", "prediction", "speech")

_MAX_LINES = 60_000
_MAX_BYTES = 30_000_000
_TEXT = 240
_PICK = 1000
_lock = threading.Lock()


def _append(row: Dict[str, Any]) -> bool:
    path = Path(KNOWLEDGE_DECISIONS_FILE)
    try:
        with _lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
            cap_jsonl(path, max_lines=_MAX_LINES, max_bytes=_MAX_BYTES)
        return True
    except OSError as exc:
        record_failure("knowledge_decisions.append", exc)
        return False


def record_decision(route: str, source: str, pick_with: Any, pick_without: Any,
                    detail: str = "") -> Optional[str]:
    """Record one informed decision; returns its id for `record_outcome`."""
    if route not in ROUTES:
        raise ValueError(f"unknown knowledge route: {route}")
    did = uuid.uuid4().hex[:12]
    a, b = str(pick_with)[:_PICK], str(pick_without)[:_PICK]
    ok = _append({"id": did, "ts": time.time(), "route": route, "source": str(source)[:_TEXT],
                  "pick_with": a, "pick_without": b, "changed": a != b,
                  "detail": detail[:_TEXT]})
    return did if ok else None


def record_outcome(decision_id: Optional[str], better: Optional[bool], detail: str = "") -> None:
    """What came of a recorded decision, compared with its counterfactual."""
    if decision_id:
        _append({"outcome_of": decision_id, "ts": time.time(), "better": better,
                 "detail": detail[:_TEXT]})


def read_decisions(path: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Every decision, oldest first, with its latest `outcome` joined (None if unknown)."""
    p = Path(path or KNOWLEDGE_DECISIONS_FILE)
    rows: Dict[str, Dict[str, Any]] = {}
    if not p.exists():
        return []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            row = json.loads(line)
        except ValueError:   # intentional: a line cut off by a hard stop
            continue
        if not isinstance(row, dict):
            continue
        if "outcome_of" in row:
            if row["outcome_of"] in rows:
                rows[row["outcome_of"]]["outcome"] = {"better": row.get("better"),
                                                      "detail": row.get("detail", "")}
        elif row.get("id"):
            rows[row["id"]] = {**row, "outcome": None}
    return list(rows.values())


def route_counts(rows: Iterable[Dict[str, Any]]) -> Dict[str, Dict[str, int]]:
    """Per route: informed / changed / changed_better / changed_worse. A changed
    decision whose outcome is unknown or not comparable is in neither of the last two."""
    out = {r: {"informed": 0, "changed": 0, "changed_better": 0, "changed_worse": 0}
           for r in ROUTES}
    for row in rows:
        c = out.setdefault(str(row.get("route")), {"informed": 0, "changed": 0,
                                                   "changed_better": 0, "changed_worse": 0})
        c["informed"] += 1
        if row.get("changed"):
            c["changed"] += 1
            better = (row.get("outcome") or {}).get("better")
            if better is not None:
                c["changed_better" if better else "changed_worse"] += 1
    return out
