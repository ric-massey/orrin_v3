# brain/goal_io.py
# Brain-side goal I/O against the single v2 GoalsAPI — no adapter object.
#
# Replaces the old GoalsBridge: the cognitive loop now talks to GoalsAPI
# directly for reads/writes, and reacts to goal LIFECYCLE through the API's
# event bus (subscribe) instead of polling list_goals() every cycle.
#
# Layering: memory/emotion reactions live HERE (brain/v1 layer), never inside
# GoalsAPI — the v2 goals package stays free of brain dependencies. GoalsAPI is
# the single source of truth for lifecycle/priority; this module is a thin
# consumer of it + its event stream.
from __future__ import annotations
from brain.cognition.global_workspace import bound_goal
from brain.core.runtime_log import get_logger

import re
import threading
from collections import deque
from typing import Any, Dict, List

from brain.utils.failure_counter import record_failure
_log = get_logger(__name__)

# Goal kinds with registered v2 handlers (executable by GoalsDaemon). Cognitive
# goals have no handler and must not be submitted (they'd fail immediately).
_EXECUTABLE_KINDS = {"coding", "research", "housekeeping", "generic", "code_edit",
                     "characterize"}
_MAX_SYNC_ATTEMPTS = 5

# B11 (Run 13 verdict §4b A): goal kinds the daemon runs end-to-end and that WAIT
# (characterize waits up to 6 h for fresh telemetry). The brain must not commit,
# research, satiety-close or step-fail them — it learns the outcome only from the
# daemon's terminal event. Committing one made the brain research its title, close
# it within minutes, "repair" the still-running daemon copy, re-absorb and
# re-commit it every ~15 min: all 18 Run-13 desyncs and 53–78 % of focus.
_DAEMON_ONLY_KINDS = {"characterize"}


def is_daemon_only(goal: Dict[str, Any]) -> bool:
    return str(goal.get("kind") or "").lower() in _DAEMON_ONLY_KINDS

# Event-driven failed-goal queue: filled by the API event-bus subscriber (which
# may run on the daemon thread) and drained by the cognitive-loop thread, so all
# context handling stays single-threaded.
_failed_q: "deque[Dict[str, Any]]" = deque(maxlen=200)
_q_lock = threading.Lock()
_installed = False
_unsub = None
_api_ref = None   # set by install_event_handler; lets v1 close paths mirror into v2

_V1_TERMINAL = {"completed", "failed", "abandoned", "cancelled"}

# ── Source-of-truth contract (GOALS_MASTER_PLAN Part II / Option D, D1) ──────────
# The v1 *cognitive* goal is authoritative for these fields — the rich layering
# (tier / origin / aspiration) that v2's FLAT Goal model (id/title/kind/spec/
# priority/status) cannot represent. v2 owns lifecycle (status/priority/execution).
#
# The seam used to DROP them on the round-trip: _goal_to_v1 defaulted `tier = kind`,
# so a recruited survival goal (kind="generic") came back tier="generic" — silently
# losing the survival layer Part I depends on. Fix per Option D: the projection
# stashes these in the v2 *spec* (a lossless free-form carrier) and the read
# restores them, so the v2 record is a regenerable PROJECTION of the cognitive goal,
# never a competing original that clobbers it.
_V1_AUTHORITATIVE_FIELDS = (
    "tier", "driven_by", "source", "recruit_aid",
    "zone", "orientation", "serves",
)


def summarize_goal(goal: Dict[str, Any], *, active: bool = False) -> Dict[str, Any]:
    """Canonical goal representation for REST and websocket telemetry."""
    spec = goal.get("spec") if isinstance(goal.get("spec"), dict) else {}
    plan = [s for s in (goal.get("plan") or spec.get("plan") or []) if isinstance(s, dict)]
    milestones = []
    for milestone in (goal.get("milestones") or spec.get("milestones") or []):
        if not isinstance(milestone, dict):
            continue
        row = dict(milestone)
        row.setdefault("text", str(row.get("milestone") or row.get("criterion") or ""))
        milestones.append(row)
    done = sum(1 for s in plan if str(s.get("status") or "").lower() == "completed")
    current = next(
        (str(s.get("step") or s.get("name") or "") for s in plan
         if str(s.get("status") or "pending").lower() not in {"completed", "done"}),
        None,
    )
    return {
        "id": goal.get("id"),
        "title": str(goal.get("title") or goal.get("name") or "(untitled)")[:160],
        "status": str(goal.get("status") or "unknown"),
        "tier": str(goal.get("tier") or goal.get("kind") or ""),
        "kind": goal.get("kind"),
        "priority": goal.get("priority"),
        "tags": [str(t) for t in (goal.get("tags") or [])][:12],
        "steps_done": done,
        "steps_total": len(plan),
        "current_step": current[:160] if current else None,
        "active": bool(active),
        "serves": str(goal.get("serves") or spec.get("serves") or "")[:160],
        "aspiration": bool(goal.get("_aspiration") or goal.get("kind") == "aspiration"),
        "description": goal.get("description") or spec.get("description"),
        "driven_by": goal.get("driven_by") or spec.get("driven_by") or spec.get("driven"),
        "definition_of_done": goal.get("definition_of_done") or spec.get("definition_of_done") or [],
        "grounded_parts": goal.get("grounded_parts") or spec.get("grounded_parts") or [],
        "milestones": milestones,
        "plan": plan,
        "history": goal.get("history") or [],
        "tracked_work": bool(goal.get("tracked_work") or spec.get("tracked_work")),
        "tracked_work_path": goal.get("tracked_work_path") or spec.get("tracked_work_path"),
        "completed_timestamp": goal.get("completed_timestamp"),
        "created_at": goal.get("created_at") or goal.get("created_timestamp"),
        "last_updated": goal.get("last_updated"),
    }


