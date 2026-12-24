"""The live route for the grounding loop (BUGS #8, step 1).

`probe_code_world` practises on the real interpreter: it writes a few commands with
the experiment's own generator, predicts each exit code, runs them in the sandbox and
is corrected by what happened. The learned concept persists, and `execute_python_code`
asks it before running anything (`_consult`), so experience can change an action.

Accuracy is prequential: a command is graded before it is learned from, and counts as
held-out only if it was never run before. Reward follows the best rolling score so
far, so re-running what is already predicted well earns nothing.

No LLM, no internet text, no authored link from a feature to failure.
"""
from __future__ import annotations

import hashlib
import random
import threading
import time
from collections import Counter
from typing import Any, Dict, List

from brain.cognition.grounding.experiment import _family
from brain.cognition.grounding.grounded_concept import GroundedConcept
from brain.cognition.grounding.world_loop import extract_features
from brain.paths import GROUNDED_CONCEPTS_FILE
from brain.think.sandbox_runner import run_python
from brain.utils.failure_counter import record_failure
from brain.utils.json_utils import load_json, save_json
from brain.utils.log import log_activity

_CONCEPT = "command_succeeds"
_BATCH = 8                  # commands per probe: well under a second of interpreter time
_REST_S = 600.0             # one probe per ten minutes, so it cannot become a monopoly
_WINDOW = 40                # rolling held-out window
_MIN_WINDOW = 10            # fewer graded commands than this is not a score
_UNTRAINED = 0.5            # what a predictor that knows nothing scores
_SEEN_MAX = 2000
_RUNS_MAX = 500

_SKIP_BELOW = 0.15          # P(success) at or under this is a confident failure
_MIN_EVIDENCE = 5           # real outcomes behind the feature that argues for failure
_AUDIT_EVERY = 4            # every 4th confident failure runs anyway: wrong beliefs must be fixable

_SYLLABLES = ("ba", "do", "fe", "gu", "ki", "lo", "mu", "ne", "po", "ra", "si", "tu", "vo", "wex", "yil", "zan")
_lock = threading.RLock()   # the tool runner's thread learns from runs too
_rng = random.Random()


# ── state ────────────────────────────────────────────────────────────────────

def _load() -> Dict[str, Any]:
    raw = load_json(GROUNDED_CONCEPTS_FILE, default_type=dict)
    st = raw.get(_CONCEPT) if isinstance(raw, dict) else None
    st = dict(st) if isinstance(st, dict) else {}
    st["concept"] = GroundedConcept.from_dict(st.get("concept") or {"name": _CONCEPT})
    for key, empty in (("window", []), ("seen", []), ("history", []), ("verdicts", {}), ("skipped", {})):
        if not isinstance(st.get(key), type(empty)):
            st[key] = empty
    return st


def _save(st: Dict[str, Any]) -> None:
    out = {**st, "concept": st["concept"].to_dict(), "seen": st["seen"][-_SEEN_MAX:],
           "window": st["window"][-_WINDOW:], "history": st["history"][-_RUNS_MAX:]}
    for key in ("verdicts", "skipped"):
        out[key] = dict(list(st[key].items())[-_RUNS_MAX:])
    save_json(GROUNDED_CONCEPTS_FILE, {_CONCEPT: out})


def _digest(code: str) -> str:
    return hashlib.sha1(code.strip().encode("utf-8", "ignore")).hexdigest()[:12]


def _held_out(window: List[List[float]]) -> Dict[str, float]:
    """Accuracy, chance and score of the graded-before-learned window. Chance is the
    better constant guess; score is 1 - mean |prediction - outcome|."""
    n = len(window)
    if not n:
        return {"n": 0, "accuracy": 0.0, "chance": 0.0, "score": 0.0}
    pos = sum(ok for _p, ok in window) / n
    return {"n": n, "accuracy": round(sum((p >= 0.5) == bool(ok) for p, ok in window) / n, 3),
            "chance": round(max(pos, 1 - pos), 3),
            "score": round(1 - sum(abs(p - ok) for p, ok in window) / n, 4)}


def _probe_resting() -> bool:
    st = (load_json(GROUNDED_CONCEPTS_FILE, default_type=dict) or {}).get(_CONCEPT)
    return isinstance(st, dict) and 0 <= time.time() - float(st.get("last_run") or 0.0) < _REST_S


# ── the cognitive act ────────────────────────────────────────────────────────

def _fresh_names(k: int = 6) -> List[str]:
    return ["".join(_rng.choices(_SYLLABLES, k=3)) for _ in range(k)]


