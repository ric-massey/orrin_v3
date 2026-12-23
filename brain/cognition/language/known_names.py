"""
language/known_names.py — names he already has help him read the next sentence.

Knowledge-graph entities and concept names go into one case-insensitive matcher, so
"star wars" is found in lowercase chat even where spaCy's own name finder misses it.
The matcher is rebuilt when either store's file changes.
"""
from __future__ import annotations

import json
import re
import threading
from typing import Any, List, Tuple

from brain.paths import CONCEPTS_FILE, KNOWLEDGE_GRAPH_FILE
from brain.utils.failure_counter import record_failure

_lock = threading.Lock()
_matcher: Any = None
_stamp: Tuple[Any, ...] = ()
_MAX_NAMES = 2000


def _file_stamp(path: Any) -> Tuple[int, int]:
    try:
        st = path.stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:  # intentional: store not written yet
        return (0, 0)


def _read(path: Any) -> Any:
    # Not load_json: sentences are parsed while the graph's write lock is held, and
    # load_json would wait on that same lock forever. Writers replace the file in one
    # step, so an unlocked read is always a whole file.
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # intentional: store not written yet
        return {}


def known_names() -> List[str]:
    """Names of usable entities and concepts, longest first."""
    from brain.cognition.fact_trust import usable
    names: dict[str, str] = {}
    graph = _read(KNOWLEDGE_GRAPH_FILE)
    entities = graph.get("entities") if isinstance(graph, dict) else None
    if isinstance(entities, dict):
        for ent in entities.values():
            if usable(ent):
                name = str(ent.get("name") or "").strip()
                names.setdefault(name.lower(), name)
    concepts = _read(CONCEPTS_FILE)
    if isinstance(concepts, dict):
        for word, entry in concepts.items():
            if not word.startswith("_") and usable(entry):
                names.setdefault(word.lower(), word)
    # "The Daily Stoic" is also said "the daily stoic" and "a Daily Stoic page".
    names = {k: re.sub(r"^(?:the|an?)\s+", "", n, flags=re.IGNORECASE) for k, n in names.items()}
    out = [n for k, n in names.items() if len(k) >= 3 and len(k.split()) <= 6]
    return sorted(out, key=len, reverse=True)[:_MAX_NAMES]


def _get_matcher(nlp: Any) -> Any:
    global _matcher, _stamp
    stamp = (id(nlp), str(KNOWLEDGE_GRAPH_FILE), _file_stamp(KNOWLEDGE_GRAPH_FILE),
             str(CONCEPTS_FILE), _file_stamp(CONCEPTS_FILE))
    if stamp == _stamp:
        return _matcher
    with _lock:
        if stamp == _stamp:
            return _matcher
        from spacy.matcher import PhraseMatcher
        matcher = PhraseMatcher(nlp.vocab, attr="LOWER")
        names = known_names()
        if names:
            matcher.add("KNOWN", [nlp.make_doc(n) for n in names])
        _matcher, _stamp = matcher, stamp
        return matcher


def known_spans(doc: Any, nlp: Any) -> List[Any]:
    """Non-overlapping spans of `doc` that name something he already knows."""
    try:
        from spacy.util import filter_spans
        matcher = _get_matcher(nlp)
        return list(filter_spans([doc[s:e] for _id, s, e in matcher(doc)]))
    except Exception as exc:  # the parse still works without the hint
        record_failure("known_names.known_spans", exc)
        return []
