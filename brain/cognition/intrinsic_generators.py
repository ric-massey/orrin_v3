# brain/cognition/intrinsic_generators.py
# The symbolic (LLM-free) intrinsic-goal generators, extracted from
# intrinsic_goals (Phase 4.5C). Each draws candidate goals from real mental
# content — KG concepts (_concept_deepening_goals), open questions, learned
# causal frontiers, active tensions, autobiographical threads, the intake->output
# making/contact ladders, and recent research — and builds them via the shared
# intrinsic_helpers._mk_goal. generate_intrinsic_goals (still in intrinsic_goals)
# orchestrates these; it re-imports them, so external callers and the orchestrator
# keep their existing references.
from __future__ import annotations
from brain.core.runtime_log import get_logger

import re
import time
import random
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional

from brain.utils.json_utils import load_json, save_json
from brain.utils.failure_counter import record_failure
from brain.paths import THREADS_FILE, DATA_DIR
from brain.cognition.intrinsic_helpers import (
    _mk_goal, _acceptable_goal_subject, _strip_goal_scaffold, _weighted_sample,
    _active_goal_titles, _RECENTLY_COMPLETED, _COOLDOWN_S,  # noqa: F401 (re-exported)
    title_respawn_blocked as _title_respawn_blocked,
)
from brain.cognition.intrinsic_objectives import objective_pressure, _serves_aspiration
from brain.utils.felt_lexicon import felt_label
from brain.cognition.fact_trust import usable
from brain.cognition.language.parse import topic_phrase
from brain.utils.topic_clean import own_titles, world_subject
from brain.cognition.answer_topics import _RUNGS, _closed_rungs, _followups, _next_question, _stored


def _rounds_exhausted(title: str) -> bool:
    from brain.goal_io import rounds_exhausted
    return rounds_exhausted(title)

_log = get_logger(__name__)

# T2.3 — an aspiration whose recruitment pressure is at/above this is "starved":
# if the candidate pool can serve it, the coverage floor picks it deterministically.
_COVERAGE_FLOOR_PRESSURE = 0.5


def _concept_deepening_goals(limit: int = 4) -> List[Dict]:
    """Goals that deepen a concept Orrin has actually learned (from the KG).

    Topic selection is INTEREST-WEIGHTED, not 'whatever he last read': each concept
    is scored by how often it has recurred (`mentions` — a persistent signal that
    accumulates across sessions) times how well-known it is (`confidence`). Names are
    scaffold-stripped first so prior goal titles can't double-wrap into
    'Understand X more deeply more deeply'.
    """
    try:
        from brain.cognition.knowledge_graph import _load_graph
        g = _load_graph()
        # Gather clean, distinct concept candidates with their recurrence.
        cands: List = []
        seen: set = set()
        for e in (g.get("entities") or {}).values():
            if not isinstance(e, dict) or e.get("type") != "concept":
                continue
            if not usable(e):       # unconfirmed: kept in the graph, not researched
                continue
            name = _strip_goal_scaffold(str(e.get("name", "")))
            if len(name) <= 3 or not _acceptable_goal_subject(name):
                continue
            if topic_phrase(name) is None:   # B4: chrome / fragments / own titles
                continue
            key = name.lower()
            if key in seen:
                continue
            seen.add(key)
            mentions = float(e.get("mentions", 1) or 1)
            conf     = float(e.get("confidence", 0.5) or 0.5)
            # Relevance: how often the concept recurs (familiarity), with diminishing
            # returns (sqrt) so over-mentioned noise can't dominate by frequency alone.
            relevance = (1.0 + mentions) ** 0.5
            cands.append((name, relevance, conf))
        if not cands:
            return []
        # Keep the most-relevant pool, then weight by CURIOSITY (information gap).
        # Loewenstein (1994) information-gap theory: curiosity peaks where a topic is
        # familiar enough to recur yet not fully grasped. Deepening a mastered topic
        # is dull; deepening a recurring gap is what a curious mind actually does — so
        # use the system's own uncertainty() signal (inverse rule+KG coverage) rather
        # than confidence (which would perversely favour what's already well-known).
        cands.sort(key=lambda t: t[1], reverse=True)
        cands = cands[:16]
        scored: List = []
        gap_by_name: Dict[str, float] = {}
        for name, relevance, conf in cands:
            try:
                from brain.symbolic.intrinsic_motivation import uncertainty as _uncertainty
                gap = float(_uncertainty(name))          # 0=fully covered, 1=unknown
            except Exception:
                gap = max(0.0, 1.0 - 0.8 * conf)         # fallback: low conf = bigger gap
            gap_by_name[name] = gap
            # C3: demand weighting — a recently-completed topic competes at its
            # current appetite, not at full strength (habituation of demand).
            try:
                from brain.cognition.intrinsic_helpers import topic_appetite
                appetite = topic_appetite(f"understand {name} more deeply")
            except Exception:
                appetite = 1.0
            scored.append((name, relevance * (0.2 + 0.8 * gap) * appetite))
        chosen = _weighted_sample(scored, limit)

        # F-LN4c: the question names the concept's own measured gap tier, not one
        # fixed template — Run 10's ten identical "What is not obvious about X?"
        # stamps made close-out scoring shape-blind.
        def _deepening_question(name: str) -> str:
            gap = gap_by_name.get(name, 0.5)
            if gap > 0.7:
                return _RUNGS[0].format(name)
            if gap > 0.4:
                return _RUNGS[1].format(name)
            # Run 12 §5 item 2: a well-covered topic asks what my notes MISS — scoreable
            # against prior claims. "What did I get wrong" was unanswerable symbolically
            # (a fetched definition can't correct a belief), so every stamp was hollow.
            return _RUNGS[2].format(name)
        return [
            _mk_goal(
                f"Understand {name} more deeply",
                f"I know a little about {name}. Use research_topic / wikipedia_search / "
                f"fetch_and_read to learn something NEW about {name} specifically, then "
                f"write the new finding to long memory.",
                driven_by="world_knowledge",
                milestones=[f"A new angle on {name} was researched.",
                            f"A new fact about {name} was written to long memory."],
                # AR2: route to the v2 ResearchHandler, whose extractive
                # synthesizer produces a sourced memo artifact LLM-free — not the
                # v1 self-report detour that produced hollow notes.
                kind="research", requires_artifact=True,
                spec={"queries": [name, f"{name} explained",
                                  f"what is not obvious about {name}"],
                      "synth_kind": "memo"},
                # R10-12: the concrete question this deepening goal must answer.
                question=_deepening_question(name),
            )
            for name in chosen
        ]
    except Exception as exc:  # KG unavailable/bad — record, originate nothing here
        record_failure("intrinsic_goals._concept_deepening_goals", exc)
        return []


# A clean, well-formed question: starts with a capitalised question word, runs
# 8–100 chars, ends in '?'. This avoids grabbing mid-sentence fragments
# ("…ycles without taking action on 'Research…?") out of instrumentation text.
_QUESTION_RE = re.compile(
    r"\b((?:What|How|Why|When|Where|Who|Which|Is|Are|Do|Does|Can|Could|Should|Would)\b[^.?!]{6,98}\?)"
)

# F-LN3 (Run 10): a question whose subject is Orrin himself has no web answer —
# it belongs to the introspection path (own memory / history / felt states),
# never to a kind="research" goal that plans web queries and fails. T1 landed:
# the subject test is thought.researchability_of_text — one classifier, not a
# second copy of the regex.
def _is_self_referential_question(q: str) -> bool:
    from brain.cognition.thought import researchability_of_text
    return researchability_of_text(q) == "self"