def probe_code_world(context: Dict[str, Any] | None = None, **_: Any) -> Dict[str, Any]:
    """Practise on the real Python interpreter: write a few small commands, predict
    whether each exits cleanly, run them in the sandbox, grade the predictions against
    the real exit codes, and learn from the errors."""
    with _lock:
        if _probe_resting():
            return {"changed": False, "throttled": True, "learning_gain": 0.0,
                    "reason": "the last probe was minutes ago"}
        st = _load()
        concept: GroundedConcept = st["concept"]
        st["last_run"] = time.time()
        seen = set(st["seen"])
        graded = right = 0
        for command in _family(_rng, _BATCH, _fresh_names()):
            feats = extract_features(command)
            p = concept.predict(feats)
            rc = int(run_python(command, timeout=5.0).get("returncode", -1))
            if rc < 0:       # the sandbox failed, not the command
                continue
            ok = rc == 0
            key = _digest(command)
            if key not in seen:
                seen.add(key)
                st["seen"].append(key)
                st["window"].append([round(p, 4), int(ok)])
                graded += 1
                right += (p >= 0.5) == ok
            concept.update(feats, ok)
        st["window"] = st["window"][-_WINDOW:]
        held = _held_out(st["window"])
        best = float(st.get("best_score", _UNTRAINED))
        gain = max(0.0, held["score"] - best) if held["n"] >= _MIN_WINDOW else 0.0
        st["best_score"] = best + gain
        st["runs"] = int(st.get("runs", 0)) + 1
        st["history"].append({"ts": st["last_run"], "run": st["runs"], **held})
        _save(st)
    text = (f"Code probe {st['runs']}: predicted {right} of {graded} new commands correctly; "
            f"rolling held-out accuracy {held['accuracy']:.2f} against {held['chance']:.2f} for guessing.")
    try:
        from brain.agency.effect_ledger import record_effect
        # novelty 0: on the ledger, but not credited as production. Practice is paid
        # through learning_gain only, and never closes a goal.
        record_effect("tool_run_effect", text, goal_id=None, novelty=0.0,
                      metadata={"domain": "world", "source": "probe_code_world",
                                "run": st["runs"], "graded": graded, "correct": right,
                                **{f"held_out_{k}": v for k, v in held.items()}})
    except Exception as exc:
        record_failure("grounding.probe_ledger", exc)
    log_activity(f"[probe] {text}")
    return {"changed": bool(graded), "learning_gain": round(gain, 4), "summary": text, "held_out": held}


# ── knowledge -> action: ask the concept before a real code run ──────────────

def _consult(code: str) -> Dict[str, Any]:
    """Should this code run? `skip` only on a confident failure that rests on a
    feature with enough real outcomes behind it. A repeat of skipped code runs once, so
    the caller can overrule a prediction and the outcome becomes known; after that the
    real verdict on that code stands. Fails open (run)."""
    advice: Dict[str, Any] = {"skip": False, "reason": "", "p": None, "signs": [], "informed": False}
    try:
        with _lock:
            st = _load()
            concept: GroundedConcept = st["concept"]
            feats = extract_features(code)
            p = concept.predict(feats)
            signs = concept.failure_signs(feats, _MIN_EVIDENCE)
            key = _digest(code)
            advice.update(p=round(p, 3), signs=signs)
            if p > _SKIP_BELOW or not signs or st["verdicts"].get(key) is True:
                return advice
            st["confident"] = int(st.get("confident", 0)) + 1
            untested_repeat = key in st["skipped"] and key not in st["verdicts"]
            audit = untested_repeat or st["confident"] % _AUDIT_EVERY == 0
            from brain.utils.knowledge_decisions import record_decision, record_outcome
            why = f"P(clean exit) {p:.2f} from {', '.join(signs)}"
            did = record_decision("code_run", f"concept:{_CONCEPT}", "run" if audit else "skip", "run", why)
            advice["informed"] = True
            if not audit:
                st["skipped"][key] = did
                if st["verdicts"].get(key) is False:
                    record_outcome(did, True, "the same code already failed in a real run")
                advice.update(skip=True, reason=f"predicted to fail before running ({why})")
            _save(st)
    except Exception as exc:
        record_failure("grounding.consult", exc)
        advice["skip"] = False
    return advice


def _learn_from_run(code: str, result: Dict[str, Any], advice: Dict[str, Any]) -> None:
    """A real run corrects the concept, and settles any earlier skip of the same code."""
    try:
        rc = int(result.get("returncode", -1))
        if rc < 0:
            return
        ok = rc == 0
        with _lock:
            st = _load()
            st["concept"].update(extract_features(code), ok)
            key = _digest(code)
            if key in st["skipped"] and key not in st["verdicts"]:
                from brain.utils.knowledge_decisions import record_outcome
                record_outcome(st["skipped"][key], not ok, f"the same code later exited {rc}")
            st["verdicts"][key] = ok
            st["real_runs"] = int(st.get("real_runs", 0)) + 1
            if advice.get("p") is not None:
                tally = Counter(st.get("real_calls") or {})
                tally["right" if (advice["p"] >= 0.5) == ok else "wrong"] += 1
                st["real_calls"] = dict(tally)
            _save(st)
    except Exception as exc:
        record_failure("grounding.learn_from_run", exc)
