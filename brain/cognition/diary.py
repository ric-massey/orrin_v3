# brain/cognition/diary.py
#
# The diary: an hour-by-hour translation, for Ric to read, of records Orrin already
# keeps. It decides nothing and is never read back into memory or goals (that would be
# the self-echo bug voice.py describes). Every line comes from a record; quoted words
# are his own, the wording around them is this translator's. An hour with nothing in
# it says so.
from __future__ import annotations

import json
import re
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from brain.paths import DATA_DIR
from brain.utils.failure_counter import record_failure

DIARY_FILE = DATA_DIR / "diary.txt"
_STATE_FILE = DATA_DIR / "diary_state.json"
HOUR_S = 3600.0
_CATCH_UP_HOURS = 24
_LIST_MAX = 5

HEADER = ("Orrin's diary. Translated from his own records, hour by hour. Words in quotes\n"
          "are his; the rest is the translator's wording.\n")

_MISS_RE = re.compile(r"expect '(.+?)'")
# The question templates he mints; the subject is the part worth reading.
_QUESTION_RE = re.compile(
    r"What (?:actually is|is there about|do I now know about) (.+?),?"
    r" (?:beyond the mentions I keep seeing|that my earlier notes on it are missing"
    r"|that I could not have said before)\?")


def _epoch(value: Any) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:  # intentional: an undated record belongs to no hour
        return 0.0


def _rows(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    text = path.read_text("utf-8", errors="replace")
    if path.suffix == ".json":
        data = json.loads(text or "[]")
        return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []
    out = []
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:  # intentional: skip a torn line
            continue
        if isinstance(row, dict):
            out.append(row)
    return out


class Records:
    """The records of one life, each with the time it belongs to."""

    def __init__(self, data_dir: Path) -> None:
        def load(name: str, *when: str) -> List[Tuple[float, Dict[str, Any]]]:
            try:
                rows = [(next((t for t in (_epoch(r.get(k)) for k in when if r.get(k)) if t), 0.0), r)
                        for r in _rows(data_dir / name)]
                return sorted((x for x in rows if x[0]), key=lambda x: x[0])
            except Exception as exc:
                record_failure(f"diary.load.{name}", exc)
                return []

        self.voice = load("voice_transcript.jsonl", "ts")
        self.completed = load("comp_goals.json", "completed_timestamp", "last_updated")
        self.failures = load("failures.jsonl", "ts")
        self.incidents = load("incidents.jsonl", "ts")
        self.decisions = load("decision_record.jsonl", "ts")
        self.cycles = load("resource_history.jsonl", "ts")

    def span(self) -> Tuple[float, float]:
        times = [t for rows in (self.voice, self.completed, self.failures, self.cycles)
                 for t, _ in rows[:1] + rows[-1:]]
        return (min(times), max(times)) if times else (0.0, 0.0)


def _clip(text: Any, n: int = 170) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0] + "…"


def _subject(text: Any) -> str:
    return _QUESTION_RE.sub(r"\1", str(text or ""))


def _listed(items: Iterable[str]) -> List[str]:
    """Each different item once with how often it came up, longest runs cut short."""
    counts = Counter(items)
    lines = [f"    {t}" + (f"  (×{n})" if n > 1 else "") for t, n in list(counts.items())[:_LIST_MAX]]
    if len(counts) > _LIST_MAX:
        lines.append(f"    …and {len(counts) - _LIST_MAX} more")
    return lines


def _held(rows: List[Tuple[float, Dict[str, Any]]], kind: str, start: float, end: float) -> List[Tuple[str, float]]:
    """How long each line of `kind` stood, the one already standing at `start` included."""
    marks = [(t, str(r.get("text") or "")) for t, r in rows if r.get("kind") == kind and t < end]
    held: Dict[str, float] = {}
    for i, (t, text) in enumerate(marks):
        until = marks[i + 1][0] if i + 1 < len(marks) else end
        if until > start:
            held[text] = held.get(text, 0.0) + until - max(t, start)
    return sorted(held.items(), key=lambda x: -x[1])


