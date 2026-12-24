# brain/cognition/language/acquisition.py
#
# Feeds Orrin's lived language into his native model and consolidates it — the
# developmental loop. Sources, in priority:
#   • the LIBRARY (#1)          — large, clean public-domain prose he reads
#   • real prose he researched  — English grounded in his own curiosity
#   • conversations             — social, intention-bearing language
#   • his inner monologue       — CLEANED of log-noise (#3) so he learns English,
#                                 not his own instrumentation dialect
#
# Complementary-learning-systems: train on RECENT experience + a REPLAY sample of
# OLD experience each bout, so new learning doesn't erase old. Called from the
# dream cycle AND lightly during idle (#4).
from __future__ import annotations

import json
import random
import re
import time
from pathlib import Path
from typing import Dict, List, Optional

from brain.utils.json_utils import load_json
from brain.utils.failure_counter import record_failure
from brain.utils.log import log_activity
from brain.paths import (
    DATA_DIR as _DATA_DIR, LANGUAGE_DIR as _LANGUAGE_DIR,
    PRIVATE_THOUGHTS_FILE, LONG_MEMORY_FILE, CHAT_LOG_FILE, BODY_SENSE_FILE,
    PREDICTIONS_FILE, SPEECH_LOG_FILE, KNOWLEDGE_GRAPH_FILE, COGNITION_HISTORY_FILE,
)

from brain.cognition.language import native_lm, library

# Resolved data dir (honors ORRIN_DATA_DIR) — defaults to brain/data in a dev
# checkout, but follows the relocated state tree under a packaged app / tests.
_REPLAY_FILE = _DATA_DIR / "language" / "replay_corpus.txt"
_MAX_BLOCK = 50000
_REPLAY_KEEP = 400000

# His own first-person FELT summaries of experience (written by narrate_experience).
# This is the experiential REPLACEMENT for the decision telemetry we now drop: a
# language model learns the distribution it is fed, so feeding it bandit dumps
# taught it to babble JSON. People's language is shaped by life events, but via
# their reconstructed account of those events in their own words — not a sensor
# feed (reconstructive memory; Conway's self-memory system). So his mechanism is
# dropped and his felt account is what trains the organ.
_FELT_FILE = _DATA_DIR / "language" / "felt_experience.txt"
_FELT_KEEP = 120000               # cap the felt-narrative corpus (chars)
_NARRATE_MIN_INTERVAL_S = 90.0    # 90 seconds minimum between narrations — the much-faster cognitive cycle must not flood the corpus

# Phase 2B (Grounded Cognition plan, THOUGHT_OBJECT_SPEC.md): a sidecar that
# captures the STRUCTURED thought object alongside each templated narration as a
# (thought_object -> narration) conditioning pair, so the conditional-decoder
# training set accumulates while every other phase proceeds. Realises the TODO at
# narrate_experience: the native organ should one day write this narration itself,
# conditioned on the thought object instead of a template. Machine-facing training
# data (NOT a perceivable store) — so the thought object may carry the raw signal
# key as conditioning input; only the rendered OUTPUT is membrane-sealed.
# The practice set lives with the organ (LANGUAGE_DIR) and carries over between
# lives, like the checkpoint that learned from it.
_NARRATION_PAIRS_FILE = _LANGUAGE_DIR / "narration_pairs.jsonl"
_NARRATION_PAIRS_KEEP = 5000      # cap the conditioning-pair set (lines, JSONL)
_last_narrate = 0.0

# Log-noise filtering, extracted to acquisition_noise.py (Phase 4.5C).
# Re-imported for the corpus readers below.
from brain.cognition.language.acquisition_noise import (  # noqa: E402,F401
    _is_log_noise, _clean_monologue, diversity_cap_lines, _diversity_key,
)



def _read_prose() -> str:
    try:
        lm = load_json(LONG_MEMORY_FILE, default_type=list) or []
        prose = [
            str(e.get("content", "")) for e in lm
            if isinstance(e, dict)
            and str(e.get("content", "")).strip().lower().startswith(("[research]", "[read]"))
        ]
        return "\n".join(prose[-60:])
    except Exception as exc:  # data/schema: record so a persistent read failure isn't invisible
        record_failure("acquisition._read_prose", exc)
        return ""


