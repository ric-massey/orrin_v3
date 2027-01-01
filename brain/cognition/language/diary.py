# brain/cognition/language/diary.py
#
# Diary sentences: plain first-person lines about what actually happened.
#
# Run 14 wrote 129 narrations and every one said "something present but hard to
# name" — a feeling with no referent. The events were there (decide_to_write_code
# blocked 16 times in a row, 58 questions answered) but nothing turned them into
# words. This module does: it reads the event stores and renders one sentence per
# new event, e.g. "I tried to write code 16 times, it wouldn't let me."
#
# Event sources (read-only, pull-based):
#   • action_impossibility.json — actions the gate kept refusing (with a count)
#   • answered_questions.json   — questions he found an answer to
#   • diary_log.jsonl           — events other modules push with note_event()
#                                 (a book read, a question asked, an answer taught)
#
# Each consumer (the narrator, the speaker) keeps its own cursor, so an event is
# told once per consumer. Symbolic and offline; no LLM.
from __future__ import annotations

import json
import random
import re
import time
from typing import Any, Dict, List, Optional

from brain.paths import DATA_DIR
from brain.utils.failure_counter import record_failure
from brain.utils.json_utils import load_json, save_json

_LOG_FILE = DATA_DIR / "language" / "diary_log.jsonl"
_CURSOR_FILE = DATA_DIR / "language" / "diary_cursor.json"
_IMPOSSIBLE_FILE = DATA_DIR / "action_impossibility.json"
_ANSWERED_FILE = DATA_DIR / "answered_questions.json"
_PAGES_FILE = DATA_DIR / "language" / "diary_pages.jsonl"
_LOG_KEEP = 2000

# A blocked action is worth a sentence once it has been refused this many times,
# and again each time the count grows by this much since it was last told.
_BLOCK_MIN = 3
_BLOCK_STEP = 5

# What a function is, said as something he tried to do ("I tried to ___").
# Unknown names go through _humanize; a name that can't be said plainly is skipped.
_ACT_INFINITIVE: Dict[str, str] = {
    "decide_to_write_code": "write code",
    "write_code": "write code",
    "run_code": "run code",
    "run_sandbox": "run code",
    "ask_llm": "ask the language model something",
    "compose_section": "write a section",
    "research_topic": "look something up",
    "wikipedia_search": "look something up on Wikipedia",
    "fetch_and_read": "read an article",
    "read_a_book": "read a book",
    "leave_note": "leave a note",
    "write_desktop_note": "leave a note on the desktop",
    "search_own_files": "search my own files",
    "grep_files": "search my files",
    "look_outward": "look outward",
    "self_review": "review how I've been doing",
    "plan_self_evolution": "plan a change to myself",
    "skill_synthesis": "build a new skill",
}

_BLOCK_FRAMES = (
    "I tried to {act} {n} times, it wouldn't let me.",
    "I tried to {act} {n} times and it wouldn't let me{why}.",
    "I kept trying to {act}, {n} times now, and it wouldn't let me{why}.",
    "{n} tries to {act}, and it wouldn't let me once{why}.",
)
_ANSWER_FRAMES = (
    "I wanted to know about {topic}. I found out {answer}.",
    "I looked up {topic}: {answer}.",
    "I read about {topic} and learned {answer}.",
)
_LOOKED_FRAMES = (
    "I looked up {topic}.",
    "I went and read about {topic}.",
)
_TAUGHT_FRAMES = (
    "I asked what {topic} is. I was told {answer}.",
    "I didn't know what {topic} was, so I asked. {answer_cap}.",
)
_ASKED_FRAMES = (
    "I asked what {topic} is.",
    "I didn't know what {topic} was, so I asked.",
)
_READ_FRAMES = (
    "I read some of {title}.",
    "I sat with {title} for a while.",
)

_WORD_RE = re.compile(r"^[a-z]+$")
_LOWER_OPENERS = {"the", "a", "an", "it", "this", "that", "in", "there", "its"}


# ── pushing events ────────────────────────────────────────────────────────────

