"""
utils/nlp_model.py — the one place the spaCy sentence model is loaded.

Everything that reads sentences (brain/cognition/language/parse.py, the knowledge
graph) shares this pipeline. A missing model degrades extraction instead of
breaking it, which is why it must also be *visible*: `check_and_record()` runs at
boot, logs one clear line, and writes PARSER_STATUS_FILE for the scorer.
"""
from __future__ import annotations

import threading
from typing import Any, Dict

from brain.core.runtime_log import get_logger
from brain.paths import PARSER_STATUS_FILE

_log = get_logger(__name__)

MODEL_NAME = "en_core_web_sm"
INSTALL_COMMAND = f"python -m spacy download {MODEL_NAME}"

_lock = threading.Lock()
_nlp: Any = None
_tried = False
_error = ""


def get_nlp() -> Any:
    """The shared spaCy pipeline, or None when spaCy or its model is absent.
    One attempt per process: a missing model does not appear mid-life."""
    global _nlp, _tried, _error
    if _tried:
        return _nlp
    with _lock:
        if _tried:
            return _nlp
        try:
            import spacy
            from brain.utils.model_assets import spacy_model
            _nlp = spacy.load(spacy_model(MODEL_NAME))
        except Exception as exc:  # intentional: any load failure means "no parser"
            _nlp = None
            _error = f"{type(exc).__name__}: {str(exc)[:160]}"
            _log.warning("sentence parser unavailable (%s); install with: %s",
                         _error, INSTALL_COMMAND)
        _tried = True
    return _nlp


def parser_available() -> bool:
    return get_nlp() is not None


def status() -> Dict[str, Any]:
    nlp = get_nlp()
    return {
        "spacy_model": MODEL_NAME,
        "loaded": nlp is not None,
        "version": str(nlp.meta.get("version", "")) if nlp is not None else "",
        "error": _error,
    }


def check_and_record() -> Dict[str, Any]:
    """Boot check: log the parser's state and persist it for the scorer."""
    from brain.utils.json_utils import save_json
    from brain.utils.log import log_activity, log_error
    from brain.utils.timeutils import now_iso_z
    state = status()
    state["checked_at"] = now_iso_z()
    save_json(PARSER_STATUS_FILE, state)
    if state["loaded"]:
        log_activity(f"[boot] Sentence parser loaded: {MODEL_NAME} {state['version']}.")
    else:
        log_error(
            f"[boot] SENTENCE PARSER MISSING: spaCy model {MODEL_NAME} did not load "
            f"({state['error']}). Fact extraction will find far less. "
            f"Install with: {INSTALL_COMMAND}"
        )
    return state
