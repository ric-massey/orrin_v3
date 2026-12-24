# brain/cognition/knowledge_graph_extract.py
# The text -> graph extraction layer of the knowledge graph (Phase 4.5C, from
# knowledge_graph.py): candidate validation + noise gating, the regex extractor,
# the preferred spaCy NER extractor (with a regex fallback), and definitional
# ("X is a Y") extraction, composed by _extract_from_text_inplace. Builds on the
# core leaf; the public observe/consolidate API imports from here.
from __future__ import annotations
from brain.core.runtime_log import get_logger

import re
from typing import Any, Dict, List, Set, Tuple

from brain.cognition.knowledge_graph_core import (
    ENTITY_TYPES, _KG_NOISE, _STOPWORDS, _CREATED_RE, _WORKS_RE, _USES_RE, _CARES_RE, _PROPER_RE,
    _infer_type, _add_entity_inplace, _add_relation_inplace, _entity_id,
)
from brain.cognition.fact_trust import USABLE, canonical_source, is_user, usable
from brain.cognition.language.parse import clean_text, parse_facts
from brain.utils.content_quarantine import strip_quarantine
from brain.utils.topic_clean import is_page_furniture

_log = get_logger(__name__)


def _is_noise(name: str) -> bool:
    """True if this candidate entity name is known garbage."""
    if not name:
        return True
    # All-caps single-word tokens are system-log / schema artifacts, not entities
    if name == name.upper() and " " not in name:
        return True
    if name in _KG_NOISE or name.lower() in _KG_NOISE:
        return True
    # Multi-word phrases containing any noise token are also garbage
    for word in name.split():
        if word in _KG_NOISE or word.upper() in _KG_NOISE:
            return True
    return False


# Minimum confidence required for an entity to survive, keyed by extraction source.
# Keeps the graph clean: weak signal sources must clear a higher bar.
_MIN_CONF_BY_SOURCE: Dict[str, float] = {
    "bare_proper_noun":      0.36,
    "long_memory_heuristic": 0.38,
    "observation":           0.40,
}
_DEFAULT_MIN_CONF = 0.35


def _validate_candidate(
    name: str,
    entity_type: str,
    confidence: float,
    source: str,
) -> Tuple[bool, float, str]:
    """
    Symbolic validation gate between regex match and graph insertion.

    Returns (is_valid, adjusted_confidence, rejection_reason).
    rejection_reason is "" on success.

    Confidence is adjusted — not just checked — so scores reflect actual
    signal quality rather than flat regex-match defaults:
      - Known entity type  → small boost  (interpretable signal)
      - Unknown type       → small penalty (ambiguous)
      - Source minimum     → hard floor per extraction path
    """
    if len(name) < 2:
        return False, 0.0, "too_short"
    if len(name) > 80:
        return False, 0.0, "too_long"
    if _is_noise(name):
        return False, 0.0, "noise"
    # Truncation/quarantine-wrapper fingerprints must never be minted into graph
    # entities. A sliced ingestion like "The Panic Divis] Wikipedia/The Panic:",
    # "Hacker News]", or "[EXTERNAL/UNTRUSTED source=https" otherwise becomes a
    # permanent node, surfaces as the top symbolic_search hit, and gets the whole
    # downstream result re-quarantined every cycle (run audit 2026-06-15 §emotion;
    # FINDINGS 2026-06-12 §9). NB: we deliberately do NOT use is_corrupt_text here
    # — its ends_mid_word predicate false-positives on legitimate long single-word
    # entities ("Photosynthesis", "cyanobacteria"). Unbalanced brackets and chunk
    # headers are the precise, name-appropriate signatures.
    try:
        from brain.utils.text_sanity import has_unbalanced_brackets
        if has_unbalanced_brackets(name) or "[chunk" in name.lower():
            return False, 0.0, "corrupt_text"
    except ImportError:  # intentional: sanity helper optional — skip the bracket check
        pass
    if name.lower() in _STOPWORDS:
        return False, 0.0, "stopword"
    if is_page_furniture(name):
        return False, 0.0, "chrome"
    # B4: a concept is a world topic — never page chrome, a clause fragment the
    # definition regex grabbed mid-sentence, or one of his own aspiration titles.
    if entity_type == "concept":
        from brain.utils.topic_clean import is_junk_topic, own_titles
        if is_junk_topic(name, own_titles()):
            return False, 0.0, "junk_topic"
    # Purely numeric tokens are not entities (dates, counts, etc.)
    if re.fullmatch(r'[\d\s\.\-,:/%+]+', name):
        return False, 0.0, "numeric"
    # Mostly-digit tokens and time/measure fragments aren't entities either —
    # the regex fallback was minting "+15%", "5h 5", "9h 54" as graph nodes.
    _alnum = [c for c in name if c.isalnum()]
    if _alnum and sum(c.isdigit() for c in _alnum) / len(_alnum) > 0.5:
        return False, 0.0, "mostly_numeric"
    if re.fullmatch(r'(?:around\s+)?\d*\s*(?:h|hr|hrs|hour|hours|m|min|mins|s|sec|secs)\b.*', name.lower()):
        return False, 0.0, "time_fragment"
    # Generic determiner/quantifier openers are phrases, not entities
    # ("around hour", "New files", "some changes") — unless the head word is
    # itself capitalized (proper noun: "New York" stays).
    _gp = re.match(r'^(?:around|new|some|many|more|other|several|various)\s+(\S+)', name, re.IGNORECASE)
    if _gp and not _gp.group(1)[0].isupper():
        return False, 0.0, "generic_phrase"

    # Confidence calibration by type quality
    if entity_type in ENTITY_TYPES and entity_type != "unknown":
        confidence = min(0.98, confidence * 1.04)   # known type: small boost
    else:
        confidence = confidence * 0.92              # unknown type: small penalty

    # Source-minimum threshold
    min_conf = _MIN_CONF_BY_SOURCE.get(source, _DEFAULT_MIN_CONF)
    if confidence < min_conf:
        return False, 0.0, f"below_min({source}:{min_conf:.2f})"

    return True, round(confidence, 4), ""


