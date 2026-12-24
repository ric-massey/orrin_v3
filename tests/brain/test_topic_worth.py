# Choosing what to look into, or nothing: reasons from live state, learned weights,
# stated reasons for every choice and every decline.
import json
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from brain.cognition import decision_record as dr
from brain.cognition import knowledge_graph as kg
from brain.cognition import topic_reasons as tr
from brain.cognition import topic_worth as tw
from brain.cognition import web_research as wr
from brain.cognition.findings import findings_about
from brain.eval import demand_expectations as de

HOLLY = "Holly is a genus of flowering plants."


@pytest.fixture
def life(tmp_path, monkeypatch):
    """An empty life in tmp_path; `life.save(name, data)` writes one of its files."""
    files = {tr: ("THREADS_FILE", "OPINIONS_FILE", "CHAT_LOG_FILE", "BODY_SENSE_FILE"),
             tw: ("TOPIC_WORTH_FILE",), dr: ("DECISION_RECORD_FILE",),
             de: ("_EXPECTATIONS_FILE",)}
    for module, names in files.items():
        for name in names:
            monkeypatch.setattr(module, name, tmp_path / getattr(module, name).name)
    import brain.cognition.answer_citation as ac
    import brain.cognition.concept_memory as cm
    import brain.cognition.intrinsic_generators as ig
    import brain.cognition.knowledge_graph_core as kgc
    import brain.cognition.term_learning as tl
    monkeypatch.setattr(ac, "_FILE", tmp_path / "answered_questions.json")
    monkeypatch.setattr(ig, "_MAKING_BACKLOG_FILE", tmp_path / "making_backlog.json")
    monkeypatch.setattr(kgc, "KNOWLEDGE_GRAPH_FILE", tmp_path / "knowledge_graph.json")
    monkeypatch.setattr(tl, "TERM_QUESTIONS_FILE", tmp_path / "term_questions.json")
    monkeypatch.setattr(cm, "lookup", lambda w: None)
    monkeypatch.setattr("brain.paths.GOALS_DIR", tmp_path)
    monkeypatch.setattr("brain.utils.polite_http._until", {})
    monkeypatch.setattr(tr, "DATA_DIR", tmp_path)
    monkeypatch.setattr(tr, "_pressure", lambda ctx: {})
    monkeypatch.setattr(tr, "_values", lambda ctx: [])
    monkeypatch.setattr(dr, "_recent", {})
    monkeypatch.setattr(de, "_cache", None)
    monkeypatch.setattr(de, "_route_signal", lambda *a: None)
    monkeypatch.setattr(wr, "_topic_cache", {})

    def save(name, data):
        (tmp_path / name).write_text(json.dumps(data))

    def says(text, ago=0.0):
        path = tmp_path / "chat_log.json"
        rows = json.loads(path.read_text()) if path.exists() else []
        ts = datetime.fromtimestamp(time.time() - ago, timezone.utc).isoformat()
        save("chat_log.json", rows + [{"role": "user", "content": text, "timestamp": ts}])

    def answered(topic, n=1):
        save("answered_questions.json", [
            {"question": f"What about {topic} do I still not understand?", "answer": f"{topic} is a subject people have studied"}] * n)

    return SimpleNamespace(dir=tmp_path, save=save, says=says, answered=answered)


def ctx(goal="", drives=None, **signals):
    c = {"drive_state_raw": drives or {}, "affect_state": {"core_signals": signals},
         "working_memory": [], "body_sense": {"body_states": ["clear"]}}
    if goal:
        c["committed_goal"] = c["bound_goal"] = {"id": "g1", "title": goal}
    return c


def pool(*names):
    return [(n, "knowledge_graph") for n in names]


def order(context, *names):
    return [j.subject for j in tw.rank(pool(*names), context, "research_topic")]


# ── Choosing ──────────────────────────────────────────────────────────────────

def test_the_goal_changes_the_order(life):
    assert order(ctx("Understand ocean tides"), "holly", "ocean tides")[0] == "ocean tides"
    assert order(ctx("Understand holly"), "holly", "ocean tides")[0] == "holly"