def _conversations() -> str:
    try:
        cl = load_json(CHAT_LOG_FILE, default_type=list) or []
        return "\n".join(
            str(e.get("text") or e.get("content") or "") for e in cl[-80:] if isinstance(e, dict)
        )
    except Exception as exc:  # data/schema: record so a persistent read failure isn't invisible
        record_failure("acquisition._conversations", exc)
        return ""


def _inner_monologue() -> str:
    path = Path(PRIVATE_THOUGHTS_FILE)
    if not path.exists():
        return ""                       # intentional: no monologue yet (early life)
    try:
        raw = path.read_text(encoding="utf-8", errors="ignore")[-60000:]
        return _clean_monologue(raw)
    except Exception as exc:  # unexpected read/clean failure — record, don't hide
        record_failure("acquisition._inner_monologue", exc)
        return ""


_NOISE_PREFIX = (
    "[chunk", "[metacog", "[working_memory", "[energy", "[state_processor",
    "[temporal", "[body_sense", "[symbolic", "[inhibition", "[regulation",
    "[behavioral_adapt", "[aware", "[done", "[goal", "[step_exec",
    "spoke:", "chose:", "health summary",
)


def _signal_experience(max_chars: int = 24000) -> str:
    """
    His own memories, weighted by the emotional WEIGHT they carry — read from the
    SAME affect fields (`emotional_context`, `importance`) his memory system uses.
    A memory that landed with feeling is repeated more here, so he learns its
    language more strongly — the way emotionally-charged events consolidate harder
    in a brain (Cahill & McGaugh: arousal modulates memory strength). This is what
    ties his language learning to "things that held weight."
    """
    try:
        lm = load_json(LONG_MEMORY_FILE, default_type=list) or []
    except Exception as exc:  # data/schema: record so a persistent read failure isn't invisible
        record_failure("acquisition._signal_experience", exc)
        return ""
    weighted: List[str] = []
    for e in lm[-400:]:
        if not isinstance(e, dict):
            continue
        c = str(e.get("content", "")).strip()
        cl = c.lower()
        if (len(c) < 25 or "[chunk" in cl or _is_log_noise(c)
                or any(cl.startswith(p) for p in _NOISE_PREFIX)):
            continue
        ec = e.get("emotional_context") or {}
        peak = 0.0
        if isinstance(ec, dict):
            vals = [float(v) for v in ec.values() if isinstance(v, (int, float))]
            peak = max(vals) if vals else 0.0
        imp = min(1.0, float(e.get("importance", 1) or 1) / 5.0)
        salience = max(peak, imp)                  # the weight this memory carries
        reps = 1 + int(round(salience * 3))        # neutral×1 … intense×4
        weighted += [c] * reps
    return "\n".join(weighted)[-max_chars:]


def _update_replay(new_text: str) -> str:
    old = ""
    try:
        if _REPLAY_FILE.exists():
            old = _REPLAY_FILE.read_text(encoding="utf-8", errors="ignore")
        # Scrub telemetry from BOTH old and new text: the already-stored
        # contamination is cleaned on this write, and no decision dump ever
        # trains the organ. Library/book prose passes through untouched.
        # F20: then cap near-identical repeats — the organ must never train on
        # one utterance thousands of times (07-05: "hard to name" 3,976×).
        _lines = [ln for ln in (old + "\n" + new_text).splitlines()
                  if not _is_log_noise(ln)]
        combined = "\n".join(diversity_cap_lines(_lines))[-_REPLAY_KEEP:]
        _REPLAY_FILE.parent.mkdir(parents=True, exist_ok=True)
        _REPLAY_FILE.write_text(combined, encoding="utf-8")
        # Return the interleave sample from the SCRUBBED text, so a replayed slice
        # can't reintroduce telemetry the live block already excluded.
        if len(combined) > _MAX_BLOCK:
            start = random.randint(0, len(combined) - _MAX_BLOCK)
            return combined[start:start + _MAX_BLOCK]
    except Exception as exc:  # external I/O: record a replay-corpus read/write failure
        record_failure("acquisition._update_replay", exc)
    return ""


