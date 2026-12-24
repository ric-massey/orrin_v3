"""E9: does experience make him better at situations he has not met? And E6: is a
prediction useful control? (docs/NEXT_RUN_TESTS.md, learning gate.)

Two families of situation, both frozen in e9_situations.json and none written for the
test (scripts/build_e9_situations.py):

  code     — a real program, or the same program after a one-edit slip. He decides
             whether to run it. Right = run what exits cleanly, skip what fails. The
             experience is `probe_code_world`, whose commands share no program with these.
  reading  — a real article on a subject he has never read about. He names four words it
             will use. Score = share that appear, with any sentence his answer came from
             removed. The experience is the answers he filed about OTHER subjects.

Five arms run Orrin's own code (`_consult`, `_prediction_for`) on the same situations:

  pre      — his state before the experience
  frozen   — the same experience with every learning write switched off
  learned  — after the experience
  restart  — the learned state, read by a new process
  removed  — after the experience, with the learned state deleted

Pass rule, fixed before held-out was scored, for each family: learned beats pre, frozen
and removed by >= 10 points, and restart beats pre by >= 10 points, each with a paired
95 % bootstrap interval above zero. In the reading family the right answer must also beat
an answer about some other subject by the same margin. The unit is the program (all its versions) or the
article. E9 passes only if both families do; one alone is reported as PARTIAL, not a pass.

E6 comes out of the code family: he is handed a program's versions in random order and
needs one that runs. Cost = real runs until a clean exit; a skipped version is tried
again if nothing else worked, so every policy ends equally correct.
"""
from __future__ import annotations

import json
import random
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Sequence, Tuple

from brain.eval.e5_answer_use import _paired_ci

SITUATIONS = Path(__file__).with_name("e9_situations.json")
MIN_GAIN = 0.10
E6_COST_CUT = 0.20
PROBES = 12               # one probe per ten minutes: two hours of a life
WORDS = 4
ARMS = ("pre", "frozen", "learned", "restart", "removed")
FAMILIES = ("code", "reading")
Scores = Dict[str, Dict[str, float]]      # family -> situation id -> score


def situations(split: str) -> Dict[str, Any]:
    data = json.loads(SITUATIONS.read_text(encoding="utf-8"))
    return {"warmup": data["warmup"], **{k: [r for r in data[k] if r["split"] == split]
                                         for k in ("topics", "programs")}}


def _data_dir() -> Path:
    import brain
    from brain.paths import DATA_DIR
    if Path(DATA_DIR).resolve() == (Path(brain.__file__).resolve().parent / "data").resolve():
        raise RuntimeError("E9 wipes its data dir; set ORRIN_DATA_DIR to a scratch dir")
    return Path(DATA_DIR)


# ── state ────────────────────────────────────────────────────────────────────

def _clear(d: Path) -> None:
    d.mkdir(parents=True, exist_ok=True)
    for child in d.iterdir():
        shutil.rmtree(child) if child.is_dir() else child.unlink()


@contextmanager
def _undone() -> Iterator[None]:
    """Whatever the block writes to his state is put back, so scoring teaches nothing."""
    d = _data_dir()
    with tempfile.TemporaryDirectory(prefix="orrin-e9-") as keep:
        saved = Path(keep) / "data"
        shutil.copytree(d, saved)
        try:
            yield
        finally:
            _clear(d)
            shutil.copytree(saved, d, dirs_exist_ok=True)


@contextmanager
def _learning_off() -> Iterator[None]:
    from brain.cognition import answer_citation
    from brain.cognition.grounding.grounded_concept import GroundedConcept
    update, save = GroundedConcept.update, answer_citation.save_json
    setattr(GroundedConcept, "update", lambda self, features, success: None)
    setattr(answer_citation, "save_json", lambda *a, **k: None)
    try:
        yield
    finally:
        setattr(GroundedConcept, "update", update)
        setattr(answer_citation, "save_json", save)


def _birth(sit: Dict[str, Any]) -> None:
    """His state before the experience: no concept, no answers, but the same background
    readings in every arm, so 'without experience' still has a base rate to guess from."""
    from brain.cognition.answer_predictions import _note_reading
    _clear(_data_dir())
    for r in sit["warmup"]:
        _note_reading(r["topic"], r["text"])


def _experience(sit: Dict[str, Any], seed: int, probes: int) -> None:
    from brain.cognition.answer_citation import note_answered
    from brain.cognition.grounding import code_world
    rest, rng = code_world._REST_S, code_world._rng
    setattr(code_world, "_REST_S", 0.0)             # the refractory paces a life, not a test
    setattr(code_world, "_rng", random.Random(seed))
    try:
        for _ in range(probes):
            code_world.probe_code_world({})
    finally:
        setattr(code_world, "_REST_S", rest)
        setattr(code_world, "_rng", rng)
    for r in sit["topics"]:
        note_answered(r["question"], r["answer"], None)