def test_the_drives_change_the_order(life):
    kg.observe("Holly is a genus of plants.", source="web:https://a.org/1")
    familiar = order(ctx(drives={"world_mastery": 0.9}), "holly", "ocean tides")
    novel = order(ctx(drives={"novelty_exploration_drive": 0.9}), "holly", "ocean tides")
    assert familiar[0] == "holly" and novel[0] == "ocean tides"


def test_what_he_knows_changes_the_order(life):
    c = ctx(exploration_drive=0.8)
    life.answered("holly", 3)
    assert order(c, "holly", "ocean tides")[0] == "ocean tides"
    life.answered("ocean tides", 3)
    assert order(c, "holly", "ocean tides")[0] == "holly"


def test_a_well_known_topic_is_declined_with_reasons(life):
    life.answered("quantum foundations", 5)
    picked, line = tw.choose(pool("quantum foundations"), ctx(exploration_drive=0.9), "research_topic")
    assert picked is None
    assert line == "Didn't look into quantum foundations: I already have notes and nothing new points at it." \
        or "I already have notes" in line
    row = dr.recent_decisions()[-1]
    assert row["verdict"] == "declined" and row["text"] == line and row["reasons"]


def test_a_topic_ric_mentioned_rises(life):
    c = ctx(exploration_drive=0.3)
    before = {j.subject: j.value for j in tw.rank(pool("holly", "ocean tides"), c, "research_topic")}
    life.says("my sister planted holly by the gate", ago=3600)
    ranked = tw.rank(pool("holly", "ocean tides"), c, "research_topic")
    assert ranked[0].subject == "holly" and ranked[0].value > before["holly"] + 0.4
    assert any(r.kind == "person" and "Ric mentioned it" in r.text for r in ranked[0].pro)
    life.save("chat_log.json", [])
    life.says("my sister planted holly by the gate", ago=20 * 86400)
    assert not any(r.kind == "person" for r in tw.rank(pool("holly"), c, "research_topic")[0].pro)


def test_other_cares_and_costs_are_read_from_their_own_files(life, monkeypatch):
    life.save("threads.json", [{"title": "ocean tides", "status": "alive"}])
    life.save("opinions.json", [{"topic": "ocean tides", "confidence": 0.7}])
    life.save("making_backlog.json", [{"topic": "ocean tides"}])
    monkeypatch.setattr(tr, "_pressure", lambda ctx: {tr._MAKE: 0.6})
    monkeypatch.setattr(tr, "_values", lambda ctx: ["honesty", "care for the ocean"])
    j = tw.rank(pool("ocean tides"), ctx(), "research_topic")[0]
    assert {"thread", "opinion", "aspiration", "value"} <= {r.kind for r in j.pro}
    kg.observe("Mercury is a planet.", source="web:https://a.org/1")
    kg.observe("Mercury is a metal.", source="web:https://b.org/1")
    strained = {**ctx(), "body_sense": {"body_states": ["strained"]}}
    monkeypatch.setattr("brain.utils.polite_http.wait_s", lambda url: 60.0)
    j = tw.rank(pool("mercury"), strained, "research_topic")[0]
    assert {"ambiguous", "strain", "site_limited"} <= {r.kind for r in j.con}


def test_a_word_from_the_conversation_is_asked_about_not_looked_up(life):
    from brain.cognition import term_learning as tl
    life.says("have you tried kombucha", ago=30)
    c = {**ctx(), "person_id": "ric"}
    picked, line = tw.choose(pool("kombucha"), c, "research_topic")
    assert picked is None and "asking Ric what it is would be quicker" in line
    assert tl.prepare_turn("i am back", c)["ask"] == "kombucha"
    tl.note_asked("kombucha", c)
    assert tl.can_ask("kombucha") is False
    assert tw.rank(pool("kombucha"), c, "research_topic")[0].value > 0      # asked already: worth looking up