def note_event(kind: str, **fields: Any) -> None:
    """Append one event for the diary to tell (best-effort, bounded)."""
    if not kind:
        return
    rec = {"kind": str(kind), "ts": time.time(), **fields}
    try:
        line = json.dumps(rec, ensure_ascii=False)
        _LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        old: List[str] = []
        if _LOG_FILE.exists():
            old = _LOG_FILE.read_text(encoding="utf-8", errors="ignore").splitlines()
        old.append(line)
        _LOG_FILE.write_text("\n".join(old[-_LOG_KEEP:]) + "\n", encoding="utf-8")
    except Exception as exc:
        record_failure("diary.note_event", exc)


# ── rendering ─────────────────────────────────────────────────────────────────

def _humanize(fn: str) -> str:
    """A function name said plainly, or '' if it can't be. Strips decision
    prefixes; every remaining part must be a plain lowercase word."""
    name = str(fn or "").strip().lower()
    for pre in ("decide_to_", "attempt_to_", "try_to_", "attempt_"):
        if name.startswith(pre):
            name = name[len(pre):]
    parts = [p for p in name.split("_") if p]
    if not (1 <= len(parts) <= 4) or not all(_WORD_RE.match(p) for p in parts):
        return ""
    return " ".join(parts)


def act_phrase(fn: str) -> str:
    return _ACT_INFINITIVE.get(str(fn or ""), "") or _humanize(fn)


def why_kind(reason: str) -> str:
    """The cause of a refusal, as a fact the thought carries: 'nomodel',
    'offline', 'notool' or ''."""
    low = str(reason or "").lower()
    if "llm" in low or "language model" in low or "provider" in low:
        return "nomodel"
    if "network" in low or "offline" in low:
        return "offline"
    if "tool" in low or "unavailable" in low or "circuit" in low:
        return "notool"
    return ""


# How each cause is said; conditional_render checks a rendering names only the
# cause its thought holds.
WHY_PHRASES = {
    "nomodel": " — there's no language model connected to do it with",
    "offline": " — I couldn't reach the network",
    "notool": " — the tool it needs wasn't there",
}


def _why(reason: str) -> str:
    return WHY_PHRASES.get(why_kind(reason), "")


def _clean_answer(text: str, topic: str) -> str:
    """One readable clause from a stored answer, or '' if it is junk."""
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    if not s or "[" in s or "/" in s or "wikipedia" in s.lower():
        return ""
    s = re.split(r"(?<=[.!?])\s", s)[0].rstrip(" .!?;:,")
    if s.lower().startswith(("is ", "are ", "was ", "were ")) and topic:
        s = f"{topic} {s}"
    words = s.split()
    if len(words) < 4 or len(s) > 180 or words[0].lower() in ("what", "who", "how", "why"):
        return ""
    w0 = words[0]
    ordinary = (w0.lower() in _LOWER_OPENERS
                or w0.lower() in topic.lower().split()
                or f" {w0.lower()} " in f" {s.lower()[len(w0):]} " and w0.lower() not in s[len(w0):])
    if w0[:1].isupper() and not w0.isupper() and ordinary:
        s = s[0].lower() + s[1:]
    return s


_Q_TOPIC_RES = (
    re.compile(r"^what is there about (.+?) that ", re.I),
    re.compile(r"^what (?:actually )?(?:is|are) (.+?)(?: explained)?(?:,| beyond|\?|$)", re.I),
    re.compile(r"^(?:how|why) does (.+?) (?:work|happen)", re.I),
)
# A topic opening with one of these is a sentence fragment the concept miner
# mistook for a name ("He repeatedly", "Often these", "Our Life").
_NOT_TOPIC_START = {
    "he", "she", "they", "we", "i", "you", "it", "our", "his", "her", "their",
    "its", "my", "your", "often", "these", "those", "this", "that", "some", "many",
    "there", "here", "when", "while", "also", "however", "products", "explanations",
    "study", "may", "all", "below", "above", "attempts", "scholars", "theory",
}


