# brain/cognition/past_reading.py
#
# What he read in earlier lives, read again once at birth. A reset wipes the knowledge
# graph and the goals daemon's artifacts, and the graph Run 14 left was mostly the old
# parser's "related_to" junk. The pages themselves were fine: keep their opening text
# (save), and at birth put each through the same call a live page read makes
# (knowledge_graph.observe, as fetch_and_read does), so the current parser decides what
# he knows. Nothing else is carried: no answers, memories or opinions.
from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any, Dict, List

from brain.paths import DATA_DIR, GOALS_DIR, PAST_READING_FILE
from brain.utils.failure_counter import record_failure
from brain.utils.topic_clean import strip_chrome

LEAD_CHARS = 1600            # what fetch_and_read gives observe from a page
_DONE_FILE = DATA_DIR / "past_reading_read.json"   # cleared by reset: re-read each life
_CITE_RE = re.compile(r"\[\s*(?:\d+|edit)\s*\]")
# Wikipedia's notes about the page, not about the subject ("For the physics concept,
# see Universe.", "This article is about the sense.", "Not to be confused with …").
_HATNOTE_RE = re.compile(r"^(?:for\b[^.]{0,120}\bsee\b|this article is about\b|"
                         r"not to be confused with\b|see also\b|main article\b|"
                         r".{0,80}\bredirects? here\b)", re.IGNORECASE)
# Page furniture: infobox source and maintenance banners.
_FURNITURE_RE = re.compile(r"\{\{|\}\}|\[\[|\]\]|\"wt\"|br\s*/>|ref name|<!--|"
                           r"\bthis (?:article|section)\b[^.]{0,40}\b(?:needs|relies|may)\b|"
                           r"please help improve|unsourced material|find sources|"
                           r"learn how and when to remove", re.IGNORECASE)
_DISAMBIGUATION_RE = re.compile(r"\bmay (?:also )?refer to\b", re.IGNORECASE)


def page_lead(raw: str) -> str:
    """The page's opening prose: chrome and citation marks dropped, sentence by sentence."""
    out: List[str] = []
    size = 0
    for sent in re.split(r"(?<=[.!?])\s+", _CITE_RE.sub("", raw or "")):
        sent = " ".join(strip_chrome(sent).split())
        if len(sent) < 20 or _HATNOTE_RE.match(sent) or _FURNITURE_RE.search(sent):
            continue
        out.append(sent if sent.endswith((".", "!", "?")) else sent + ".")
        size += len(sent) + 1
        if size >= LEAD_CHARS:
            break
    return " ".join(out)[:LEAD_CHARS]


def _load() -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    try:
        for line in PAST_READING_FILE.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if isinstance(row, dict) and row.get("url") and row.get("text"):
                rows.append(row)
    except FileNotFoundError:
        pass
    return rows


def save(artifacts: Path = GOALS_DIR / "artifacts") -> int:
    """Add the pages the daemon fetched (its s_*_docs.json lists) to the kept file, once
    per URL. Returns how many were added."""
    rows = _load()
    seen = {r["url"] for r in rows}
    added = 0
    for listing in sorted(artifacts.glob("*/s_*_docs.json")):
        try:
            docs = json.loads(listing.read_text(encoding="utf-8")).get("docs") or []
        except (OSError, ValueError):
            continue
        for doc in docs:
            url = str(doc.get("url") or "")
            if not url or url in seen:
                continue
            path = listing.parent / Path(str(doc.get("path") or "")).name
            try:
                raw = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            text = page_lead(raw)
            if not text or _DISAMBIGUATION_RE.search(text[:300]):
                continue        # a list of other pages, not one subject
            title = raw.split(" - Wikipedia", 1)[0].strip()[:100] if " - Wikipedia" in raw[:200] else ""
            rows.append({"url": url, "title": title, "text": text})
            seen.add(url)
            added += 1
    PAST_READING_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = PAST_READING_FILE.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    tmp.replace(PAST_READING_FILE)
    return added


def reread() -> int:
    """Read every kept page into the knowledge graph, once per life. Returns pages read."""
    try:
        if json.loads(_DONE_FILE.read_text(encoding="utf-8") or "{}").get("read"):
            return 0
    except (OSError, ValueError):
        pass
    from brain.cognition.knowledge_graph import observe
    from brain.utils.log import log_activity
    rows = _load()
    done = 0
    for row in rows:
        try:
            title = str(row.get("title") or "")
            observe(f"{title}.\n{row['text']}" if title else row["text"], source=f"web:{row['url']}")
            done += 1
        except Exception as exc:
            record_failure("past_reading.reread", exc)
    _DONE_FILE.write_text(json.dumps({"read": done, "of": len(rows)}), encoding="utf-8")
    if rows:
        log_activity(f"[past_reading] re-read {done} pages from earlier lives into the knowledge graph")
    return done


def reread_in_background() -> None:
    """Boot hook: the re-read takes ~30 s, so it must not hold up the window."""
    if PAST_READING_FILE.exists():
        threading.Thread(target=reread, name="past-reading", daemon=True).start()