def _open_question_goals(context: Dict[str, Any], long_mem: list, limit: int = 3) -> List[Dict]:
    """Goals from genuine, well-formed open questions surfaced in memory."""
    out, seen = [], set()
    sources = list((context.get("working_memory") or [])[-12:]) + list(long_mem[-20:])
    # F7 (2026-07-05 findings): a question the USER asked is addressed TO Orrin
    # — it belongs to the conversational path, never the intrinsic-question
    # miner. Ric's "What do you think?" became three funnel candidates. Skip
    # entries whose provenance is user speech, and the miner also never treats
    # the latest live user input as its own open question.
    _live_user = str(context.get("latest_user_input") or "").strip().lower()
    for entry in reversed(sources):
        # T1: ONE provenance predicate replaces the per-miner prefix lists.
        # F-LN1 (own outbound questions), F7 (user speech), and telemetry
        # lines are all the same rule: not his own thought ⇒ not his gap.
        from brain.cognition.thought import is_minable_as_own_gap
        if not is_minable_as_own_gap(entry):
            continue
        text = str(entry.get("content", entry) if isinstance(entry, dict) else entry)
        if "?" not in text:
            continue
        for m in _QUESTION_RE.finditer(text):
            q = _strip_goal_scaffold(m.group(1).strip())  # avoid 'Find out: Find out:'
            low = q.lower()
            if not q or low in seen or not _acceptable_goal_subject(q):
                continue
            if _live_user and low in _live_user:
                continue   # F7: verbatim user speech is not Orrin's open question
            seen.add(low)
            # F-LN3: ROUTE by subject, don't filter. A self-referential question
            # is a real gap, but its answer lives in his own memory/history —
            # build it as an introspective generic goal (the _tension_goals
            # pattern), never a web-research goal that plans dead queries.
            if _is_self_referential_question(q):
                out.append(_mk_goal(
                    f"Reflect on my open question: {q[:80]}",
                    f"I keep wondering: '{q}'. The subject is me, so the answer is in "
                    f"my own memory and history, not on the web — recall what I know, "
                    f"weigh it, and write the reflection to long memory.",
                    driven_by="self_exploration",
                    milestones=[f"Reflected on: {q[:50]}",
                                "A reflection was written to long memory."],
                    question=q,
                ))
            else:
                # Title is noun-phrased ("Open question: …") so it survives the
                # _acceptable_goal_subject title-filter in _varied_symbolic_goal — a
                # leading imperative ("Find out: …") is rejected there as a verb-phrase.
                out.append(_mk_goal(
                    f"Open question: {q}",
                    f"This question surfaced: '{q}'. Investigate it with research/search/fetch "
                    f"and write what I find to long memory.",
                    driven_by="world_knowledge",
                    milestones=[f"Investigated: {q[:50]}", "A finding was written to long memory."],
                    # AR2: a genuine open question is web research — v2 handler kind.
                    kind="research", requires_artifact=True,
                    spec={"queries": [q], "synth_kind": "memo"},
                    # F-LN4a: the mined question IS the goal's question — stamp it at
                    # creation so close-out scores against the real gap, not a template.
                    question=q,
                ))
            if len(out) >= limit:
                return out
    return out


# ── Phase 2 / Fix B: goals sourced from learned structure and from his own history.
# These widen origination past research/concept/question so a goal reads less like a
# lookup and more like "wanting something specific." Each returns List[Dict] via
# _mk_goal and is wired into _varied_symbolic_goal's candidate pool, where the
# existing dedup / cooldown / _acceptable_goal_subject filters already gate them.

# A best-known cause weaker than this is a genuine hole in the learned causal model.
_CAUSAL_LEAD_MIN_SCORE = 0.50


def _causal_frontier_goals(limit: int = 2) -> List[Dict]:
    """Goals from holes in the LEARNED CAUSAL MODEL.

    For each outcome Orrin has actually observed, if even his best-known cause is
    weak (causal_score below _CAUSAL_LEAD_MIN_SCORE), the cause is a genuine gap —
    so investigating what really brings that outcome about is a goal that emerges
    from the structure of what he's learned, not from an affect bucket. (Newell &
    Simon means-ends: the gap itself is the motivation.)
    """
    # Introspection-skew gate (2026-06-30 run): this generator only ever serves
    # "Understand my own mind", and its goals complete CHEAPLY (searching his own
    # files), so left ungated it dominated the contribution ledger (93% of credit in
    # the 7.9k-cycle run) and starved the outward aspirations (make / connect, at
    # 0%). When self-understanding is already well-fed relative to the others, stop
    # flooding the pool with more introspective candidates. Self-balancing: as this
    # aspiration's pressure rises from neglect, the gate reopens.
    # SOFTENED 2026-06-30: the first version went fully silent (`return []`) when
    # self-understanding was well-fed, which over-corrected — it flipped the 7.9k-run's
    # 93%-introspection skew to 100%-"make things" / 0%-everything-else. The gate now
    # only ever EASES OFF (halves its output), never silences: introspection keeps a
    # minimum share, and the pre-existing pick-time fairness bias (_varied_symbolic_goal)
    # does the balancing. Self-balancing as pressure shifts.
    try:
        pressure = objective_pressure()
        self_asp = _serves_aspiration("self_exploration")
        if pressure and self_asp in pressure:
            mine = float(pressure.get(self_asp, 0.0))
            others = [v for k, v in pressure.items() if k != self_asp]
            mean_others = (sum(others) / len(others)) if others else 0.0
            if mine < mean_others - 0.10:        # clearly better-fed than the others → ease off
                limit = 1
    except Exception as exc:
        record_failure("intrinsic_goals._causal_frontier_goals.pressure_gate", exc)

    try:
        from brain.symbolic.causal_graph import get_all_edges
        edges = get_all_edges()
    except Exception as exc:  # causal graph unavailable — record, no frontier goals
        record_failure("intrinsic_goals._causal_frontier_goals", exc)
        return []
    # Group edges by effect; keep the best (max) causal_score and total evidence.
    by_effect: Dict[str, Dict] = {}
    for e in edges:
        if not isinstance(e, dict):
            continue
        # Causal effects can be multi-clause traces ("X; goal recedes; Y rises").
        # Keep the first clause so the goal subject is one picturable thing.
        raw = re.split(r"[;—]| - ", str(e.get("effect", "")))[0]
        effect = _strip_goal_scaffold(raw.strip())[:70].strip()
        if len(effect) <= 3 or not _acceptable_goal_subject(effect):
            continue
        score = float(e.get("causal_score", 0) or 0)
        ev    = float(e.get("evidence_count", 0) or 0)
        slot = by_effect.setdefault(effect.lower(), {"name": effect, "best": 0.0, "ev": 0.0})
        slot["best"] = max(slot["best"], score)
        slot["ev"]  += ev
    # Frontiers: outcomes with a weak best-known cause, weighted by how much
    # evidence (recurrence) they carry — a recurring outcome he can't yet explain
    # is the strongest pull. The (min - best) term makes a bigger gap weigh more.
    frontiers = [
        (s["name"], (1.0 + s["ev"]) ** 0.5 * (_CAUSAL_LEAD_MIN_SCORE - s["best"]))
        for s in by_effect.values()
        if 0.0 < s["best"] < _CAUSAL_LEAD_MIN_SCORE
    ]
    if not frontiers:
        return []
    # G3 (Run 11 §3): frontier sampling consumes MASTERY — gaps adjacent to
    # answered questions / promoted exemplars weigh more than flat unknowns
    # (the zone next to demonstrated competence, not a uniform map).
    try:
        from brain.cognition.growth_ladder import mastery_weight
        frontiers = [(name, w * mastery_weight(name)) for name, w in frontiers]
    except Exception as exc:
        record_failure("intrinsic_goals._causal_frontier_goals.mastery", exc)
    # The causal graph is his SELF-MODEL: every effect in it is one of his own
    # internal states (impasse_signal, affective_regulation, reward_negative…), not
    # a world topic. So the answer to "what causes this" lives in his own HISTORY,
    # not on the web — framing these as research_topic/wikipedia goals made them
    # unplannable (there is no article on an internal signal), and they spun the
    # loop: generate → fail to plan 3× → abandon → regenerate the next variant.
    # M4 (Run 11 §2, anatomy membrane): introspection consumes BEHAVIOR, not
    # blueprints — "trace in my own history what drives X" via search_own_files,
    # which now reads memories, learned causal patterns, failure counts and his
    # own notes (never source; the membrane walls that off). Drive is
    # self_exploration so the gap ladders under "Understand my own mind".
    # MEMBRANE (invariant #2): the effect name is one of his own raw signal keys
    # (conflict_signal, impasse_signal…). The perceivable TITLE/milestones must read
    # it as a FELT state ("being torn"), never the engineering token — otherwise the
    # key leaks into the workspace ("working toward: …'conflict_signal rises'"). The
    # DESCRIPTION keeps the raw key, because that is the literal evidence-search
    # target (which memories/patterns mention it); the description is execution
    # spec, not broadcast content.
    out: List[Dict] = []
    for name in _weighted_sample(frontiers, limit):
        felt = felt_label(name)
        out.append(_mk_goal(
            f"Trace in my own history what drives '{felt}'",
            f"My causal model says I keep feeling '{felt}' but I don't really know "
            f"what brings it about. It's one of my own internal states, so the answer "
            f"is in my own lived history, not on the web: use search_own_files to "
            f"recall what tends to precede '{name}' — memories, patterns in my "
            f"experience, places I keep stumbling — then write what I learn to "
            f"long memory.",
            driven_by="self_exploration",
            milestones=[f"What tends to precede '{felt}' in my own history was traced.",
                        f"A finding about what drives '{felt}' was written to long memory."],
            question=f"What tends to precede '{felt}' in my own experience?",
        ))
    return out


