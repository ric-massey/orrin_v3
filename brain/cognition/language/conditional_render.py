"""brain/cognition/language/conditional_render.py

Phase 2C/2D (Grounded Cognition plan, THOUGHT_OBJECT_SPEC.md): the native LM as
MOUTH. The symbolic mind builds a thought object (the SEMANTIC register — what is
meant); this module renders it into words via the native organ (the SURFACE
register — how it is said), then GATES the result so his voice only flips from the
templates to the organ when the organ is actually fluent and the rendering is
faithful. Until then, the caller's template stands — authenticity over fluency.

The pieces:
  • serialize_thought()  — 2C(i): a COMPACT conditioning prefix (native_lm's
    context is _BLOCK=128 tokens, so the prefix must be short).
  • narration_pairs_corpus() — formats the accumulating (thought -> narration)
    pairs (Phase 2B) as `prefix + narration` so consolidation can train the organ
    to RENDER, not just free-run.
  • render_from_thought() — 2D: serialize -> native_lm.generate -> strip prefix ->
    VALIDATE. Returns rendered text only if it passes the gate, else None (the
    caller falls back to its template).

The 2C(ii) second-signal decision (recorded): the DEFAULT is to accept the
near-template ceiling (the project's authenticity-over-fluency value). The
self-contained supra-template signal we use is RECONSTRUCTION consistency —
round-tripping thought -> words and checking the meaning survived — because it
needs no human rating and no external model. `_reconstruction_ok` is that check in
gating form; it is also the seed of a future contrastive/reconstruction training
signal. The bright line (spec §4) is enforced here: a rendering is rejected unless
it is membrane-clean, non-degenerate, and reconstruction-consistent.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from typing import Dict, List, Optional, Tuple

from brain.paths import LANGUAGE_DIR
from brain.utils.failure_counter import record_failure
from brain.utils.felt_lexicon import is_internal_identifier, strip_scaffold, has_scaffold

# Same sidecar the narrator writes (Phase 2B).
_PAIRS_FILE = LANGUAGE_DIR / "narration_pairs.jsonl"

# Fluency gate: perplexity on the SENTENCE tokens of HELD-OUT pairs (pairs the
# organ never practised), given their thought prefix, must drop below this
# before the organ is trusted to render. Measured that way it can't be gamed by
# predicting the scaffold or by memorising practised lines (the 2026-06-30
# failure). ~vocab at random, falling as it learns. Env-tunable; the per-output
# reconstruction check is the real safety net.
_FLUENCY_MAX_PERPLEXITY = float(os.environ.get("ORRIN_RENDER_MAX_PPL", "6.0"))
_MIN_HELD_OUT = 12          # held-out pairs needed before the gate can open
_RENDER_TRIALS = 16         # held-out thoughts rendered at each gate check
_MIN_RENDER_PASS = float(os.environ.get("ORRIN_RENDER_MIN_PASS", "0.6"))
_MIN_RENDER_WORDS = 3       # below this is degenerate, not speech


def serialize_thought(thought: Dict) -> str:
    """2C(i): compact conditioning prefix for native_lm. Deterministic, short.

    e.g. {intent:narrate_experience, affect:{felt:"being stuck"},
          concept_refs:[{type:act,handle:search_own_files}]}
      -> '<say narrate_experience | being stuck | search_own_files>'
    The felt SURFACE is used (never the raw signal key) so the prefix the organ
    learns to continue from is itself membrane-clean."""
    if not isinstance(thought, dict):
        return "<say>"
    intent = str(thought.get("intent") or "speak").strip()[:32]
    affect = thought.get("affect") or {}
    feel = str(affect.get("felt") or "").strip()[:48] if isinstance(affect, dict) else ""
    refs = thought.get("concept_refs") or []
    handles: List[str] = []
    if isinstance(refs, list):
        for r in refs:
            if isinstance(r, dict) and r.get("handle"):
                handles.append(str(r["handle"]).strip()[:32])
    parts = [intent]
    if feel:
        parts.append(feel)
    if handles:
        parts.append(" ".join(handles[:3]))
    # Diary facts (the event kind, a count, an outcome): the specifics a
    # faithful rendering must keep.
    facts = thought.get("facts") or {}
    if isinstance(facts, dict):
        vals = [str(facts[k]) for k in ("event", "tries", "outcome", "why") if facts.get(k)]
        if vals:
            parts.append(" ".join(vals)[:40])
    return "<say " + " | ".join(parts) + ">"


def _read_pairs(limit: Optional[int] = None) -> List[Dict]:
    if not _PAIRS_FILE.exists():
        return []
    try:
        lines = _PAIRS_FILE.read_text(encoding="utf-8", errors="ignore").splitlines()
    except Exception as exc:
        record_failure("conditional_render._read_pairs", exc)
        return []
    if limit:
        lines = lines[-limit:]
    out: List[Dict] = []
    for ln in lines:
        ln = ln.strip()
        if not ln:
            continue
        try:
            rec = json.loads(ln)
            if isinstance(rec, dict) and rec.get("narration"):
                out.append(rec)
        except Exception:  # intentional: skip a malformed narration-log line, keep scanning
            continue
    return out


def narration_pairs_corpus(max_chars: int = 50000) -> str:
    """Format the accumulated (thought -> narration) pairs as `prefix + narration`
    training text, so consolidation teaches the organ to render from the prefix.
    Each example: '<say ...> narration' on its own line.

    F20: read-side diversity cap — a store contaminated before the write-side
    floor landed (07-05: one narration 968×) still trains at bounded repeats."""
    from brain.cognition.language.acquisition_noise import diversity_cap_lines
    examples: List[str] = []
    for rec in _read_pairs():
        prefix = serialize_thought(rec.get("thought") or {})
        narration = str(rec.get("narration") or "").strip()
        if narration:
            examples.append(f"{prefix} {narration}")
    return ("\n".join(diversity_cap_lines(examples)))[-max_chars:]


def _held_out(sentence: str) -> bool:
    """One pair in eight (stable hash of the sentence) is never practised; the
    fluency gate measures on those."""
    return int(hashlib.sha1(sentence.strip().lower().encode()).hexdigest(), 16) % 8 == 0


def practice_pairs(held_out: bool = False, limit: int = 4000) -> List[Tuple[str, str]]:
    """(thought prefix, sentence) pairs from the practice set — the training
    split, or the held-out split the gate measures on. Read-side diversity
    capped (F20) so a repeated line still trains at bounded weight."""
    from brain.cognition.language.acquisition_noise import _diversity_key
    out: List[Tuple[str, str]] = []
    seen: Dict[str, int] = {}
    for rec in _read_pairs(limit):
        sentence = str(rec.get("narration") or "").strip()
        if not sentence or has_scaffold(sentence) or _held_out(sentence) != held_out:
            continue
        k = _diversity_key(sentence)
        seen[k] = seen.get(k, 0) + 1
        if seen[k] > 4:
            continue
        out.append((serialize_thought(rec.get("thought") or {}), sentence))
    return out


# ── Validation (the bright line, spec §4) ────────────────────────────────────

def _non_degenerate(text: str) -> bool:
    words = [w for w in text.split() if w.strip()]
    if len(words) < _MIN_RENDER_WORDS:
        return False
    # Not just one token repeated (a common small-LM failure mode).
    return len(set(w.lower() for w in words)) >= max(3, len(words) // 2)


def _membrane_clean(text: str) -> bool:
    """Output is perceivable content — it must carry no internal identifier
    (invariant #2)."""
    return not is_internal_identifier(text)


def _reconstruction_ok(thought: Dict, text: str) -> bool:
    """2C(ii) reconstruction signal in gating form: the rendered words must still
    carry the thought's MEANING — its felt term and/or a referenced concept's
    words must survive the round-trip. This is what stops the organ from emitting
    fluent-but-unrelated prose (originating content, spec §4)."""
    low = text.lower()
    affect = thought.get("affect") or {}
    feel = str(affect.get("felt") or "").lower() if isinstance(affect, dict) else ""
    # A content word from the felt term, or from a concept handle, must appear.
    anchors: List[str] = []
    for token in feel.replace("-", " ").split():
        if len(token) > 3:
            anchors.append(token)
    for r in (thought.get("concept_refs") or []):
        if isinstance(r, dict) and r.get("handle"):
            for token in str(r["handle"]).replace("_", " ").split():
                if len(token) > 3:
                    anchors.append(token)
    # A count in the thought ("16 tries") must survive word for word, and no
    # number may appear that the thought doesn't hold.
    facts = thought.get("facts") or {}
    if isinstance(facts, dict) and facts:
        allowed = {str(int(v)) for v in facts.values() if isinstance(v, int)}
        for k in ("tries",):
            if facts.get(k) and not re.search(rf"\b{int(facts[k])}\b", text):
                return False
        if any(n not in allowed for n in re.findall(r"\b\d+\b", text)):
            return False
        if not _event_cues_ok(str(facts.get("event") or ""), low):
            return False
        if not _cause_ok(str(facts.get("why") or ""), low):
            return False
        # A diary thought's topic/act must survive whole ("the hierarchy of
        # needs", not "the hierarchy of time").
        for r in (thought.get("concept_refs") or []):
            h = str(r.get("handle") or "").lower() if isinstance(r, dict) else ""
            if h and h not in low:
                return False
            if facts.get("event") in ("asked", "taught") and h and not re.search(
                    rf"what {re.escape(h)} (?:is|was)\b", low):
                return False                       # "I asked what emergence." is not a sentence
    if not anchors:
        return True   # nothing to anchor to (rare) — don't block on it
    return any(a in low for a in anchors)


# Diary events: a rendering must carry a cue of its own event, and none of the
# cues that belong only to another ("I didn't know what memory was, so I tried to
# run code 211" — an 'asked' thought said as a refusal — got through on the
# topic word alone in the first simulated life).
_EVENT_CUES: Dict[str, Tuple[str, ...]] = {
    "blocked": ("let me", "refus", "wouldn't", "couldn't", "blocked", "tries", "tried"),
    "answered": ("looked", "read", "found", "learned", "know"),
    "asked": ("ask",),
    "taught": ("told", "ask", "learned"),
    "read": ("read", "sat with"),
}
_EXCLUSIVE_CUES: Dict[str, Tuple[str, ...]] = {
    "blocked": ("let me", "tries", "tried to", "refus"),
    "asked": ("so i asked", "i asked"),
}


# A refusal's cause, as it may be said. A rendering may name no cause, or the
# one its thought holds — never another ("the tool it needs wasn't there" for a
# refusal that was really "no language model").
_CAUSE_CUES: Dict[str, Tuple[str, ...]] = {
    "nomodel": ("language model", "llm"),
    "offline": ("network", "offline", "internet"),
    "notool": ("tool",),
}


def _cause_ok(why: str, low: str) -> bool:
    return not any(any(c in low for c in cues)
                   for kind, cues in _CAUSE_CUES.items() if kind != why)


def _event_cues_ok(event: str, low: str) -> bool:
    cues = _EVENT_CUES.get(event)
    if cues is None:
        return True
    if not any(c in low for c in cues):
        return False
    for other, excl in _EXCLUSIVE_CUES.items():
        if other == event or (event == "taught" and other == "asked"):   # told after asking
            continue
        if any(c in low for c in excl):
            return False
    return True


# The fluency check runs a torch forward pass — cache it so it isn't recomputed
# on every single utterance (compose_from_motive is called often).
_fluent_cache: Dict[str, float] = {"ts": 0.0, "value": 0.0}
_FLUENT_TTL_S = 300.0       # the gate renders _RENDER_TRIALS thoughts; re-check every 5 min


def _held_out_thoughts(n: int) -> List[Dict]:
    """Up to n distinct held-out thoughts (never practised) to try rendering."""
    out: List[Dict] = []
    seen: set = set()
    for rec in reversed(_read_pairs(4000)):
        sentence = str(rec.get("narration") or "")
        thought = rec.get("thought")
        if not isinstance(thought, dict) or not _held_out(sentence):
            continue
        key = serialize_thought(thought)
        if key in seen or not thought.get("concept_refs"):
            continue
        seen.add(key)
        out.append(thought)
        if len(out) >= n:
            break
    return out


def organ_fluent() -> bool:
    """The gate, opened by the organ itself once it is good enough. Two tests,
    both on HELD-OUT thoughts it never practised:
      1. perplexity of their sentences, given the thought, ≤ _FLUENCY_MAX_PERPLEXITY;
      2. at least _MIN_RENDER_PASS of its renderings of them pass the bright
         line (faithful, facts kept, membrane-clean, non-degenerate).
    Perplexity alone opened it too early in a simulated life: at ~3.6 only 4 of
    40 renderings were faithful. Cached for _FLUENT_TTL_S (the gate only moves
    across training bouts); the last measurements sit in _fluent_cache."""
    import time
    now = time.time()
    if now - _fluent_cache["ts"] < _FLUENT_TTL_S:
        return bool(_fluent_cache["value"])
    result = False
    try:
        from brain.cognition.language import native_lm
        if native_lm.available():
            held = practice_pairs(held_out=True)
            if len(held) >= _MIN_HELD_OUT:        # enough unseen thoughts to judge by
                ppl = native_lm.evaluate_pairs(held)
                _fluent_cache["ppl"] = float(ppl) if ppl is not None else -1.0
                if ppl is not None and ppl <= _FLUENCY_MAX_PERPLEXITY:
                    trials = _held_out_thoughts(_RENDER_TRIALS)
                    passed = sum(1 for t in trials if _render(t, attempts=1))
                    rate = passed / len(trials) if trials else 0.0
                    _fluent_cache["render_pass"] = round(rate, 3)
                    result = len(trials) >= _RENDER_TRIALS // 2 and rate >= _MIN_RENDER_PASS
    except Exception as exc:
        record_failure("conditional_render.organ_fluent", exc)
        result = False
    _fluent_cache["ts"] = now
    _fluent_cache["value"] = 1.0 if result else 0.0
    return result


def _render(thought: Dict, *, length: int = 60, temperature: float = 0.6,
            attempts: int = 3) -> Optional[str]:
    """Render a thought through the organ, ungated: the first of `attempts`
    samples that passes the bright line, else None."""
    from brain.cognition.language import native_lm
    prefix = serialize_thought(thought)
    for _ in range(max(1, attempts)):
        try:
            # No repetition penalty: it counts the prompt, so it pushed the organ
            # AWAY from copying the count and topic it was given (a simulated
            # life passed 13/37 held-out thoughts with it, 31/37 without).
            # _non_degenerate still rejects loops.
            raw = native_lm.generate(prompt=prefix, length=length, temperature=temperature,
                                     repetition_penalty=1.0, stop_at_eos=True,
                                     continuation_only=True) or ""
        except Exception as exc:
            record_failure("conditional_render._render", exc)
            return None
        # Strip the scaffold robustly in case any survived (it is never a target
        # in practice, but an older checkpoint may emit it).
        text = raw[len(prefix):] if raw.startswith(prefix) else raw
        text = strip_scaffold(text).strip().split("\n", 1)[0].strip()
        if not text or has_scaffold(text):
            continue
        if _non_degenerate(text) and _membrane_clean(text) and _reconstruction_ok(thought, text):
            return text
    return None


def render_from_thought(thought: Dict, *, length: int = 60,
                        temperature: float = 0.6) -> Optional[str]:
    """2D: render a thought object into words via the native organ, GATED. Returns
    the rendered utterance only if the organ is fluent AND the output passes the
    bright line (membrane-clean, non-degenerate, reconstruction-consistent);
    otherwise None, and the caller uses its template. Fail-safe."""
    if not isinstance(thought, dict) or not organ_fluent():
        return None
    return _render(thought, length=length, temperature=temperature)