def test_every_choice_and_decline_states_its_reasons(life):
    life.says("what is holly?", ago=7200)
    c = ctx("Understand holly", exploration_drive=0.6)
    picked, line = tw.choose(pool("holly", "ocean tides"), c, "research_topic")
    assert picked.subject == "holly" and line.startswith("Looked into holly: ")
    assert "Ric asked about it" in line and "it ties to my goal “holly”" in line
    tw.choose([], c, "research_topic")
    tw.choose(pool("ocean tides"), ctx(), "research_topic")
    rows = dr.recent_decisions("research_topic")
    assert [r["verdict"] for r in rows] == ["chose", "declined", "declined"]
    assert all(": " in r["text"] for r in rows)


def test_the_diary_tells_it(life):
    from brain.cognition import diary
    tw.choose(pool("holly"), ctx("Understand holly", exploration_drive=0.9), "research_topic")
    tw.choose(pool("ocean tides"), ctx(), "research_topic")
    page = diary.write_life(life.dir)
    now = time.time()
    page = diary.write_hour(diary.Records(life.dir), now - 3600, now + 60)
    assert "Looked into holly: it ties to my goal" in page
    assert "Didn't look into ocean tides: " in page


# ── Learning ──────────────────────────────────────────────────────────────────

def _choose_holly():
    picked, _ = tw.choose(pool("holly"), ctx("Understand holly", exploration_drive=0.5), "research_topic")
    assert picked


def test_weights_move_both_ways_and_persist(life):
    assert set(tw.weights().values()) == {1.0}
    _choose_holly()
    assert tw.note_answer("holly", True)
    up = tw.weights()["goal"]
    assert up > 1.0 and tw.weights()["person"] == 1.0           # only the reasons it was chosen for
    assert not tw.note_answer("holly", True)                    # one outcome per choice
    _choose_holly()
    tw.note_answer("holly", False)
    assert tw.weights()["goal"] < up
    assert json.loads((life.dir / "topic_worth.json").read_text())["weights"]["goal"] == tw.weights()["goal"]


def test_a_reason_that_never_pays_stops_winning(life):
    c = ctx("Understand holly")
    assert tw.rank(pool("holly"), c, "research_topic")[0].value > 0
    for _ in range(8):
        tw.note_choice(tw.rank(pool("holly"), c, "research_topic")[0], c, "research_topic")
        tw.note_answer("holly", False)
    (life.dir / "topic_worth.json").write_text(json.dumps({"weights": tw.weights()}))
    assert tw.rank(pool("holly"), c, "research_topic")[0].value <= 0


def test_reuse_and_informed_decisions_count_later(life):
    _choose_holly()
    d = life.dir / "artifacts" / "g1"
    d.mkdir(parents=True)
    (d / "claims.json").write_text(json.dumps({"question": "What about holly do I still not understand?"}))
    assert tw.note_reused_file(d / "claims.json")
    after_reuse = tw.weights()["goal"]
    assert 1.0 < after_reuse
    assert tw.note_informed("What about holly do I still not understand?")
    assert tw.weights()["goal"] > after_reuse


def test_the_drive_weight_follows_measured_relief(life):
    c = ctx(drives={"world_mastery": 0.9, "novelty_exploration_drive": 0.9}, exploration_drive=0.9)
    tw.choose(pool("holly"), c, "research_topic")
    tw.note_relief("research_topic", {"world_mastery": (0.2, 0.0)})  # chosen for novelty; that did not move
    assert tw.weights()["drive"] < 1.0 and tw.weights()["curiosity"] == 1.0
    assert de.get_expectation("research_topic", "novelty_exploration_drive") < 0.25
    de._cache = None                                                # a restart
    assert de.get_expectation("research_topic", "novelty_exploration_drive") < 0.25


def test_relief_beyond_what_was_expected_raises_the_drive_weight(life):
    tw.choose(pool("holly"), ctx(drives={"novelty_exploration_drive": 0.9}, exploration_drive=0.9), "research_topic")
    tw.note_relief("research_topic", {"novelty_exploration_drive": (0.3, 0.1)})
    assert tw.weights()["drive"] > 1.0