# ── the situations ───────────────────────────────────────────────────────────

def _cases(sit: Dict[str, Any], seed: int) -> List[Tuple[str, Dict[str, Any]]]:
    cases = [(p["id"], v) for p in sit["programs"] for v in p["versions"]]
    random.Random(1000 + seed).shuffle(cases)
    return cases


def score(sit: Dict[str, Any], seed: int) -> Scores:
    """His decisions on every situation from the state on disk. Learns nothing."""
    from brain.cognition.answer_predictions import _prediction_for, _usual_terms, _without_sentence
    from brain.cognition.grounding.code_world import _consult
    from brain.utils.subject_terms import matched_terms
    right: Dict[str, List[float]] = {}
    reading: Dict[str, float] = {}
    with _undone():
        for pid, v in _cases(sit, seed):
            right.setdefault(pid, []).append(float(_consult(v["code"])["skip"] == (v["exits"] != 0)))
        for r in sit["topics"]:
            pred = _prediction_for(r["topic"])
            words = pred["source_data"]["terms"] if pred else _usual_terms(r["topic"])[:WORDS]
            body = _without_sentence(r["text"], r["answer"])
            reading[f"{r['id']} > {r['topic']}"] = len(matched_terms(words, body)) / WORDS
    return {"code": {k: sum(v) / len(v) for k, v in right.items()}, "reading": reading}


def other_answer_scores(sit: Dict[str, Any]) -> Dict[str, float]:
    """The reading family predicted from an answer about some other subject: what any
    answer of this kind would score, whether or not it bears on the article."""
    from brain.cognition.answer_predictions import _answer_terms, _without_sentence
    from brain.utils.subject_terms import matched_terms
    rows, out = sit["topics"], {}
    for r in rows:
        others = [o for o in rows if o["topic"] != r["topic"] and o["id"].lower() != r["topic"].lower()]
        hits = [len(matched_terms(_answer_terms(o, r["topic"]), _without_sentence(r["text"], r["answer"]))) for o in others]
        out[f"{r['id']} > {r['topic']}"] = sum(hits) / len(hits) / WORDS
    return out


def _score_in_new_process(split: str, seed: int) -> Scores:
    run = subprocess.run([sys.executable, "-m", "brain.eval.e9_experience", split, str(seed)],
                         capture_output=True, text=True, timeout=120,
                         cwd=Path(__file__).resolve().parents[2])
    if run.returncode != 0:
        raise RuntimeError(f"the restart arm failed: {run.stderr[-500:]}")
    out: Scores = json.loads(run.stdout.strip().splitlines()[-1])
    return out


# ── E6 ───────────────────────────────────────────────────────────────────────

def _runs_until_clean(versions: Sequence[Dict[str, Any]], ask: bool) -> Tuple[int, bool]:
    from brain.cognition.grounding.code_world import _consult
    left, cost = list(versions), 0
    for _pass in range(2):
        skipped = []
        for v in left:
            if ask and _pass == 0 and _consult(v["code"])["skip"]:
                skipped.append(v)
                continue
            cost += 1
            if v["exits"] == 0:
                return cost, True
        left = skipped
    return cost, False


def search_cost(sit: Dict[str, Any], seed: int, ask: bool = True) -> Dict[str, Tuple[int, bool]]:
    rng, out = random.Random(2000 + seed), {}
    with _undone():
        for p in sit["programs"]:
            order = list(p["versions"])
            rng.shuffle(order)
            out[p["id"]] = _runs_until_clean(order, ask)
    return out


def accuracy(sit: Dict[str, Any]) -> Dict[str, float]:
    from brain.cognition.grounding.code_world import _load
    from brain.cognition.grounding.world_loop import extract_features
    concept, cases = _load()["concept"], _cases(sit, 0)
    clean = sum(v["exits"] == 0 for _p, v in cases) / len(cases)
    hit = sum((concept.predict(extract_features(v["code"])) >= 0.5) == (v["exits"] == 0) for _p, v in cases)
    return {"n": len(cases), "accuracy": hit / len(cases), "baseline": max(clean, 1 - clean)}


# ── the run ──────────────────────────────────────────────────────────────────

def _mean(runs: List[Dict[str, float]]) -> Dict[str, float]:
    return {k: sum(r[k] for r in runs) / len(runs) for k in runs[0]}