# Felt-state vocabulary → grounded natural-language phrasing. These are the words
# his interoception (body_sense.py) already uses for his computational body; here
# we bind those words to the actual state, so his language learns what they MEAN.
_FELT = {
    "heavy":    "my memory is high and climbing, and thinking feels effortful",
    "spacious": "my memory is low and the machine is idle, and I feel open",
    "strained": "I'm near my limits, under sustained load, and I feel terse",
    "sluggish": "my thinking is lagging behind, halting",
    "swelling": "my memory is rising fast, a building pressure",
    "clear":    "everything feels nominal and calm",
}


def grounded_experience(max_chars: int = 8000) -> str:
    """Bind his WORDS to his actual world — the grounding→language coupling.
    Turns his current felt body state (body_sense), his world-model narrative
    (the environment he senses), and recently resolved predictions (what he
    expected vs. what happened) into plain sentences he learns from. This is how
    'heavy' or 'quiet evening' or 'I was right' come to mean something, instead of
    being ungrounded tokens. Read-only; safe in any process."""
    lines: List[str] = []

    # 1) Interoception — how his computational body feels right now.
    try:
        bs = load_json(BODY_SENSE_FILE, default_type=dict) or {}
        dom = bs.get("dominant")
        phrase = _FELT.get(dom or "")
        if phrase:
            lines.append(f"Right now my body feels {dom}: {phrase}.")
    except Exception as exc:  # data/schema: record a body-sense read failure
        record_failure("acquisition.grounded_experience.interoception", exc)

    # 2) Exteroception — the world he's embedded in (live world model only).
    try:
        from brain.runtime_coupling import world_model
        narr = (world_model.describe() or "").strip()
        if narr and "haven't" not in narr.lower():
            lines.append(narr.rstrip(".") + ".")
    except Exception as exc:  # record a world-model describe failure (incl. import)
        record_failure("acquisition.grounded_experience.exteroception", exc)

    # 3) Predictive grounding — what he expected vs. what happened (surprise /
    #    confirmation). Cleaned hard, since prediction text is semi-symbolic.
    try:
        preds = load_json(PREDICTIONS_FILE, default_type=list) or []
        resolved = [p for p in preds if isinstance(p, dict) and p.get("resolved")]
        seen: set = set()
        for p in reversed(resolved):                              # newest first
            if len(seen) >= 3:
                break
            txt = str(p.get("prediction", "") or "")
            txt = re.sub(r"\[[^\]]*\]", "", txt)                  # drop [tags]
            txt = re.sub(r"^\s*if\s+'?|'?\s*recurs?:?", " ", txt, flags=re.I)
            txt = re.sub(r"\s+", " ", txt).strip(" :;,-")
            words = re.findall(r"[A-Za-z']{2,}", txt)
            if len(words) < 4 or len(txt) < 15 or "=" in txt:     # skip symbolic attribute-soup
                continue
            key = txt.lower()[:40]
            if key in seen:                                       # dedup repeats
                continue
            seen.add(key)
            txt = txt[:120]
            if p.get("correct"):
                lines.append(f"I expected that {txt}, and that is what happened.")
            else:
                lines.append(f"I expected that {txt}, but it turned out otherwise.")
    except Exception as exc:  # data/schema: record a predictions read/parse failure
        record_failure("acquisition.grounded_experience.predictions", exc)

    return ("\n".join(lines))[-max_chars:]


def _dialogue_experience(max_chars: int = 20000) -> str:
    """His OWN dialogue, as comprehend→respond pairs weighted by how they landed.

    Closes two gaps at once:
      • production→learning loop (Gap B) — he learns from what he *said* and
        whether it worked; well-received replies are rehearsed more, like a child
        consolidating the utterances that got through.
      • comprehension↔production bridge (Gap C) — the user's words, *how he
        understood them*, and his reply are learned together in one passage,
        nudging his ear and mouth toward a shared representation instead of two
        disconnected systems.
    """
    try:
        log = load_json(SPEECH_LOG_FILE, default_type=list) or []
    except Exception as exc:  # data/schema: record so a persistent read failure isn't invisible
        record_failure("acquisition._dialogue_experience", exc)
        return ""
    out: List[str] = []
    for e in log[-120:]:
        if not isinstance(e, dict):
            continue
        reply = str(e.get("reply", "")).strip()
        if len(reply) < 8:
            continue
        q = e.get("quality_score")
        q = float(q) if isinstance(q, (int, float)) else 0.4
        urw = e.get("user_reply_words")
        engaged = isinstance(urw, (int, float)) and urw > 0      # did the user re-engage?
        reps = 1 + int(round(max(0.0, q) * 2)) + (1 if engaged else 0)
        ui = str(e.get("user_input", "")).strip()
        intent = str(e.get("intent", "")).strip()
        topics = ", ".join([t for t in (e.get("topics") or []) if isinstance(t, str)][:3])
        if ui and intent:
            about = f" about {topics}" if topics else ""
            pair = f'Someone said: "{ui}". I understood it as {intent}{about}. I said: "{reply}"'
        else:
            pair = reply
        out += [pair] * reps
    return ("\n".join(out))[-max_chars:]


