# Run 14: 39 of 229 research goals failed, 34 of them because Wikipedia refused a burst of
# searches and the refusal was recorded as "found nothing".
import io
import json
import threading
import urllib.error

import pytest

from brain.cognition import web_fetch as wf
from brain.cognition import web_research as wr
from brain.cognition import wikipedia_search as ws
from brain.utils import polite_http as ph
from brain.utils.subject_terms import asked_subject
from goals.handlers.research import ResearchHandler
from goals.model import Goal, Status, Step

START = 1_800_000_000.0
HIT = json.dumps({"query": {"search": [{"title": "Formal logic", "snippet": "x"}]}}).encode()


class _Web:
    """A site that answers `refusals` requests with 429 first, on a fake clock."""

    def __init__(self, monkeypatch, refusals=0, retry_after=None):
        self.now, self.refusals, self.retry_after = START, refusals, retry_after
        self.sent = []
        self.body = HIT
        self.mu = threading.Lock()
        for name in ("_next_ok", "_until", "_strikes", "_last_refusal"):
            monkeypatch.setattr(ph, name, {})
        monkeypatch.setattr(ph.time, "time", lambda: self.now)
        monkeypatch.setattr(ph.time, "sleep", self._sleep)
        monkeypatch.setattr(ph.urllib.request, "urlopen", self._open)

    def _sleep(self, s):
        with self.mu:
            self.now += s

    def _open(self, req, **_):
        self.sent.append(self.now)
        if self.refusals:
            self.refusals -= 1
            headers = {"Retry-After": self.retry_after} if self.retry_after else {}
            raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", headers, None)
        return io.BytesIO(self.body)


def _search_step(tmp_path, queries):
    from runtime.goal_web_hooks import goal_web_search
    goal = Goal(id="g1", title="Understand formal logic", kind="research", spec={"queries": queries})
    step = Step(id="s1", goal_id="g1", name="search", action={"op": "search"}, status=Status.READY)
    ctx = {"artifacts_dir": str(tmp_path), "web_search": goal_web_search}
    return ResearchHandler().tick(goal, step, ctx)


def test_requests_to_one_site_are_spaced(monkeypatch):
    web = _Web(monkeypatch)
    for _ in range(3):
        wf._get("https://en.wikipedia.org/x")
    gaps = [b - a for a, b in zip(web.sent, web.sent[1:])]
    assert all(g >= ph.MIN_GAP_S for g in gaps)


def test_a_goal_search_waits_out_a_refusal(monkeypatch, tmp_path):
    web = _Web(monkeypatch, refusals=2)
    step = _search_step(tmp_path, ["formal logic"])
    assert step.status == Status.DONE and len(web.sent) == 3
    assert json.loads((tmp_path / "g1" / "s1_search.json").read_text())["urls"]


def test_a_refused_search_is_retried_not_finished(monkeypatch, tmp_path):
    _Web(monkeypatch, refusals=99)
    step = _search_step(tmp_path, ["formal logic", "formal logic explained"])
    assert step.status == Status.READY and "refusing" in step.last_error
    assert not list(tmp_path.rglob("*_search.json"))


def test_a_real_empty_answer_is_still_an_answer(monkeypatch, tmp_path):
    web = _Web(monkeypatch)
    web.body = json.dumps({"query": {"search": []}}).encode()
    assert _search_step(tmp_path, ["zzqx"]).status == Status.DONE


def test_the_site_is_left_alone_for_as_long_as_it_asks(monkeypatch):
    web = _Web(monkeypatch, refusals=1, retry_after="30")
    with pytest.raises(wf.WebRefused):
        wf._get("https://en.wikipedia.org/x")
    with pytest.raises(wf.WebRefused):
        wf._get("https://en.wikipedia.org/y")
    assert len(web.sent) == 1 and web.now < START + 4
    web.now += 31
    assert wf._get("https://en.wikipedia.org/x") == HIT


def test_research_topic_does_not_write_off_a_refused_topic(monkeypatch):
    _Web(monkeypatch, refusals=99)
    monkeypatch.setattr(wr, "_last_research", 0.0)
    monkeypatch.setattr(wr, "_topic_cache", {})
    monkeypatch.setattr(wr, "_pick_topic", lambda ctx, *a: "formal logic")
    out = wr.research_topic({})
    assert out["throttled"] and "refused" in out["reason"]
    assert not wr._topic_recently_tried("formal logic")


def test_wikipedia_search_says_it_was_refused(monkeypatch):
    _Web(monkeypatch, refusals=99)
    monkeypatch.setattr(ws, "_LAST_WIKI_TS", 0.0)
    monkeypatch.setattr(ws, "_pick_query", lambda ctx: "formal logic")
    assert "refusing" in ws.wikipedia_search({})


@pytest.mark.parametrize("question, subject", [
    ("What actually is Mathematical logic, beyond the mentions I keep seeing?", "Mathematical logic"),
    ("What is there about foundations of quantum mechanics that my earlier notes on it are missi",
     "foundations of quantum mechanics"),
    ("What is there about formal logic that my", "formal logic"),
    ("What about ocean tides do I still not understand?", "ocean tides"),
    ("how memory works in the brain", ""),
])
def test_the_subject_of_his_question(question, subject):
    assert asked_subject(question) == subject


def test_a_follow_on_round_searches_the_subject():
    from brain import goal_io
    title = "Answer: What actually is Mathematical logic, beyond the mentions I keep seeing?"
    gd = {"title": title, "kind": "research", "spec": {}}
    goal_io._make_followon(gd, dict(gd), title, ["p1"])
    assert gd["spec"]["queries"] == ["Mathematical logic open problems",
                                     "Mathematical logic criticism and debate"]


@pytest.mark.parametrize("name, module, stamp", [
    ("research_topic", wr, "_last_research"), ("wikipedia_search", ws, "_LAST_WIKI_TS")])
def test_an_action_is_not_offered_while_resting(monkeypatch, name, module, stamp):
    from brain.think.think_utils.selection import candidates as c
    monkeypatch.setattr(c, "load_json", lambda *a, **k: [name, "look_around", "seek_novelty"])
    monkeypatch.setattr(c, "_load_behavioral_names", frozenset)
    monkeypatch.setattr(wr, "_last_research", 0.0)
    monkeypatch.setattr(ws, "_LAST_WIKI_TS", 0.0)
    assert name in c._load_action_defs()[0]
    monkeypatch.setattr(module, stamp, wr.time.time())
    assert name not in c._load_action_defs()[0]
