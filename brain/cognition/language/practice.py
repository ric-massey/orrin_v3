# brain/cognition/language/practice.py
#
# Practice sentences: what Orrin says is kept as a (thought -> sentence) pair,
# so the native organ learns to say it from the thought — the narrator's diary
# lines (acquisition.py) and the replies whose words follow from their thought
# (diary replies, "What's X?" questions — speech_generator._PRACTISED_REPLIES).
#
# Only sentences fit to be learned are kept: Run 14 also said things like
# "Something relevant — Working memory summary: - Spoke: …" and
# "Rics-MacBook-Air-3.local (tool): 24.5.0; load_1m=2", and those must never
# become practice.
from __future__ import annotations

import re
from typing import Any, Dict, List

from brain.utils.failure_counter import record_failure

_MIN_CHARS = 8
_MAX_CHARS = 240
_JUNK = re.compile(
    r"\[|\]|\{|\}|working memory|wikipedia/|external/|untrusted|\.local\b|load_\d|"
    r"\b\w+_\w+\b|https?:|\d+\.\d+\.\d+|referenced \d+ times",
    re.I)
_ALPHA = re.compile(r"[A-Za-z']+")


def fit_to_practise(sentence: str) -> bool:
    """True if `sentence` is plain language worth learning to say."""
    s = str(sentence or "").strip()
    if not (_MIN_CHARS <= len(s) <= _MAX_CHARS) or _JUNK.search(s):
        return False
    words = _ALPHA.findall(s)
    if len(words) < 2:
        return False
    if sum(len(w) for w in words) / max(1, len(s)) < 0.6:      # mostly letters
        return False
    try:
        from brain.utils.felt_lexicon import has_scaffold, is_internal_identifier
        from brain.cognition.language.acquisition_noise import _is_log_noise
        if has_scaffold(s) or is_internal_identifier(s) or _is_log_noise(s):
            return False
    except ImportError as exc:
        record_failure("practice.fit_to_practise", exc)
        return False
    return True


def thought_from_plan(plan: Dict[str, Any], comprehension: Dict[str, Any]) -> Dict[str, Any]:
    """The thought object behind a spoken reply: what was meant, not the words."""
    if isinstance(plan.get("diary_event"), dict):
        from brain.cognition.language.diary import thought_for
        t = thought_for(plan["diary_event"])
        t["recipient"] = "user"
        return t
    refs: List[Dict[str, str]] = []
    topic = str(plan.get("ask_topic") or "")
    if topic:
        refs.append({"type": "topic", "handle": topic})
    else:
        for t in (comprehension.get("topics") or [])[:2]:
            if isinstance(t, str) and t.strip():
                refs.append({"type": "topic", "handle": t.strip()[:40]})
    return {
        "intent": str(plan.get("response_type") or "reply"),
        "recipient": "user",
        "affect": {"felt": str(plan.get("tone") or "")},
        "concept_refs": refs,
        "stance": "first_person",
    }


def record(thought: Dict[str, Any], sentence: str) -> bool:
    """Keep one practice pair if the sentence is fit to learn. Best-effort."""
    if not isinstance(thought, dict) or not fit_to_practise(sentence):
        return False
    try:
        from brain.cognition.language.acquisition import _append_narration_pair
        _append_narration_pair(thought, str(sentence).strip())
        return True
    except Exception as exc:
        record_failure("practice.record", exc)
        return False