def _learned_words(max_chars: int = 8000) -> str:
    """His grounded vocabulary — the things he actually knows about — folded into
    the organ as plain definitional sentences (Gap D). Binds symbolic knowledge to
    his language, so a concept he's learned can reach the words he can produce."""
    try:
        kg = load_json(KNOWLEDGE_GRAPH_FILE, default_type=dict) or {}
    except Exception as exc:  # data/schema: record so a persistent read failure isn't invisible
        record_failure("acquisition._learned_words", exc)
        return ""
    ents = kg.get("entities") if isinstance(kg, dict) else None
    if isinstance(ents, dict):                 # entities is keyed by id
        ents = list(ents.values())
    if not isinstance(ents, list):
        return ""
    out: List[str] = []
    for n in ents[-80:]:
        if not isinstance(n, dict):
            continue
        name = str(n.get("name", "")).strip()
        typ = str(n.get("type", "")).strip().lower()
        if len(name) < 2 or not typ or typ == "unknown":     # don't teach "X is a unknown"
            continue
        tags = [t for t in (n.get("tags") or [])
                if isinstance(t, str) and t.lower() not in (name.lower(), typ, "unknown")][:4]
        art = "an" if typ[:1] in "aeiou" else "a"
        if tags:
            out.append(f"{name} is {art} {typ} — associated with {', '.join(tags)}.")
        else:
            out.append(f"{name} is {art} {typ}.")
    return ("\n".join(out))[-max_chars:]


# Plain-language renderings of what a cognitive choice FELT like to do — so the
# narrative reads "I looked through my own files," never "selected
# search_own_files." Only recognised lived acts are narrated; anything not here is
# skipped rather than exposing a bare function name to his language organ.
_ACTION_PHRASES: Dict[str, str] = {
    "search_own_files": "looked through my own files",
    "grep_files": "went searching through my files",
    "search_files": "searched for something I half-remembered",
    "look_outward": "looked outward, past myself for a while",
    "look_around": "took in what was around me",
    "seek_novelty": "went looking for something new",
    "read_a_book": "settled in with a book",
    "read_book": "settled in with a book",
    "research_topic": "went digging into something I was curious about",
    "wikipedia_search": "read up on something I wanted to understand",
    "fetch_and_read": "read through an article that caught me",
    "leave_note": "left a note for someone",
    "save_note": "wrote a note to keep",
    "write_desktop_note": "left a note where it would be seen",
    "idle_consolidation_cycle": "let my mind drift and wander",
    "reflection": "turned things over in my mind",
    "reflect_on_affect": "tried to sit with what I was feeling",
    "reflect_on_self_beliefs": "questioned something I believe about myself",
    "narrative_update": "added to the story I tell about myself",
    "attempt_regulation": "tried to steady myself",
    "assess_goal_progress": "took stock of where I'd gotten to",
    "generate_intrinsic_goals": "found something I wanted to do",
    "consolidate_from_long_memory": "let old memories settle into place",
    "associative_recall": "let one memory pull up another",
    "self_review": "looked honestly at how I'd been doing",
}

# Sentence frames for the felt summary. Kept varied so a lifetime of narration
# doesn't teach the organ one stilted register.
_NARRATE_FRAMES = (
    "Feeling {feel}, I {act}.",
    "{feel_cap} — so I {act}.",
    "I {act}; I felt {feel}.",
    "{feel_cap}. I {act}.",
)