def _question_topic(question: str) -> str:
    q = str(question or "").strip()
    for rx in _Q_TOPIC_RES:
        m = rx.search(q)
        if m:
            t = m.group(1).strip(" ,.?")
            words = t.split()
            if not (2 <= len(t) <= 60) or not words:
                return ""
            if words[0].lower() in _NOT_TOPIC_START or any(c in t for c in "'—[("):
                return ""
            return t
    return ""


def render(event: Dict[str, Any]) -> str:
    """One diary sentence for an event, or '' if it can't be said plainly."""
    kind = str(event.get("kind") or "")
    if kind == "blocked":
        act = act_phrase(event.get("act", ""))
        n = int(event.get("tries") or 0)
        if not act or n < 2:
            return ""
        why = _why(event.get("reason", ""))
        frame = random.choice(_BLOCK_FRAMES if why else _BLOCK_FRAMES[:1] + _BLOCK_FRAMES[2:])
        line = frame.format(act=act, n=n, why=why)
        return line[0].upper() + line[1:]
    if kind == "answered":
        topic = str(event.get("topic") or "").strip()
        if not topic:
            return ""
        raw = str(event.get("answer") or "").strip()
        answer = _clean_answer(raw, topic)
        # Quote the answer only when it is a whole sentence; a slice from the
        # middle of a page ("corrupted by physical damage to …") is not said.
        whole = raw[:1].isupper() or raw.lower().startswith(topic.lower())
        if not answer or not whole:
            return random.choice(_LOOKED_FRAMES).format(topic=topic)
        return random.choice(_ANSWER_FRAMES).format(topic=topic, answer=answer)
    if kind == "taught":
        topic = str(event.get("topic") or "").strip()
        answer = _clean_answer(event.get("answer", ""), topic)
        if not topic or not answer:
            return ""
        return random.choice(_TAUGHT_FRAMES).format(
            topic=topic, answer=answer, answer_cap=answer[0].upper() + answer[1:])
    if kind == "asked":
        topic = str(event.get("topic") or "").strip()
        return random.choice(_ASKED_FRAMES).format(topic=topic) if topic else ""
    if kind == "read":
        title = str(event.get("title") or "").strip()
        return random.choice(_READ_FRAMES).format(title=f"“{title}”") if title else ""
    return ""


# ── pulling new events ────────────────────────────────────────────────────────

def _load_cursor(consumer: str) -> Dict[str, Any]:
    allc = load_json(_CURSOR_FILE, default_type=dict) or {}
    cur = allc.get(consumer) if isinstance(allc, dict) else None
    return cur if isinstance(cur, dict) else {"blocked": {}, "answered_ts": 0.0, "log_ts": 0.0}


def _save_cursor(consumer: str, cur: Dict[str, Any]) -> None:
    try:
        allc = load_json(_CURSOR_FILE, default_type=dict) or {}
        if not isinstance(allc, dict):
            allc = {}
        allc[consumer] = cur
        save_json(_CURSOR_FILE, allc)
    except Exception as exc:
        record_failure("diary._save_cursor", exc)


def _pending(cur: Dict[str, Any]) -> List[Dict[str, Any]]:
    """New events past this cursor, oldest first."""
    out: List[Dict[str, Any]] = []
    told = cur.get("blocked") or {}
    imp = load_json(_IMPOSSIBLE_FILE, default_type=dict) or {}
    if isinstance(imp, dict):
        for fn, row in imp.items():
            if not isinstance(row, dict):
                continue
            n = int(row.get("consecutive") or 0)
            last = int(told.get(fn) or 0)
            if n >= _BLOCK_MIN and (last == 0 or n - last >= _BLOCK_STEP or n < last):
                out.append({"kind": "blocked", "act": fn, "tries": n,
                            "reason": row.get("reason", ""), "ts": float(row.get("ts") or 0)})
    aq = load_json(_ANSWERED_FILE, default_type=list) or []
    since = float(cur.get("answered_ts") or 0.0)
    if isinstance(aq, list):
        for r in aq:
            if not isinstance(r, dict) or float(r.get("ts") or 0) <= since:
                continue
            topic = _question_topic(r.get("question", ""))
            out.append({"kind": "answered", "topic": topic, "answer": r.get("answer", ""),
                        "ts": float(r.get("ts") or 0)})
    log_since = float(cur.get("log_ts") or 0.0)
    if _LOG_FILE.exists():
        try:
            for ln in _LOG_FILE.read_text(encoding="utf-8", errors="ignore").splitlines()[-200:]:
                try:
                    rec = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(rec, dict) and float(rec.get("ts") or 0) > log_since:
                    out.append(rec)
        except OSError as exc:
            record_failure("diary._pending.log", exc)
    out.sort(key=lambda e: float(e.get("ts") or 0))
    return out