def write_hour(rec: Records, start: float, end: float) -> str:
    """One diary entry for [start, end)."""
    def within(rows: List[Tuple[float, Dict[str, Any]]]) -> List[Dict[str, Any]]:
        return [r for t, r in rows if start <= t < end]

    t0, t1 = datetime.fromtimestamp(start), datetime.fromtimestamp(end)
    lines = [f"{t0:%a} {t0.day} {t0:%b}, {t0:%H:%M}–{t1:%H:%M}"]
    voice, cycles = within(rec.voice), within(rec.cycles)
    done, failed, broke = within(rec.completed), within(rec.failures), within(rec.incidents)
    choices = [(str(d.get("verdict")), str(d.get("text") or "")) for d in within(rec.decisions)]
    if not (voice or cycles or done or failed or broke or choices):
        return lines[0] + "\n  No records.\n"

    def section(title: str, items: Iterable[str]) -> None:
        body = _listed(items)
        if body:
            lines.extend([f"  {title}", *body])

    said = [(str(r.get("kind")), str(r.get("text") or "")) for r in voice]
    alive_to = min(end, rec.span()[1])   # nothing is held after his last record
    goals = _held(rec.voice, "intent", start, alive_to)
    section("Working on", [f"“{_clip(t)}” ({max(1, round(s / 60))} min)" for t, s in goals if s >= 60][:4])
    section("Chose", [_clip(t, 260) for v, t in choices if v == "chose"])
    section("Declined or dropped", [_clip(t, 260) for v, t in choices if v != "chose"])
    section("Found out", [_clip(_subject(t[len("Answered:"):]), 260) for k, t in said if k == "closeout" and t.startswith("Answered:")])
    section("Couldn't answer", [_clip(_subject(t[len("Not answered:"):])) for k, t in said if k == "closeout" and t.startswith("Not answered:")])
    section("Said", [f"“{_clip(t)}”" for k, t in said if k in ("speech", "final")])
    section("Finished", [_clip(_subject(g.get("title") or g.get("name"))) for g in done])
    section("Gave up on", [f"{_clip(_subject(f.get('title')), 100)} — {_clip(f.get('reason'), 90)}"
                           for f in failed if f.get("site") == "goal_failure"])
    misses = Counter(m.group(1) for m in (_MISS_RE.search(t) for k, t in said if k == "prediction") if m)
    if misses:
        lines.append(f"  Expected a feeling his actions did not bear out: {sum(misses.values())} times, mostly "
                     + ", ".join(f"“{e}” ({n})" for e, n in misses.most_common(3)))
    from brain.cognition.incident_review import _source, describe_error
    section("Broke", [f"{_source(i)}: {describe_error(i)}" for i in broke]
            + [f"{f.get('site')}: {_clip(f.get('error'), 110)}" for f in failed if f.get("site") != "goal_failure"])

    feeling = _held(rec.voice, "felt", start, alive_to)
    if feeling:
        total = sum(s for _, s in feeling) or 1.0
        lines.append("  Strongest signal: " + ", ".join(
            f"“{t}” {round(100 * s / total)}%" for t, s in feeling[:2]))
    states = Counter(s for r in cycles for s in (r.get("states") or []) if s != "clear")
    if states:
        lines.append("  Body: " + ", ".join(
            f"{s.replace('_', ' ')} {round(100 * n / len(cycles))}% of the time" for s, n in states.most_common(3)))
    acts = Counter(str(r.get("last_fn")).replace("_", " ") for r in cycles if r.get("last_fn"))
    if acts:
        lines.append(f"  Most of {len(cycles)} cycles went to: " + ", ".join(
            f"{a} ({n})" for a, n in acts.most_common(3)))
    return "\n".join(lines) + "\n"


def write_life(data_dir: Path, *, last_hours: Optional[int] = None) -> str:
    """The whole diary of a life (or its last hours) straight from its records."""
    rec = Records(data_dir)
    first, last = rec.span()
    if not last:
        return HEADER + "\nNo records.\n"
    start = first - first % HOUR_S
    if last_hours:
        start = max(start, last - last % HOUR_S - (last_hours - 1) * HOUR_S)
    entries = []
    while start <= last:
        entries.append(write_hour(rec, start, start + HOUR_S))
        start += HOUR_S
    return HEADER + "\n" + "\n".join(entries)


def write_due_entries(now: Optional[float] = None) -> int:
    """Append an entry for each hour finished since the last one. Written as he goes
    because the records are capped and drop their oldest rows. Never raises."""
    from brain.utils.json_utils import load_json, save_json
    try:
        now = time.time() if now is None else now
        this_hour = now - now % HOUR_S
        state: Dict[str, Any] = load_json(_STATE_FILE, default_type=dict) or {}
        done_to = float(state.get("written_to") or 0.0)
        if done_to >= this_hour:
            return 0
        rec = Records(DATA_DIR)
        if not done_to:
            first = rec.span()[0]
            if not first:
                return 0
            done_to = first - first % HOUR_S
        start = max(done_to, this_hour - _CATCH_UP_HOURS * HOUR_S)
        entries = []
        while start < this_hour:
            entries.append(write_hour(rec, start, start + HOUR_S))
            start += HOUR_S
        if entries:
            new = not DIARY_FILE.exists() or not DIARY_FILE.stat().st_size
            with DIARY_FILE.open("a", encoding="utf-8") as fh:
                fh.write((HEADER if new else "") + "\n" + "\n".join(entries))
        save_json(_STATE_FILE, {"written_to": this_hour})
        return len(entries)
    except Exception as exc:
        record_failure("diary.write_due_entries", exc)
        return 0