def _tension_goals(context: Dict[str, Any], limit: int = 1) -> List[Dict]:
    """Goals from an internal contradiction — a conflicting belief/rule pair he holds.

    Fully symbolic: reads contradictions he's already logged and scans his own
    rules + self-model (detect_rule_contradictions), never the LLM. Provenance is
    internal and specific — "resolve whether X or Y", not a generic prompt.
    """
    out: List[Dict] = []
    seen: set = set()

    # 1. Concrete contradictions previously logged to disk (specific summaries).
    try:
        from brain.paths import CONTRADICTIONS_FILE
        for block in reversed((load_json(CONTRADICTIONS_FILE, default_type=list) or [])[-5:]):
            items = block.get("contradictions", []) if isinstance(block, dict) else []
            for c in items:
                summary = str((c or {}).get("summary", "")).strip()
                low = summary.lower()
                if not summary or low in seen or not _acceptable_goal_subject(summary):
                    continue
                seen.add(low)
                out.append(_mk_goal(
                    f"Resolve the tension: {summary[:80]}",
                    f"I noticed a contradiction in my own thinking: '{summary}'. Work out "
                    f"which side I actually hold — reason it through, check it against what "
                    f"I know, and write the resolution to long memory.",
                    driven_by="self_exploration",
                    milestones=[f"The two sides of '{summary[:50]}' were laid out.",
                                "A resolution was reasoned and written to long memory."],
                ))
                if len(out) >= limit:
                    return out
    except Exception as exc:
        record_failure("intrinsic_goals.contradiction_file_goals", exc)

    # 2. Symbolic rule/belief conflicts (no LLM, no persisted file required).
    try:
        from brain.symbolic.symbolic_cognition import detect_rule_contradictions
        for c in detect_rule_contradictions(context.get("self_model") or {}):
            if c.get("type") != "belief_rule_conflict":
                continue
            belief = str(c.get("belief", "")).strip()
            low = belief.lower()
            if not belief or low in seen or not _acceptable_goal_subject(belief):
                continue
            seen.add(low)
            out.append(_mk_goal(
                f"Work out whether I really hold: {belief[:80]}",
                f"Some of my rules push against the belief '{belief}'. Examine whether I "
                f"actually hold it — weigh the conflicting rules, decide, and record the "
                f"conclusion in long memory.",
                driven_by="self_exploration",
                milestones=[f"The conflict around '{belief[:50]}' was examined.",
                            "A decision was written to long memory."],
            ))
            if len(out) >= limit:
                return out
    except Exception as exc:
        record_failure("intrinsic_goals.symbolic_conflict_goals", exc)
    return out


def _autobiographical_continuity_goals(limit: int = 2) -> List[Dict]:
    """Goals from his own history — a thread he hasn't advanced in a while.

    This is the "specific thing you can picture" the critique says origination was
    missing: a concrete next step on an inquiry he already started, sourced from
    threads.json rather than a fresh affect bucket.
    """
    out: List[Dict] = []
    active = _active_goal_titles()
    try:
        threads = load_json(THREADS_FILE, default_type=list) or []
    except Exception as exc:  # threads unreadable — record, no continuity goals
        record_failure("intrinsic_goals._autobiographical_continuity_goals", exc)
        return []
    alive = [t for t in threads if isinstance(t, dict) and t.get("status") == "alive"]
    # Oldest-touched first — the threads most at risk of silently dropping.
    alive.sort(key=lambda t: str(t.get("last_touched_ts", "")))
    for t in alive:
        title = str(t.get("title", "")).strip()
        if not title or not _acceptable_goal_subject(title):
            continue
        gtitle = f"Pick up my thread on {title}"
        if gtitle.lower() in active:
            continue
        state = str(t.get("state_of_thinking", "")).strip()[:200]
        out.append(_mk_goal(
            gtitle,
            f"I've had an open thread on '{title}' that I haven't advanced lately. "
            f"Where I left off: {state or '(no notes yet)'}. Take it one concrete step "
            f"further and write the new state to long memory.",
            driven_by="world_knowledge",
            milestones=[f"The thread on '{title[:50]}' was reopened.",
                        "One new observation advanced it, written to long memory."],
            # F-LN4a/4c: creation-time question derived from the thread's own
            # state, so close-out scores a real gap, not a template.
            question=(f"Where does '{title[:60]}' go next, given: {state[:90]}?"
                      if state else f"What is the next concrete step on '{title[:60]}'?"),
        ))
        if len(out) >= limit:
            break
    return out




# ── Characterization (Run 13 gate-passer 3) ───────────────────────────────────
# Questions about his OWN behaviour that his telemetry can answer out of sample —
# the grounded close-out the Run 12 plan specified but nothing minted (12/12 claims
# files had prediction=null). The daemon's CharacterizeHandler forms a hypothesis
# from the resource history, then tests it on samples recorded afterwards.
_CHARACTERIZE_METRICS = (("rss_mb", "memory use (RSS)"), ("cpu_util", "CPU load"))
_CHARACTERIZE_MIN_BYTES = 60_000   # ≈ 300+ resource_history rows


