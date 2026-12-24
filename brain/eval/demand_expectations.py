# eval/demand_expectations.py
#
# What each action has really done for each drive.
#   - Keeps a per-(action, drive) EMA of the relief observed AFTER the action:
#     motivation/outcome_relief.py measures it (level before minus after, 0 when no
#     outcome came) and calls record_outcome. Until 2026-12-23 nothing called it.
#   - The prediction error, gap = actual - expected, goes to the control signals:
#       gap < -GAP_THRESHOLD  → reward_negative bump  (expected relief did not come)
#       gap >  GAP_THRESHOLD  → reward_positive bump  (more relief than expected)
#   - The selector reads the learned rows as a small bounded term
#     (think/think_utils/selection/knowledge_terms.py).
#
# The expectation file is human-readable JSON: {"action:drive": expected relief}.
from __future__ import annotations

from brain.core.runtime_log import get_logger
import json
import os
import tempfile
import threading
from typing import Any, Dict, Optional
from brain.paths import DATA_DIR
from brain.utils.failure_counter import record_failure

_log = get_logger(__name__)

_EXPECTATIONS_FILE = DATA_DIR / "drive_expectations.json"  # DATA_DIR, so an isolated life keeps its own
_EMA_ALPHA      = 0.15   # learning rate — ~6 observations to update half-weight
_GAP_THRESHOLD  = 0.08   # minimum gap magnitude to trigger an affect response
_AFFECT_SCALE   = 0.30   # max affect bump magnitude (gap=1.0 → 0.30 bump)
# Expectation floor. It must stay below _GAP_THRESHOLD: every mapped function now
# reports here, and one that never relieves its drive would otherwise raise
# reward_negative on each run for the rest of a life. At 0.10 it did exactly that;
# at 0.05 the error fades once the expectation is learned.
_EXPECTATION_FLOOR = 0.05

_lock = threading.Lock()
_cache: Optional[Dict[str, Any]] = None   # {"{action}:{drive}": float}


def _load() -> Dict[str, Any]:
    global _cache
    if _cache is not None:
        return _cache
    try:
        with open(_EXPECTATIONS_FILE, "r", encoding="utf-8") as f:
            _cache = json.load(f)
            if not isinstance(_cache, dict):
                _cache = {}
    except Exception:
        _cache = {}
    return _cache


def _save(data: Dict[str, Any]) -> None:
    _EXPECTATIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.NamedTemporaryFile(
            "w", delete=False, dir=str(_EXPECTATIONS_FILE.parent), encoding="utf-8"
        ) as tmp:
            json.dump(data, tmp, ensure_ascii=False, indent=2)
            tmp.flush()
            os.fsync(tmp.fileno())
            tmp_name = tmp.name
        os.replace(tmp_name, str(_EXPECTATIONS_FILE))
    except Exception as _e:
        record_failure("drive_expectations._save", _e)


def get_expectation(action: str, drive: str) -> float:
    """Return the current expected relief for (action, drive).  Defaults to 0.25."""
    with _lock:
        data = _load()
        return float(data.get(f"{action}:{drive}", 0.25))


def learned_expectations() -> Dict[str, Dict[str, float]]:
    """{drive: {action: expected relief}} for the pairs with at least one outcome."""
    out: Dict[str, Dict[str, float]] = {}
    with _lock:
        for key, value in _load().items():
            action, _, drive = key.rpartition(":")
            if action and isinstance(value, (int, float)):
                out.setdefault(drive, {})[action] = float(value)
    return out


def record_outcome(action: str, drive: str, actual_relief: float, prior: float = 0.25) -> float:
    """
    Called when an action's outcome for a drive is known (0.0 = none came).
    Computes prediction error, routes it to affect, then updates the EMA.
    `prior` is the expectation before the first outcome. Returns the prediction error.
    """
    with _lock:
        data = _load()
        key  = f"{action}:{drive}"
        expected = float(data.get(key, prior))
        gap = actual_relief - expected

        # Route gap to affect system
        _route_signal(action, drive, gap, actual_relief, expected)

        data[key] = round(max(_EXPECTATION_FLOOR, expected + _EMA_ALPHA * gap), 4)
        _cache_update(key, data[key])
        _save(data)
        return gap


def _cache_update(key: str, value: float) -> None:
    global _cache
    if _cache is not None:
        _cache[key] = value


def _bump_signal_file(emotion: str, amount: float) -> None:
    """
    Submit a small affect increment for a context-free background path.

    Previously wrote affect_state.json directly (a last-writer-wins race with the
    main loop, V3_AUDIT §1.1). Now routes the increment through the AffectArbiter's
    thread-safe inbox (context=None); the main loop drains and applies it at
    commit_signals, so update_signal_state remains the sole file writer.
    """
    try:
        from brain.control_signals.arbiter import submit_signal
        submit_signal(None, emotion, float(amount), source="drive_expect", ttl_cycles=2)
    except Exception as _e:
        record_failure("drive_expectations._bump_signal_file", _e)


def _route_signal(
    action: str,
    drive: str,
    gap: float,
    actual: float,
    expected: float,
) -> None:
    """
    Translate prediction error into felt affect.

    Negative gap (disappointment): actual < expected.
        The act didn't fill the hole the way we hoped.
        Bump reward_negative proportional to the shortfall.

    Positive gap (delight): actual > expected.
        Contact landed better than anticipated.
        Bump reward_positive proportional to the surprise.
    """
    if abs(gap) < _GAP_THRESHOLD:
        return  # within expected range — no emotional residue

    magnitude = round(min(1.0, abs(gap)) * _AFFECT_SCALE, 4)

    if gap < 0:
        # Disappointment: reached out, expected relief, got less.
        _bump_signal_file("reward_negative", magnitude)
        try:
            from brain.utils.log import log_activity
            log_activity(
                f"[drive_exp] {action}→{drive}: actual {actual:.2f} < expected "
                f"{expected:.2f} (gap {gap:.2f}) → reward_negative +{magnitude:.2f}"
            )
        except Exception as _e:
            record_failure("drive_expectations._route_signal", _e)
    else:
        # Delight: contact landed better than expected.
        _bump_signal_file("reward_positive", magnitude)
        try:
            from brain.utils.log import log_activity
            log_activity(
                f"[drive_exp] {action}→{drive}: actual {actual:.2f} > expected "
                f"{expected:.2f} (gap +{gap:.2f}) → reward_positive +{magnitude:.2f}"
            )
        except Exception as _e:
            record_failure("drive_expectations._route_signal.2", _e)
