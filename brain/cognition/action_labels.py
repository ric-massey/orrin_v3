"""What Ric says about Orrin's actions, as structured records (D4, the labeling channel).

"Reading helps when you're stuck" becomes {action, functions, condition, sign,
source: user:ric}. These are the statements answer_use was built for: unlike an answer
about the world, they DO describe a function. The sign is part of the record, so
"searching is a waste of time" lowers the action it names.

Only plain present-tense statements and instructions addressed to him are taken. A
question, a report about Ric ("reading helps me"), or a statement that points both ways
is ignored: a missed label costs a repeat, a misread one steers him wrongly.

TODO(claude/parser-meaning): replace `_parse_label`'s patterns with the shared parser
when that branch lands. The record shape and everything below it can stay.
"""
from __future__ import annotations

import re
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

from brain.cognition.answer_use import _stem, _STOP
from brain.paths import ACTION_LABELS_FILE
from brain.utils.failure_counter import record_failure
from brain.utils.json_utils import load_json, save_json
from brain.utils.log import log_activity

_MAX_LABELS = 100
_SOURCE = "user:ric"

_GOOD = (r"helps?|works?(?: well)?|pays? off|(?:is|are) (?:really |very |so )?(?:good|great|useful|helpful|worth it"
         r"|worthwhile|worth doing|the best)")
_BAD = (r"hurts?|backfires?|costs? (?:you )?(?:too much|a lot)|wastes? (?:your )?time"
        r"|(?:is|are) (?:really |very |just |too |a |so )*(?:waste(?: of time)?|useless|unhelpful|pointless|bad|costly"
        r"|expensive|counterproductive|harmful|not worth it|slow)")
_NOT = r"(?:does ?n[o']?t|do ?n[o']?t|never|is ?n[o']?t|are ?n[o']?t|rarely|won'?t|does not|do not|is not|are not)"
_ADV = r"(?:really |usually |often |always |actually |only |generally )?"
_WHEN = r"(?:when(?:ever)?|if|while)"
_ACTION = r"(?P<action>(?:the )?[a-z][a-z' _-]{2,48}?)"

_COND = rf"(?:,? (?P<notwhen>(?:but )?not )?{_WHEN} (?P<cond>.+))?"
_STATEMENT = re.compile(rf"^{_ACTION} {_ADV}(?:(?P<bad>{_BAD})|(?P<neg>{_NOT} {_ADV}(?:help(?:s|ful|ing)?|work(?:s|ing)?|pay off"
                        rf"|good|great|useful|worth it|worthwhile))|(?P<good>{_GOOD})) ?{_COND}$")
_DO = re.compile(rf"^(?:you should |try |do more |you (?:need to|could) |please )(?P<not>not )?(?:try )?{_ACTION}{_COND}$")
_DONT = re.compile(rf"^(?:you should )?(?:stop|avoid|quit|do less|less|don't bother|don'?t|never|you shouldn'?t) {_ACTION}{_COND}$")
_LEAD_COND = re.compile(rf"^{_WHEN} (?P<cond>[^,]+), (?P<rest>.+)$")
_PREFIX = re.compile(r"^(?:(?:ok(?:ay)?|hey|well|so|also|orrin|and|fyi|i think(?: that)?|i find(?: that)?|remember(?: that)?"
                     r"|i(?:'ve| have) noticed(?: that)?)[, ]+)+")
_DOUBT = re.compile(r"^i (?:don'?t|do not) think (?:that )?")
_QUESTION = re.compile(r"^(?:does|do you|is|are|did|can|could|would|will|what|why|how|when is|which|who|should i)\b")

# States he can check. Anything else must be the subject he is deciding about.
_STATES: Tuple[Tuple[str, str], ...] = (
    (r"\b(?:stuck|blocked|no progress|getting nowhere|impasse|frustrated)\b", "stuck"),
    (r"\b(?:bored|repeating|looping|in a loop|in a rut|stagnat\w*)\b", "bored"),
    (r"\b(?:tired|exhausted|low on energy|low energy|drained|worn out)\b", "tired"),
    (r"\b(?:alone|nobody|no one|quiet|by yourself|not here|away)\b", "alone"),
    (r"\b(?:stressed|anxious|overwhelmed|upset|under threat)\b", "stressed"),
    (r"\bcurious\b", "curious"),
)
# Share the verb, not the activity: "reading" is not checking his CPU.
_NOT_THE_ACTIVITY = frozenset({"read_vitals", "read_clipboard"})
_FILLER = frozenset({"thing", "stuff", "bit", "lot", "time", "work", "mak", "tak", "go", "going", "more", "less"})


def _key(word: str) -> str:
    s = _stem(word)
    if len(s) > 3 and s[-1] == s[-2]:
        s = s[:-1]                       # running -> runn -> run
    return s[:-1] if len(s) > 4 and s.endswith("e") else s


def _keys(text: str) -> List[str]:
    out = []
    for w in re.findall(r"[a-z]{3,}", text.lower()):
        k = _key(w)
        if w not in _STOP and k not in _FILLER and k not in out:
            out.append(k)
    return out