def _extract_with_regex(g: Dict, text: str, source: str) -> Tuple[int, int]:
    """
    Regex-based heuristic extraction directly on graph dict (fallback parser).
    Returns (entities_added_or_updated, relations_added_or_updated).

    Validation contract:
      Every candidate passes through _validate_candidate() before insertion.
      Rejected candidates are logged at DEBUG level (not silently dropped).
      When nothing is extracted from substantial text, that is also logged
      so the extraction pipeline stays auditable.
    """
    entities_n = 0
    relations_n = 0
    rejected: List[str] = []   # (name:reason) pairs collected for debug log
    text = (text or "")

    def _guarded_add_entity(
        name: str, etype: str, conf: float, src: str, **kwargs: Any
    ) -> bool:
        """Validate, then add. Returns True if accepted."""
        ok, adj, reason = _validate_candidate(name, etype, conf, src)
        if not ok:
            rejected.append(f"{name!r}:{reason}")
            return False
        _add_entity_inplace(g, name, etype, confidence=adj, source=src, **kwargs)
        return True

    # ── Pattern 3: "X created/built/wrote/authored Y" ─────────────────────────
    for m in _CREATED_RE.finditer(text):
        src, tgt = m.group(1).strip(), m.group(2).strip()
        if (src and tgt
                and _guarded_add_entity(src, "unknown", 0.62, source)
                and _guarded_add_entity(tgt, "unknown", 0.62, source)):
            _add_relation_inplace(g, src, "created", tgt, confidence=0.68, source=source)
            entities_n += 2; relations_n += 1

    # ── Pattern 4: "X works on Y" ─────────────────────────────────────────────
    for m in _WORKS_RE.finditer(text):
        src, tgt = m.group(1).strip(), m.group(2).strip()
        if (src and tgt
                and _guarded_add_entity(src, "unknown", 0.58, source)
                and _guarded_add_entity(tgt, "unknown", 0.58, source)):
            _add_relation_inplace(g, src, "works_on", tgt, confidence=0.62, source=source)
            entities_n += 2; relations_n += 1

    # ── Pattern 5: "X uses Y" ─────────────────────────────────────────────────
    for m in _USES_RE.finditer(text):
        src, tgt = m.group(1).strip(), m.group(2).strip()
        if (src and tgt
                and _guarded_add_entity(src, "unknown", 0.52, source)
                and _guarded_add_entity(tgt, "unknown", 0.52, source)):
            _add_relation_inplace(g, src, "uses", tgt, confidence=0.55, source=source)
            entities_n += 2; relations_n += 1

    # ── Pattern 6: "X cares about Y" ──────────────────────────────────────────
    for m in _CARES_RE.finditer(text):
        src = m.group(1).strip()
        tgt = re.sub(r'[.,;!?]+$', '', m.group(2).strip()).strip()
        if (src and tgt and len(tgt) >= 2
                and _guarded_add_entity(src, "person", 0.55, source)
                and _guarded_add_entity(tgt, "unknown", 0.50, source)):
            _add_relation_inplace(g, src, "cares_about", tgt, confidence=0.55, source=source)
            entities_n += 2; relations_n += 1

    # ── Pattern 7: Bare proper noun sequences (weakest signal) ────────────────
    seen: Set[str] = set()
    for m in _PROPER_RE.finditer(text):
        noun = m.group(1).strip()
        if noun in seen or noun.lower() in _STOPWORDS:
            continue
        seen.add(noun)
        words = noun.split()
        if len(words) == 1 and len(noun) < 4:
            rejected.append(f"{noun!r}:too_short_bare")
            continue
        etype = _infer_type(noun)
        if _guarded_add_entity(noun, etype, 0.40, "bare_proper_noun"):
            entities_n += 1

    # ── Audit log ─────────────────────────────────────────────────────────────
    if rejected:
        _log.debug("[kg] %s: rejected %d candidate(s): %s",
                   source, len(rejected), ", ".join(rejected[:8]))
    if entities_n == 0 and relations_n == 0 and len(text) > 50:
        _log.debug("[kg] no extractions from %d-char text (source=%s): %.80s…",
                   len(text), source, text)

    return entities_n, relations_n