def _advance(cur: Dict[str, Any], ev: Dict[str, Any]) -> None:
    kind = ev.get("kind")
    ts = float(ev.get("ts") or 0)
    if kind == "blocked":
        cur.setdefault("blocked", {})[str(ev.get("act"))] = int(ev.get("tries") or 0)
    elif kind == "answered":
        cur["answered_ts"] = max(float(cur.get("answered_ts") or 0), ts)
    else:
        cur["log_ts"] = max(float(cur.get("log_ts") or 0), ts)


def next_entry(consumer: str = "narrator") -> Optional[Dict[str, Any]]:
    """The next untold event for `consumer`, rendered: {"event", "line"} or None.
    Events that can't be said plainly are consumed silently so they don't block
    the queue."""
    try:
        cur = _load_cursor(consumer)
        found: Optional[Dict[str, Any]] = None
        for ev in _pending(cur):
            _advance(cur, ev)
            line = render(ev)
            if line:
                found = {"event": ev, "line": line}
                break
        _save_cursor(consumer, cur)
        return found
    except Exception as exc:
        record_failure("diary.next_entry", exc)
        return None


def thought_for(event: Dict[str, Any]) -> Dict[str, Any]:
    """The structured thought object behind a diary line (THOUGHT_OBJECT_SPEC):
    what the organ is conditioned on when it practises saying it. `facts` carries
    the specifics a faithful rendering must keep (the count, the topic)."""
    kind = str(event.get("kind") or "")
    refs: List[Dict[str, str]] = []
    facts: Dict[str, Any] = {"event": kind}
    if kind == "blocked":
        refs.append({"type": "act", "handle": act_phrase(event.get("act", ""))})
        facts["tries"] = int(event.get("tries") or 0)
        facts["outcome"] = "refused"
        why = why_kind(event.get("reason", ""))
        if why:
            facts["why"] = why
    elif kind in ("answered", "taught", "asked"):
        refs.append({"type": "topic", "handle": str(event.get("topic") or "")})
    elif kind == "read":
        refs.append({"type": "book", "handle": str(event.get("title") or "")})
    return {
        "intent": "diary",
        "recipient": "self",
        "affect": {},
        "concept_refs": [r for r in refs if r["handle"]],
        "facts": facts,
        "stance": "first_person",
    }


def in_his_words(event: Dict[str, Any], template_line: str) -> Dict[str, str]:
    """Say a diary event: in the organ's own words when its gate is open and the
    rendering keeps the facts (conditional_render), else the template line.
    Returns {"line", "voice": "own"|"template"}."""
    own = None
    try:
        from brain.cognition.language.conditional_render import render_from_thought
        own = render_from_thought(thought_for(event))
    except Exception as exc:
        record_failure("diary.in_his_words", exc)
    if own:
        return {"line": own, "voice": "own"}
    return {"line": template_line, "voice": "template"}


def write_page(line: str, voice: str, kind: str = "") -> None:
    """Append one diary page (what he wrote, and whose words they were) — the
    record of the handoff from template to his own voice."""
    try:
        _PAGES_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(_PAGES_FILE, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": time.time(), "line": line, "voice": voice,
                                 "kind": kind}, ensure_ascii=False) + "\n")
    except OSError as exc:
        record_failure("diary.write_page", exc)