def judge(arms: Dict[str, Scores], other: Dict[str, float]) -> Dict[str, Any]:
    """The pass rule, on {arm: {family: {situation: score}}} and the other-answer scores."""
    rng, out = random.Random(9), {}
    for fam in FAMILIES:
        ids = sorted(arms["pre"][fam])
        gains = {f"{a} - {b}": _paired_ci([arms[a][fam][i] - arms[b][fam][i] for i in ids], rng)
                 for a, b in (("learned", "pre"), ("learned", "frozen"), ("restart", "pre"), ("learned", "removed"))}
        if fam == "reading":
            gains["learned - other answer"] = _paired_ci([arms["learned"][fam][i] - other[i] for i in ids], rng)
        out[fam] = {"units": len(ids), "score": {a: round(sum(arms[a][fam].values()) / max(1, len(ids)), 4) for a in ARMS},
                    "gains": gains, "passed": all(g["mean"] >= MIN_GAIN and g["lo"] > 0 for g in gains.values())}
    won = [f for f in FAMILIES if out[f]["passed"]]
    return {"families": out, "verdict": "PASS" if len(won) == len(FAMILIES) else "PARTIAL" if won else "FAIL"}


def judge_e6(costs: Dict[str, List[Dict[str, Tuple[int, bool]]]], acc: Dict[str, float]) -> Dict[str, Any]:
    total = {a: sum(c for run in runs for c, _ok in run.values()) for a, runs in costs.items()}
    solved = {a: sum(ok for run in runs for _c, ok in run.values()) for a, runs in costs.items()}
    cut = {a: round(1 - total["learned"] / max(1, total[a]), 4) for a in ("no_prediction", "frozen")}
    per = {a: _mean([{k: float(c) for k, (c, _ok) in run.items()} for run in runs]) for a, runs in costs.items()}
    ci = {a: _paired_ci([per[a][k] - per["learned"][k] for k in per[a]], random.Random(6)) for a in cut}
    passed = (acc["accuracy"] > acc["baseline"] and len(set(solved.values())) == 1
              and all(c >= E6_COST_CUT for c in cut.values()) and all(g["lo"] > 0 for g in ci.values()))
    return {"real_runs": total, "solved": solved, "cost_cut": cut, "runs_saved_per_program": ci,
            "accuracy": {k: round(v, 4) for k, v in acc.items()}, "verdict": "PASS" if passed else "FAIL"}


def run(split: str = "heldout", seeds: int = 5, probes: int = PROBES) -> Dict[str, Any]:
    from brain.cognition.answer_citation import _FILE as answers
    from brain.paths import GROUNDED_CONCEPTS_FILE
    sit = situations(split)
    got: Dict[str, List[Scores]] = {a: [] for a in ARMS}
    costs: Dict[str, List[Dict[str, Tuple[int, bool]]]] = {a: [] for a in ("no_prediction", "frozen", "learned")}
    accs = []
    for seed in range(seeds):
        _birth(sit)
        got["pre"].append(score(sit, seed))
        costs["no_prediction"].append(search_cost(sit, seed, ask=False))
        with _learning_off():
            _experience(sit, seed, probes)
        got["frozen"].append(score(sit, seed))
        costs["frozen"].append(search_cost(sit, seed))
        _birth(sit)
        _experience(sit, seed, probes)
        got["learned"].append(score(sit, seed))
        costs["learned"].append(search_cost(sit, seed))
        accs.append(accuracy(sit))
        got["restart"].append(_score_in_new_process(split, seed))
        for f in (GROUNDED_CONCEPTS_FILE, answers):
            Path(f).unlink(missing_ok=True)
        got["removed"].append(score(sit, seed))
    arms: Dict[str, Scores] = {a: {f: _mean([s[f] for s in runs]) for f in FAMILIES} for a, runs in got.items()}
    return {"split": split, "seeds": seeds, "probes": probes, **judge(arms, other_answer_scores(sit)), "e6": judge_e6(costs, _mean(accs)), "arms": arms}


def summary(r: Dict[str, Any]) -> str:
    lines = [f"E9 experience: split {r['split']}, {r['seeds']} seeds, {r['probes']} probes each"]
    for fam, f in r["families"].items():
        lines.append(f"  {fam} ({f['units']} units)  " + "  ".join(f"{a} {s:.3f}" for a, s in f["score"].items()))
        lines += [f"    {k:24s} {g['mean']:+.3f} [{g['lo']:+.3f}, {g['hi']:+.3f}]" for k, g in f["gains"].items()]
        lines.append(f"    {'PASS' if f['passed'] else 'FAIL'}")
    e6 = r["e6"]
    lines += [f"  E9 VERDICT: {r['verdict']}",
              f"E6 prediction as control: accuracy {e6['accuracy']['accuracy']:.3f} against {e6['accuracy']['baseline']:.3f}; "
              f"real runs {e6['real_runs']}; solved {e6['solved']}; cost cut {e6['cost_cut']}",
              f"  E6 VERDICT: {e6['verdict']}"]
    return "\n".join(lines)


if __name__ == "__main__":        # the restart arm: a new process, the same files
    print(json.dumps(score(situations(sys.argv[1]), int(sys.argv[2]))))