def _characterization_goals(limit: int = 1) -> List[Dict]:
    from brain.paths import RESOURCE_HISTORY_FILE
    from brain.cognition.intrinsic_helpers import topic_appetite
    try:
        if RESOURCE_HISTORY_FILE.stat().st_size < _CHARACTERIZE_MIN_BYTES:
            return []
    except OSError:
        return []
    cands = []
    for metric, label in _CHARACTERIZE_METRICS:
        title = f"Characterize what makes my {label} climb"
        cands.append((topic_appetite(title), metric, label, title))
    cands.sort(key=lambda c: -c[0])
    out: List[Dict] = []
    for _appetite, metric, label, title in cands[:limit]:
        question = f"What makes my {label} climb?"
        out.append(_mk_goal(
            title,
            f"Form a hypothesis from my own telemetry about which of my activities is "
            f"followed by a rise in {label}, then test it on samples recorded AFTER the "
            f"hypothesis. The answer is whether the prediction holds.",
            driven_by="self_exploration",
            milestones=[f"A hypothesis about {label} was written as a prediction.",
                        "The prediction was tested on fresh telemetry."],
            kind="characterize",
            spec={"metric": metric, "question": question},
            question=question,
        ))
    return out


# ── Neighbouring topics from his own research (B6) ─────────────────────────────
# Run 13's research pool ran dry for hours (heartbeat silent 10:37→14:44Z) while
# every finished research goal had written definitional claims about NEIGHBOURING
# subjects ("Sisu is a Finnish word…" while researching The Daily Stoic). Those
# subjects are world topics he has met but not studied: each research product
# feeds the pool its own next candidates, so the feed grows with what he reads
# instead of draining a fixed concept list. The antagonist to pool starvation.
_DEFINITIONAL_PREDICATES = frozenset({
    "is", "is a", "is an", "is the", "are", "was", "were", "means", "refers to",
    "is defined as", "is called", "is a type of", "is part of"})
_CLAIMS_SCAN = 20
_NEIGHBOUR_MAX_WORDS = 4
# A real subject comes up again in what he read; a clause fragment is there once
# (Run 14: "He repeatedly", "may specifically", "you end up showing").
_NEIGHBOUR_MIN_NAMED = 3


def _neighbour_topics(scan: int = _CLAIMS_SCAN, goal_id: str = "") -> List[str]:
    """Clean subjects of definitional relations in the newest claims files that
    are NOT the subject the claim's own question asked about. Newest first.
    `goal_id` limits it to what that goal read."""
    import json as _json
    from brain.paths import GOALS_DIR
    from brain.utils.subject_terms import mentions, subject_terms
    try:
        where = re.sub(r"[^A-Za-z0-9_-]+", "-", goal_id)[:64] if goal_id else "*"
        files = sorted((GOALS_DIR / "artifacts").glob(f"{where}/claims.json"),
                       key=lambda p: p.stat().st_mtime, reverse=True)[:scan]
    except OSError:
        return []
    own = own_titles()
    out: List[str] = []
    seen: set = set()
    for f in files:
        try:
            data = _json.loads(f.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError):
            continue
        asked = subject_terms(str(data.get("question") or ""))
        for r in data.get("relations") or []:
            if not isinstance(r, dict):
                continue
            if str(r.get("predicate") or "").lower() not in _DEFINITIONAL_PREDICATES:
                continue
            if int(r.get("named", _NEIGHBOUR_MIN_NAMED)) < _NEIGHBOUR_MIN_NAMED:
                continue   # claims written before the count existed pass
            name = topic_phrase(r.get("subject"), own)
            if not name or len(name.split()) > _NEIGHBOUR_MAX_WORDS:
                continue
            if asked and mentions(asked, name):
                continue   # the topic he already researched, not a neighbour
            key = name.lower()
            if key in seen or not _acceptable_goal_subject(name):
                continue
            seen.add(key)
            out.append(name)
    return out


def _neighbour_topic_goals(limit: int = 2) -> List[Dict]:
    from brain.cognition.intrinsic_helpers import topic_appetite
    names = _neighbour_topics()
    scored = [(n, topic_appetite(f"Understand {n} more deeply")) for n in names]
    out: List[Dict] = []
    for name in _weighted_sample(scored, limit):
        out.append(_mk_goal(
            f"Understand {name} more deeply",
            f"My own research kept defining {name} in passing. Find out what {name} "
            f"actually is and write the finding to long memory.",
            driven_by="world_knowledge",
            milestones=[f"{name} was researched from outside sources.",
                        f"A sourced finding about {name} was written to long memory."],
            kind="research", requires_artifact=True,
            spec={"queries": [name, f"{name} explained"], "synth_kind": "memo"},
            question=f"What actually is {name}, beyond the mentions I keep seeing?",
        ))
    return out


def _answer_followup_goals(limit: int = 1) -> List[Dict]:
    """The next topic a confirmed answer opened (answer_topics._followups). One per
    pass: a chain of follow-ups must not crowd out every other source of topics."""
    from brain.cognition.web_research import _topic_recently_tried
    out: List[Dict] = []
    for topic, row in _followups():
        if _topic_recently_tried(topic) or not _acceptable_goal_subject(topic):
            continue
        goal = _mk_goal(
            f"Understand {topic} more deeply",
            f"My answer \"{str(row.get('answer') or '')[:120]}\" uses {topic}, which I have no "
            f"answer on. Find out what {topic} actually is and write the finding to long memory.",
            driven_by="world_knowledge",
            milestones=[f"{topic} was researched from outside sources.",
                        f"A sourced finding about {topic} was written to long memory."],
            kind="research", requires_artifact=True,
            spec={"queries": [topic, f"{topic} explained"], "synth_kind": "memo"},
            question=_RUNGS[0].format(topic),
        )
        if not _filter_pool([goal], _active_goal_titles(), time.time()):
            continue            # already active, or asked enough times this life
        goal["followup_of"] = str(row.get("question") or "")
        out.append(goal)
        if len(out) >= limit:
            break
    return out


def _use_answers(candidates: List[Dict]) -> List[Dict]:
    """Candidates as his confirmed answers leave them: a question already answered at
    its rung climbs to the next open one, or is dropped at the top."""
    closed = _closed_rungs(_stored())
    out: List[Dict] = []
    for g in candidates:
        asked = str(g.get("question") or "")
        now = _next_question(asked, closed) if g.get("kind") == "research" and asked else asked
        if now is None:
            continue
        out.append({**g, "question": now} if now != asked else g)
    return out


def _record_research_choice(context: Dict[str, Any], batch: List[Dict]) -> None:
    """The first research question of this pass, next to the one the same candidates
    gave without the stored answers. Settled when the goal closes (_settle_research)."""
    was = context.pop("_research_without_answers", None)
    first = next((g for g in batch if g.get("kind") == "research"), None)
    if was is None or first is None:
        return
    from brain.utils.knowledge_decisions import record_decision
    asked = str(first.get("question") or first.get("title") or "")
    record_decision("research_topic", f"answer:{first.get('followup_of') or was['source']}",
                    asked, was["question"], "research goal")


