# Run 14: Wikipedia answered HTTP 429 and nothing read the code. The search came back
# empty, and the research goals failed with "no URLs to fetch".
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from brain.cognition import web_fetch, web_research, wikipedia_search
from brain.utils import polite_http as ph
from goals.handlers.research import ResearchHandler
from goals.model import Goal, Status, Step
from runtime import goal_web_hooks as hooks


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    for name in ("_next_ok", "_until", "_strikes", "_last_refusal"):
        monkeypatch.setattr(ph, name, {})
    monkeypatch.setattr(ph, "MIN_GAP_S", 0.0)


@pytest.fixture
def site():
    """A local web server whose replies the test sets."""
    replies, seen = [], []

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.path)
            code, headers, body = replies.pop(0) if replies else (200, {}, b"ok")
            self.send_response(code)
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    srv.replies, srv.seen, srv.url = replies, seen, f"http://127.0.0.1:{srv.server_port}/x"
    yield srv
    srv.shutdown()
    srv.server_close()


def test_a_429_stops_further_requests_until_the_wait_is_over(site, monkeypatch):
    site.replies.append((429, {"Retry-After": "120"}, b""))
    with pytest.raises(web_fetch.WebRefused):
        web_fetch._get(site.url)
    assert 110 < ph.wait_s(site.url) <= 120
    with pytest.raises(web_fetch.WebRefused):
        web_fetch._get(site.url)
    assert len(site.seen) == 1                      # the second call never went out
    now = ph.time.time()
    monkeypatch.setattr(ph.time, "time", lambda: now + 121)
    assert web_fetch._get(site.url) == b"ok"


def test_the_wait_grows_when_the_site_gives_no_time(monkeypatch):
    waits = [ph.note_limited("https://a.org/") for _ in range(9)]
    assert waits[:3] == [5, 10, 20] and waits[-1] == 320
    now = ph.time.time()
    monkeypatch.setattr(ph.time, "time", lambda: now + ph.CALM_S + 1)
    assert ph.note_limited("https://a.org/") == 5


def test_a_site_that_keeps_saying_one_second_is_given_longer(monkeypatch):
    waits = [ph.note_limited("https://a.org/", {"Retry-After": "1"}) for _ in range(9)]
    assert waits == [1, 2, 4, 8, 16, 32, 64, 64, 64]


def test_other_errors_and_other_sites_are_not_held_up(site):
    site.replies.append((404, {}, b""))
    assert web_fetch._get(site.url) is None
    assert ph.wait_s(site.url) == 0
    ph.note_limited("https://a.org/")
    assert web_fetch._get(site.url) == b"ok"


def test_requests_to_one_site_are_spaced(site, monkeypatch):
    slept = []
    monkeypatch.setattr(ph, "MIN_GAP_S", 5.0)
    # Only this module's clock: other tests' threads sleep on the real one.
    monkeypatch.setattr(ph, "time", SimpleNamespace(time=time.time, sleep=slept.append))
    for _ in range(3):
        web_fetch._get(site.url, patience=30)
    assert len(slept) == 2 and slept[0] > 4 and slept[1] > 9


def _research(tmp_path):
    goal = Goal(id="g1", title="Understand kombucha", kind="research", spec={"queries": ["kombucha"]})
    ctx = {"artifacts_dir": str(tmp_path / "a"), "web_search": hooks.goal_web_search,
           "web_fetch": hooks.goal_web_fetch}
    return ResearchHandler(), goal, ctx


def _step(op):
    return Step(id=f"s_{op}", goal_id="g1", name=op, action={"op": op}, status=Status.READY)


def test_a_rate_limited_search_waits_instead_of_failing(tmp_path, monkeypatch):
    from brain.behavior.tools import toolkit
    monkeypatch.setattr(toolkit, "web_search", lambda q: {})
    ph.note_limited("https://en.wikipedia.org/", {"Retry-After": "90"})
    handler, goal, ctx = _research(tmp_path)
    step = _step("search")
    for _ in range(5):
        step = handler.tick(goal, step, ctx)
    assert step.status == Status.READY and step.attempts == 0
    assert handler.is_blocked(goal, ctx)[0]
    now = ph.time.time()
    monkeypatch.setattr(ph.time, "time", lambda: now + 100)
    assert not handler.is_blocked(goal, ctx)[0]


def test_a_rate_limited_fetch_waits_and_then_reads(tmp_path, site, monkeypatch):
    handler, goal, ctx = _research(tmp_path)
    goal.spec["urls"] = [site.url]
    site.replies.append((429, {"Retry-After": "90"}, b""))
    step = handler.tick(goal, _step("fetch"), ctx)
    assert step.status == Status.READY and step.attempts == 0
    now = ph.time.time()
    monkeypatch.setattr(ph.time, "time", lambda: now + 100)
    site.replies.append((200, {}, b"<p>Kombucha is a fermented tea.</p>"))
    step = handler.tick(goal, step, ctx)
    assert step.status == Status.DONE, step.last_error


def test_the_conscious_lane_keeps_the_page_for_later(monkeypatch):
    url = "https://en.wikipedia.org/wiki/Kombucha"
    monkeypatch.setattr(web_research, "_pick_url", lambda ctx: url)
    monkeypatch.setattr(web_research, "_last_fetch", 0.0)
    monkeypatch.setattr(wikipedia_search, "_LAST_WIKI_TS", 0.0)
    monkeypatch.setattr(web_research, "_url_cache", {})
    ph.note_limited(url)
    assert web_research.fetch_and_read({})["throttled"]
    assert not web_research._url_recently_read(url)
    monkeypatch.setattr(web_research, "_pick_topic", lambda ctx, *a: "kombucha")
    assert "refusing" in wikipedia_search.wikipedia_search({})


def test_requests_name_the_site_and_no_email(site, monkeypatch):
    sent = []
    real = ph.urllib.request.urlopen
    monkeypatch.setattr(ph.urllib.request, "urlopen",
                        lambda req, **k: (sent.append(req.get_header("User-agent")), real(req, **k))[1])
    web_fetch._get(site.url)
    assert "https://ricmassey.com" in sent[0] and "@" not in sent[0]
    root = Path(web_fetch.__file__).resolve().parents[1]
    for path in root.rglob("*.py"):
        for line in path.read_text(encoding="utf-8").splitlines():
            if "User-Agent" in line:
                assert "@" not in line, path