def summarize_goal_tree(
    goals: Any,
    *,
    committed_id: Any = None,
    committed: Dict[str, Any] | None = None,
    limit: int = 40,
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()

    def add(goal: Dict[str, Any], forced_active: bool = False) -> None:
        if not (goal.get("title") or goal.get("name")):
            return
        gid = str(goal.get("id") or goal.get("title") or goal.get("name"))
        if gid in seen:
            return
        seen.add(gid)
        status = str(goal.get("status") or "").lower()
        active = forced_active or (committed_id is not None and str(goal.get("id")) == str(committed_id))
        if committed_id is None:
            active = status in {"active", "committed", "in_progress", "running"}
        out.append(summarize_goal(goal, active=active))

    if isinstance(committed, dict):
        add(committed, True)

    def walk(value: Any) -> None:
        if len(out) >= limit:
            return
        if isinstance(value, dict):
            if (value.get("title") or value.get("name")) and value.get("status"):
                add(value)
            for child in value.get("subgoals") or []:
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(goals)
    return out[:limit]


def _goal_to_v1(g) -> Dict[str, Any]:
    """Shape a v2 Goal object into the v1-compatible dict cognition functions read."""
    spec = dict(g.spec or {})
    out = {
        "id": g.id,
        "title": g.title,
        "name": g.title,            # v1 compat: functions read "name"
        "kind": g.kind,
        # tier is v1-AUTHORITATIVE (Option D): restore it from the projection's spec;
        # fall back to kind only for legacy goals projected before the contract.
        "tier": spec.get("tier") or g.kind,
        "priority": g.priority.name if hasattr(g.priority, "name") else str(g.priority),
        "tags": list(g.tags or []),
        "spec": spec,
        "next_action": (g.spec or {}).get("next_action"),
        "deadline": g.deadline.isoformat() if g.deadline else None,
        "status": "in_progress",
    }
    for key in (
        "definition_of_done", "grounded_parts", "plan", "milestones",
        "requires_artifact", "tracked_work", "tracked_work_path",
        "comprehension_source", "comprehended_at",
    ):
        if key in spec:
            out[key] = spec[key]
    # Restore the rest of the v1-authoritative cognitive fields from the projection
    # spec (tier already handled above) so a v2 round-trip never strips driven_by /
    # source / recruit_aid / zone / orientation / serves.
    for key in _V1_AUTHORITATIVE_FIELDS:
        if key != "tier" and key in spec and key not in out:
            out[key] = spec[key]
    return out


def _load_v1_tree() -> List[Dict[str, Any]]:
    try:
        from brain.cognition.planning.goals import load_goals
        return load_goals()
    except Exception as _e:
        record_failure("goal_io._load_v1_tree", _e)
        return []


def _find_v1_node(tree: List[Dict[str, Any]], gid: str, name: str,
                  *, idless_title_only: bool = False):
    """Find a goal node in the v1 tree by id (preferred) or name/title, recursing
    into subgoals. Two passes so a name collision can't shadow the id match.

    Slice 1C.6: `idless_title_only` restricts the title fallback to id-LESS nodes.
    A titled node that already carries a DIFFERENT real id is a distinct goal that
    merely shares a title — merging the two is the store-desync (Run 11: 1 residual
    orphan-RUNNING repair). With this flag the caller absorbs the v2 goal as its own
    fresh v1 node instead of clobbering another goal's identity."""
    def walk(nodes, pred):
        for n in nodes or []:
            if isinstance(n, dict):
                if pred(n):
                    return n
                hit = walk(n.get("subgoals"), pred)
                if hit is not None:
                    return hit
        return None

    node = walk(tree, lambda n: n.get("id") == gid) if gid else None
    if node is None and name:
        if idless_title_only:
            node = walk(tree, lambda n: (not n.get("id"))
                        and (n.get("name") == name or n.get("title") == name))
        else:
            node = walk(tree, lambda n: n.get("name") == name or n.get("title") == name)
    return node


def close_goal_v2(goal_id: str, status: str = "DONE", reason: str = "") -> bool:
    """Best-effort mirror of a brain-side goal close into the v2 store, so the
    next committed_goals_v1() pull doesn't resurrect the goal as in_progress."""
    api = _api_ref
    if api is None or not goal_id:
        return False
    try:
        from goals.model import Status
        g = api.get_goal(goal_id)
        if g is None:
            return False
        if g.is_terminal:
            return True
        api.update_goal(goal_id, status=Status(status))
        _log.info("[goal_io] mirrored v1 close into v2: %s -> %s%s",
                  goal_id, status, f" ({reason})" if reason else "")
        return True
    except Exception as _e:
        record_failure("goal_io.close_goal_v2", _e)
        return False


# Statuses a v1 goal can be committed/pursued from (vs. _V1_TERMINAL).
_COMMITTABLE_STATUSES = {"proposed", "pending", "in_progress", "active", "running"}
# Directional layers that are never committed (they're aspirations, not tasks).
_NONCOMMITTABLE_TIERS = {"aspiration", "long_term"}
_BUCKET_NAME = "Immediate Actions"   # the micro-goal container, not a goal itself


def _tier_weight(tier: Any) -> int:
    """Reuse the executive's tier ordering so v1 selection honours the same floor
    (survival > core/existential > … ) Part I established. Fail-safe to 1."""
    try:
        from brain.cognition.planning.executive import _TIER_TURNS
        return int(_TIER_TURNS.get(str(tier or "").lower(), 1))
    except Exception:  # intentional: tier ordering is best-effort, fail-safe to 1
        return 1


def _priority_rank(p: Any) -> int:
    if isinstance(p, (int, float)):
        return int(p)
    return {"LOW": 1, "NORMAL": 3, "HIGH": 4, "CRITICAL": 5}.get(str(p or "").upper(), 3)


def _committable_from_v1_tree(limit: int) -> List[Dict[str, Any]]:
    """The committed goals, chosen from the v1 cognitive tree, ordered by the
    commitment score (tier/priority + learned value − staleness − avoidance;
    commitment_value.commit_score). Skips the Immediate-Actions container and
    non-directional long_term / aspiration / terminal goals. Returns shallow
    copies so the loop's per-cycle edits don't corrupt the tree."""
    tree = _load_v1_tree()
    found: List[Dict[str, Any]] = []
    # F-LN6: the committable cut is the FIRST gate on the handoff chain — a
    # research goal skipped here never reaches sync/daemon. Log the decision
    # (change-dedup'd) for every research-capable node so the starvation cause
    # is named from evidence, not guessed.
    from brain.utils.handoff_log import log_handoff

    def _note(n: Dict[str, Any], decision: str, reason: str) -> None:
        if str(n.get("kind") or "").lower() == "research":
            log_handoff("committable_from_v1_tree",
                        str(n.get("title") or n.get("name") or "?"),
                        "research", decision, reason)

    def walk(nodes: Any) -> None:
        for n in nodes or []:
            if not isinstance(n, dict):
                continue
            name = n.get("name") or n.get("title")
            status = str(n.get("status") or "").lower()
            tier = str(n.get("tier") or n.get("kind") or "").lower()
            # P4 — a `long_term` goal is normally non-committable (a signpost), but a
            # DIRECTIONAL one (marked directional / never_complete) IS committable: it
            # becomes the active driver that spawns and sequences the next concrete
            # sub-task. It still never files DONE (mark_goal_completed guards that), so
            # it's committable-but-non-terminal.
            # F2 (RUN8_FIX_PLAN_2026-07-14): the enduring aspirations (`_aspiration`)
            # are also committable directions. Only one ever carried directional/
            # never_complete (promote_one_directional caps at one), so admitting only
            # those left order_committable's directional pool single-member and F1's
            # release had nowhere to hand the slot. `_aspiration` marks exactly the
            # four enduring directions; the directional cap in order_committable still
            # lets only the highest-scored one drive at a time (the rest stay signposts).
            committable_tier = (tier not in _NONCOMMITTABLE_TIERS) or (
                tier == "long_term"
                and bool(n.get("directional") or n.get("never_complete")
                         or n.get("_aspiration")))
            if is_daemon_only(n):
                pass
            elif (n.get("name") != _BUCKET_NAME and name
                    and status in _COMMITTABLE_STATUSES
                    and status not in _V1_TERMINAL
                    and committable_tier):
                found.append(n)
            elif name and n.get("name") != _BUCKET_NAME:
                if status not in _COMMITTABLE_STATUSES or status in _V1_TERMINAL:
                    _note(n, "skipped", f"status {status!r} not committable")
                elif not committable_tier:
                    _note(n, "skipped", f"tier {tier!r} non-committable")
            walk(n.get("subgoals"))

    walk(tree)
    # Fix 2 (RUN6_FIX_PLAN §3): ordering + the P4 directional cap now live in
    # commitment_value.order_committable — sorted on a commitment SCORE (tier/
    # priority + learned value − staleness − avoidance), not the raw
    # tier+priority stable-sort that let one directional goal hold the driver
    # slot 99.9 % of Run 5 with no path to let go.
    from brain.cognition.planning.commitment_value import order_committable
    ordered = order_committable(found, tier_weight_fn=_tier_weight,
                                priority_rank_fn=_priority_rank, limit=limit)
    # F-LN6: the ordering cut — a research goal can be committable yet always
    # ranked out of the limit; that too must be visible in the decision log.
    def _key(g: Dict[str, Any]) -> str:
        return str(g.get("id") or g.get("title") or g.get("name") or "")

    chosen = {_key(g) for g in ordered}
    for g in found:
        _note(g, "committed" if _key(g) in chosen else "ordered_out",
              f"limit {limit}, pool {len(found)}")
    return ordered


def _reconcile_open_v2_into_v1(api) -> None:
    """Keep the v1 tree in sync with v2's open work-orders so v1 can be the single
    committed-goal source (Option D). For each open v2 goal:
      • no v1 node yet  → absorb it into the tree (v2 id stamped, tier/origin restored
        from spec) so a goal that currently lives only in v2 isn't stranded;
      • v1 node already terminal → mirror the close into v2 (DONE) so the daemon stops
        running a goal the cognitive layer has finished (anti-resurrection guard).
    Idempotent: an existing, non-terminal node is left untouched (the v1 node is the
    authority; its pursuit/cognitive state must win)."""
    try:
        from goals.model import Status
        from brain.cognition.planning.goals import add_goal, save_goals
        open_goals = api.list_goals(statuses=[Status.NEW, Status.RUNNING], limit=200)
        tree = _load_v1_tree()
        to_add: List[Dict[str, Any]] = []
        to_close: List[tuple] = []
        dirty = False
        for g in open_goals:
            d = _goal_to_v1(g)   # carries tier/origin restored from spec (D2 read)
            vid = d.get("id")
            # Slice 1C.6: id-first, and the title fallback only adopts id-LESS
            # orphans — never merges a v2 goal onto a v1 node with a different real
            # id (that fork-merge was the residual store-desync). A genuine
            # title collision → absorb the v2 goal as its own node below.
            node = _find_v1_node(tree, vid, d.get("name"), idless_title_only=True)
            if node is None:
                d.setdefault("status", "in_progress")
                to_add.append(d)
            elif str(node.get("status", "")).lower() in _V1_TERMINAL:
                # B11: a daemon-only goal's lifecycle is the daemon's; a v1 close
                # (sweep/prune) must not cancel the work it is still waiting on.
                if not is_daemon_only(d):
                    to_close.append((vid, node.get("status")))
            elif vid and not node.get("id"):
                # An id-less title-matched node: adopt the canonical v2 id so
                # completion/failure events reconcile by id, not title. (A node with
                # a different real id was excluded above, so this can only id-stamp
                # a genuine orphan — never clobber a distinct goal's identity.)
                node["id"] = vid
                dirty = True
        # Persist id-stamps BEFORE any add_goal (which reloads+saves the tree and
        # would otherwise clobber the in-memory stamps).
        if dirty:
            save_goals(tree)
        for d in to_add:
            add_goal(d)
        for vid, status in to_close:
            close_goal_v2(vid, status="DONE", reason=f"v1:{status}")
    except Exception as _e:
        record_failure("goal_io._reconcile_open_v2_into_v1", _e)


def committed_goals_v1(api, context: Dict[str, Any] | None = None,
                       limit: int = 3) -> List[Dict[str, Any]]:
    """The committed goals — chosen from the v1 cognitive tree, which is the single
    source of truth for WHICH goals are committed (Option D, Part II). v2 remains the
    execution projection: it still runs executable work-orders and reports events
    back, but it no longer decides what's committed. Reconciles v2's open goals into
    v1 first (absorb new / close finished), then selects tier-then-priority from v1."""
    if api is not None:
        _reconcile_open_v2_into_v1(api)
    return _committable_from_v1_tree(limit)


def _credit_spec_artifact_refs(spec: Dict[str, Any], citing_goal_id: str) -> None:
    """A2.2 (RUN4_FIX_PLAN): a new goal whose spec references a prior goal's
    artifact is *building on produced work* — credit tier-3 re-use at bind time.
    Scans the spec's string values for paths under the artifacts tree."""
    try:
        import json as _json
        import re as _re
        from brain.agency.effect_ledger import mark_reused_path
        blob = _json.dumps(spec, default=str)
        for m in set(_re.findall(r"[\w./~-]*goals/artifacts/[\w./-]+", blob)):
            mark_reused_path(m, citing_goal_id=citing_goal_id)
    except Exception as _e:
        record_failure("goal_io._credit_spec_artifact_refs", _e)


_TERMINAL_V2 = {"DONE", "FAILED", "CANCELLED"}
_ROUND_RE = re.compile(r"\s+—\s+round\s+\d+$")

# Fresh search angles per follow-on round: the same queries re-fetch the same
# pages, which the prior-claims novelty check (epistemic_closeout) scores as
# nothing new. Each round looks somewhere the last one didn't.
_FOLLOWON_ANGLES = (
    ("open problems", "criticism and debate"),
    ("history and development", "applications and examples"),
    ("recent research", "common misconceptions"),
)
# B5 (Run 13): the angles used to cycle (`% len`), so round 21 of "The Daily Stoic"
# re-fetched round 2's pages (34 "no URLs" failures, max round 16-21). A topic gets
# its base round plus one round per angle; after that a research proposal is dropped and
# the curiosity moves to the neighbouring topics its claims named
# (intrinsic_generators._neighbour_topic_goals).
MAX_ROUND = 1 + len(_FOLLOWON_ANGLES)


def open_daemon_goal_count(kind: str) -> "int | None":
    """Open (NEW/RUNNING) daemon goals of `kind`; None when no store is installed."""
    if _api_ref is None:
        return None
    from goals.model import Status
    return sum(1 for g in _api_ref.list_goals(statuses=[Status.NEW, Status.RUNNING], limit=200)
               if getattr(g, "kind", "") == kind)


_finished_rounds_cache: Dict[str, Any] = {"ts": 0.0, "counts": {}}


def rounds_exhausted(title: str) -> bool:
    """True when `title`'s topic has finished MAX_ROUND rounds in the daemon store
    (B5), so generators stop proposing it. Store read cached for 60 s; False when
    the store is unavailable."""
    import time as _time
    now = _time.time()
    if now - float(_finished_rounds_cache["ts"]) > 60.0:
        counts: Dict[str, int] = {}
        try:
            if _api_ref is not None:
                for g in _api_ref.list_goals(limit=500):
                    if _is_terminal_v2(g):
                        k = _round_base(g.title).lower()
                        counts[k] = counts.get(k, 0) + 1
        except Exception as _e:
            record_failure("goal_io.rounds_exhausted", _e)
        _finished_rounds_cache.update(ts=now, counts=counts)
    return int(_finished_rounds_cache["counts"].get(_round_base(title).lower(), 0)) >= MAX_ROUND


def _is_terminal_v2(g: Any) -> bool:
    st = getattr(g, "status", "")
    return str(getattr(st, "value", st)).upper() in _TERMINAL_V2


def _round_base(title: str) -> str:
    return _ROUND_RE.sub("", str(title or "")).strip()


def _make_followon(gd: Dict[str, Any], src: Dict[str, Any], title: str,
                   prior_ids: List[str]) -> str:
    """Turn a proposal whose title already finished into round k+1: a distinct title
    (no twin-title seam with the finished goal), lineage to the prior round, and for
    research a fresh set of query angles. Mutates gd/src; returns the new title."""
    base = _round_base(title)
    k = len(prior_ids) + 1
    new_title = f"{base} — round {k}"
    gd["title"] = src["title"] = new_title
    spec = dict(gd.get("spec") or {})
    spec["followon_of"] = prior_ids[-1]
    if str(gd.get("kind")) == "research":
        topic = re.sub(r"(?i)^(understand|open question:|answer:)\s+|\s+more deeply$", "", base).strip()
        from brain.utils.subject_terms import asked_subject
        topic = asked_subject(topic) or topic
        a, b = _FOLLOWON_ANGLES[min(k - 2, len(_FOLLOWON_ANGLES) - 1)]
        spec["queries"] = [f"{topic} {a}", f"{topic} {b}"]
        spec["build_on_prior"] = True
    gd["spec"] = spec
    gd.pop("id", None)
    src.pop("id", None)
    return new_title


# Proposals from code paths that hold no `context` (close-out follow-ups fire from
# the event bus, closure sweeps and maintenance). Drained into
# context["proposed_goals"] at the next sync, so they take the one handoff path.
_pending_proposals: "deque[Dict[str, Any]]" = deque(maxlen=50)


def queue_proposal(goal: Dict[str, Any]) -> None:
    with _q_lock:
        _pending_proposals.append(goal)


def _drain_pending_proposals(context: Dict[str, Any]) -> None:
    with _q_lock:
        pending = list(_pending_proposals)
        _pending_proposals.clear()
    if pending:
        context.setdefault("proposed_goals", []).extend(pending)


def sync_proposed_goals(api, context: Dict[str, Any]) -> None:
    """Create executable goals from context['proposed_goals'] via GoalsAPI.create_goal."""
    _drain_pending_proposals(context)
    proposed: List[Dict[str, Any]] = context.get("proposed_goals") or []
    if not proposed:
        return

    # F-LN6: every decision on the brain→daemon handoff is written down —
    # Run 10's daemon lane starved with no record of WHY goals didn't queue.
    from brain.utils.handoff_log import log_handoff

    # Drop entries that exceeded max retry attempts (prevents unbounded growth).
    fresh: List[Dict[str, Any]] = []
    for g in proposed:
        if int(g.get("_sync_attempts") or 0) >= _MAX_SYNC_ATTEMPTS:
            record_failure("goal_io.goal_dropped",
                           ValueError(f"goal {str(g.get('title','?'))[:50]!r} dropped after max sync attempts"))
            log_handoff("sync_proposed_goals", str(g.get("title") or "?"),
                        str(g.get("kind") or ""), "dropped",
                        f"max sync attempts ({_MAX_SYNC_ATTEMPTS})")
        else:
            fresh.append(g)
    if not fresh:
        context["proposed_goals"] = []
        return

    try:
        # title → id so a dedup-skip can still hand the proposal the canonical id of
        # the v2 goal it matches (otherwise the source node would stay id-less and
        # later events would only ever title-match it).
        _all_v2 = list(api.list_goals(limit=500))
        # Run 12 Feed (DEMO_RUN_2026-08-19 §4.1): a TERMINAL v2 goal is never adopted
        # by a new proposal. Adopting a DONE goal made the proposal a no-op, and once
        # the topic pool had cycled through, every proposal landed on one — the daemon
        # sat silent from 04:23Z to death. Only live goals are adoptable; a proposal
        # that matches a finished title becomes a round-k follow-on (below).
        existing = {g.title: g.id for g in _all_v2 if not _is_terminal_v2(g)}
        finished: Dict[str, List[str]] = {}
        for g in _all_v2:
            if _is_terminal_v2(g):
                finished.setdefault(_round_base(g.title), []).append(g.id)
    except Exception as _e:
        # API down — keep proposals for retry rather than risk duplicate submission.
        _log.warning("[goal_io] list_goals failed (%s); deferring sync pass", _e)
        for g in fresh:
            log_handoff("sync_proposed_goals", str(g.get("title") or "?"),
                        str(g.get("kind") or ""), "deferred", f"v2 API down: {_e}")
        context["proposed_goals"] = fresh
        return

    remaining: List[Dict[str, Any]] = []
    for gd in fresh:
        # `hydrate_goal_model` below REBINDS `gd` to a fresh dict; keep the original
        # proposal reference so the canonical id is stamped back onto the node that
        # actually lives in context["proposed_goals"], not the discarded copy.
        src = gd
        kind = gd.get("kind", "cognitive")
        title = gd.get("title", "Unnamed goal")
        if not (gd.get("milestones") or []):
            record_failure("goal_io.no_milestones", ValueError(f"goal {title[:60]!r} has no milestones"))
        try:
            if kind in _EXECUTABLE_KINDS:
                if (kind == "research" and title not in existing
                        and _round_base(title) in finished
                        and len(finished[_round_base(title)]) >= MAX_ROUND):
                    log_handoff("sync_proposed_goals", title, kind, "rounds_exhausted",
                                f"{len(finished[_round_base(title)])} rounds finished "
                                f"(max {MAX_ROUND})")
                    continue
                if title not in existing and _round_base(title) in finished:
                    title = _make_followon(gd, src, title, finished[_round_base(title)])
                    log_handoff("sync_proposed_goals", title, kind, "followon",
                                f"prior round(s) finished: {','.join(finished[_round_base(title)][-3:])}")
                if title in existing:
                    # Already in v2 — adopt its id onto the source node so this
                    # proposal joins the one canonical thread instead of forking.
                    gd["id"] = existing[title]
                    log_handoff("sync_proposed_goals", title, kind,
                                "adopted_existing", f"v2 already holds {existing[title]}")
                    continue
                try:
                    from brain.cognition.planning.goal_comprehension import hydrate_goal_model
                    gd = hydrate_goal_model(gd, context)
                except Exception as exc:
                    record_failure("goal_io.sync_proposed_goals.hydrate", exc)
                spec = dict(gd.get("spec") or {})
                for key in (
                    "definition_of_done", "grounded_parts", "plan", "milestones",
                    "requires_artifact", "tracked_work", "comprehension_source",
                    "comprehended_at",
                    # Slice 1C: the epistemic question must survive the v2 round-trip,
                    # or a daemon-completed understanding goal has no gap to score its
                    # claims.json against (Run 11: dropped, close-out derived a weak
                    # title question). `prediction` carries the checkable claim too.
                    "question", "prediction",
                ):
                    if key in gd:
                        spec.setdefault(key, gd[key])
                # Project the v1-authoritative cognitive fields into the spec so they
                # survive the v2 round-trip (Option D — the v2 record is a projection
                # of the cognitive goal, not a flatter copy that loses tier/origin).
                for key in _V1_AUTHORITATIVE_FIELDS:
                    if gd.get(key) is not None:
                        spec.setdefault(key, gd[key])
                # Canonical-ID contract: pass the source node's id (the cognitive
                # layer minted it at commit) so v2 ADOPTS it rather than minting a
                # rival id; capture the return and write the id back onto the source
                # node so v1↔v2 share one identity. R10-2: an id-less proposal whose
                # title already lives in the v1 TREE adopts that node's id rather than
                # letting v2 mint a rival (the Run-9 twin: daemon uuid vs brain md5).
                if not gd.get("id"):
                    try:
                        tree = _load_v1_tree()
                        node = _find_v1_node(tree, "", title)
                        if node is not None and node.get("id") and (
                                str(node.get("status", "")).lower() not in _V1_TERMINAL):
                            gd["id"] = node["id"]
                            src["id"] = node["id"]
                    except Exception as _e:
                        record_failure("goal_io.sync_proposed_goals.adopt_v1_id", _e)
                created = api.create_goal(title=title, kind=kind, spec=spec,
                                          priority=gd.get("priority", "NORMAL"),
                                          tags=gd.get("tags") or [], id=gd.get("id"))
                if created is not None and getattr(created, "id", None):
                    src["id"] = created.id   # stamp the live proposal node
                    gd["id"] = created.id
                    # B14: credited once the citing goal has its id (Run 13:
                    # 114 of 833 reuse rows named a citer).
                    _credit_spec_artifact_refs(spec, str(created.id))
                    existing[title] = created.id
                    log_handoff("sync_proposed_goals", title, kind,
                                "queued", f"v2 created {created.id}")
                    # F-LN7: funnel stage 3 — a making goal reached the explicit
                    # produce handoff (queued to the producing lane).
                    if gd.get("requires_artifact") or spec.get("requires_artifact"):
                        try:
                            from brain.cognition.production_funnel import record_once as _pf_once
                            _pf_once("handoff", str(created.id))
                        except Exception:  # intentional: funnel is best-effort
                            pass
                else:
                    log_handoff("sync_proposed_goals", title, kind,
                                "create_returned_none", "api.create_goal gave no id")
            else:
                # cognitive/internal goals have no v2 handler — left for v1 memory
                # paths. Logged so a research-CAPABLE goal mis-kinded as cognitive
                # is visible instead of silently never reaching the daemon.
                log_handoff("sync_proposed_goals", title, kind,
                            "not_executable", f"kind {kind!r} has no v2 handler")
        except Exception as _sync_exc:
            gd["_sync_attempts"] = int(gd.get("_sync_attempts") or 0) + 1
            log_handoff("sync_proposed_goals", title, kind, "sync_error_retry",
                        f"attempt {gd['_sync_attempts']}/{_MAX_SYNC_ATTEMPTS}: {_sync_exc}")
            if gd["_sync_attempts"] < _MAX_SYNC_ATTEMPTS:
                remaining.append(gd)
    context["proposed_goals"] = remaining


def record_goal_progress(context: Dict[str, Any]) -> None:
    """Every 5 cycles, append a goal-progress line to goal_progress_log.jsonl.
    F17 (2026-07-08): goal_progress is telemetry, not episodic memory — as LM
    entries these were 1,431/2,001 rows at the 07-05 death, composting learning."""
    goal = bound_goal(context)
    if not isinstance(goal, dict) or not goal.get("title"):
        return
    cc = context.get("cycle_count") or {}
    cycle = int(cc.get("count", 0) if isinstance(cc, dict) else cc or 0)
    if cycle % 5 != 0:
        return
    recent_picks = (context.get("recent_picks") or [])[-5:]
    last_thought = ""
    for entry in reversed((context.get("working_memory") or [])[-3:]):
        text = entry if isinstance(entry, str) else (entry.get("content", "") if isinstance(entry, dict) else "")
        if str(text or "").strip():
            last_thought = str(text).strip()[:120]
            break
    try:
        from brain.paths import LOGS_DIR
        from brain.utils.json_utils import append_jsonl
        from brain.utils.timeutils import now_iso_z
        append_jsonl(LOGS_DIR / "goal_progress_log.jsonl", {
            "ts": now_iso_z(), "cycle": cycle,
            "goal_id": str(goal.get("id") or ""),
            "goal": str(goal.get("title") or "")[:160],
            "recent_picks": recent_picks, "last_thought": last_thought,
        })
    except Exception as _e:
        record_failure("goal_io.record_goal_progress", _e)


# ---------- event-bus driven terminal-goal reaction ----------
_V2_EVENT_TERMINAL = {"done", "failed", "cancelled"}


_DAEMON_STAMPED: "deque[str]" = deque(maxlen=1000)


def _stamp_daemon_completion(event: Dict[str, Any]) -> None:
    """Slice 1C.1/1C.3 (keystone pinch 5a): epistemic close-out for goals that
    complete on the DAEMON lane. `stamp_closeout` has zero call sites in goals/;
    the runner is in goals/ and must not import brain cognition, so we stamp HERE,
    on the brain side, off the daemon-forwarded GoalFinished event.

    For a DONE understanding goal: score its claims.json (Slice 1C.2), stamp
    question + answered, archive it into comp_goals.json, and — when the question is
    NOT answered — spawn a follow-up carrying it (never annotate-and-close; the
    Slice 1C.3 leak was daemon completions bypassing rung-1 entirely)."""
    gid = str(event.get("goal_id") or "")
    if not gid or gid in _DAEMON_STAMPED or _api_ref is None:
        return
    try:
        g = _api_ref.get_goal(gid)
        if g is None:
            return
        spec = dict(getattr(g, "spec", None) or {})
        goal = {
            "id": g.id,
            "title": g.title,
            "name": g.title,
            "kind": getattr(g, "kind", "") or event.get("goal_kind") or "",
            "driven_by": spec.get("driven_by") or "",
            "question": spec.get("question") or "",
            "spec": spec,
        }
        from brain.cognition.epistemic_closeout import (
            _is_understanding_goal, stamp_closeout, spawn_followup_goal,
        )
        if not _is_understanding_goal(goal):
            return
        _DAEMON_STAMPED.append(gid)
        answered = stamp_closeout(goal)
        if answered is None:
            return
        # Archive the stamped record so comp_goals.json carries question + answered
        # for daemon-completed understanding goals (the 1C.1 observable).
        try:
            from brain.paths import COMPLETED_GOALS_FILE
            from brain.utils.json_utils import load_json, save_json
            arch = load_json(COMPLETED_GOALS_FILE, default_type=list)
            if not isinstance(arch, list):
                arch = []
            from brain.utils.timeutils import now_iso_z
            rec = dict(goal)
            rec["status"] = "completed"
            # Readers date a completion by this (diary, evaluator, autobiography);
            # Run 14 archived 84 of these without it.
            rec["completed_timestamp"] = rec["last_updated"] = now_iso_z()
            arch.append(rec)
            save_json(COMPLETED_GOALS_FILE, arch[-500:])
        except Exception as _ae:
            record_failure("goal_io._stamp_daemon_completion.archive", _ae)
        # 1C.3: an unanswered question survives as a follow-up rather than being
        # silently annotated-and-closed on the daemon lane.
        if answered is False:
            spawn_followup_goal(goal)
    except Exception as _e:
        record_failure("goal_io._stamp_daemon_completion", _e)


def _on_event(event: Dict[str, Any]) -> None:
    """GoalsAPI event-bus / daemon-sink subscriber: react to TERMINAL goal
    transitions (Run 4 fix A1). Previously only `failed` was handled, so a v2
    DONE never touched the v1 mirror — the mirror stayed `in_progress` until
    the 200-cycle reconciler logged a "resurrection repaired" (12 repairs ≈ 12
    completions in the 2026-07-03 run). Now every terminal status closes the
    v1 mirror at the event itself; the reconciler stays purely an instrument.

    Idempotence is free: a v1-initiated close already removed/terminated the
    v1 node before close_goal_v2 fired this event, so close_v1_mirror no-ops."""
    try:
        if event.get("step_id"):
            return   # step lifecycle event (daemon sink forwards those too)
        status = str(event.get("status", "")).lower()
        if status not in _V2_EVENT_TERMINAL:
            return
        _queue_outcome_appraisal(event, status)
        if status == "failed":
            with _q_lock:
                _failed_q.append({
                    "id": event.get("goal_id"),
                    "title": event.get("title"),
                    "name": event.get("title"),
                    "kind": event.get("goal_kind"),
                })
        elif status == "done":
            # Slice 1C.1: a DONE understanding goal gets its epistemic close-out here,
            # on the brain side of the daemon completion — the keystone the runner (in
            # goals/) can't stamp itself. (cancelled is terminal but not a completion.)
            _stamp_daemon_completion(event)
        try:
            from brain.cognition.planning.goal_reconcile import close_v1_mirror
            close_v1_mirror(str(event.get("goal_id") or ""),
                            str(event.get("title") or ""),
                            status.upper())
        except Exception as _e:
            record_failure("goal_io._on_event.close_mirror", _e)
    except Exception as _e:
        record_failure("goal_io._on_event", _e)


def _queue_outcome_appraisal(event: Dict[str, Any], status: str) -> None:
    """B2 (F1): a daemon goal outcome is a structured appraisal event. Agency on
    failure comes from the goal's last_error ("no URLs to fetch" is the world,
    not his act), not from the pronouns in a failure notice."""
    if status not in ("done", "failed"):
        return
    try:
        from brain.utils.appraisal_events import failure_agency, queue_appraisal_event
        title = str(event.get("title") or "")
        g = event.get("goal")
        last_error = str(getattr(g, "last_error", None)
                         or (event.get("extra") or {}).get("reason") or "")
        queue_appraisal_event({
            "kind": f"goal_{status}",
            "outcome": "help" if status == "done" else "block",
            "agency": "self" if status == "done" else failure_agency(last_error),
            "goal": title,
            "about": title,
            "repeated": bool(_ROUND_RE.search(title)),
        })
    except Exception as _e:
        record_failure("goal_io._queue_outcome_appraisal", _e)


def on_goal_event(event: Dict[str, Any]) -> None:
    """Public entry for goal lifecycle events that do NOT flow through the
    GoalsAPI bus — daemon-side finalization (`goals_daemon._finalize_goals`,
    `runner._maybe_finalize_goal`) emits only to the reaper sink, so main.py's
    sink forwards those events here. Without this bridge a daemon-side DONE
    never reached any brain listener at all."""
    if isinstance(event, dict):
        _on_event(event)


def install_event_handler(api) -> bool:
    """Subscribe to GoalsAPI lifecycle events once. Returns True if installed."""
    global _installed, _unsub, _api_ref
    if api is not None:
        _api_ref = api   # keep a ref so close_goal_v2 works from v1 close paths
    if _installed or api is None:
        return _installed
    try:
        _unsub = api.subscribe(_on_event)
        _installed = True
        _log.info("[goal_io] subscribed to GoalsAPI event bus")
    except Exception as _e:
        _log.warning("[goal_io] subscribe failed: %s", _e)
    return _installed


def drain_failed_goals(api, context: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Process FAILED-goal events queued by the bus (called from the loop thread).
    De-dupes against context['_reacted_failed_goals'] and runs mark_goal_failed.
    Replaces the old per-cycle list_goals(FAILED) poll.
    """
    with _q_lock:
        batch = list(_failed_q)
        _failed_q.clear()
    if not batch:
        return []

    seen_list: list = context.setdefault("_reacted_failed_goals", [])
    if len(seen_list) > 500:
        del seen_list[:-500]
    seen = set(seen_list)

    processed: List[Dict[str, Any]] = []
    for fg in batch:
        gid = fg.get("id")
        if not gid or gid in seen:
            continue
        reason = ""
        try:
            g = api.get_goal(gid) if api else None
            reason = (getattr(g, "last_error", "") or "") if g else ""
        except Exception as _e:
            record_failure("goal_io.drain_failed_goals", _e)
        # Cognitive goals have no v2 handler by design — don't treat as real failures.
        if fg.get("kind") not in _EXECUTABLE_KINDS and reason == "no_handler":
            continue
        seen.add(gid)
        seen_list.append(gid)
        try:
            from brain.cognition.planning.goals import mark_goal_failed
            mark_goal_failed(fg, reason=reason, context=context)
        except Exception as _e:
            _log.warning("mark_goal_failed error: %s", _e)
        processed.append(fg)
    return processed
