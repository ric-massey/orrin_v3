---
name: run-analysis
description: Standing discipline for Orrin staging-run work — capturing a life, scoring it against the gate in docs/NEXT_RUN_TESTS.md, or doing a skeptic pass over the code. Use whenever the user asks to capture a run, score a run, write a verdict, analyze a life, or audit run evidence.
---

# Orrin run analysis — standing rules

Lessons paid for across Runs 1–9. Every one of these exists because skipping
it once produced a wrong or unattributable conclusion. Do them every time,
even when the run "looks clean."

## Before scoring anything

1. **Establish the run's shape first**: boot count (`grep "Run stamp"` across
   `activity_log.txt` + `rotated/`), cycle contiguity in
   `production_loop.jsonl`, birth/death timestamps, death reason per segment.
   Segments change every denominator.
2. **State the LLM mode up front** in the verdict: `mode: symbolic-only` or
   `mode: LLM-assisted` (check for `[ask_llm] Blocked` lines). Memo quality,
   exemplar promotion, and synthesis conclusions are mode-dependent — Run 9's
   first-ever promoted exemplars were offline scrape-stitches because nobody
   noticed the mode.
3. **Name the build commit.** If the life ran on uncommitted code, say so
   loudly in the verdict — Run 9 has no commit hash and can never be
   reproduced. Push for: commit before launch, SHA in the boot Run stamp.
4. **Check the log isn't lying**: `run_orrin.sh` tee output block-buffers
   (looks frozen); trust `brain/data` mtimes, not the log tail. `crash.log`
   cycle numbers can be stale buffered stdout — the `production_loop` cycle
   seam is the only crash-accurate counter.

## Capture (before any reset touches anything)

- `brain/data/`: `outcome_metrics.json`, `effect_ledger.jsonl`,
  `comp_goals.json`, `goals_mem.json`, `action_reward_ema.json`,
  `commitment_signals.json`, `production_loop.jsonl`, `production_funnel.json`,
  `aspiration_scoreboard.json`, `failures.jsonl`, `habituation.json`
- `brain/data/diary.txt` and `incidents.jsonl`; start by reading the diary
  (`scripts/read_diary.py --all --data <run>/data` makes it for older runs)
- repo-root `outbox/notes.json` (the notes he left; proof for note goals)
- `activity_log.txt` **plus all of `rotated/`** (the life usually spans 6–9
  rotated files; since B22 they are `*.txt.gz` — read with `zcat`/`gzip.open`)
- **Promoted exemplars**: a life run in place writes them into
  `tests/fixtures/quality_golden/exemplars/` (untracked until the capture commit —
  review each one, they become the standard); a life with `ORRIN_DATA_DIR` set writes
  them to `<data dir>/promoted_exemplars/`. Never `git add -A` after a life without
  looking: smoke life 4's junk note was swept into a commit that way (2026-11-02).
- `brain/data/tracked_work/` (the manuscripts `compose_section` writes; Run 13's
  75 credited babble sections were found only on the second pass)
- Check **private-log retention** before scoring anything from it: Run 13's rotation
  kept only the last ~10 h of `private_thoughts` (breaker/inhibition lines live there).
  From Run 14 (B22) rotated segments are gzipped and bounded at 100 MB compressed
  per log, so the whole life should be present.
- The **full `data/goals/` daemon tree** (WAL + state + snapshots +
  artifacts) — verify the copy with `diff -rq`. Run 8 lost this and the
  diagnosis had to mine the live WAL.
- Folder convention: `docs/Behavioral Evaluation & Runtime Diagnostics/
  demo_runs/<date>-run/` with `data/`, `logs/`, `goals_daemon/`, and a
  `DEMO_RUN_<date>.md` verdict. Add the run's row to `DEMO_RUNS.md` and a
  result block in `docs/NEXT_RUN_TESTS.md`.

## Scoring — non-negotiables

- **Score every historical monopoly layer, every run**: ignition source,
  candidate-generator flavor, committed-goal occupancy, value EMA. One
  `uniq -c` each. The monopoly relocated through layers that had stopped
  being scored (Runs 2→8), and ignition saturation (10,278/10,278 ignited,
  `drive_mastery` pinned at 1.00) went unseen because ignition scoring
  stopped after Run 3.
- **Reset-safe totals**: sum `production_loop.jsonl` booleans across the
  whole file; never trust tail cumulative counters (they reset at relaunch).
- **Run the §6 read-side checks** in `docs/NEXT_RUN_TESTS.md` (funnel stages
  beyond `candidate`, material classes, goal-id coverage, cooldown truth,
  speech grounding, writeback pressure, delayed-reward sources).
- **Honest-failure checks** (Run 8/9 lesson): no step `attempts` >
  `max_attempts`; no DONE→FAILED flap; failed goals carry a real
  `last_error`; a "FAILED" goal with artifacts on disk means either the
  runner race or misfiled drive-by intake — distinguish them (check artifact
  topic + provenance vs the goal title).
