# brain/cognition/incident_review.py
#
# Reads incidents.jsonl, which nothing in Orrin did before: in Run 14 one tool failed
# nine times with the same error and no part of him saw it. Two readers:
#   notice_incident   as it happens: an error that no change of input would avoid
#                     counts towards the tool becoming impossible (impossibility.py)
#   review_incidents  in the failure review: a repeated error becomes one memory,
#                     written again only when the count has doubled
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

from brain.paths import DATA_DIR, INCIDENTS_FILE
from brain.utils.failure_counter import record_failure
from brain.utils.json_utils import load_json, save_json
from brain.utils.log import log_activity

_STATE_FILE = DATA_DIR / "incident_review_state.json"
_PATTERN_MIN = 2
_TAIL_LINES = 2000

# Errors about the surroundings of the call rather than what was asked of it.
_STANDING = frozenset({"PermissionError", "FileNotFoundError", "NotADirectoryError",
                       "ImportError", "ModuleNotFoundError"})


def _source(ev: Dict[str, Any]) -> str:
    extra = ev.get("extra")
    extra = extra if isinstance(extra, dict) else {}
    name = str(extra.get("fn") or extra.get("action") or "")
    if name:
        return name
    # Older rows carry no name; the first frame below the router has it.
    m = re.search(r"in (?!wrapper\b)(\w+)\n", str(ev.get("trace") or ""))
    return m.group(1) if m else str(ev.get("phase") or "unknown")


def describe_error(ev: Dict[str, Any]) -> str:
    """The error without the part that differs each time (file names, numbers, ids)."""
    msg = str(ev.get("msg") or "").splitlines()[0] if ev.get("msg") else ""
    msg = re.sub(r"(/)([^/'\"\s]+)(?=['\"]|\s|$)", r"\1…", msg)
    msg = re.sub(r"\[Errno \d+\]\s*", "", msg)
    return f"{ev.get('type') or 'Error'}: {re.sub(r'[0-9a-f]{8,}|[0-9]+', '#', msg)}"[:160]


def notice_incident(ev: Dict[str, Any]) -> None:
    """Never raises: this runs inside error handling."""
    try:
        given = ev.get("extra")
        extra: Dict[str, Any] = given if isinstance(given, dict) else {}
        if (ev.get("phase") != "tool" or ev.get("type") not in _STANDING
                or extra.get("own_input")):
            return
        from brain.control_signals.reward_signals.impossibility import note_tool_error
        tool, error = _source(ev), describe_error(ev)
        wait = note_tool_error(tool, error)
        if wait is None:
            return
        from brain.cog_memory.working_memory import update_working_memory
        update_working_memory({
            "content": f"[internal fault] {tool} keeps failing the same way ({error}). "
                       f"Leaving it alone for {wait / 3600:.0f} h, then one more try.",
            "event_type": "internal_fault", "importance": 4, "priority": 3,
        })
        log_activity(f"[incidents] {tool} marked impossible for {wait / 3600:.0f} h: {error}")
    except Exception as exc:
        record_failure("incident_review.notice_incident", exc)


def tool_resting(tool: str) -> str:
    """Why the tool is being left alone right now; "" when it may be tried."""
    from brain.control_signals.reward_signals.impossibility import impossible_reason, is_impossible
    return (impossible_reason(tool) or "repeated errors") if is_impossible(tool) else ""


def tool_worked(tool: str) -> None:
    from brain.control_signals.reward_signals.impossibility import note_possible
    note_possible(tool)


def _read_since(ts: str) -> List[Dict[str, Any]]:
    if not INCIDENTS_FILE.exists():
        return []
    rows = []
    for line in INCIDENTS_FILE.read_text("utf-8", errors="replace").splitlines()[-_TAIL_LINES:]:
        try:
            row = json.loads(line)
        except ValueError:  # intentional: skip a torn line
            continue
        if isinstance(row, dict) and str(row.get("ts") or "") > ts:
            rows.append(row)
    return rows


def review_incidents(context: Optional[Dict[str, Any]] = None) -> int:
    """Turn repeated incidents into failure_pattern memories. Returns how many."""
    try:
        state: Dict[str, Any] = load_json(_STATE_FILE, default_type=dict) or {}
        rows = _read_since(str(state.get("last_ts") or ""))
        if not rows:
            return 0
        known = state.get("patterns")
        seen: Dict[str, Dict[str, Any]] = known if isinstance(known, dict) else {}
        for row in rows:
            source, error = _source(row), describe_error(row)
            p = seen.setdefault(f"{source}|{error}", {"source": source, "error": error,
                                                      "count": 0, "told": 0})
            p["count"] += 1
        written = 0
        from brain.cog_memory.long_memory import update_long_memory
        for p in seen.values():
            if p["count"] < max(_PATTERN_MIN, 2 * p["told"]):
                continue
            update_long_memory(
                f"Failure pattern: {p['source']} has failed {p['count']} times the same way "
                f"— {p['error']}. Trying it again unchanged has not helped.",
                emotion="impasse_signal", event_type="failure_pattern",
                importance=4, priority=3, context=context)
            p["told"] = p["count"]
            written += 1
        state.update(last_ts=max(str(r.get("ts") or "") for r in rows), patterns=seen)
        save_json(_STATE_FILE, state)
        if written:
            log_activity(f"[incidents] {written} repeated error(s) written up from {len(rows)} new incident(s).")
        return written
    except Exception as exc:
        record_failure("incident_review.review_incidents", exc)
        return 0