def test_relief_is_what_the_drive_actually_fell_by(life):
    from brain.motivation.substrate import _MotivationEngine
    engine = _MotivationEngine()
    engine._drives.update(world_mastery=0.05, competence=0.9)
    found = {"_last_reach_outcome": SimpleNamespace(info_gain=1.0)}
    relief = engine.outcome_satisfy("research_topic", found)
    assert relief["world_mastery"][0] == pytest.approx(0.05) and relief["competence"][0] == 0.0
    assert engine.outcome_satisfy("research_topic", {"_fn_outcome": {"throttled": True}}) == {}


def test_a_goal_close_teaches_the_choice_that_started_it(life):
    j = tw.rank(pool("holly"), ctx("Understand holly"), "research_goal")[0]
    tw.note_choice(j, ctx(), "research_goal")
    goal = {"title": "Understand holly more deeply", "kind": "research",
            "question": "What actually is holly, beyond the mentions I keep seeing?"}
    assert tw.note_goal_closed(goal, True) and tw.weights()["goal"] > 1.0


# ── What counts as having learned something ───────────────────────────────────

def test_only_findings_about_the_subject_count(life):
    web = "web:wikipedia"
    assert findings_about("holly", HOLLY, web)[0] == 1.0
    assert findings_about("evolutionary biology",
                          "Evolutionary economics is a school of economic thought.", web)[0] == 0
    assert findings_about("holly", "Holly Golightly is a character in a novella.", web)[0] == 0
    assert findings_about("holly", "Ilex or holly is a genus of flowering plants.", web)[0] == 1.0
    kg.observe(HOLLY, source=web)
    assert findings_about("holly", HOLLY, web)[0] == 0              # he already had it


def test_another_sense_of_the_word_does_not_count(life):
    kg.observe("Holly is a singer.", source="user:ric")
    assert findings_about("holly", HOLLY, "web:wikipedia")[0] == 0


def test_new_graph_nodes_are_not_gain():
    from brain.cognition.exploration_value import _info_gain
    page = "Evolutionary economics is a school of economic thought. " * 10
    assert _info_gain(page, 0.0) == 0.0
    assert _info_gain(page, 2.0) == 1.0


# ── In the running functions ──────────────────────────────────────────────────

def test_research_declines_without_a_web_call(life, monkeypatch):
    from brain.cognition.action_accounting import is_declined, is_noop_result
    monkeypatch.setattr(wr, "_last_research", 0.0)
    monkeypatch.setattr(wr, "_candidate_topics", lambda c: pool("ocean tides"))
    monkeypatch.setattr(wr, "_ddg_search", lambda t: pytest.fail("looked it up anyway"))
    out = wr.research_topic(ctx())
    assert out["reason"].startswith("Didn't look into ocean tides: ")
    assert is_declined(out) and not is_noop_result(out)
    assert wr.research_resting()


def test_research_learns_from_what_it_found(life, monkeypatch):
    monkeypatch.setattr(wr, "_candidate_topics", lambda c: pool("holly"))
    for page, better in (("Evolutionary economics is a school of economic thought.", False), (HOLLY, True)):
        monkeypatch.setattr(wr, "_last_research", 0.0)
        monkeypatch.setattr(wr, "_topic_cache", {})
        monkeypatch.setattr(wr, "_ddg_search", lambda t, page=page: page)
        before = tw.weights()["goal"]
        wr.research_topic(ctx("Understand holly", exploration_drive=0.5))
        assert (tw.weights()["goal"] > before) is better


