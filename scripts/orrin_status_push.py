#!/usr/bin/env python3
"""Push a small status snapshot to the orrin-status Worker, once a minute.

    ORRIN_STATUS_URL=https://orrin-status.<subdomain>.workers.dev \
    ORRIN_STATUS_TOKEN=... \
    .venv/bin/python scripts/orrin_status_push.py

Both variables come from .env (gitignored). Without them this exits 0 and does
nothing, so it is safe to wire into run_orrin.sh unconditionally.

── why this is a separate process ──
It reads Orrin's state files and never imports him. A crash, a hung socket or a
bad response here cannot slow a cognitive cycle, cannot hold a file lock he
needs, and cannot appear in his failure log as something he did. Run 12 is an
acceptance life whose verdict has to describe HIS behaviour, and a telemetry
bug inside the process would be indistinguishable from one of his own.

── what it is allowed to send ──
Every field below is copied out by name. The Worker re-checks the same list on
arrival, so this list is the second of two gates rather than the only one — but
it is the one with the reasons written next to it:

  • his SPEECH is his composed reply and nothing else. A speech_log entry keeps
    `user_input` on the same record; that key is never read here. What Ric said
    to him is not the exhibit.
  • private_thoughts.txt is never opened. His interior is sealed while he is
    alive — his own /api/death endpoint refuses it until a life has ended, and
    a status page does not get to reverse that.
  • no memory records, no theory_of_mind, no known_persons, no chat_log: those
    describe real people, most of whom are not Ric.
  • goal TITLES, not goal bodies. A title says what he is working on; a body
    quotes whatever he read to get there.
"""
from __future__ import annotations

import json
import os
import signal
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
_env_data = os.environ.get("ORRIN_DATA_DIR")
DATA = Path(_env_data).resolve() if _env_data else REPO / "brain" / "data"
CURSOR = REPO / "tmp" / "status_push_cursor.json"

URL = (os.environ.get("ORRIN_STATUS_URL") or "").rstrip("/")
TOKEN = os.environ.get("ORRIN_STATUS_TOKEN") or ""
INTERVAL_S = float(os.environ.get("ORRIN_STATUS_INTERVAL_S", "60"))

# A heartbeat older than this means the loop is not turning, whatever the file
# says about a clean shutdown. Cycles run roughly one per 30s, so two minutes is
# a stall rather than a slow cycle.
HEARTBEAT_FRESH_S = 120.0
SPEECH_PER_PUSH = 50

_stop = False


def _on_signal(_sig: int, _frm: Any) -> None:
    global _stop
    _stop = True


def _read(name: str, default: Any) -> Any:
    """Best-effort read of one of his state files. He is writing these while we
    read them, so a torn or half-written file is normal and not an error — the
    next push is a minute away and will see a whole one."""
    try:
        return json.loads((DATA / name).read_text("utf-8"))
    except Exception:
        return default


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat().replace("+00:00", "Z")


def _parse(iso: str) -> float | None:
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def _cursor() -> dict:
    try:
        return json.loads(CURSOR.read_text("utf-8"))
    except Exception:
        return {}


def _save_cursor(c: dict) -> None:
    try:
        CURSOR.parent.mkdir(parents=True, exist_ok=True)
        CURSOR.write_text(json.dumps(c), encoding="utf-8")
    except Exception:
        pass  # a lost cursor re-sends a few lines; the Worker takes the newest


def _build_sha() -> str:
    return (os.environ.get("ORRIN_BUILD_SHA") or "").strip()[:24]


def _speech_since(after_ts: float) -> list[dict]:
    """His replies, newest last. `user_input` is deliberately not read."""
    rows = _read("speech_log.json", [])
    if not isinstance(rows, list):
        return []
    out = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        stamp = row.get("timestamp")
        reply = row.get("reply")
        if not isinstance(stamp, str) or not isinstance(reply, str) or not reply.strip():
            continue
        ts = _parse(stamp)
        if ts is None or ts <= after_ts:
            continue
        line = {"at": stamp, "text": reply.strip()}
        kind = row.get("response_type")
        tone = row.get("tone")
        if isinstance(kind, str) and kind:
            line["kind"] = kind
        if isinstance(tone, str) and tone:
            line["tone"] = tone
        out.append((ts, line))
    out.sort(key=lambda p: p[0])
    return [line for _, line in out[-SPEECH_PER_PUSH:]]


def _alive(heartbeat: dict) -> bool:
    """Two things have to hold: the heartbeat file is recent, and it does not
    record a clean shutdown. Either alone lies — a stopped process leaves a
    perfectly readable heartbeat behind, and a mid-run crash never gets to write
    clean_shutdown at all."""
    ts = heartbeat.get("ts")
    if not isinstance(ts, (int, float)):
        return False
    if (time.time() - float(ts)) > HEARTBEAT_FRESH_S:
        return False
    return heartbeat.get("clean_shutdown") is not True


