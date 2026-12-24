"""Score a life against the Run 14 gate's read-side rows (NEXT_RUN_TESTS.md):
feed (B11, B20, B6, B5, B13), memory (B1, B3), selection (R1, monopoly, F1, B7)
and the learning contract (F2, F3, F4, A1).

    python3 scripts/score_life.py <life dir>     # the dir holding data/ and state/

Built for the 2026-11-02 smoke life, which ran with ORRIN_DATA_DIR / ORRIN_STATE_DIR
pointed at <life dir>/data and <life dir>/state. For a life run in place, pass a
dir with data -> brain/data and state -> the daemon tree. Reads only.
"""
import collections
import datetime as dt
import json
import re
import sys
from pathlib import Path

L = Path(sys.argv[1])
D, ST = L / "data", L / "state"
repo = Path(__file__).resolve().parents[1]


def j(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except Exception:
        return default


def ts(s):
    return dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))


act = (D / "activity_log.txt").read_text(errors="replace")
priv = (D / "private_thoughts.txt").read_text(errors="replace") if (D / "private_thoughts.txt").exists() else ""
out = {}

# ── shape ────────────────────────────────────────────────────────────────
out["cycles"] = (j(D / "cycle_count.json") or {}).get("count")
out["llm_blocked_lines"] = len(re.findall(r"\[ask_llm\] Blocked", act + priv))

# ── daemon WAL (B11, B20, B6, B5) ────────────────────────────────────────
rows = [json.loads(l) for l in (ST / "goals" / "wal.log").read_text().splitlines() if l.strip()]
goals = {}
times = []
for r in rows:
    if r.get("ts"):
        times.append(ts(r["ts"]))
    if r.get("type") == "goal_upsert":
        goals[r["goal"]["id"]] = r["goal"]
kinds = collections.Counter(g.get("kind") for g in goals.values())
status = collections.Counter(g.get("status") for g in goals.values())
goal_rows = [r for r in rows if r.get("type") == "goal_upsert"]
char_rows = sum(1 for r in goal_rows if r["goal"].get("kind") == "characterize")
out["daemon_goals"] = len(goals)
out["daemon_kinds"] = dict(kinds)
out["daemon_status"] = dict(status)
out["daemon_errors"] = dict(collections.Counter(g.get("last_error") for g in goals.values() if g.get("last_error")))
out["B11_characterize_share_of_goal_rows"] = round(char_rows / max(1, len(goal_rows)), 3)
# the repair line, not check_orphaned_commitments (a function name that matches "orphan")
out["B11_orphan_running_repairs"] = sum(
    1 for line in (act + priv).splitlines()
    if re.search(r"orphan.*(RUNNING|repair)|(repair|reset).*orphan", line, re.I)
    and "check_orphaned" not in line)
answers = [g for g in goals.values() if str(g.get("title", "")).startswith("Answer:")]
out["B20_answer_goals"] = len(answers)
out["B20_answer_goals_failed_unreachable"] = sum(1 for g in answers if g.get("status") == "FAILED" and "unreachable" in str(g.get("last_error", "")).lower())
times.sort()
gaps = [(b - a).total_seconds() / 60 for a, b in zip(times, times[1:])]
out["B6_longest_wal_silence_min"] = round(max(gaps), 1) if gaps else None
rounds = [int(m) for m in re.findall(r"round (\d+)", " ".join(str(g.get("title", "")) for g in goals.values()))]
out["B5_max_follow_on_round"] = max(rounds) if rounds else 0
out["B6_neighbour_topic_lines"] = len(re.findall(r"neighbou?r", act + priv, re.I))

# ── selection (R1, monopoly, F1, B7) ─────────────────────────────────────
ds = j(D / "decision_stats.json", {}) or {}
total = sum(int(v.get("count", 0)) for v in ds.values() if isinstance(v, dict))
top = sorted(((v.get("count", 0), k) for k, v in ds.items() if isinstance(v, dict)), reverse=True)[:6]
out["picks_total"] = total
out["top_picks"] = [(k, c, round(c / max(1, total), 3)) for c, k in top]
sys.path.insert(0, str(repo))
manifest = set(json.loads((repo / "brain/data/capability_descriptions.json").read_text()))
src = (repo / "brain/think/think_utils/selection/candidates.py").read_text()
blk = src[src.index("_DECLARED_WITHOUT_DESCRIPTION: frozenset[str] = frozenset({"):]
extra = set(re.findall(r'"([a-z_]+)"', blk[: blk.index("})")]))
undeclared = {k: v.get("count") for k, v in ds.items() if isinstance(v, dict) and k not in manifest | extra}
out["R1_undeclared_picks"] = undeclared
ema = j(D / "action_reward_ema.json", {}) or {}
out["F1_ema_assess_goal_progress"] = ema.get("assess_goal_progress")
out["F1_ema_top"] = sorted(((round(v, 3), k) for k, v in ema.items() if isinstance(v, (int, float)) and k != "cycle"), reverse=True)[:5]
rt = ds.get("research_topic") or {}
out["B7_research_topic"] = {"count": rt.get("count"), "avg_reward": round(rt.get("avg_reward", 0), 3)}

