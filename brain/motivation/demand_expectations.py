# brain/motivation/demand_expectations.py
#
# How much each action has actually relieved each demand: a running average of the
# measured drop in the demand's activation when the action ran (the motivation
# engine reports the drop, brain/loop/finalize.py records it). Used to decide
# whether a topic chosen for a demand is likely to relieve it, and afterwards
# whether it did. It sends nothing into the control signals: the reward prediction
# error already goes there, and this would count it twice.
from __future__ import annotations

import threading
import time
from typing import Any, Dict, Optional

from brain.paths import DEMAND_EXPECTATIONS_FILE
from brain.utils.failure_counter import record_failure
from brain.utils.json_utils import load_json, save_json

NEUTRAL = 0.10       # expected relief before anything was measured
_ALPHA = 0.15
_SAVE_EVERY_S = 30.0

_lock = threading.Lock()
_cache: Optional[Dict[str, float]] = None
_last_save = 0.0


def _load() -> Dict[str, float]:
    global _cache
    if _cache is None:
        raw: Any = load_json(DEMAND_EXPECTATIONS_FILE, default_type=dict)
        _cache = {str(k): float(v) for k, v in raw.items()
                  if isinstance(v, (int, float))} if isinstance(raw, dict) else {}
    return _cache


def get_expectation(action: str, demand: str) -> float:
    """Expected relief of `demand` from `action`, on the demand's 0-1 scale."""
    with _lock:
        return _load().get(f"{action}:{demand}", NEUTRAL)


def record_outcome(action: str, demand: str, relief: float) -> float:
    """Learn from one measured relief. Returns it minus what was expected."""
    global _last_save
    with _lock:
        data = _load()
        key = f"{action}:{demand}"
        gap = float(relief) - data.get(key, NEUTRAL)
        data[key] = round(data.get(key, NEUTRAL) + _ALPHA * gap, 4)
        if time.time() - _last_save >= _SAVE_EVERY_S:
            _last_save = time.time()
            try:
                save_json(DEMAND_EXPECTATIONS_FILE, data)
            except Exception as exc:
                record_failure("demand_expectations.save", exc)
        return gap