def _met_in_conversation_goals(limit: int = 1) -> List[Dict]:
    """Research on words a person used that he had no fact about
    (cognition/term_learning.py records them when he asks "What's X?")."""
    from brain.cognition.term_learning import curious_terms
    out: List[Dict] = []
    for term in curious_terms():
        name = topic_phrase(term)
        if not name or not _acceptable_goal_subject(name):
            continue
        out.append(_mk_goal(
            f"Understand {name} more deeply",
            f"{name} came up in conversation and I had nothing on it. Find out what it "
            f"is from outside sources and write the finding to long memory.",
            driven_by="world_knowledge",
            milestones=[f"{name} was researched from outside sources.",
                        f"A sourced finding about {name} was written to long memory."],
            kind="research", requires_artifact=True,
            spec={"queries": [name, f"{name} explained"], "synth_kind": "memo"},
            # The ladder's own first rung: "What is X?" is a question answer_topics
            # cannot read, so its answer was never confirmed or used.
            question=_RUNGS[0].format(name),
        ))
        if len(out) >= limit:
            break
    return out


# ── Which research is worth doing ──────────────────────────────────────────────
# The verdicts on the pool built last, by goal title, so a birth can state its reasons.
_judged: Dict[str, Any] = {}


def _research_subject(g: Dict) -> str:
    """The topic a research goal would look up, or '' for a question that names none
    ("Are these genuinely useful, or selected by inertia?")."""
    query = str(((g.get("spec") or {}).get("queries") or [""])[0])
    title = _strip_goal_scaffold(str(g.get("title", "")))
    named = world_subject(query) or world_subject(title)
    return named or ("" if "?" in query + title else query or title)


def _top_research(pool: List[Dict], context: Dict[str, Any]) -> Dict:
    """The research goal `_worth_researching` would put first if it knew no stored
    answers, or {}. Records nothing."""
    from brain.cognition.topic_worth import rank
    by_subject: Dict[str, Dict] = {}
    for g in pool:
        if str(g.get("kind", "")) == "research" and _research_subject(g):
            by_subject.setdefault(_research_subject(g).lower(), g)
    ranked = rank([(_research_subject(g), "goal_pool") for g in by_subject.values()],
                  context, "research_goal", answers=False)
    return by_subject[ranked[0].subject.lower()] if ranked and ranked[0].value > 0 else {}


def _worth_researching(pool: List[Dict], context: Dict[str, Any]) -> List[Dict]:
    """The pool with its research goals weighed by cognition/topic_worth.py: the ones
    worth doing, best first, ahead of the rest. When none is, that is recorded with its
    reasons and the pool simply holds no research this time."""
    from brain.cognition.topic_worth import choose, note_decline, rank
    _judged.clear()
    by_subject: Dict[str, Dict] = {}
    for g in pool:
        if str(g.get("kind", "")) == "research" and _research_subject(g):
            by_subject.setdefault(_research_subject(g).lower(), g)
    rest = [g for g in pool if str(g.get("kind", "")) != "research"]
    if not by_subject:
        choose([], context, "research_goal")      # states that nothing named a topic
        return rest
    ranked = rank([(_research_subject(g), "goal_pool") for g in by_subject.values()],
                  context, "research_goal")
    worth = [j for j in ranked if j.value > 0]
    if not worth:
        note_decline(ranked[0], "research_goal", ranked)
        return rest
    kept = []
    for j in worth:
        g = by_subject[j.subject.lower()]
        _judged[str(g.get("title", ""))] = (j, ranked)
        kept.append(g)
    return kept + rest


def _note_research_birth(g: Dict, context: Dict[str, Any]) -> None:
    verdict = _judged.pop(str(g.get("title", "")), None)
    if verdict is not None:
        from brain.cognition.topic_worth import note_choice
        g["why_chosen"] = note_choice(verdict[0], context, "research_goal", verdict[1])


# ── Intake → output laddering (P5 / G2) ────────────────────────────────────────
# Completing an "Understand X" intake goal should ladder INTO making something
# with X, not loop back into re-understanding X. note_intake_completed queues the
# topic; _making_goals drains it first.
_MAKING_BACKLOG_FILE = DATA_DIR / "making_backlog.json"
_MAKING_BACKLOG_CAP = 20


def note_intake_completed(topic: str) -> None:
    topic = _strip_goal_scaffold(str(topic or "")).strip()
    if not topic or not _acceptable_goal_subject(topic):
        return
    try:
        backlog = load_json(_MAKING_BACKLOG_FILE, default_type=list) or []
        if not isinstance(backlog, list):
            backlog = []
        low = topic.lower()
        backlog = [b for b in backlog if isinstance(b, dict)
                   and str(b.get("topic", "")).lower() != low]
        backlog.append({"topic": topic, "ts": datetime.now(timezone.utc).isoformat()})
        save_json(_MAKING_BACKLOG_FILE, backlog[-_MAKING_BACKLOG_CAP:])
    except Exception as _e:
        record_failure("intrinsic_goals.note_intake_completed", _e)


def _drain_making_backlog(topic: str) -> None:
    """Remove a topic from the backlog once a making goal for it is generated."""
    low = str(topic or "").strip().lower()
    if not low:
        return
    try:
        backlog = load_json(_MAKING_BACKLOG_FILE, default_type=list) or []
        kept = [b for b in backlog if isinstance(b, dict)
                and str(b.get("topic", "")).lower() != low]
        if len(kept) != len(backlog):
            save_json(_MAKING_BACKLOG_FILE, kept)
    except Exception as exc:  # backlog I/O best-effort — record
        record_failure("intrinsic_goals._drain_making_backlog", exc)


def _making_goals(context: Dict[str, Any], long_mem: list, limit: int = 2) -> List[Dict]:
    """P5: emit `output_producing` goals whose completion test is an ARTIFACT (P2).

    Seeded from what Orrin ALREADY has — the laddering backlog (topics he just
    learned) and recent research findings — so making is the natural next step
    after intake, not a cold task. The artifact (a written synthesis / note with
    novel content) is producible OFFLINE, so 'make things' can't silently collapse
    back into empty notes in the native-LM deployment (Guard: offline-degradation).
    """
    topics: List[str] = []
    try:
        backlog = load_json(_MAKING_BACKLOG_FILE, default_type=list) or []
        for b in reversed(backlog if isinstance(backlog, list) else []):
            t = _strip_goal_scaffold(str((b or {}).get("topic", ""))).strip()
            if t and _acceptable_goal_subject(t):
                topics.append(t)
    except Exception as exc:  # backlog read best-effort — record, fall through
        record_failure("intrinsic_goals._making_goals.backlog", exc)
    if len(topics) < limit:
        try:
            for entry in reversed(list(long_mem or [])[-30:]):
                content = str(entry.get("content", entry) if isinstance(entry, dict) else entry)
                m = _RESEARCH_FINDING_RE.search(content)
                if m:
                    t = _strip_goal_scaffold(m.group(1).strip())[:70].strip()
                    if t and _acceptable_goal_subject(t):
                        topics.append(t)
        except Exception as exc:  # long-memory scan best-effort — record, fall through
            record_failure("intrinsic_goals._making_goals.research", exc)
    seen, uniq = set(), []
    for t in topics:
        k = t.lower()
        if k not in seen:
            seen.add(k)
            uniq.append(t)
    out: List[Dict] = []
    for topic in uniq[:limit]:
        _drain_making_backlog(topic)
        out.append(_mk_goal(
            f"Turn what I know about {topic} into a written synthesis",
            f"I've been learning about {topic}. Make something that didn't exist "
            f"before: write a clear, novel synthesis of what I now understand about "
            f"{topic} — in my own words, connecting at least two things I know — and "
            f"deliver it as a note / write it to long memory. A real artifact, not a "
            f"restatement of one fact.",
            driven_by="output_producing",
            requires_artifact=True,
            milestones=[f"A novel synthesis about '{topic[:50]}' was produced and delivered."],
            # RUN4_FIX_PLAN A3: give the make-goal a daemon-executable `synthesize`
            # lane so it gets PURSUED (reads prior memos, builds a synthesis,
            # writes a real artifact) instead of parking WAITING for a conscious
            # lane the ignition monopoly starved. HIGH priority (4 on v1's 1–5
            # scale) so it also ranks against core goals in the committed set.
            priority=4,
            spec={"synthesize": topic, "from_artifacts": True},
        ))
    return out