# ── F2: history rows carry their own reward ──────────────────────────────
ch = j(D / "cognition_history.json", []) or []
delib = [r for r in ch if r.get("lane") == "deliberate"]
out["F2_history_rows"] = len(delib)
out["F2_rows_with_executed_override"] = sum(1 for r in delib if r.get("executed"))
out["F2_rows_satisfaction_fallback"] = sum(1 for r in delib if r.get("reward_source") == "satisfaction")
out["F2_rows_missing_reward"] = sum(1 for r in delib if r.get("reward") is None)

# ── F3: the signal map holds values ──────────────────────────────────────
sfm = {k: v for k, v in (j(D / "signal_function_map.json", {}) or {}).items() if isinstance(v, dict)}
out["F3_functions_per_signal"] = {k: len(v) for k, v in sfm.items()}
out["F3_negative_values"] = sum(1 for v in sfm.values() for x in v.values() if isinstance(x, (int, float)) and x < 0)

# ── F4 / A1: answers ─────────────────────────────────────────────────────
aq = j(D / "answered_questions.json", []) or []
out["answered_questions"] = len(aq)
out["F4_topic_recurrences"] = sum(int(r.get("topic_recurrences", 0) or 0) for r in aq)
out["A1_informed"] = sum(int(r.get("informed", 0) or 0) for r in aq)
out["A1_decisions_changed"] = sum(int(r.get("decisions_changed", 0) or 0) for r in aq)
out["A1_rows"] = [{k: r.get(k) for k in ("question", "answer", "informed", "decisions_changed")} for r in aq if r.get("informed")]

# ── BUGS #8: knowledge -> action, every route ────────────────────────────
try:
    from brain.cognition.answer_topics import _reasks
    from brain.utils.knowledge_decisions import read_decisions, route_counts
    kd = read_decisions(D / "knowledge_decisions.jsonl")
    out["K_routes"] = {r: c for r, c in route_counts(kd).items() if c["informed"]}
    out["K_changed_all_routes"] = sum(1 for r in kd if r["changed"])
    out["K_changed_to_audit"] = [{k: r.get(k) for k in ("route", "source", "pick_with", "pick_without", "outcome")}
                                 for r in kd if r["changed"]][:40]
    out["K_replies_using_an_answer"] = sum(1 for r in kd if r["route"] == "speech" and r["changed"])
    again, asked = _reasks(j(D / "comp_goals.json", []) or [])
    out["K_reasks_of_a_confirmed_answer"] = f"{again} of {asked}"
except Exception as exc:
    out["K_routes"] = f"unavailable: {exc}"
gc = (j(D / "grounded_concepts.json", {}) or {}).get("command_succeeds") or {}
out["K_probe"] = {"runs": gc.get("runs", 0), "share_of_picks": round((ds.get("probe_code_world") or {}).get("count", 0) / max(1, total), 3),
                  "held_out": [{k: h.get(k) for k in ("run", "n", "accuracy", "chance")} for h in (gc.get("history") or [])[-3:]],
                  "real_code_runs": gc.get("real_runs", 0), "real_predictions": gc.get("real_calls")}
out["K_demand_expectation_rows"] = len(j(D / "drive_expectations.json", {}) or {})

# ── B3: memory about his world ───────────────────────────────────────────
ltm = j(D / "long_memory.json", []) or []
et = collections.Counter(str(e.get("event_type")) for e in ltm if isinstance(e, dict))
out["ltm_rows"] = len(ltm)
out["ltm_event_types_top"] = et.most_common(8)
summ = sum(1 for e in ltm if isinstance(e, dict) and "Working memory summary" in str(e.get("content", "")))
out["B1_B3_selflog_summary_share"] = round(summ / max(1, len(ltm)), 3)
out["B1_chose_rows"] = sum(1 for e in ltm if isinstance(e, dict) and "🧠 Chose:" in str(e.get("content", "")))
try:  # the code's own test for "about his world" (needs brain importable)
    from brain.cog_memory.long_memory import is_world_finding
    out["B3_world_finding_share"] = round(sum(1 for e in ltm if isinstance(e, dict) and is_world_finding(e)) / max(1, len(ltm)), 3)
except Exception as exc:
    out["B3_world_finding_share"] = f"unavailable: {exc}"
out["B13_generation_skip_lines"] = len(re.findall(r"open action debt|intrinsic.*skip", act + priv, re.I))
out["B13_generation_batches"] = act.count("Symbolic goals proposed")

# ── parser and meaning (P1–P8), grounding (G1), rate limits (W1) ─────────
FUNCTION_WORDS = set("a an the this that these those it its he she they we i you his her their our my "
                     "there here also still now then very not only just even both each every some any "
                     "no one ones other another such is are was were be been has have had".split())