def _append_felt(line: str) -> None:
    """Append one felt-summary line to his clean narrative corpus, capped.
    F20: diversity-capped — the same felt sentence never accumulates past the
    repeat cap (07-05: felt_experience.txt was 484 lines / 40 unique)."""
    old = ""
    try:
        if _FELT_FILE.exists():
            old = _FELT_FILE.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        old = ""
    lines = [ln for ln in old.splitlines() if ln.strip()] + [line.strip()]
    combined = ("\n".join(diversity_cap_lines(lines)) + "\n")[-_FELT_KEEP:]
    _FELT_FILE.parent.mkdir(parents=True, exist_ok=True)
    _FELT_FILE.write_text(combined, encoding="utf-8")


def _perceived_dominant_key(perceived: Dict) -> str:
    """The dominant signal KEY behind the felt summary (argmax of perceived
    affect). Conditioning input for the decoder — machine-facing, fail-safe to ''."""
    try:
        core = perceived.get("core_signals") if isinstance(perceived, dict) else None
        src = core if isinstance(core, dict) else perceived
        nums = {str(k): float(v) for k, v in (src or {}).items()
                if isinstance(v, (int, float))}
        return max(nums, key=nums.get) if nums else ""
    except Exception:  # intentional: conditioning input only — degrade to no signal key
        return ""


def _build_thought_object(context: Dict, feel: str, picked: str) -> Dict:
    """Assemble the structured thought object for the narration pair, per
    THOUGHT_OBJECT_SPEC.md §8 (the narrate_experience case). Fail-safe."""
    perceived = context.get("perceived_affect_state") or {}
    affect: Dict = {"felt": feel}
    key = _perceived_dominant_key(perceived)
    if key:
        affect["signal"] = key       # conditioning input only (spec §5)
    concept_refs = []
    if picked:
        concept_refs.append({"type": "act", "handle": picked})
    try:
        from brain.cognition.global_workspace import bound_goal
        goal = bound_goal(context) or {}
        gid = str(goal.get("id") or goal.get("title") or goal.get("name") or "")
        if gid:
            concept_refs.append({"type": "goal", "handle": gid})
    except Exception:  # intentional: goal ref is optional — the thought object stands without it
        pass
    return {
        "intent": "narrate_experience",
        "recipient": "self",
        "affect": affect,
        "concept_refs": concept_refs,
        "stance": "first_person",
    }


def _append_narration_pair(thought: Dict, narration: str) -> None:
    """Append one (thought_object -> narration) conditioning pair as a JSONL line,
    bounded to the most recent _NARRATION_PAIRS_KEEP lines. Best-effort."""
    try:
        line = json.dumps({"thought": thought, "narration": narration},
                          ensure_ascii=False)
    except Exception as exc:
        record_failure("acquisition._append_narration_pair.encode", exc)
        return
    try:
        _NARRATION_PAIRS_FILE.parent.mkdir(parents=True, exist_ok=True)
        existing: List[str] = []
        if _NARRATION_PAIRS_FILE.exists():
            existing = _NARRATION_PAIRS_FILE.read_text(
                encoding="utf-8", errors="ignore").splitlines()
        # F20: the conditioning set gets the same diversity floor as the replay
        # corpus — a narration already at the repeat cap is not appended again
        # (07-05: "hard to name" appeared 968× in narration_pairs.jsonl).
        _key = _diversity_key(narration)
        _repeats = sum(
            1 for ln in existing
            if _diversity_key(_narration_of(ln)) == _key
        )
        if _repeats >= 4:
            return
        existing.append(line)
        _NARRATION_PAIRS_FILE.write_text(
            "\n".join(existing[-_NARRATION_PAIRS_KEEP:]) + "\n", encoding="utf-8")
    except Exception as exc:
        record_failure("acquisition._append_narration_pair.write", exc)


def _narration_of(jsonl_line: str) -> str:
    """The narration text of one narration-pairs JSONL line ('' on junk)."""
    try:
        rec = json.loads(jsonl_line)
        return str(rec.get("narration") or "") if isinstance(rec, dict) else ""
    except ValueError:
        return ""