# ─── spaCy-based extraction (preferred; regex above is the fallback) ──────────
# Entities come from spaCy NER; typed relations come from the dependency parse
# (subject→verb→object) used as a rule matcher — more robust than the regexes.
# Every candidate still passes the SAME noise filters (_validate_candidate →
# _is_noise / _STOPWORDS). If spaCy or its model is unavailable, we fall back to
# the regex parser — spaCy is not a hard dependency.
def _get_nlp() -> Any:
    from brain.utils.nlp_model import get_nlp
    return get_nlp()


def _spacy_available() -> bool:
    return _get_nlp() is not None


# spaCy NER label → graph entity type
_NER_TYPE: Dict[str, str] = {
    "PERSON": "person", "ORG": "organization", "NORP": "organization",
    "GPE": "place", "LOC": "place", "FAC": "place",
    "PRODUCT": "tool", "WORK_OF_ART": "concept", "LANGUAGE": "concept",
    "EVENT": "event",
}
def _try_add_entity(g: Dict, name: str, etype: str, conf: float, src: str,
                    rejected: List[str], **kwargs: Any) -> bool:
    """Validate (noise filters + type adjustment) then add. True if accepted."""
    name = (name or "").strip()
    if not name:
        return False
    ok, adj, reason = _validate_candidate(name, etype, conf, src)
    if not ok:
        rejected.append(f"{name!r}:{reason}")
        return False
    _add_entity_inplace(g, name, etype, confidence=adj, source=src, **kwargs)
    return True


def _span_text(tok) -> str:
    """Full proper-noun span for a dependency token (e.g. 'Ric Massey', not 'Massey')."""
    for e in tok.doc.ents:
        if e.start <= tok.i < e.end:
            return e.text.strip()
    parts = [tok] + [c for c in tok.children if c.dep_ in ("compound", "flat", "amod")]
    parts.sort(key=lambda t: t.i)
    return " ".join(t.text for t in parts).strip()


def _extract_with_spacy(g: Dict, text: str, source: str) -> Tuple[int, int]:
    nlp = _get_nlp()
    if nlp is None:
        return _extract_with_regex(g, text, source)
    entities_n = 0
    rejected: List[str] = []
    doc = nlp((text or "")[:5000])

    # 1) Named entities
    for ent in doc.ents:
        etype = _NER_TYPE.get(ent.label_)
        if etype is None:       # dates, counts, amounts: values, not things
            continue
        name = re.sub(r"^the\s+|['’]s$", "", ent.text.strip())
        if _try_add_entity(g, name, etype, 0.62, source, rejected,
                           extra_tags=[ent.label_.lower()]):
            entities_n += 1

    # 2) Proper-noun chunks NER missed (weakest signal)
    for chunk in doc.noun_chunks:
        root = chunk.root
        if root.pos_ == "PROPN" and not root.ent_type_:
            name = _span_text(root)
            if name.lower() in _STOPWORDS:
                continue
            if _try_add_entity(g, name, _infer_type(name), 0.42, "spacy_propn", rejected):
                entities_n += 1

    if rejected:
        _log.debug("[kg] %s(spacy): rejected %d candidate(s): %s",
                   source, len(rejected), ", ".join(rejected[:8]))
    return entities_n, 0