- **Never score an intermediate event as learning** (F12, 2026-11-02). Topic
  recurrences (the old "citations" — overlap counted after the pick, F4), reuse
  rows, ladder rungs, prediction-scored answers and artifact counts are reported
  as what they are. A verdict says "learned", "improved" or "used what he knows"
  only when the learning gate in `docs/NEXT_RUN_TESTS.md` (E5/E6/E9: frozen code,
  matched control, held-out situations) passed; a life-to-life difference is
  never that evidence, because the code changed between lives.
- **Reuse rows**: verify real `cycle` + `metadata.path`, subject-token
  overlap with the citing goal, and whether the citing goal succeeded (Run 8:
  reuse was time-locked ≤250 ms before failures — always check).

- **Subtract what survived the reset** (Run 14). `reset_orrin.py` keeps some files between
  lives (`ALWAYS_KEEP`, `SOFT_KEEP`), so their counters are all-lives totals. Compare with
  the previous capture before calling one a per-cycle rate: B24 was scored red twice on
  rule hits carried over since June.

## Update the bug list (every run, before the verdict is done)

- Go through every line of `docs/BUGS.md` §1–§3 and put this run's number on it. If it
  wasn't measured, say so on the line.
- Add each new finding as one line: what's wrong, first seen, status, the number that
  proves it fixed. A finding that is only in the verdict will get lost: the stuck body
  sense was noticed on 06-18 and was still open in Run 14.
- Move a bug to **fixed** only when this run or a named test proves it. Building a fix
  makes it **built**. If a fixed bug comes back, reopen the same line.
- Re-rank §1, and correct any earlier verdict number that turns out wrong.

## Standing skeptic questions (ask on every pass, not just gate items)

- Any **gate-blocked or structurally impossible action with a healthy reward
  EMA**? (Run 9: `decide_to_write_code` blocked 369/369, EMA #2 at 0.618 —
  reward pays gesture unless proven otherwise.)
- Any **signal flat at a bound** (0.0 or 1.0) for hundreds of cycles? A
  threshold fed by a saturated signal is a wire, not a gate.
- Any **rule/knowledge hit-count growing faster than ~1×/cycle**? That's loop
  noise wearing a confidence score (Run 9: 66,087 hits on one rule).
- **Does the causal graph have any non-interoceptive edge yet?** (Run 9:
  241/241 self-edges.)
- **Do instruments still measure anything?** Funnel stages nothing reaches,
  unwired stats fns — flag dead instruments; they create fake coverage.
- **Same title, two goal ids?** The dual-store seam manufactures desyncs,
  double-failures, and fake honest-failure violations.

## Ground-truth discipline (read before building any fix off an analysis)

- **Test a fix/check against the REAL artifacts, not your description of them.**
  A claim in a prior verdict — or one you made earlier this session — is a
  hypothesis, not ground truth. `Read`/`grep` the actual files the check will
  run on and confirm the pathology is where you think before writing, then run
  the check against those real files and confirm it fires on the true positive
  and spares the true negatives. (2026-07-18: the exemplar originality veto was
  built to the claim "one exemplar is a pasted abstract"; the first version
  passed all three because the scrape came from a different code path than
  assumed. Only reading the real files revealed the true signal — the artifact's
  own `source:` provenance footer.)
- **Provenance beats heuristics.** Prefer the fact the system already records
  about itself (a `source:`/stamp/ID footer, a WAL field) over any text
  heuristic layered on top. The self-declaration is exact; the heuristic guesses.
- **Confident prose ≠ correct answer.** The bridge between them is running it
  against reality. When a synthetic-only test passes, it has told you the code
  runs, not that it catches the real thing.

## Attribution discipline

- **Prefer a forced-fire harness test over a life observable** whenever the
  code path is reachable in a test (the R9-F7 pattern: the refractory is
  proven by `tests/brain/test_refractory_harness.py`, not by waiting a life).
- When two levers ship together, **pre-register which observable separates
  them** before launch — Run 8 shipped F1+F2 bundled and couldn't attribute
  the win (it was F2; F1 turned out unreachable).
- A signal that pattern-matches a known failure may have a new cause: run the
  second-pass audit (the Run 8 §4b convention) before letting a red stand.

## Verdict framing

- Per-signal scoring against the exact gate text, verbatim thresholds. A miss
  is "**failed fix, not a matter of interpretation**" — never reinterpret the
  gate to pass it; if the gate itself is wrong, rescore it explicitly in a
  dated section (the G2 harness rescoring pattern) rather than silently.
- End every verdict with a numbered next-run fix list with **per-item
  observables** (what number moves, read from which store).
- Update memory (`project_staging_runN_capture`) and the `MEMORY.md` index
  line when the verdict lands.
- Post the verdict to the Orrin page: `scripts/site_update.py --kind "run result"
  --publish`, in plain English for friends and family (what passed, what didn't,
  what's next), `--href` to the verdict on GitHub. Push the repo first so the link
  resolves.
