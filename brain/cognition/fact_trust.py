"""
cognition/fact_trust.py — where a fact came from and how far to rely on it.

One rule set for every store that keeps facts (knowledge graph, symbolic world
model, concept memory), written into the `source` and `confidence` fields they
already have:

  user:<person id>   told directly by a person            trusted
  web:<url or site>  read in a clean definition           usable
                     read in any other sentence           kept, not used
  own_log            his own notes and memory entries     kept, not used

"Kept, not used" facts stay out of answers and research topics until a second
independent source, or a person, says the same thing.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urlparse

USER_CONFIDENCE = 0.90
WEB_DEFINITION_CONFIDENCE = 0.60
LOW_CONFIDENCE = 0.35
USABLE = 0.50               # below this: not in answers, not a research topic
CONFIRMED_CONFIDENCE = 0.65
_CEILING = 0.98

OWN_LOG = "own_log"
_WEB_LABELS = frozenset({"web", "web_research", "web_search", "fetch_and_read", "wikipedia",
                         "rss", "research", "external_web"})
_TAG_SOURCE_RE = re.compile(r"\[EXTERNAL/UNTRUSTED\s+source=([^\]\s]+)")


def user_source(context: Optional[Dict[str, Any]] = None) -> str:
    ctx = context or {}
    return f"user:{ctx.get('person_id') or ctx.get('user_id') or 'unknown'}"


def web_source(where: Any) -> str:
    return f"web:{str(where or 'unknown').strip()[:160]}"


def canonical_source(source: Any, context: Optional[Dict[str, Any]] = None) -> str:
    """Map a caller's label onto the three families above."""
    s = str(source or "").strip()
    if s.startswith(("user:", "web:")) or s == OWN_LOG:
        return s
    if s in ("user_input", "conversation", "user"):
        return user_source(context)
    if s in _WEB_LABELS:
        return web_source(s)
    if s.startswith(("http://", "https://", "wikipedia:")):
        return web_source(s)
    return OWN_LOG


def source_of_text(text: str, default: str = OWN_LOG) -> str:
    """A memory entry that quotes the web keeps the web as its source."""
    m = _TAG_SOURCE_RE.search(str(text or ""))
    return web_source(m.group(1)) if m else default


def is_user(source: Any) -> bool:
    return str(source or "").startswith("user:")


def is_web(source: Any) -> bool:
    return str(source or "").startswith("web:")


def base_confidence(source: str, *, clean_definition: bool = False) -> float:
    if is_user(source):
        return USER_CONFIDENCE
    if is_web(source) and clean_definition:
        return WEB_DEFINITION_CONFIDENCE
    return LOW_CONFIDENCE


def origin(source: str) -> str:
    """Two facts are independent only when their origins differ. Two pages of one site
    are one origin. So are Wikipedia and an unnamed search result, because search
    summaries usually quote Wikipedia. His own notes confirm nothing."""
    s = str(source or "")
    if is_web(s):
        where = s[4:]
        host = urlparse(where).netloc if "://" in where else where.split(":")[0]
        host = host.lower().removeprefix("www.")
        return "web:wikipedia" if host in _WEB_LABELS | {"unknown"} or "wikipedia" in host \
            else f"web:{host}"
    return s


def usable(entry: Any) -> bool:
    """May this stored fact be used in an answer or as a research topic? Entries
    written before confidence existed (seeds, bootstrap) count as usable."""
    if not isinstance(entry, dict):
        return False
    try:
        return float(entry.get("confidence", 1.0)) >= USABLE
    except (TypeError, ValueError):
        return False


def reinforce(entry: Dict[str, Any], source: str, confidence: float) -> None:
    """The same fact again. Repetition from one origin barely counts; a second
    independent origin or a person confirms it, and clears a clash flag."""
    old = float(entry.get("confidence", 0.5))
    seen: List[str] = list(entry.get("sources") or [str(entry.get("source") or "")])
    known = {origin(s) for s in seen}
    fresh = origin(source) not in known and source != OWN_LOG
    if is_user(source):
        if not is_user(entry.get("source")):
            entry["source"] = source
        entry["confidence"] = round(max(old, confidence), 4)
        entry.pop("clash", None)
    elif fresh and is_web(source) and any(k != OWN_LOG for k in known):
        combined = 1.0 - (1.0 - old) * (1.0 - confidence)
        entry["confidence"] = round(min(_CEILING, max(combined, CONFIRMED_CONFIDENCE)), 4)
        entry.pop("clash", None)
    elif fresh and is_web(source):
        entry["source"] = source          # only his own notes said it before
        entry["confidence"] = round(max(old, confidence), 4)
    elif old >= USABLE:
        entry["confidence"] = round(min(_CEILING, old + 0.02), 4)
    if source not in seen:
        entry["sources"] = (seen + [source])[-8:]


def _head(phrase: str) -> str:
    words = str(phrase or "").lower().split(" of ")[0].split()
    return words[-1] if words else ""


def find_clash(subject: str, obj: str, confidence: float,
               known: Iterable[Dict[str, Any]]) -> str:
    """The stored is_a this new one contradicts, as "subject is_a object", or "".
    `known` rows carry subject/object/confidence. Only a MORE trusted fact counts;
    equals sit side by side. Rows that agree on the head noun ("tv show",
    "science fiction tv show") or are one is_a step apart do not clash."""
    s, o = subject.lower().strip(), obj.lower().strip()
    rows = [(str(r.get("subject") or "").lower(), str(r.get("object") or "").lower(),
             float(r.get("confidence") or 0.0)) for r in known]
    parents: Dict[str, set[str]] = {}
    for a, b, _c in rows:
        parents.setdefault(a, set()).add(b)
    for a, b, conf in rows:
        if conf <= confidence:
            continue
        if a == o and b == s:
            return f"{a} is_a {b}"          # the reverse is already trusted
        if a != s or b == o or _head(b) == _head(o):
            continue
        if o in parents.get(b, ()) or b in parents.get(o, ()):
            continue
        return f"{a} is_a {b}"
    return ""
