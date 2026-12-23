"""
cognition/concept_memory.py

Persistent semantic memory: structured concept definitions Orrin can query
without an LLM. Backed by brain/data/concepts.json.

Provides:
  lookup(word)               → dict or None
  query(text, limit)         → list of matching concept dicts
  learn(word, ...)           → persist a new or updated concept
  get_context_for_prompt(text) → formatted string for inner loop injection
"""
from __future__ import annotations
from brain.core.runtime_log import get_logger

import re
from typing import Any, Dict, List, Optional

from brain.utils.json_utils import load_json, save_json
_log = get_logger(__name__)

from brain.paths import DATA_DIR
from brain.utils.failure_counter import record_failure
from brain.cognition.fact_trust import (
    LOW_CONFIDENCE, OWN_LOG, USER_CONFIDENCE, canonical_source, usable,
)
from brain.cognition.language.parse import parse_facts
_CONCEPTS_PATH = DATA_DIR / "concepts.json"
_KB_PATH = DATA_DIR / "knowledge_base.json"
_concepts_cache: Optional[Dict[str, Any]] = None
_cache_mtime: float = 0.0
_kb_cache: Optional[list] = None
_kb_mtime: float = 0.0
_MAX_UNEXPLAINED = 60

_STOPWORDS = frozenset({
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "i", "you", "he", "she", "it", "we", "they", "me", "him", "her", "us",
    "my", "your", "his", "its", "our", "their", "that", "this", "these",
    "those", "what", "which", "who", "how", "when", "where", "why", "and",
    "or", "but", "so", "if", "of", "in", "on", "at", "to", "for", "with",
    "by", "from", "as", "do", "did", "does", "have", "has", "had", "not",
    "no", "can", "will", "just", "about", "also", "than", "then", "there",
})


def _read_store() -> Dict[str, Any]:
    """concepts.json as a dict. Older lives wrote a bare word list to the same file;
    those words carry no meaning, so they are dropped."""
    raw = load_json(_CONCEPTS_PATH, default_type=dict)
    return raw if isinstance(raw, dict) else {}


def _load() -> Dict[str, Any]:
    global _concepts_cache, _cache_mtime
    try:
        mtime = _CONCEPTS_PATH.stat().st_mtime
        if _concepts_cache is not None and mtime == _cache_mtime:
            return _concepts_cache
        _concepts_cache = {k: v for k, v in _read_store().items()
                           if not k.startswith("_") and isinstance(v, dict)}
        _cache_mtime = mtime
    except Exception:
        if _concepts_cache is None:
            _concepts_cache = {}
    return _concepts_cache


def _load_kb() -> list:
    global _kb_cache, _kb_mtime
    try:
        mtime = _KB_PATH.stat().st_mtime
        if _kb_cache is not None and mtime == _kb_mtime:
            return _kb_cache
        _kb_cache = load_json(_KB_PATH, default_type=list) or []
        _kb_mtime = mtime
    except Exception:
        if _kb_cache is None:
            _kb_cache = []
    return _kb_cache


def _invalidate() -> None:
    global _concepts_cache
    _concepts_cache = None


def lookup(word: str) -> Optional[Dict[str, Any]]:
    """Direct concept lookup by exact word (case-insensitive). Returns None if not found."""
    if not word:
        return None
    key = word.strip().lower()
    concepts = _load()
    entry = concepts.get(key)
    if entry is None or not usable(entry):
        return None
    return {"word": key, **entry}


def _tokenize(text: str) -> List[str]:
    tokens = re.findall(r"[a-z]+", str(text).lower())
    return [t for t in tokens if t not in _STOPWORDS and len(t) > 2]


def _score(entry: Dict[str, Any], tokens: List[str], word: str) -> float:
    """Score a concept entry's relevance to the query tokens."""
    score = 0.0
    parts = [w for w in word.split() if w not in _STOPWORDS]
    if parts and all(w in tokens for w in parts):
        score += 3.0
    definition = (entry.get("definition") or "").lower()
    is_a = [x.lower() for x in (entry.get("is_a") or [])]
    related = [x.lower() for x in (entry.get("related") or [])]
    for tok in tokens:
        if tok == word:
            continue
        if tok in is_a:
            score += 2.0
        elif tok in related:
            score += 1.5
        elif tok in definition:
            score += 0.5
    return score


def query(text: str, limit: int = 5) -> List[Dict[str, Any]]:
    """Return up to `limit` concepts relevant to the given text, ranked by relevance."""
    if not text:
        return []
    tokens = _tokenize(text)
    if not tokens:
        return []
    concepts = _load()
    scored = []
    for word, entry in concepts.items():
        if not usable(entry):
            continue
        s = _score(entry, tokens, word)
        if s > 0:
            scored.append((s, word, entry))
    scored.sort(key=lambda x: -x[0])
    return [{"word": w, **e} for _, w, e in scored[:limit]]