def _functions_for(action: str) -> List[str]:
    """The declared functions the phrase names. All its words in one function's name
    beats all its words in one description; nothing else counts."""
    from brain.think.think_utils.selection.candidates import _is_selectable_name, _manifest_names
    want = _keys(action.replace("_", " "))
    if not want:
        return []
    names = [n for n in sorted(_manifest_names()) if _is_selectable_name(n) and n not in _NOT_THE_ACTIVITY]
    by_name = [n for n in names if all(k in _keys(n.replace("_", " ")) for k in want)]
    if len(want) == 1 and not re.match(r"[a-z]+ing\b", action):
        # One bare noun names an activity only if a function starts with it:
        # "research helps" does, "the code works" does not.
        return [n for n in by_name if _keys(n.split("_")[0]) == want]
    if by_name or len(want) < 2:
        return by_name
    from brain.think.think_utils.selection.catalog import _capability_descriptions
    caps = _capability_descriptions()
    hits = [n for n in names if all(k in _keys(f"{n.replace('_', ' ')} {caps.get(n, '')}") for k in want)]
    return hits if len(hits) <= 3 else []        # generic words fit many descriptions


def _parse_label(text: str) -> Optional[Dict[str, Any]]:
    """{action, condition, sign} for a statement about an action, or None."""
    raw = " ".join(str(text or "").replace("’", "'").split()).lower()
    if not raw or raw.endswith("?") or len(raw) > 160:
        return None
    raw = re.sub(r"^(?:yes|no|yeah|nah)[,. ]+", "", raw).strip(" .!")
    raw = _PREFIX.sub("", raw)
    flip = bool(_DOUBT.match(raw))
    raw = _DOUBT.sub("", raw)
    if _QUESTION.match(raw):
        return None
    lead = _LEAD_COND.match(raw)
    cond = ""
    if lead:
        cond, raw = lead.group("cond"), lead.group("rest")
    m = _STATEMENT.match(raw)
    if m:
        sign = 1 if m.group("good") else -1
    else:
        m = _DONT.match(raw)
        sign = -1
        if not m:
            m = _DO.match(raw)
            sign = -1 if m and m.group("not") else 1
            if m and not (cond or m.group("cond") or raw.startswith("do more ")):
                return None                      # a request for now, not a standing rule
    if not m:
        return None
    if m.group("notwhen"):
        sign = -sign                             # "helps, but not when you're tired"
    if flip:
        sign = -sign
    cond = " ".join((m.group("cond") or cond or "").split())
    action = re.sub(r"^(?:the|to|some|your) ", "", m.group("action").strip())
    if m.re is _DONT and raw.startswith(("don", "never", "you should")) \
            and not re.match(r"[a-z]+ing\b", action) and len(_keys(action)) < 2:
        return None                              # "don't leave" is not about leave_note
    if re.search(r"\b(?:i|i'm|me|my)\b", f"{action} {cond}") or re.search(r"\b(?:but|though|sometimes)\b", raw) \
            and not m.group("notwhen"):
        return None
    return {"action": action, "condition": cond, "sign": sign}


def _rows() -> List[Dict[str, Any]]:
    d = load_json(ACTION_LABELS_FILE, default_type=list)
    return [r for r in d if isinstance(r, dict) and r.get("sign")] if isinstance(d, list) else []


def _note_statement(text: str) -> Optional[Dict[str, Any]]:
    """File what Ric said if it is a label. A newer statement about the same action and
    condition replaces the older one. A phrase that names no function is not filed."""
    try:
        parsed = _parse_label(text)
        if not parsed:
            return None
        functions = _functions_for(parsed["action"])
        if not functions:
            return None
        row = {"id": uuid.uuid4().hex[:12], **parsed, "functions": functions, "source": _SOURCE,
               "text": str(text)[:200], "ts": round(time.time(), 1)}
        same = (row["functions"], row["condition"])
        rows = [r for r in _rows() if (r.get("functions"), r.get("condition")) != same]
        save_json(ACTION_LABELS_FILE, (rows + [row])[-_MAX_LABELS:])
        log_activity(f"[labels] Ric: {row['action']} {'+' if row['sign'] > 0 else '-'}"
                     f"{' when ' + row['condition'] if row['condition'] else ''} -> {', '.join(functions)}")
        return row
    except Exception as exc:
        record_failure("action_labels.note_statement", exc)
        return None


def _state_now(state: str, context: Dict[str, Any]) -> bool:
    affect = context.get("affect_state") or {}
    core = affect.get("core_signals") or affect

    def level(*names: str) -> float:
        return max(float(core.get(n) or 0.0) for n in names)
    if state == "stuck":
        return level("impasse_signal") >= 0.4
    if state == "bored":
        return level("stagnation_signal") >= 0.4
    if state == "tired":
        return context.get("energy_state") == "low" or float(affect.get("resource_deficit") or 0.0) >= 0.55
    if state == "alone":
        return float((context.get("social_presence") or {}).get("silence_s") or 0.0) > 1800
    if state == "stressed":
        return level("threat_level", "risk_estimate", "conflict_signal") >= 0.5
    return level("exploration_drive") >= 0.6


def _holds(condition: str, context: Dict[str, Any], deciding: str) -> bool:
    """Is the label's condition true now? One he cannot check is not."""
    if not condition:
        return True
    for pattern, state in _STATES:
        if re.search(pattern, condition):
            return _state_now(state, context) != bool(re.search(r"\b(?:not|aren't|isn't|never)\b", condition))
    from brain.utils.subject_terms import matched_terms, subject_terms
    terms = [t for t in subject_terms(condition) if t not in ("working", "doing", "trying", "want", "need")]
    return bool(terms) and len(matched_terms(terms, deciding)) == len(terms)