def test_a_refused_lookup_teaches_nothing(life, monkeypatch):
    def refuse(topic):
        raise wr.WebRefused("en.wikipedia.org", 30)
    monkeypatch.setattr(wr, "_last_research", 0.0)
    monkeypatch.setattr(wr, "_candidate_topics", lambda c: pool("holly"))
    monkeypatch.setattr(wr, "_ddg_search", refuse)
    monkeypatch.setattr(wr, "_wiki_summary", refuse)
    assert wr.research_topic(ctx("Understand holly", exploration_drive=0.5))["throttled"]
    assert set(tw.weights().values()) == {1.0}
    assert json.loads((life.dir / "topic_worth.json").read_text())["choices"] == []
    assert dr.recent_decisions()[-1]["verdict"] == "dropped"


def test_research_goals_are_weighed_the_same_way(life, monkeypatch):
    from brain.cognition import intrinsic_generators as ig
    life.answered("holly", 5)
    goals = [ig._mk_goal(f"Understand {n} more deeply", "d", driven_by="world_knowledge", kind="research",
                         spec={"queries": [n]}) for n in ("holly", "ocean tides")]
    c = ctx("Learn about ocean tides", exploration_drive=0.5)
    monkeypatch.setattr(ig, "_build_symbolic_pool", lambda context, lm: ig._worth_researching(goals, context))
    batch = ig._varied_symbolic_goals(c, [], research_only=True)
    assert [g["title"] for g in batch] == ["Understand ocean tides more deeply"]
    assert batch[0]["why_chosen"].startswith("Set out to look into ocean tides: it ties to my goal")


def test_an_unknown_word_alone_is_not_reason_enough(life):
    """Run 14 replay: "X-Hinges", seen once, passed on a mastery demand pinned at 1.0."""
    kg.observe("Mathematics is a science.", source="web:https://a.org/1")
    c = ctx(drives={"world_mastery": 1.0}, exploration_drive=0.2)
    picked, line = tw.choose(pool("X-Hinges"), c, "research_topic")
    assert picked is None and "points at it" in line


def test_a_question_that_names_no_topic_is_not_researched():
    from brain.cognition import intrinsic_generators as ig
    q = "Are these genuinely useful, or selected by inertia?"
    goal = {"title": f"Open question: {q}", "kind": "research", "spec": {"queries": [q]}}
    assert ig._research_subject(goal) == ""


def test_no_topic_list_is_left():
    import inspect
    from brain.cognition import intrinsic_generators as ig
    assert not hasattr(wr, "_INTERESTING_FALLBACKS") and not hasattr(ig, "_seed_topic_goals")
    source = "".join(inspect.getsource(m) for m in (wr, ig, tw, tr)).lower()
    assert "stoic philosophy" not in source and "general relativity" not in source


def test_a_decline_reaches_no_learner(monkeypatch):
    """Through the loop's own dispatcher: no reward, no bandit update, no drive relief."""
    from brain.cognition.action_accounting import note_if_declined
    from brain.motivation import substrate
    c = {}
    assert note_if_declined(c, "research_topic", {"changed": False, "declined": True, "reason": "r"})
    assert c["_declined_this_cycle"] and c["_reward_rate_updated_this_cycle"]
    assert not note_if_declined({}, "research_topic", {"changed": False, "reason": "r"})
    monkeypatch.setattr("brain.motivation.outcome_relief.record_outcome",
                        lambda *a, **k: pytest.fail("learned from a decline"))
    monkeypatch.setattr(substrate, "_get_engine", lambda: substrate._MotivationEngine())
    assert substrate.evaluate_cycle_satisfaction("", {}) == {}


def test_the_dispatcher_skips_the_bandit_on_a_decline(monkeypatch):
    from brain.loop import execute
    monkeypatch.setattr(execute, "bandit_learn", lambda *a, **k: pytest.fail("learned from a decline"))
    monkeypatch.setitem(execute.COGNITIVE_FUNCTIONS, "research_topic", {
        "function": lambda context=None: {"changed": False, "declined": True, "reason": "r"}})
    context, reward, acted = execute.execute_cognition_function(
        {"working_memory": []}, {"next_function": "research_topic"}, "d1", None, None, {})
    assert reward == 0.0 and acted is False and context["_declined_this_cycle"]
    assert "_executed_fn" not in context