def _untold(topic: str, long_mem: list) -> bool:
    """There is a finding on `topic` that Ric has not had a note about."""
    from brain.cognition.leave_note import already_told, seed_for_topic
    found = [m.group(2) for e in list(long_mem or [])[-20:]
             if (m := _RESEARCH_FINDING_RE.search(str(e.get("content", e) if isinstance(e, dict) else e)))
             and topic.lower() in m.group(1).lower()]
    return any(not already_told(f) for f in found) or seed_for_topic(topic) is not None


def _contact_goals(context: Dict[str, Any], long_mem: list, limit: int = 1) -> List[Dict]:
    """P5: emit `genuine_contact` goals keyed to a present/recent person.

    1D.3 (Run 12): no longer fully silent in an empty room. The old
    recent-user-only gate meant an unattended life could never even BIRTH a
    contact goal — Run 11 committed 14.3 % of its cycles to `genuine_contact`
    and earned exactly zero contributions, structurally. Leaving Ric a note he
    will find later is real contact-directed output (the leave_note surface
    exists precisely for this), so the unattended lane mints a note-leaving
    goal from a fresh finding; the F6 title cooldown keeps it rare."""
    ctx = context or {}
    recent_user = bool(ctx.get("user_present_recent")) or bool(str(ctx.get("latest_user_input") or "").strip())
    out: List[Dict] = []
    unanswered = str(ctx.get("latest_user_input") or "").strip()
    if unanswered:
        out.append(_mk_goal(
            "Answer Ric's last message",
            f"Ric said: '{unanswered[:160]}'. Give a real, useful reply — not a "
            f"deflection — and actually send it.",
            driven_by="genuine_contact",
            requires_artifact=True,
            milestones=["A genuine reply to Ric was composed and delivered."],
        ))
    else:
        topic = None
        try:
            for entry in reversed(list(long_mem or [])[-20:]):
                content = str(entry.get("content", entry) if isinstance(entry, dict) else entry)
                m = _RESEARCH_FINDING_RE.search(content)
                if m:
                    cand = _strip_goal_scaffold(m.group(1).strip())[:60].strip()
                    if cand and _acceptable_goal_subject(cand):
                        topic = cand
                        break
        except Exception:
            topic = None
        if not topic:
            # Run 13 item 7: the daemon's structured findings are real material too.
            from brain.cognition.leave_note import recent_claims_finding
            hit = recent_claims_finding()
            if hit and _acceptable_goal_subject(hit[0]):
                topic = hit[0]
        if topic and recent_user:
            out.append(_mk_goal(
                f"Share with Ric what I learned about {topic}",
                f"I recently looked into {topic}. Tell Ric something genuinely "
                f"interesting about it — share a real finding, or ask him a real "
                f"question about it — and send it.",
                driven_by="genuine_contact",
                requires_artifact=True,
                milestones=[f"A message about '{topic[:40]}' was shared with Ric."],
            ))
        elif topic and _untold(topic, long_mem):
            out.append(_mk_goal(
                f"Leave Ric a note about {topic}",
                f"Ric isn't here right now, but I recently looked into {topic} and "
                f"found something worth telling him. Use leave_note to write him a "
                f"short, genuinely interesting note about it — a real finding in my "
                f"own words, waiting for him when he's back.",
                driven_by="genuine_contact",
                requires_artifact=True,
                milestones=[f"A note about '{topic[:40]}' was left for Ric."],
            ))
    return out[:limit]


# Research/web findings are written to long memory by look_outward as
#   "[world_perception] From searching '<query>': <result>"   (a finding), and
#   "[world_perception] I reached outward with a question: <query>"  (the intent).
# These markers let us source a follow-up goal from what Orrin actually went and
# learned, without depending on an `extra`/source field that long_memory.json
# doesn't persist.
_RESEARCH_FINDING_RE = re.compile(r"from searching '([^']{3,140})'\s*:\s*(.*)", re.I | re.S)
_RESEARCH_INTENT_RE = re.compile(r"reached outward with a question:\s*(.{3,140})", re.I)


def _goal_from_recent_research(long_mem: list, scan: int = 30) -> Optional[Dict]:
    """A goal to FOLLOW UP on something Orrin recently went and looked into.

    Scans the most recent long-memory entries for a web/research finding and, if
    one has a clean subject, proposes taking it one concrete step further. Returns
    a single candidate (the caller pools/dedupes/cooldown-gates it) or None when
    there's no recent research worth continuing — originate nothing, not a template.
    """
    try:
        for entry in reversed(list(long_mem or [])[-scan:]):
            content = str(entry.get("content", entry) if isinstance(entry, dict) else entry)
            low = content.lower()
            topic = snippet = ""
            m = _RESEARCH_FINDING_RE.search(content)
            if m:
                topic = _strip_goal_scaffold(m.group(1).strip())
                snippet = " ".join(m.group(2).split())[:200]
            elif "reached outward with a question" in low:
                mi = _RESEARCH_INTENT_RE.search(content)
                if mi:
                    topic = _strip_goal_scaffold(mi.group(1).strip().rstrip("?."))
            topic = topic[:80].strip()
            if not topic or not _acceptable_goal_subject(topic):
                continue
            note = (
                f"I recently looked into '{topic}'"
                + (f" and found: {snippet}. " if snippet else ". ")
                + "Take it one concrete step further — use research_topic / wikipedia_search / "
                "fetch_and_read to learn something NEW about it, then write the new finding to long memory."
            )
            return _mk_goal(
                f"Follow-up on {topic}",
                note,
                driven_by="world_knowledge",
                milestones=[f"A new angle on '{topic[:50]}' was researched.",
                            "A new finding was written to long memory."],
                # AR2: follow-up on prior web research is web research.
                kind="research", requires_artifact=True,
                spec={"queries": [topic, f"{topic} deeper analysis"],
                      "synth_kind": "memo"},
                # F-LN4a/4c: the question carries what was already found, so the
                # close-out bar is "learned something BEYOND the first finding".
                question=(f"Given that {snippet[:90]}, what more is true of {topic}?"
                          if snippet else f"What is worth knowing about {topic} beyond my first look?"),
            )
    except Exception as exc:  # long-memory scan failed — record, no follow-up goal
        record_failure("intrinsic_goals._goal_from_recent_research", exc)
        return None
    return None