STARTERS = FUNCTION_WORDS | set("said says see seen make makes made get gets got go goes went".split())


def first(s):
    return (str(s).lower().split() or [""])[0]


kg = (j(D / "knowledge_graph.json", {}) or {}).get("relations") or []
wm_rel = (j(D / "symbolic_world_model.json", {}) or {}).get("relations") or []
kinds_of = [(r.get("relation"), r.get("target_name"), r) for r in kg] + \
           [(r.get("predicate"), r.get("object"), r) for r in wm_rel]
isa = [str(o).strip().lower() for k, o, _ in kinds_of if k == "is_a"]
concepts = j(D / "concepts.json", {}) or {}
names = list(concepts) if isinstance(concepts, dict) else [str(c.get("name", c) if isinstance(c, dict) else c) for c in concepts]
asks = j(D / "term_questions.json", {}) or {}
topics = re.findall(r"Understand (.+?) more deeply", " \n".join(str(g.get("title", "")) for g in goals.values()))
out["P1_is_a_objects_bad"] = [o for o in isa if not o or o in FUNCTION_WORDS or o.endswith("ly")][:12]
out["P1_is_a_total"] = len(isa)
out["P2_related_to_share"] = round(sum(1 for k, _, _ in kinds_of if k == "related_to") / max(1, len(kinds_of)), 3)
out["P3_wrapper_concepts"] = [n for n in names if n.lower() in ("external", "untrusted", "source", "external_untrusted")]
given = {"the nature of mathematics", "the world", "the daily stoic"}      # seed topics and feed names, not extracted
out["P4_bad_start_topics"] = [t for t in topics if first(t) in STARTERS and t.lower() not in given][:12]
out["P5_facts_from_people"] = sum(1 for _, _, r in kinds_of if str(r.get("source", "")).startswith("user:"))
out["P6_words_asked_about"] = [a.get("term") for a in asks.get("asked") or []]
out["P6_asks_answered"] = sum(1 for a in asks.get("asked") or [] if a.get("answered"))
out["P7_parser"] = j(D / "parser_status.json")
out["P8_clashing_facts"] = sum(1 for _, _, r in kinds_of if r.get("clash"))
out["G1_grounding"] = (out["K_probe"]["held_out"] or [None])[-1]
out["W1_sites_asked_for_fewer_requests"] = act.count("asked for fewer requests; waiting")
out["W1_goals_failed_no_urls"] = sum(1 for g in goals.values() if g.get("status") == "FAILED" and "no URLs to fetch" in str(g))

# ── choosing what to look into (D1–D5) ───────────────────────────────────
OLD_LIST = {"consciousness and subjective experience", "quantum mechanics foundations", "history of written language",
            "emergence in complex systems", "how memory works in the brain", "philosophy of time",
            "evolutionary biology and cooperation", "general relativity explained", "the nature of mathematics",
            "stoic philosophy and daily life"}     # removed 2026-12-24; kept here to score its absence
looked = re.findall(r"Researching topic: '([^']+)'", act)
dp = D / "decision_record.jsonl"
picks = [json.loads(l) for l in dp.read_text(errors="replace").splitlines() if l.strip()] if dp.exists() else []
picks = [p for p in picks if p.get("kind") == "research_topic"]
chose = [p for p in picks if p.get("verdict") == "chose"]
declined = [p for p in picks if p.get("verdict") == "declined"]
CARES = {"goal", "thread", "aspiration", "value", "drive", "opinion", "person"}
out["D1_old_list_goals"] = sum(1 for t in topics if t.lower() in OLD_LIST)
out["D1_old_list_lookups"] = sum(1 for t in looked if t.lower() in OLD_LIST)
out["D2_declines"] = len(declined)
out["D2_declines_without_reason"] = sum(1 for p in declined if ": " not in str(p.get("text", "")))
out["D3_choices"] = len(chose)
out["D3_share_citing_a_care"] = round(sum(1 for p in chose if any(
    r.get("kind") in CARES for r in p.get("reasons") or [])) / max(1, len(chose)), 3)
worth = j(D / "topic_worth.json", {}) or {}
done = [bool(c["answered"]) for c in worth.get("choices") or [] if "answered" in c]
half = len(done) // 2
out["D4_answered_share_halves"] = [round(sum(h) / len(h), 3) if h else None for h in (done[:half], done[half:])]
out["D4_weights"] = worth.get("weights")
out["D5_first_choice"] = chose[0].get("text") if chose else None

# ── crash / health ───────────────────────────────────────────────────────
stdout = (L / "stdout.txt").read_text(errors="replace") if (L / "stdout.txt").exists() else ""
out["tracebacks_stdout"] = stdout.count("Traceback")
fj = D / "failures.jsonl"
if fj.exists():
    fc = collections.Counter(json.loads(l).get("where") or json.loads(l).get("site") or "?" for l in fj.read_text().splitlines() if l.strip())
    out["failure_sites_top"] = fc.most_common(8)

print(json.dumps(out, indent=1, default=str))