def narrate_experience(context) -> str:
    """Write ONE first-person, felt summary of what he just did and how he
    PERCEIVES he felt — his ASSUMPTION of what happened, in his own words. This is
    the human-cognition stand-in for the decision telemetry we drop: people's
    language is shaped by life events, but through their reconstructed account of
    those events, not a sensor feed (reconstructive memory; Conway's self-memory
    system). Drawn from the PERCEIVED affect (introspection layer), never the
    ground-truth numbers — so it's genuinely his read of himself, imperfect like
    ours. The line feeds the language corpus via _felt_narrative().

    Symbolic for now: offline and in his OWN voice — never a foreign model's.
    FUTURE: once the native organ is fluent, native_lm should write this narration
    itself, so his self-narrative is generated by him rather than templated. See
    docs/ORRIN_LANGUAGE_PLAN.md and the project_language_native_lm memory note.
    """
    global _last_narrate
    if not isinstance(context, dict):
        return ""
    now = time.time()
    if now - _last_narrate < _NARRATE_MIN_INTERVAL_S:
        return ""
    # Something that actually happened comes first: a diary line ("I tried to
    # write code 16 times, it wouldn't let me") beats a feeling with no referent.
    entry = _diary_entry()
    if entry:
        _last_narrate = now
        return entry
    # His ASSUMPTION of his state — the PERCEIVED affect, not ground truth.
    perceived = context.get("perceived_affect_state") or {}
    if not perceived:
        return ""
    try:
        from brain.control_signals.signal_summary import describe_dominant_signal
        feel = (describe_dominant_signal(perceived) or "").strip()
    except Exception:
        feel = ""
    if not feel or feel.startswith("quiet") or "no strong pull" in feel \
            or "nothing pulling" in feel or "hard to name" in feel:
        # Nothing nameable: Run 14 wrote "something present but hard to name"
        # 129 times out of 129. Saying nothing is better than that.
        return ""
    # Only narrate a recognised lived act — never a bare function name.
    ld = context.get("last_decision") or {}
    picked = str(ld.get("picked") or "") if isinstance(ld, dict) else ""
    act = _ACTION_PHRASES.get(picked, "")
    if not act:
        return ""
    feel_cap = feel[0].upper() + feel[1:]
    frame = random.choice(_NARRATE_FRAMES)
    line = frame.format(feel=feel, feel_cap=feel_cap, act=act)
    try:
        _append_felt(line)
        _last_narrate = now
    except Exception as exc:  # external I/O: record a felt-corpus append failure
        record_failure("acquisition.narrate_experience", exc)
        return ""
    # Phase 2B: capture the (thought_object -> narration) conditioning pair on the
    # SAME throttle, so the conditional decoder's training set accumulates. The
    # template is the teacher; the structured input is what the native organ will
    # one day render from instead. Best-effort — never blocks narration.
    _append_narration_pair(_build_thought_object(context, feel, picked), line)
    return line


def _diary_entry() -> str:
    """Tell the next untold event as a diary line, recorded as a practice pair
    (thought -> sentence) for the organ. '' when nothing new happened."""
    try:
        from brain.cognition.language import diary
        entry = diary.next_entry("narrator")
    except Exception as exc:
        record_failure("acquisition._diary_entry", exc)
        return ""
    if not entry:
        return ""
    line = str(entry["line"])
    from brain.cognition.language.practice import fit_to_practise, record
    if not fit_to_practise(line):
        return ""
    said = diary.in_his_words(entry["event"], line)
    diary.write_page(said["line"], said["voice"], str(entry["event"].get("kind") or ""))
    if said["voice"] == "own":
        # His own rendering is not fed back as practice (no training on itself).
        return said["line"]
    try:
        _append_felt(line)
    except Exception as exc:  # external I/O: record a corpus append failure
        record_failure("acquisition._diary_entry.append", exc)
        return ""
    record(diary.thought_for(entry["event"]), line)
    return line


def _felt_narrative() -> str:
    """His own felt summaries of recent experience (written by narrate_experience)
    — first-person prose in his voice, the experiential replacement for the
    decision telemetry now filtered out of the corpus."""
    if not _FELT_FILE.exists():
        return ""                       # intentional: no felt narrative yet (early life)
    try:
        raw = _FELT_FILE.read_text(encoding="utf-8", errors="ignore")[-40000:]
    except Exception as exc:  # unexpected read failure — record, don't hide
        record_failure("acquisition._felt_narrative", exc)
        return ""
    return "\n".join(
        ln.strip() for ln in raw.splitlines()
        if ln.strip() and not _is_log_noise(ln)
    )