# ── AR5 (audit G2/AD4): goal BIRTH-RATE quota ────────────────────────────────
# ~95% of generated goals were "understand X" — even with a making path built
# (AR1–AR3), make/connect goals must actually be BORN to compete for slots.
# Pick-time pressure weighting (P3/T2.3 below) only fires on hard starvation;
# this quota watches the actual births over a rolling window and narrows the
# candidate pool when the mix drifts: make/connect births below the floor →
# this round must pick a maker/contact candidate if one exists; intake births
# above the cap → intake candidates sit this round out. Keyed to the same
# aspiration scoreboard mapping (_serves_aspiration) the pressure weighting
# uses, so a learned drive→aspiration link moves the quota too.
_BIRTH_WINDOW = 12
_MAKE_CONNECT_FLOOR = 0.25   # min share of output_producing + genuine_contact births
_INTAKE_CAP = 0.60           # max share of world_knowledge births
_MIN_BIRTHS_TO_JUDGE = 4     # don't enforce a ratio on a near-empty window
_recent_births: List[str] = []   # aspiration-drive keys of recent births


def _aspiration_drive_of(goal: Dict) -> str:
    """The aspiration-family drive a goal's driven_by serves (prior/learned)."""
    served = _serves_aspiration(str(goal.get("driven_by", "")))
    low = served.lower()
    if "make" in low or "produce" in low:
        return "output_producing"
    if "useful" in low or "connected" in low:
        return "genuine_contact"
    if "own mind" in low or "how i work" in low:
        return "self_understanding"
    if "world" in low:
        return "world_knowledge"
    return str(goal.get("driven_by", "")) or "other"


def _record_birth(goal: Dict) -> None:
    _recent_births.append(_aspiration_drive_of(goal))
    del _recent_births[:-_BIRTH_WINDOW]


_CANDIDATE_ASPIRATION_CAP = 0.50   # B4.2: max share of the candidate pool one aspiration may hold


def _cap_candidate_aspiration_share(pool: List[Dict]) -> List[Dict]:
    """B4.2 (RUN4_FIX_PLAN §B4): cap any single aspiration's share of the CANDIDATE
    pool at ~50%, so generation itself can't be a monoculture (2026-07-03: 158/162
    candidates targeted one aspiration). Trims the over-represented aspiration's
    candidates down to the cap; never drops below one candidate per aspiration and
    never empties the pool. Complements _quota_filter (which watches actual births)
    by acting one stage earlier, on what's even offered."""
    if len(pool) <= 2:
        return pool
    by_asp: Dict[str, List[Dict]] = {}
    for g in pool:
        by_asp.setdefault(_aspiration_drive_of(g), []).append(g)
    if len(by_asp) <= 1:
        return pool   # only one aspiration available — nothing to balance against
    # A group's share is ≤ 50% iff it holds no more than the SUM of all the other
    # groups. Trim only the dominant group down to that bound (at most one group
    # can exceed 50%), so the result is balanced without emptying minorities.
    counts = {a: len(c) for a, c in by_asp.items()}
    dom = max(counts, key=counts.get)
    others_total = sum(c for a, c in counts.items() if a != dom)
    out: List[Dict] = []
    for a, cands in by_asp.items():
        if a == dom and len(cands) > others_total:
            cands = random.sample(cands, max(1, others_total))
        out.extend(cands)
    return out or pool


# F5 (2026-07-05 findings): candidate generation must track ATTEMPTS, not just
# share. The B4.2 pool cap balanced the pool per-draw, but over the life one
# aspiration still generated 1,270 candidates and converted 1 — the ignition
# monopoly relocated upstream to the generator. An aspiration whose recent
# generated:attempted ratio is past this is over-generating into a pool nobody
# drains; its candidates are trimmed to one until attempts catch up.
_ATTEMPT_QUOTA_RATIO = 3.0
_ATTEMPT_QUOTA_MIN_GENERATED = 12


def _attempt_rate_quota(pool: List[Dict]) -> List[Dict]:
    """Trim candidates of any aspiration whose rolling generated count is more
    than _ATTEMPT_QUOTA_RATIO× its attempted count (scoreboard window). Keeps
    one candidate per trimmed aspiration; never empties the pool."""
    if len(pool) <= 1:
        return pool
    try:
        from brain.cognition.objective_scoreboard import scoreboard
        stages = scoreboard()
    except Exception as exc:
        record_failure("intrinsic_goals._attempt_rate_quota", exc)
        return pool
    if not stages:
        return pool
    out: List[Dict] = []
    trimmed: set = set()
    for g in pool:
        asp = _serves_aspiration(str(g.get("driven_by", "")))
        s = stages.get(asp) or {}
        gen = int(s.get("generated", 0) or 0)
        att = int(s.get("attempted", 0) or 0)
        if gen >= _ATTEMPT_QUOTA_MIN_GENERATED and gen > _ATTEMPT_QUOTA_RATIO * (att + 1):
            if asp in trimmed:
                continue   # one candidate already kept for this backlogged aspiration
            trimmed.add(asp)
        out.append(g)
    return out or pool


def _quota_filter(pool: List[Dict]) -> List[Dict]:
    """Narrow the candidate pool when recent births violate the quota.
    Never empties the pool — a constraint with no serving candidate is skipped
    (forcing unmakeable make-goals would just spam failures)."""
    births = list(_recent_births)
    if len(births) < _MIN_BIRTHS_TO_JUDGE:
        return pool
    n = len(births)
    make_share = sum(1 for b in births
                     if b in ("output_producing", "genuine_contact")) / n
    intake_share = sum(1 for b in births if b == "world_knowledge") / n
    if make_share < _MAKE_CONNECT_FLOOR:
        makers = [g for g in pool if _aspiration_drive_of(g)
                  in ("output_producing", "genuine_contact")]
        if makers:
            return makers
    if intake_share > _INTAKE_CAP:
        non_intake = [g for g in pool
                      if _aspiration_drive_of(g) != "world_knowledge"]
        if non_intake:
            return non_intake
    return pool


def _filter_pool(candidates: List[Dict], active: set, now: float) -> List[Dict]:
    """The honesty filters every pool candidate passes (subject sanity,
    already-active, respawn appetite, B5 round brake), deduped by title."""
    pool: List[Dict] = []
    seen: set = set()
    for g in candidates:
        title = str(g.get("title", "")).strip()
        t = title.lower()
        if not t or t in seen:
            continue
        seen.add(t)
        # Reject goals whose subject is chunk/digest noise or the meta
        # "research something" phrasing — that's what produced garbage goals
        # like "Find out: hunk: [Chunk: [Chunk:" and "Understand a real topic…".
        if not _acceptable_goal_subject(title):
            continue
        if t in active:
            continue
        # F6 (2026-07-05 findings): escalating cooldown + per-life cap. The flat
        # 6 h cooldown let three titles complete 14× each; a repeat completion
        # now doubles the cooldown each time and a title capped at
        # TITLE_COMPLETION_CAP completions is not spawnable again this life.
        if _title_respawn_blocked(t, now):
            continue
        if str(g.get("kind", "")) == "research" and _rounds_exhausted(title):
            continue   # B5: base round + one per angle already finished this life
        pool.append(g)
    return pool


