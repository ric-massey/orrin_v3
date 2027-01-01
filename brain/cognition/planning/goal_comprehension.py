"""Turn a goal label into a checkable, actionable goal model."""
from __future__ import annotations

import re
from typing import Any, Dict, List

from brain.cognition.planning.note_goals import note_topic
from brain.utils.generate_response import generate_response, get_thinking_model, llm_ok
from brain.utils.json_utils import extract_json
from brain.utils.llm_gate import llm_callable_by
from brain.utils.timeutils import now_iso_z

_LONG_FORM = re.compile(
    r"\b(book|manuscript|paper|essay|article|report|guide|chapter|synthesis)\b",
    re.I,
)
_OUTPUT = re.compile(r"\b(write|build|create|make|compose|publish|implement|produce|draft)\b", re.I)
_MODEL_FIELDS = (
    "definition_of_done",
    "grounded_parts",
    "plan",
    "milestones",
    "requires_artifact",
    "tracked_work",
    "artifact_strategy",
    "comprehension_source",
    "comprehended_at",
)


def _text(goal: Dict[str, Any]) -> str:
    spec_raw = goal.get("spec")
    spec: Dict[str, Any] = spec_raw if isinstance(spec_raw, dict) else {}
    return " ".join(str(v or "") for v in (
        goal.get("title"), goal.get("name"), goal.get("description"), spec.get("description")
    )).strip()


def _criterion(text: str, *, kind: str = "quality", target: Any = True) -> Dict[str, Any]:
    return {"criterion": text[:240], "kind": kind, "target": target, "met": False}


def _plan_step(text: str, *, production: bool = False) -> Dict[str, Any]:
    step: Dict[str, Any] = {"step": text[:240], "status": "pending", "generated_at": now_iso_z()}
    if production:
        step["action"] = {
            "function": "compose_section",
            "artifact_kind": "tracked_work",
            "section": text[:160],
        }
    return step


# F10 (2026-07-08 addendum): a long-form plan that opens with compose_section
# meets F1's grounded-or-failed composer with an empty material pool and stalls
# on "nothing to synthesize" forever. The plan must gather before it composes.
_GATHER_FUNCTIONS = ("research_topic", "fetch_and_read")


def _gather_step(text: str, function: str) -> Dict[str, Any]:
    return {
        "step": text[:240], "status": "pending", "generated_at": now_iso_z(),
        "action": {"function": function, "purpose": "gather_material",
                   "topic": text[:160]},
    }


def _ensure_production_actions(model: Dict[str, Any]) -> None:
    """Make long-form production executable without guessing from prose.

    F10: compose_section only attaches AFTER the plan has gather steps — the
    first two actionless steps become material-gathering actions, and any step
    whose text reads as gathering keeps a gather action instead of a compose."""
    if not model.get("tracked_work"):
        return
    model["requires_artifact"] = True
    model["artifact_strategy"] = {
        "function": "compose_section",
        "artifact_kind": "tracked_work",
    }
    plan = model.get("plan")
    if not isinstance(plan, list):
        return
    gather_count = 0
    for item in plan:
        if not isinstance(item, dict):
            continue
        action = item.get("action")
        if isinstance(action, dict) and action.get("function"):
            if (action.get("function") in _GATHER_FUNCTIONS
                    or action.get("purpose") == "gather_material"):
                gather_count += 1
            continue
        text = str(item.get("step") or "").strip()
        if not text:
            continue
        if gather_count < 2:
            fn = _GATHER_FUNCTIONS[min(gather_count, len(_GATHER_FUNCTIONS) - 1)]
            item["action"] = {"function": fn, "purpose": "gather_material",
                              "topic": text[:160]}
            gather_count += 1
            continue
        item["action"] = {
            "function": "compose_section",
            "artifact_kind": "tracked_work",
            "section": text[:160],
        }


def _note_model(topic: str) -> Dict[str, Any]:
    """The re-mint in commitment.py keeps only a goal's title, so a note goal's model
    is rebuilt from the title: one act, and the delivered note as its only proof."""
    done = f"A note about '{topic[:40]}' was left for Ric."
    step = _plan_step(f"Leave Ric the note about {topic}")
    step["action"] = {"function": "leave_note", "topic": topic[:160]}
    return {
        "definition_of_done": [_criterion(done, kind="artifact")],
        "grounded_parts": [f"a real finding about {topic}"[:240], "a note left for Ric"],
        "plan": [step],
        "milestones": [{"text": done, "milestone": done, "criterion_kind": "artifact",
                        "met": False}],
        "requires_artifact": True,
        "tracked_work": False,
        "comprehension_source": "symbolic",
    }