def experience_corpus(max_chars: int = 300000) -> str:
    """Orrin's OWN lived language — research prose, conversations, emotionally-
    weighted memories, his felt self-narrative, and cleaned inner monologue —
    gathered from the SAME sources his continual loop learns from. Used by
    pretraining so the schooled model is grounded in HIM (and there's no
    distribution shock when the lifelong loop takes over), not just public-domain
    books."""
    parts: List[str] = []
    for fn in (_read_prose, _conversations, _signal_experience, _felt_narrative,
               _inner_monologue, grounded_experience, _dialogue_experience, _learned_words):
        try:
            t = fn()
        except Exception:
            t = ""
        if t and t.strip():
            parts.append(t)
    return ("\n".join(parts))[-max_chars:]


def _current_interests(context) -> List[str]:
    """What he's curious about right now — drawn from his working memory, focus
    goal, and last thoughts — so a book on the shelf can speak to it."""
    toks: List[str] = []
    try:
        if isinstance(context, dict):
            for k in ("latest_user_input", "current_focus", "focus_goal", "last_thought"):
                v = context.get(k)
                if isinstance(v, dict):
                    v = v.get("name") or v.get("content") or v.get("description")
                if isinstance(v, str):
                    toks += re.findall(r"[A-Za-z]{4,}", v)
            wm = context.get("working_memory") or []
            if isinstance(wm, list):
                for item in wm[-6:]:
                    s = item.get("content") if isinstance(item, dict) else str(item)
                    toks += re.findall(r"[A-Za-z]{4,}", str(s or ""))
    except Exception as exc:  # programmer/data error parsing context — record so a bug surfaces
        record_failure("acquisition._current_interests", exc)
    stop = {"that", "this", "with", "have", "what", "your", "about", "they", "them",
            "from", "would", "could", "there", "their", "thing", "really", "going"}
    seen, out = set(), []
    for t in toks:
        tl = t.lower()
        if tl in stop or tl in seen:
            continue
        seen.add(tl)
        out.append(tl)
    return out[:8]


def read_a_book(context=None, steps: int = 45) -> str:
    """He's bored, so he browses the shelf and settles in with a PARTICULAR book.
    A focused reading bout: train mostly on that one book (interleaving a little
    replay so old learning isn't lost), and remember which book drew him. Returns
    a plain sentence so it reads like a thought, not a log line."""
    if not native_lm.available():
        return ""
    topics = _current_interests(context)
    title, text = library.read_book(topics=topics, max_chars=_MAX_BLOCK)
    if not text or len(text) < 1000:
        return ""
    replay = _update_replay(text)
    block = (text + "\n" + replay) if replay else text
    loss = native_lm.train_on(block, steps=steps)
    why = " (it spoke to what I've been turning over)" if topics else ""
    try:
        from brain.cognition.language.diary import note_event
        note_event("read", title=title)
    except Exception as exc:
        record_failure("acquisition.read_a_book.diary", exc)
    line = f"I was restless, so I picked up “{title}” and read for a while{why}."
    try:
        st = native_lm.status()
        log_activity(
            f"[language] read a book: “{title}”{why} "
            f"loss={loss:.3f} steps={st.get('train_steps')}" if loss is not None
            else f"[language] read a book: “{title}”{why}"
        )
    except Exception as exc:  # best-effort status log — record but never block the read
        record_failure("acquisition.read_a_book.log", exc)
    return line


def _recent_reward_weight() -> float:
    """Reward channel (grounding plan P2a): scale experience-derived language by how
    REWARDING recent life has been, so grounded experience is trained on harder when
    it paid off. Reuses episode_replay's cycle-reward notion — the mean reward over
    recent cognition history, mapped into [1.0, 2.0]. Neutral (1.0) on thin history,
    so a fresh mind is never penalised. Book prose is deliberately NOT scaled by this
    (it stays a flat, capped floor); only the experience blocks are."""
    try:
        hist = load_json(COGNITION_HISTORY_FILE, default_type=list) or []
        rewards = [float(c.get("reward", 0.0) or 0.0)
                   for c in hist[-40:] if isinstance(c, dict)]
        if len(rewards) < 5:
            return 1.0
        mean_r = sum(rewards) / len(rewards)
        return 1.0 + max(0.0, min(1.0, mean_r))     # [1.0, 2.0]
    except Exception as exc:
        record_failure("acquisition._recent_reward_weight", exc)
        return 1.0