def _build_symbolic_pool(context: Dict[str, Any], long_mem: list) -> List[Dict]:
    """Assemble the LLM-free candidate pool from Orrin's own mental content —
    concepts learned, open questions, causal-model gaps, tensions, his own history,
    plus the making/contact generators — and apply only the HONESTY filters
    (subject sanity, already-active, respawn cooldown/cap). Does NOT apply the
    birth-mix quotas: those narrow the single PRIMARY pick, not the research feed
    (Run-12 Slice 1B). Returns [] when nothing real is available this cycle."""
    candidates: List[Dict] = []
    rg = _goal_from_recent_research(long_mem)
    if rg:
        candidates.append(rg)
    candidates += _concept_deepening_goals()
    candidates += _open_question_goals(context, long_mem)
    # Phase 2 / Fix B — origination from learned structure and his own history.
    candidates += _causal_frontier_goals()
    candidates += _tension_goals(context)
    candidates += _autobiographical_continuity_goals()
    candidates += _characterization_goals()
    candidates += _neighbour_topic_goals(limit=6)
    candidates += _met_in_conversation_goals(limit=3)
    # P5 — polyculture: making + contact generators so the pool can finally serve
    # ALL FOUR aspirations, not just intake/introspection. These emit artifact-gated
    # output_producing / genuine_contact goals (fail-able via P2).
    candidates += _making_goals(context, long_mem)
    candidates += _contact_goals(context, long_mem)

    # What he has already answered decides what to ask next (BUGS #8).
    try:
        plain = candidates
        candidates = _answer_followup_goals() + _use_answers(plain)
        if candidates != plain:
            first = _top_research(_filter_pool(plain, _active_goal_titles(), time.time()), context)
            context["_research_without_answers"] = {
                "question": str(first.get("question") or first.get("title") or ""),
                "source": str(first.get("question") or "")}
    except Exception as exc:
        record_failure("intrinsic_goals.use_answers", exc)

    pool = _filter_pool(candidates, _active_goal_titles(), time.time())
    return _worth_researching(pool, context)


def _pick_primary_from_pool(context: Dict[str, Any], pool: List[Dict]) -> Optional[Dict]:
    """The coverage-floor / mastery-weighted SINGLE pick (unchanged behaviour), run
    over the birth-mix-quota'd pool. Returns None when the quotas empty the pool."""
    if not pool:
        return None
    # Which research topic was settled by its worth: only the best one competes here.
    research = [g for g in pool if str(g.get("kind", "")) == "research"]
    pool = [g for g in pool if g not in research[1:]]
    # B4.2 — cap any single aspiration's share of the candidate pool at ~50% so
    # generation itself isn't a monoculture (before the birth-rate quota narrows it).
    pool = _cap_candidate_aspiration_share(pool)
    # F5 — attempt-rate quota: an aspiration generating far more candidates than
    # ever get ATTEMPTED is trimmed to one until the backlog drains.
    pool = _attempt_rate_quota(pool)
    # AR5 — birth-rate quota: narrow the pool when the recent birth mix violates
    # the make/connect floor or the intake cap (see _quota_filter above).
    pool = _quota_filter(pool)
    if not pool:
        return None
    chosen: Optional[Dict] = None
    # P3 — bias the pick toward starved aspirations so a 0%-progress direction
    # ("Make things") actually gets recruited instead of losing every uniform draw
    # to the abundant intake candidates.
    try:
        pressure = objective_pressure(context)
        if pressure:
            # T2.3 Change 2 — generation COVERAGE FLOOR (round-robin, on top of the
            # weighting). When an aspiration is genuinely starved (pressure above the
            # floor) AND the pool has a candidate that serves it, pick that candidate
            # DETERMINISTICALLY rather than leaving its recruitment to a probabilistic
            # draw it kept losing. Pressure decays as the direction gets contributions,
            # so the floor rotates across aspirations — every aspiration with an
            # available candidate gets a minimum share of generation over the window.
            starved = max(pressure, key=pressure.get)
            if float(pressure.get(starved, 0.0)) >= _COVERAGE_FLOOR_PRESSURE:
                floor_cands = [g for g in pool
                               if _serves_aspiration(str(g.get("driven_by", ""))) == starved]
                if floor_cands:
                    chosen = random.choice(floor_cands)
            if chosen is None:
                # G3: within fairness weighting, a candidate adjacent to
                # demonstrated mastery (answered questions, exemplars) edges out
                # a flat unknown — build near competence. The coverage floor
                # above stays authoritative; mastery never overrides starvation.
                try:
                    from brain.cognition.growth_ladder import mastery_weight as _mw
                except Exception:
                    _mw = None
                scored = [
                    (g, (1.0 + 2.0 * float(pressure.get(_serves_aspiration(str(g.get("driven_by", ""))), 0.0)))
                        * (_mw(str(g.get("title", "")) + " " + str(g.get("description", ""))[:200])
                           if _mw else 1.0))
                    for g in pool
                ]
                picked = _weighted_sample(scored, 1)
                if picked:
                    chosen = picked[0]
    except Exception as exc:  # aspiration weighting optional — record, pick at random
        record_failure("intrinsic_goals._varied_symbolic_goal.pressure", exc)
    if chosen is None:
        chosen = random.choice(pool)
    return chosen


# Daemon-executable kinds the feed proposes alongside the primary pick.
_DAEMON_FEED_KINDS = ("research", "characterize")


def _varied_symbolic_goals(context: Dict[str, Any], long_mem: list,
                           *, max_research: int = 2,
                           research_only: bool = False) -> List[Dict]:
    """Batch generation (Run-12 Slice 1B.1/1B.2). One pass emits the coverage-floor
    PRIMARY pick AND, in addition, up to `max_research` daemon-executable research
    candidates that already exist in the pool — so the daemon/research feed is never
    starved just because the single coverage pick landed on a make/connect
    aspiration (Run 10/11: reuse 0, WAL silent ~12 h). The research extras bypass the
    birth-mix quotas (which only narrow the primary pick) but still respect the
    honesty filters baked into `_build_symbolic_pool`. Returns [] on an empty pool.

    `research_only=True` (the Slice 1B.3 feed heartbeat) skips the primary pick and
    the birth-mix quotas entirely, emitting ONLY the research subset.

    NO-CLAMPS: this OPPOSES the intake-monopoly throttle by feeding research
    directly, rather than adding a new limiter (memory `unopposed_force_principle`)."""
    base_pool = _build_symbolic_pool(context, long_mem)
    if not base_pool:
        return []   # nothing real to pursue right now — originate nothing, not a template

    batch: List[Dict] = []
    seen: set = set()
    if not research_only:
        primary = _pick_primary_from_pool(context, base_pool)
        if primary is not None:
            batch.append(primary)
            seen.add(str(primary.get("title", "")).strip().lower())

    # Additionally emit the research subset so a `kind:"research"` goal is proposed
    # whenever one exists — independent of which aspiration the floor picked.
    for g in base_pool:
        if len(batch) >= 1 + max_research:
            break
        if str(g.get("kind", "")) not in _DAEMON_FEED_KINDS:
            continue
        t = str(g.get("title", "")).strip().lower()
        if not t or t in seen:
            continue
        seen.add(t)
        batch.append(g)

    _record_research_choice(context, batch)
    for g in batch:
        _record_birth(g)   # AR5 — the quota watches actual births
        _note_research_birth(g, context)
    return batch


def _varied_symbolic_goal(context: Dict[str, Any], long_mem: list) -> Optional[Dict]:
    """Back-compat single-goal wrapper over `_varied_symbolic_goals`: the coverage-floor
    primary pick, or None when the pool is empty. Prefer the batch form in callers that
    can propose more than one goal (the daemon feed depends on it)."""
    base_pool = _build_symbolic_pool(context, long_mem)
    if not base_pool:
        return None
    chosen = _pick_primary_from_pool(context, base_pool)
    if chosen is None:
        return None
    _record_birth(chosen)
    _note_research_birth(chosen, context)
    return chosen