def learn(
    word: str,
    definition: str,
    is_a: Optional[List[str]] = None,
    related: Optional[List[str]] = None,
    source: str = "conversation",
    confidence: float = USER_CONFIDENCE,
) -> None:
    """Persist a new or updated concept to concepts.json. A less trusted definition
    never replaces a more trusted one."""
    if not word or not definition:
        return
    key = word.strip().lower()
    concepts = _load()
    existing = concepts.get(key) or {}
    if existing.get("definition") and float(existing.get("confidence", 1.0)) > confidence:
        return
    merged_is_a = list({*existing.get("is_a", []), *(is_a or [])})
    merged_related = list({*existing.get("related", []), *(related or [])})
    concepts[key] = {
        "definition": definition.strip(),
        "is_a": merged_is_a,
        "related": merged_related,
        "source": source,
        "confidence": confidence,
    }
    try:
        raw = _read_store()
        raw[key] = concepts[key]
        save_json(_CONCEPTS_PATH, raw)
        _invalidate()
        try:  # surface into the Brain Memory Inspector (concept store)
            from backend.telemetry_bridge import mirror_memory as _mm
            _mm("write", store="concept", key=key, summary=definition.strip())
        except (ImportError, OSError):  # best-effort telemetry mirror — never block concept write
            pass
    except Exception as _e:
        record_failure("concept_memory.learn", _e)


def note_mentions(counts: Dict[str, int]) -> None:
    """Record names met repeatedly but not yet explained. They carry no definition
    and stay below the trust line, so they are never offered as knowledge."""
    raw = _read_store()
    for name, count in counts.items():
        key = name.strip().lower()
        if not key:
            continue
        entry = raw.setdefault(key, {"definition": "", "is_a": [], "related": [],
                                     "source": OWN_LOG, "confidence": LOW_CONFIDENCE})
        if isinstance(entry, dict):
            entry["mentions"] = max(int(entry.get("mentions") or 0), int(count))
    bare = [k for k, v in raw.items() if isinstance(v, dict) and not v.get("definition")
            and not k.startswith("_")]
    bare.sort(key=lambda k: raw[k].get("mentions", 0), reverse=True)
    for k in bare[_MAX_UNEXPLAINED:]:
        del raw[k]
    save_json(_CONCEPTS_PATH, raw)
    _invalidate()


def learn_from_text(text: str, source: str = "conversation", *, antecedent: str = "") -> List[str]:
    """Persist the definitions ("X is a Y", "X means Y") stated in `text`. Returns
    the words learned."""
    if not text:
        return []
    learned: List[str] = []
    for fact in parse_facts(text, canonical_source(source), antecedent=antecedent):
        if fact.relation not in ("is_a", "means"):
            continue
        verb = "means" if fact.relation == "means" else "is"
        learn(
            word=fact.subject,
            definition=f"{fact.subject[:1].upper()}{fact.subject[1:]} {verb} {fact.gloss or fact.object}.",
            is_a=[fact.object.lower()] if fact.relation == "is_a" else [],
            source=fact.source,
            confidence=fact.confidence,
        )
        learned.append(fact.subject)
    return learned


def _kb_query(tokens: list, limit: int = 2) -> list:
    """Search knowledge_base.json for entries relevant to the query tokens."""
    kb = _load_kb()
    scored = []
    token_set = set(tokens)
    for entry in kb:
        if not isinstance(entry, dict):
            continue
        tags = set(t.lower() for t in (entry.get("tags") or []))
        content_tokens = set(re.findall(r"[a-z]{3,}", (entry.get("content") or "").lower()))
        overlap_tags = len(token_set & tags)
        overlap_content = len(token_set & content_tokens)
        score = overlap_tags * 2.0 + overlap_content * 0.5
        if score > 0:
            scored.append((score, entry))
    scored.sort(key=lambda x: -x[0])
    return [e for _, e in scored[:limit]]


def get_context_for_prompt(text: str, limit: int = 4) -> str:
    """
    Return a compact string of relevant concept definitions and world facts
    for inner loop injection. Searches both concepts.json and knowledge_base.json.
    Returns empty string if nothing relevant found.
    """
    tokens = _tokenize(text)
    if not tokens:
        return ""

    sections = []

    # Concept definitions
    matches = query(text, limit=limit)
    if matches:
        lines = []
        for m in matches:
            word = m["word"]
            defn = m.get("definition", "")
            is_a = m.get("is_a", [])
            if is_a:
                lines.append(f"{word} ({', '.join(is_a[:2])}): {defn}")
            else:
                lines.append(f"{word}: {defn}")
        sections.append("Concepts:\n" + "\n".join(lines))

    # World knowledge facts
    kb_matches = _kb_query(tokens, limit=2)
    if kb_matches:
        facts = [e.get("content", "") for e in kb_matches if e.get("content")]
        if facts:
            sections.append("Facts:\n" + "\n".join(facts))

    return "\n".join(sections) if sections else ""