def _fallback(goal: Dict[str, Any]) -> Dict[str, Any]:
    topic = note_topic(goal)
    if topic:
        return _note_model(topic)
    text = _text(goal) or "Complete the stated goal"
    long_form = bool(_LONG_FORM.search(text))
    output = bool(_OUTPUT.search(text) or long_form)
    if long_form:
        # F10: gather → cite → synthesize → review, never five composes. The
        # composer is grounded-or-failed (F1), so material must exist first.
        parts = ["gathered source material", "a cited primary source",
                 "synthesized sections", "coherence review", "final manuscript"]
        criteria = [
            _criterion("A persistent manuscript exists and contains a clear purpose or thesis.", kind="artifact"),
            _criterion("The manuscript has an explicit outline with at least three substantive sections.", kind="sections", target=3),
            _criterion("Each completed section advances the stated purpose without placeholder text.", kind="quality"),
        ]
    elif output:
        parts = ["intended outcome", "required components", "implementation", "validation", "durable result"]
        criteria = [
            _criterion("A durable artifact exists for this goal.", kind="artifact"),
            _criterion("The artifact directly addresses the goal rather than merely describing intent.", kind="quality"),
            _criterion("The result has been checked against the stated outcome.", kind="validation"),
        ]
    else:
        parts = ["question or desired change", "relevant evidence", "reasoned conclusion", "observable consequence"]
        criteria = [
            _criterion("Relevant evidence or observations have been recorded.", kind="evidence"),
            _criterion("A reasoned conclusion directly answers the goal.", kind="quality"),
            _criterion("At least one observable consequence or next decision is identified.", kind="outcome"),
        ]
    if long_form:
        plan = [
            _gather_step("Gather source material on the topic with research_topic",
                         "research_topic"),
            _gather_step("Read one primary source in depth with fetch_and_read",
                         "fetch_and_read"),
            _plan_step("Synthesize a section from the gathered sources", production=True),
            _plan_step("Review the manuscript for coherence", production=True),
            _plan_step("Complete the final manuscript", production=True),
        ]
    else:
        plan = [_plan_step(f"Establish {part}") for part in parts]
    milestones = [
        {"milestone": row["criterion"], "criterion_kind": row["kind"], "met": False}
        for row in criteria
    ]
    model = {
        "definition_of_done": criteria,
        "grounded_parts": parts,
        "plan": plan,
        "milestones": milestones,
        "requires_artifact": output,
        "tracked_work": long_form,
        "comprehension_source": "symbolic",
    }
    _ensure_production_actions(model)
    return model


def _llm_comprehension(goal: Dict[str, Any]) -> Dict[str, Any]:
    prompt = (
        "Convert this goal into a grounded, checkable goal model. Return JSON only with: "
        "grounded_parts (3-7 concrete component strings), definition_of_done "
        "(3-6 objects with criterion, kind, target), plan (ordered step strings), "
        "milestones (checkable milestone strings), requires_artifact (boolean), "
        "tracked_work (boolean). Criteria must be objectively checkable and must not "
        "use self-report as evidence.\nGoal: " + _text(goal)
    )
    raw = llm_ok(generate_response(prompt, config={"model": get_thinking_model()}), "goals")
    data = extract_json(raw or "")
    return data if isinstance(data, dict) else {}


def comprehend_goal(goal: Dict[str, Any], context: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """Return a copy enriched with a definition of done, grounded parts and derived plan."""
    if not isinstance(goal, dict):
        return goal
    out = dict(goal)
    model = _fallback(out)
    if not note_topic(out) and llm_callable_by("goals"):
        try:
            proposed = _llm_comprehension(out)
            parts = [str(x).strip() for x in proposed.get("grounded_parts", []) if str(x).strip()]
            criteria: List[Dict[str, Any]] = []
            for item in proposed.get("definition_of_done", []):
                if isinstance(item, dict) and str(item.get("criterion") or "").strip():
                    row = dict(item)
                    row.setdefault("met", False)
                    criteria.append(row)
            plan_text = [str(x).strip() for x in proposed.get("plan", []) if str(x).strip()]
            milestone_text = [str(x).strip() for x in proposed.get("milestones", []) if str(x).strip()]
            if parts and criteria and plan_text:
                model.update({
                    "grounded_parts": parts[:7],
                    "definition_of_done": criteria[:6],
                    "plan": [_plan_step(x, production=bool(proposed.get("tracked_work")))
                             for x in plan_text[:8]],
                    "milestones": [{"milestone": x, "met": False} for x in milestone_text[:8]],
                    "requires_artifact": bool(proposed.get("requires_artifact")),
                    "tracked_work": bool(proposed.get("tracked_work")),
                    "comprehension_source": "llm",
                })
        except Exception as exc:
            from brain.utils.failure_counter import record_failure
            record_failure("goal_comprehension.comprehend_goal.llm", exc)
    for key, value in model.items():
        if key in {"plan", "milestones"} and out.get(key):
            continue
        out.setdefault(key, value)
    _ensure_production_actions(out)
    out["comprehended_at"] = now_iso_z()
    return out


def hydrate_goal_model(
    goal: Dict[str, Any],
    context: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """Idempotently expose one complete goal model at both top level and spec."""
    if not isinstance(goal, dict):
        return goal
    out = dict(goal)
    spec = dict(out.get("spec") or {})

    # Older v2 goals may hold the model only inside spec. Promote it before
    # deciding whether comprehension is needed.
    for key in _MODEL_FIELDS:
        if key not in out and key in spec:
            out[key] = spec[key]

    required = ("definition_of_done", "grounded_parts", "plan")
    if any(not out.get(key) for key in required):
        out = comprehend_goal(out, context)
    else:
        _ensure_production_actions(out)
        out.setdefault("comprehended_at", now_iso_z())

    spec = dict(out.get("spec") or spec)
    for key in _MODEL_FIELDS:
        if key in out:
            spec[key] = out[key]
    out["spec"] = spec
    return out
