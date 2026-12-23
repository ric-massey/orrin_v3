"""The grounding loop's route into a running life (Grounded Cognition plan §3).

`probe_code_world` is a selectable act. Each run makes a few small commands it has
never run, predicts whether each will exit cleanly, runs them in the sandbox, grades
the predictions on the real exit codes and corrects the concept. What it learned
is kept in GROUNDED_CONCEPT_FILE, so a later life of the same mind carries on.

Guardrails from the plan: no internet and no LLM anywhere in this path, the graded
fact is one the program did not write, no authored symbol is retired, and the budget
and margin are fixed in advance (world_loop.MAX_EPISODES, TRANSFER_MARGIN). If the
budget is spent without beating chance by the margin, the act stops and says so.
"""
from __future__ import annotations

import hashlib
import random
import time
from typing import Any, Dict, List, Optional

from brain.cognition.grounding.grounded_concept import GroundedConcept
from brain.cognition.grounding.world_loop import (
    MAX_EPISODES,
    TRANSFER_MARGIN,
    extract_features,
    query_world,
)
from brain.paths import GROUNDED_CONCEPT_FILE
from brain.utils.failure_counter import record_failure
from brain.utils.json_utils import load_json, save_json
from brain.utils.log import log_activity
from brain.utils.timeutils import now_iso_z

COMMANDS_PER_PROBE = 6
MIN_GAP_S = 120.0
_TIMEOUT_S = 2.0
_REPLAY = 60            # recent real outcomes gone over again after each probe
_WINDOW = 100           # recent predictions that accuracy and chance are read from
_MAX_SEEN = 4000
_last_probe = 0.0


def _name(rng: random.Random) -> str:
    return "".join(rng.choice("bdfgklmnprstvz") + rng.choice("aeiou") for _ in range(3)) + "_q"


def _command(rng: random.Random) -> str:
    a, b = rng.randint(1, 9999), rng.randint(1, 9999)
    n = _name(rng)
    return rng.choice([
        # runs cleanly
        f"print({a} + {b})", f"{n} = {a}\nprint({n} * {b})", f"print(len('{n}') + {a})",
        f"print({a} / {b})",
        # uses a name nothing defined
        f"print({n})", f"{_name(rng)} = {n} + {a}",
        # divides by zero
        f"print({a} // 0)",
        # which way these go is not visible in the structural features
        f"print([{a}, {b}][{rng.choice([0, 1, 5])}])", f"print(int('{rng.choice([str(a), n])}'))",
    ])


def _digest(command: str) -> str:
    return hashlib.sha256(command.encode("utf-8")).hexdigest()[:12]


def _new_commands(rng: random.Random, seen: set[str], n: int) -> List[str]:
    out: List[str] = []
    for _ in range(n * 20):
        command = _command(rng)
        if _digest(command) not in seen:
            seen.add(_digest(command))
            out.append(command)
        if len(out) == n:
            break
    return out


def standing(recent: List[Dict[str, Any]]) -> Dict[str, float]:
    """Accuracy on commands never run before, against always guessing the commoner outcome."""
    n = len(recent)
    if not n:
        return {"n": 0, "accuracy": 0.0, "chance": 0.0}
    ok = sum(1 for r in recent if r["actual"]) / n
    return {"n": n, "accuracy": round(sum(1 for r in recent if r["actual"] == r["predicted"]) / n, 3),
            "chance": round(max(ok, 1.0 - ok), 3)}


def _record(rows: List[Dict[str, Any]], now: Dict[str, float], context: Dict[str, Any]) -> None:
    from brain.agency.effect_ledger import record_effect
    lines = [f"{r['command']!r}: predicted {'exit 0' if r['predicted'] else 'failure'}, "
             f"exit code {r['returncode']}" for r in rows]
    # Priced by how wrong he was: a command he could already call teaches nothing, and
    # random names must not count as novelty.
    surprise = sum(r["error"] for r in rows) / len(rows)
    record_effect("tool_run_effect", "[probe_code_world]\n" + "\n".join(lines),
                  novelty=surprise, context=context,
                  metadata={"domain": "world", "action": "probe_code_world", "commands": len(rows),
                            "correct": sum(1 for r in rows if r["predicted"] == r["actual"]),
                            "accuracy": now["accuracy"], "chance": now["chance"]})


def probe_code_world(context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Predict whether a few new commands will exit cleanly, run them in the sandbox,
    and learn from the real exit codes."""
    global _last_probe
    if time.time() - _last_probe < MIN_GAP_S:
        return {"changed": False, "reason": "probed the sandbox a moment ago"}
    raw: Any = load_json(GROUNDED_CONCEPT_FILE, default_type=dict)
    state: Dict[str, Any] = raw if isinstance(raw, dict) else {}
    if state.get("verdict") == "no_transfer":
        return {"changed": False, "reason": "budget spent; predictions did not beat chance"}
    _last_probe = time.time()

    concept = GroundedConcept.from_dict(state.get("concept") or {})
    seen_order: List[str] = list(state.get("seen") or [])
    seen = set(seen_order)
    recent: List[Dict[str, Any]] = list(state.get("recent") or [])
    rows: List[Dict[str, Any]] = []
    for command in _new_commands(random.Random(), seen, COMMANDS_PER_PROBE):
        seen_order.append(_digest(command))
        p_ok = concept.predict(extract_features(command))       # before it is run
        try:
            outcome = query_world(command, timeout=_TIMEOUT_S)
        except Exception as exc:
            record_failure("grounding.live_probe.run", exc)
            continue
        if int(outcome["returncode"]) < 0:
            continue        # the sandbox failed or timed out: not a fact about the command
        actual = bool(outcome["observables"]["exit_success"])
        concept.update(outcome["features"], actual)
        rows.append({"command": command, "features": sorted(outcome["features"]),
                     "predicted": p_ok >= 0.5, "actual": actual,
                     "returncode": int(outcome["returncode"]),
                     "error": round(abs(p_ok - float(actual)), 3)})
    if not rows:
        return {"changed": False, "reason": "no command could be run in the sandbox"}

    recent = (recent + [{k: r[k] for k in ("features", "predicted", "actual")} for r in rows])[-_WINDOW:]
    for r in recent[-_REPLAY:]:
        concept.update(r["features"], r["actual"])

    now = standing(recent)
    total = int(state.get("commands_run") or 0) + len(rows)
    verdict = str(state.get("verdict") or "")
    if not verdict and total >= MAX_EPISODES:
        verdict = "transfer" if now["accuracy"] - now["chance"] >= TRANSFER_MARGIN else "no_transfer"
        log_activity(f"[probe_code_world] verdict after {total} commands: {verdict}")
    point = {"ts": now_iso_z(), "commands_run": total, **now}
    save_json(GROUNDED_CONCEPT_FILE, {
        "concept": concept.to_dict(), "signature": concept.signature(), "commands_run": total,
        "verdict": verdict, "recent": recent, "seen": seen_order[-_MAX_SEEN:],
        "history": [*(state.get("history") or []), point][-200:]})
    right = sum(1 for r in rows if r["predicted"] == r["actual"])
    line = (f"predicted {right} of {len(rows)} new commands; over the last {now['n']}, "
            f"{now['accuracy']:.0%} right against {now['chance']:.0%} by chance")
    log_activity(f"[probe_code_world] {line}")
    try:
        _record(rows, now, context or {})
    except Exception as exc:
        record_failure("grounding.live_probe.record", exc)
    return {"changed": True, "result": line, **now}
