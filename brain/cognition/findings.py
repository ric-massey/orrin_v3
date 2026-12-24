# brain/cognition/findings.py
#
# What a piece of text taught about a subject: the facts the sentence parser accepts,
# that are about that subject and not a namesake or a neighbour, and that were not
# already stored. New graph nodes are not findings (Run 14: "Evolutionary economics is
# a school of economic thought" was filed as an answer about evolutionary biology).
from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

from brain.cognition.fact_trust import find_clash, usable
from brain.cognition.language.parse import Fact, parse_facts
from brain.utils.failure_counter import record_failure
from brain.utils.subject_terms import matched_terms, subject_terms

ANSWERED = 1.0       # one plain definition, or two weaker statements


def same_subject(topic: str, name: str, *, part: float = 0.5) -> bool:
    """Whether `name` is `topic` itself: no word of its own, and enough of the topic's."""
    want, got = subject_terms(topic), subject_terms(name)
    if not want or not got or len(matched_terms(got, topic)) < len(got):
        return False
    return len(matched_terms(want, name)) >= part * len(want)


def stored_facts(subject: str) -> List[Dict[str, Any]]:
    """Trusted stored relations of `subject`: rows of relation/object/confidence/source."""
    from brain.cognition.knowledge_graph_core import _entity_id, _load_graph
    eid = _entity_id(subject)
    return [{"subject": subject, "relation": r.get("relation"), "object": r.get("target_name"),
             "confidence": r.get("confidence"), "source": r.get("source")}
            for r in _load_graph()["relations"] if r.get("source_id") == eid and usable(r)]


def _alias_sentence(topic: str, text: str, fact: Fact) -> bool:
    """"Ilex or holly is a genus …": the fact is filed under the other name."""
    return bool(re.search(rf"{re.escape(fact.subject)}\b[^.\n]{{0,40}}\bor\s+(?:the\s+)?"
                          rf"{re.escape(topic)}\s+(?:is|are|was|were)\b", text, re.IGNORECASE))


def findings_about(topic: str, text: str, source: str,
                   *, title_only: bool = False) -> Tuple[float, List[Fact]]:
    """(weight, facts) that `text` adds about `topic`. Call it before storing the text.
    A definition the trust rules accept weighs 1, any other accepted statement ½.
    `title_only`: `topic` is an article's headline, which names more than one thing."""
    try:
        rows = [r for r in stored_facts(topic) if r["relation"] == "is_a"]
        known = {(r["relation"], str(r["object"]).lower()) for r in stored_facts(topic)}
        kept: List[Fact] = []
        weight = 0.0
        for fact in parse_facts(text, source):
            if not (same_subject(topic, fact.subject, part=0.0 if title_only else 0.5)
                    or _alias_sentence(topic, text, fact)):
                continue
            key = (fact.relation, fact.object.lower())
            if key in known:
                continue
            if fact.relation == "is_a" and find_clash(topic, fact.object, fact.confidence, rows):
                continue        # another sense of the word than the one he was told
            known.add(key)
            kept.append(fact)
            weight += 1.0 if usable({"confidence": fact.confidence}) else 0.5
        return weight, kept
    except Exception as exc:
        record_failure("findings.findings_about", exc)
        return 0.0, []