# Concept / definitional capture (LLM-free). The NER + proper-noun extractors
# above are tuned for named entities (people, places, orgs) and miss lowercase
# common-noun CONCEPTS — exactly what research and reading produce ("a black hole
# is a region of spacetime"). Without this, what Orrin reads never becomes durable
# knowledge when the LLM is offline. Tulving (1972): episode → semantic.
_RESEARCH_TOPIC_RE = re.compile(r"\[(?:research|read)\]\s+(.+?)\s*[:—]", re.IGNORECASE)
_RESEARCHED_RE = re.compile(r"researched\s+['\"]([^'\"]{2,60})['\"]", re.IGNORECASE)


def _apply_facts(g: Dict, text: str, source: str, antecedent: str = "") -> Tuple[int, int]:
    """Write the shared parser's facts into the graph (entities, typed relations,
    and the defining phrase as an `is_a` / `means` property on the subject)."""
    e = r = 0
    for f in parse_facts(text, source, antecedent=antecedent):
        # The word gates apply; the confidence is the fact's own.
        sides = [f.subject] if f.relation == "means" else [f.subject, f.object]
        if not all(_validate_candidate(n, "concept", 0.9, source)[0] for n in sides):
            continue
        defines = f.relation in ("is_a", "means")
        etype = _infer_type(f.subject, f.object) if f.relation == "is_a" else "unknown"
        if defines and etype == "unknown":
            etype = "concept"
        eid = _add_entity_inplace(g, f.subject, etype, confidence=f.confidence, source=source)
        if not eid:
            continue
        e += 1
        ent = g["entities"][eid]
        if defines and ent.get("type") == "unknown":
            ent["type"] = etype
        kept = f.confidence >= USABLE
        if f.relation != "means":
            if not _add_relation_inplace(g, f.subject, f.relation, f.object,
                                         confidence=f.confidence, source=source):
                continue
            r += 1
            # Filed under the names as given ("the Moon" is not normalized there).
            rel = next((x for x in reversed(g["relations"])
                        if x.get("source_id") == _entity_id(f.subject)
                        and x.get("relation") == f.relation
                        and x.get("target_id") == _entity_id(f.object)), None)
            kept = rel is not None and usable(rel)
            if kept and rel is not None:   # a confirmed fact makes its subject usable too
                ent["confidence"] = max(float(ent.get("confidence", 0.0)),
                                        float(rel["confidence"]))
        props = ent.setdefault("properties", {})
        if defines and f.gloss and kept:
            props[f.relation] = f.gloss[:120]
    return e, r


def _extract_definitional(g: Dict, text: str, source: str, antecedent: str = "") -> Tuple[int, int]:
    """The researched topic itself ("[research] X: …"), then every parsed fact."""
    e = 0
    t = strip_quarantine(text or "")
    m = _RESEARCH_TOPIC_RE.search(t[:1000]) or _RESEARCHED_RE.search(t[:1000])
    if m:
        topic = m.group(1).strip().strip("'\"").strip()
        if topic and 2 <= len(topic) <= 60 and topic.lower() not in _STOPWORDS:
            ok, adj, _reason = _validate_candidate(topic, "concept", 0.62, "research")
            if ok:
                _add_entity_inplace(g, topic, "concept", confidence=adj, source=source)
                e += 1
    e_facts, r_facts = _apply_facts(g, t, source, antecedent)
    return e + e_facts, r_facts


def _extract_from_text_inplace(g: Dict, text: str, source: str,
                               antecedent: str = "") -> Tuple[int, int]:
    """
    Extract entities + relations from text (LLM-free). Facts come from the shared
    parser (language/parse.py); names come from spaCy, or proper-noun patterns when
    the model is missing. `source` is canonical: user:… / web:… / own_log.
    """
    source = canonical_source(source)
    e_def, r_def = _extract_definitional(g, text, source, antecedent)
    text = clean_text(text, casual=is_user(source))
    if _spacy_available():
        try:
            e, r = _extract_with_spacy(g, text, source)
            return e_def + e, r_def + r
        except Exception as exc:
            _log.warning("[kg] spaCy extraction failed (%s) — regex fallback", exc)
    e, r = _extract_with_regex(g, text, source)
    return e_def + e, r_def + r