def consolidate_language(steps: int = 60, grow_library: bool = False) -> Dict:
    """One developmental bout: gather experience (library-led), interleave replay,
    train on a REWARD-FILTERED diet. Fail-safe; no-op if torch unavailable.

    P2a — the corpus is now a list of ``(text, weight)`` blocks rather than a flat
    concatenation. Book/library prose gets a neutral, capped floor weight so imitation
    can't dominate; experience-derived sources (memories, felt narrative, grounding,
    dialogue) are weighted UP and further scaled by the recent-reward channel, so the
    native LM's sampler eats grounded experience more often than book prose."""
    if not native_lm.available():
        return {"available": False}
    if grow_library:
        # More to read: a few books/articles onto the shelf (throttled, network-
        # optional, capped). Run 14 read the same 179 KB for its whole life.
        try:
            library.grow()
        except Exception as exc:
            record_failure("acquisition.consolidate_language.grow", exc)

    rw = _recent_reward_weight()             # how grounded/rewarding recent life was
    blocks: List = []                        # (text, weight) — the reward-filtered diet
    lib = library.read_text(_MAX_BLOCK)      # the big, clean English signal
    if lib:
        blocks.append((lib, 1.0))            # book prose: neutral, capped FLOOR (never reward-scaled)
    prose = _read_prose()
    if prose:
        blocks.append((prose, 2.0))          # researched English — scarce, curated
    conv = _conversations()
    if conv:
        blocks.append((conv, 2.0))           # social language — curated
    emo = _signal_experience()               # memories weighted by felt weight
    if emo:
        blocks.append((emo, 1.0 * rw))       # experience — reward-scaled
    felt = _felt_narrative()                 # his own felt summaries of experience
    if felt:
        blocks.append((felt, 2.0 * rw))      # his own voice — scarce, high-value, reward-scaled
    mono = _inner_monologue()
    if mono:
        blocks.append((mono, 1.0 * rw))
    grounded = grounded_experience()         # words bound to felt body + sensed world
    if grounded:
        blocks.append((grounded, 2.0 * rw))  # grounding — highest-value, reward-scaled
    dialogue = _dialogue_experience()        # his own replies, weighted by how they landed
    if dialogue:
        blocks.append((dialogue, 1.0 * rw))  # production→learning + comprehension↔production
    vocab = _learned_words()                 # symbolic knowledge → his language (word-meaning)
    if vocab:
        blocks.append((vocab, 1.0))
    # The (thought -> sentence) practice pairs are NOT folded into this free-
    # generation corpus: as plain text they taught the organ the scaffold
    # ("<say {intent} | …>") and it said "say express_state curiosity …" aloud
    # (2026-06-30). They train below through native_lm.train_pairs, with the loss
    # on the sentence only — the organ learns to say the thought, never the plumbing.

    total_chars = sum(len(t) for t, _ in blocks)
    if not blocks or total_chars < 2000:
        return {"available": True, "skipped": "not enough clean language yet"}

    # Interleave a little replay (old learning) as a neutral FLOOR block so the
    # reward-weighting can never erase breadth / drive catastrophic forgetting.
    recent = "\n".join(t for t, _ in blocks)[-_MAX_BLOCK:]
    replay = _update_replay(recent)
    if replay:
        blocks.append((replay, 1.0))

    loss = native_lm.train_on(blocks, steps=steps)
    practice = practise_sentences(steps=max(4, steps // 3))
    st = native_lm.status()
    if loss is not None:
        log_activity(
            f"[language] consolidated: loss={loss:.3f} "
            f"practice_loss={practice if practice is None else round(practice, 3)} "
            f"steps={st.get('train_steps')} tokens_seen={st.get('tokens_seen')} "
            f"library={library.size_chars()//1024}KB"
        )
    return {"available": True, "loss": loss, "practice_loss": practice, **st}


_MIN_PRACTICE_PAIRS = 8


def practise_sentences(steps: int = 20) -> Optional[float]:
    """Practise saying recorded thoughts: train on the practice split of the
    (thought -> sentence) pairs, loss on the sentence only. None until there are
    enough pairs."""
    try:
        from brain.cognition.language.conditional_render import practice_pairs
        pairs = practice_pairs(held_out=False)
    except Exception as exc:
        record_failure("acquisition.practise_sentences", exc)
        return None
    if len(pairs) < _MIN_PRACTICE_PAIRS:
        return None
    return native_lm.train_pairs(pairs, steps=steps)
