"""
utils/polite_http.py — one place for outbound page requests, so a site that says
"too many requests" is left alone for as long as it asked.

Run 14 lost 13 research goals to HTTP 429 from Wikipedia: each caller sent its own
requests, none read the reply code, and an empty reply looked like "no results".
Every caller now shares one gap and one wait per host.
"""
from __future__ import annotations

import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from email.utils import parsedate_to_datetime
from typing import Any, Dict, Optional

from brain.utils.log import log_activity

# Sent with every page request. The site is the contact address (Ric, 2026-12-24);
# never put an email or a name here.
USER_AGENT = "Orrin/1.0 (+https://ricmassey.com; personal research agent)"

MIN_GAP_S = 1.0             # between two requests to one host
FIRST_WAIT_S = 5.0         # when the site gives no Retry-After; doubles on each repeat
MAX_WAIT_S = 3600.0
CALM_S = 600.0             # this long without a refusal clears a host's count

_lock = threading.Lock()
_next_ok: Dict[str, float] = {}     # host → when the next request may go out
_until: Dict[str, float] = {}       # host → end of the wait the site asked for
_strikes: Dict[str, int] = {}
_last_refusal: Dict[str, float] = {}


class WebRefused(Exception):
    """The site is refusing requests for now (429/503). Not the same as finding nothing.
    `retry_after_s` is how long is left to wait."""

    def __init__(self, host: str, retry_after_s: float) -> None:
        super().__init__(f"{host} is refusing requests, resting {int(retry_after_s)}s more")
        self.host = host
        self.retry_after_s = retry_after_s


def _host(url: str) -> str:
    return (urllib.parse.urlsplit(url).hostname or "").lower()


def _retry_after(headers: Any) -> Optional[float]:
    """Seconds from a Retry-After header, which is a number or an HTTP date."""
    raw = str((headers or {}).get("Retry-After") or "").strip()
    if not raw:
        return None
    if raw.isdigit():
        return float(raw)
    try:
        return max(0.0, parsedate_to_datetime(raw).timestamp() - time.time())
    except (TypeError, ValueError):  # intentional: unreadable header → use our own wait
        return None


def wait_s(url: str) -> float:
    """Seconds left before `url`'s site may be asked again; 0 when it is free."""
    with _lock:
        return max(0.0, _until.get(_host(url), 0.0) - time.time())


def note_limited(url: str, headers: Any = None) -> float:
    """Record a 429/503 from `url`'s site. Returns the wait in seconds."""
    host = _host(url)
    asked = _retry_after(headers)
    with _lock:
        now = time.time()
        if now - _last_refusal.get(host, 0.0) > CALM_S:
            _strikes[host] = 0
        _last_refusal[host] = now
        strikes = _strikes[host] = _strikes.get(host, 0) + 1
        # Wikipedia says "1" each time while still refusing (seen 19 times in four
        # minutes), so a repeat waits longer than it was told to.
        growth = 2.0 ** min(strikes - 1, 6)
        wait = min(MAX_WAIT_S, FIRST_WAIT_S * growth if asked is None else max(asked, growth))
        _until[host] = max(_until.get(host, 0.0), time.time() + wait)
    log_activity(f"[http] {host} asked for fewer requests; waiting {int(wait)}s")
    return wait


def take_turn(url: str, patience: float = 3.0) -> None:
    """Wait for this host's next free slot; WebRefused if it is further off than `patience`."""
    host = _host(url)
    with _lock:
        now = time.time()
        turn = max(now, _next_ok.get(host, 0.0), _until.get(host, 0.0))
        if turn - now > patience:
            raise WebRefused(host, turn - now)
        _next_ok[host] = turn + MIN_GAP_S
    if turn > now:
        time.sleep(turn - now)


def fetch(url: str, *, timeout: float, context: ssl.SSLContext, patience: float = 3.0) -> bytes:
    """GET `url`, trying again after a refusal (429, or a 503 that says when to come back)
    for as long as `patience` seconds allow. Raises WebRefused past that."""
    deadline = time.time() + patience
    while True:
        take_turn(url, max(0.0, deadline - time.time()))
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=context) as resp:
                body: bytes = resp.read()
            return body
        except urllib.error.HTTPError as exc:
            if exc.code != 429 and not (exc.code == 503 and _retry_after(exc.headers) is not None):
                raise
            note_limited(url, exc.headers)