_last_rate_sample: tuple[float, int] | None = None


def _cycle_rate(cycle: Any) -> float | None:
    """Seconds per cognitive cycle, measured across the gap between two pushes.

    Held in memory rather than on disk on purpose: a rate carried across a
    restart would span whatever downtime sat between them and report a stall
    that never happened. One missing number on the first push of a session is
    the cheaper mistake."""
    global _last_rate_sample
    if not isinstance(cycle, int):
        return None
    now = time.time()
    prior = _last_rate_sample
    _last_rate_sample = (now, cycle)
    if prior is None:
        return None
    dt, dc = now - prior[0], cycle - prior[1]
    if dc <= 0 or dt <= 0:
        return None
    return round(dt / dc, 2)


def _active_goal(goals: Any) -> tuple[str, int]:
    if not isinstance(goals, list):
        return "", 0
    active = [g for g in goals if isinstance(g, dict) and g.get("status") == "active"]
    title = ""
    if active:
        name = active[0].get("name")
        if isinstance(name, str):
            title = name[:140]
    return title, len(active)


def snapshot(alive_override: bool | None = None) -> dict | None:
    heartbeat = _read("heartbeat.json", {})
    lifetime = _read("runtime_lifetime.json", {})
    started = lifetime.get("start_time")
    if not isinstance(started, str):
        return None  # no life on disk yet; nothing to say

    sha = _build_sha()
    run_id = (f"{sha}-" if sha else "") + started[:19]
    alive = _alive(heartbeat) if alive_override is None else alive_override

    snap: dict[str, Any] = {"runId": run_id[:64], "startedAt": started, "alive": alive}
    if sha:
        snap["buildSha"] = sha

    cycle = _read("cycle_count.json", {}).get("count")
    if isinstance(cycle, int):
        snap["cycle"] = cycle

    began = _parse(started)
    if began is not None:
        # The age of the LIFE, which is not the uptime of the process: the
        # 2026-09-02 life ran, lay dormant for twelve days with the machine off,
        # and resumed on the same cycle counter. Dividing this by the cycle
        # count would report a rate he has never run at, which is why the rate
        # below is measured between two pushes instead.
        snap["lifeAgeS"] = round(max(0.0, time.time() - began), 1)

    rate = _cycle_rate(cycle)
    if rate is not None:
        snap["secPerCycle"] = rate

    mood = _read("smoothed_state.json", {})
    for key in ("valence", "energy", "stability"):
        v = mood.get(key)
        if isinstance(v, (int, float)):
            snap[key] = round(float(v), 4)

    sat = _read("cognition_state.json", {}).get("satisfaction")
    if isinstance(sat, (int, float)):
        snap["satisfaction"] = round(float(sat), 4)

    goal, count = _active_goal(_read("goals_mem.json", []))
    if goal:
        snap["goal"] = goal
    snap["goalsActive"] = count

    try:
        import psutil  # optional: absent is fine, the field just does not appear
        snap["rssMb"] = round(psutil.Process().memory_info().rss / (1024 * 1024), 1)
    except Exception:
        pass

    return snap


def push(body: dict) -> tuple[bool, str]:
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        f"{URL}/status",
        data=data,
        method="POST",
        headers={"content-type": "application/json", "authorization": f"Bearer {TOKEN}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as res:
            return True, f"{res.status}"
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}"
    except Exception as e:  # network down, DNS, timeout — all the same to us
        return False, type(e).__name__


def main() -> int:
    if not URL or not TOKEN:
        print("[status] ORRIN_STATUS_URL / ORRIN_STATUS_TOKEN not set → not pushing")
        return 0

    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)

    print(f"[status] pushing to {URL}/status every {INTERVAL_S:.0f}s")
    cursor = _cursor()
    last_speech_ts = float(cursor.get("last_speech_ts") or 0.0)

    while not _stop:
        snap = snapshot()
        if snap is not None:
            lines = _speech_since(last_speech_ts)
            if lines:
                snap["speech"] = lines
            sent, note = push(snap)
            if sent and lines:
                newest = max((_parse(l["at"]) or 0.0) for l in lines)
                last_speech_ts = max(last_speech_ts, newest)
                _save_cursor({"last_speech_ts": last_speech_ts})
            if not sent:
                # Loud enough to find in the log, quiet enough not to flood it.
                print(f"[status] push failed ({note}) — will retry", file=sys.stderr)

        # Sleep in slices so a stop signal is honoured promptly rather than up
        # to a full interval later.
        waited = 0.0
        while waited < INTERVAL_S and not _stop:
            time.sleep(0.5)
            waited += 0.5

    # One last push saying the loop is down, so the page flips to "asleep"
    # immediately instead of waiting out the staleness window.
    final = snapshot(alive_override=False)
    if final is not None:
        push(final)
    print("[status] stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
