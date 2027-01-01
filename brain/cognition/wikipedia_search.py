# brain/cognition/wikipedia_search.py
# Looks up Wikipedia summaries using the free REST API (no API key required).
from __future__ import annotations
from brain.core.runtime_log import get_logger

import json
import re
import time
import urllib.parse
from typing import Dict, Any, Optional

from brain.utils.log import log_activity, log_private
from brain.cognition.web_fetch import WebRefused, _get
from brain.cog_memory.long_memory import update_long_memory
from brain.utils.content_quarantine import quarantine_text, quarantine_extra
from brain.utils.failure_counter import record_failure
_log = get_logger(__name__)

_LAST_WIKI_TS: float = 0.0
_MIN_INTERVAL_S: float = 300.0  # at most every 5 minutes
_STRIP_TAGS = re.compile(r'<[^>]+>')


def wikipedia_resting() -> bool:
    """wikipedia_search is inside its own rest interval, so picking it does nothing."""
    return time.time() - _LAST_WIKI_TS < _MIN_INTERVAL_S


def wikipedia_search(context: Dict[str, Any] = None) -> Any:
    """Look up a Wikipedia article driven by current exploration_drive or active threads."""
    global _LAST_WIKI_TS
    now = time.time()
    if now - _LAST_WIKI_TS < _MIN_INTERVAL_S:
        return "Already searched Wikipedia recently — waiting before looking again."

    from brain.cognition.findings import ANSWERED, findings_about
    from brain.cognition.topic_worth import note_answer, withdraw
    context = context or {}
    query = _pick_query(context)
    _LAST_WIKI_TS = now   # a lookup that finds nothing rests too
    if not query:
        return {"changed": False, "declined": True,
                "reason": context.pop("_topic_declined", "") or "no topic worth looking into"}

    try:
        result = _wiki_summary(query)
    except WebRefused as exc:
        withdraw(query, str(exc))
        return "Wikipedia is refusing requests right now — waiting before looking again."
    from brain.cognition.web_research import _record_topic_attempt, _settle_topic
    _record_topic_attempt(query, success=bool(result))
    learned, _facts = findings_about(query, result["summary"], "web:wikipedia") if result else (0.0, [])
    note_answer(query, learned >= ANSWERED, actions=("wikipedia_search",))
    if not result:
        return f"Wikipedia had nothing for '{query}'."

    # Quarantine: the summary is fetched from Wikipedia and will flow into
    # prompts that drive goals and action selection (Finding 7). Wrap it
    # inline so any prompt that quotes it carries the untrusted marker.
    summary_q = quarantine_text(result['summary'][:400], source=f"wikipedia:{result['title']}")
    update_long_memory(
        f"[wikipedia] {result['title']}: {summary_q}",
        emotion="exploration_drive",
        event_type="world_perception",
        importance=3,
        context=context,
        extra=quarantine_extra({"source": "wikipedia", "query": query, "title": result["title"]}),
    )
    try:
        from brain.cognition.knowledge_graph import observe as _kg_observe
        _kg_observe(
            f"{result['title']}.\n{result['summary'][:1200]}",
            source=f"web:wikipedia:{result['title']}",
            context=context,
        )
    except Exception as _e:
        record_failure("wikipedia_search.knowledge_graph", _e)

    log_activity(f"[wikipedia_search] {result['title']}")
    text = f"Wikipedia on '{result['title']}': {result['summary'][:200]}"
    try:
        from brain.cognition.exploration_value import ReachOutcome, record_reach_outcome
        gain = record_reach_outcome("wikipedia_search", text, learned, context)
        _settle_topic(context, gain)
        from brain.cognition.answer_predictions import _note_reading
        _note_reading(query, str(result["summary"]))
        context["_last_reach_outcome"] = ReachOutcome(
            "world", acted=True, is_external=True, info_gain=gain,
            created_memory=True, satisfied_curiosity=gain > 0.0,
            inner_fn="wikipedia_search", text=text,
        )
    except (ImportError, TypeError, ValueError):  # best-effort reach-outcome record — never block the search
        pass
    return text


def _pick_query(context: Dict[str, Any]) -> str:
    """research_topic's own choice of subject, sharing its recently-tried cache. This used
    to fall back to his first core value: Run 14 got the "Growth" article 31 times and
    955 failed lookups."""
    from brain.cognition.web_research import _pick_topic
    return _pick_topic(context, "wikipedia_search")


def _wiki_summary(query: str, timeout: int = 8) -> Optional[Dict]:
    """Try page/summary endpoint first, fall back to opensearch."""
    slug = urllib.parse.quote(query.replace(" ", "_"))
    url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{slug}"
    try:
        raw = _get(url, timeout=timeout)
        data = json.loads(raw) if raw else {}
        extract = data.get("extract", "")
        if extract:
            return {"title": data.get("title", query), "summary": extract[:600]}
    except WebRefused:
        raise
    except Exception as e:
        log_private(f"[wikipedia_search] direct lookup failed '{query}': {e}")

    return _wiki_opensearch(query, timeout)


def _wiki_opensearch(query: str, timeout: int = 8) -> Optional[Dict]:
    """Use Wikipedia opensearch to find the best matching article."""
    try:
        q = urllib.parse.quote(query)
        url = (
            f"https://en.wikipedia.org/w/api.php"
            f"?action=query&list=search&srsearch={q}&format=json&srlimit=1"
        )
        raw = _get(url, timeout=timeout)
        data = json.loads(raw) if raw else {}
        results = data.get("query", {}).get("search", [])
        if not results:
            return None
        title   = results[0].get("title", "")
        snippet = _STRIP_TAGS.sub("", results[0].get("snippet", ""))
        if title and snippet:
            # Relevance gate: fuzzy search matches almost anything; only store
            # results whose title shares the query's content words.
            from brain.cognition.web_research import _title_matches_query
            if not _title_matches_query(query, title):
                log_private(f"[wikipedia_search] opensearch match '{title}' irrelevant to '{query}' — discarded")
                return None
            return {"title": title, "summary": snippet[:400]}
    except WebRefused:
        raise
    except Exception as _e:
        record_failure("wikipedia_search._wiki_opensearch", _e)
    return None
