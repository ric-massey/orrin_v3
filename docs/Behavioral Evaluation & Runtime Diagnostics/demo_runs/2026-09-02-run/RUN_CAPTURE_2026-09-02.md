# Run 12 capture — 2026-09-02 life

Raw boundaries, preconditions, snapshot manifest, and unjudged headline numbers.
No verdict here: Run 12's gate is the 8-item list in
`demo_runs/2026-07-21-run/DEMO_RUN_2026-07-21.md §5` plus the Run-12 paragraph in
`NEXT_RUN_TESTS.md`, and scoring it needs a pass this document deliberately does
not make.

**This life was stopped by the operator mid-flight, not run to a gate.** It was
ended to release a Windows folder lock (see §"Why the run was stopped"), so the
acceptance question Run 12 exists to answer is still open. Treat every number
below as a partial life.

## Boundaries — one life, three process segments and a 12-day dormancy

The cycle counter is **continuous from 1 to 12,167** and `production_loop.jsonl`
carries exactly **12,167 rows, one per cycle, with no discontinuity** — but the
life did not run in one process, and it did not run on consecutive days.

| Marker | Local (EDT) | UTC | Cycle |
|---|---|---|---|
| Launch (segment 1, `pid=50630`) | 2026-08-19 19:15:07 | 23:15:07 | 1 |
| First `goal_progress` row | 2026-08-19 19:15:29 | 23:15:29 | 5 |
| `mem_guard` soft pressure #1 (slope 2.565 MB/s, rss 1,582 MB) | 2026-08-20 07:36:26 | 11:36:26 | — |
| `mem_guard` soft pressure #2 (slope 14.881 MB/s, rss 1,508 MB) | 2026-08-20 07:50:53 | 11:50:53 | — |
| Last `goal_progress` row of segment 1 | 2026-08-20 10:45:20 | 14:45:20 | 10,970 |
| Segment 1 clean shutdown | 2026-08-20 23:08:38 | 2026-08-21 03:08:38 | — |
| **Dormancy — no log lines at all** | 2026-08-21 → 2026-09-01 | — | frozen at 10,970 |
| First Sep-02 log activity (`embed_similarity` model load) | 2026-09-02 08:14:25 | 12:14:25 | — |
| Launch (segment 2, `pid=598`) | 2026-09-02 08:26:13 | 12:26:13 | — |
| **Segment 2 dies — `Fatal Python error: Aborted`** | ~2026-09-02 08:36 | ~12:36 | — |
| Launch (segment 3, `pid=532`) | 2026-09-02 08:36:22 | 12:36:22 | — |
| First segment-3 `goal_progress` row | 2026-09-02 08:39:33 | 12:39:33 | 10,975 |
| Operator `SIGTERM` | 2026-09-02 18:01:54 | 22:01:54 | 12,167 |
| `graceful shutdown — stopping subsystems…` | 2026-09-02 18:01:54 | 22:01:54 | — |
| `shutdown complete.` | 2026-09-02 18:02:04 | 22:02:04 | — |

Segment 3 — the only substantial stretch on 09-02 — ran **9 h 25 m** and turned
**1,193 cycles** (10,975 → 12,167). The August segment turned the other 10,970.

There is a **5-cycle gap at the dormancy seam** (10,970 → 10,975) in
`goal_progress_log.jsonl`, but *not* in `production_loop.jsonl`, which is
row-continuous across the same range. The production rows for 10,971–10,974
therefore exist without matching goal-progress rows — the seam is in the
goal-progress writer, not the loop.

### Segment 2's death — `Fatal Python error: Aborted`, unattributed

`logs/crash.log` records the whole of it:

```
--- session start 2026-09-02T08:26:13.158223 pid=598 ---
Fatal Python error: Aborted

Thread 0x000072bfe4b0e740 (most recent call first):
  <no Python frame>

Extension modules: _cffi_backend, … torch._C, … cuda.bindings.driver,
cuda.bindings.cyruntime, cuda.bindings.runtime, sklearn…, scipy… (total: 146)
```

**`<no Python frame>`** is the whole finding: this is a native `abort()` inside a
C extension during or just after import, not a Python-level exception. There is
no traceback to chase and no `error_log.txt` entry. The module list is the only
evidence, and the notable entries are the **CUDA bindings** (`cuda.bindings.driver`,
`cyruntime`, `runtime`) loaded alongside `torch._C` — a GPU-capable torch stack
initialising inside WSL2. That is the first thing to bisect; it is **not proven**
to be the cause, and this capture does not claim it is.

The relaunch 9 seconds later (`pid=532`) resumed the same cycle counter and ran
clean for 9.4 h, so whatever aborted was **not reproducible on the retry**.
Segment 2 wrote no cycles.

### Why the run was stopped

Not a crash, not the lifespan, not a watchdog — an operator `SIGTERM` sent to
release a **Windows folder lock**. `pid=532` was a WSL2 process holding
`cwd = /mnt/c/Claude Code Projects/orrin_v3`, i.e. a Linux process holding a
directory on the Windows drive over drvfs. Windows cannot see WSL processes, so
Explorer and the Claude desktop app both reported the folder as "in use by
another program" for as long as the run lived.

At the moment of the stop the process held **240 open file descriptors, 218 of
them duplicate handles on one file** — `brain/logs/orrin_runtime.log`. That leak
is a real bug in this build; it is written up in §"Live bug LN-1" below and was
fixed after the capture.

The shutdown itself was clean and is worth recording as a pass: `SIGTERM` →
`stop_event` → 10 s of subsystem unwind → `shutdown complete.`, with
`heartbeat.json` `clean_shutdown: true` and `final_thoughts.json`
`death_reason: "operator_stop"`. **Run 11's `graceful_shutdown` hang did not
recur.**

## Preconditions

- **Build:** `90a01c4` *"Run 12: harden run_orrin.sh caffeinate for the unattended
  acceptance life"*, on `main`.
- **Tree was dirty at launch** — the life did not run a committed tree. Modified:
  `brain/cognition/runtime_lifetime.py`, `brain/data/cognitive_functions.json`,
  `run_orrin.sh`. Untracked: `scripts/orrin_keep_awake.ps1`, two
  `tests/fixtures/quality_golden/exemplars/*.md`. **Run 12 is not reproducible
  from a commit** — this is the same reproducibility caveat Run 10 was the first
  to clear, and it has regressed.
- **Symbolic-only.** `LLM unavailable — skipping last-resort generate (no update)`
  appears **130×** in the runtime log. No provider key. Every growth-axis gate
  that requires prose is therefore unreachable by construction, exactly as in
  Runs 10 and 11.
- **Platform: WSL2 on Windows**, not macOS. This is the first captured life on
  WSL, and the `run_orrin.sh` caffeinate hardening in `90a01c4` exists because
  `caffeinate` is macOS-only — on WSL the sleep inhibitor was silently absent.
- **The launcher was not used.** `pid=532`'s parent was `/init` (pid 318), not
  `run_orrin.sh`. The life ran as a bare `.venv/bin/python main.py` orphaned to
  init, so the wrapper's auto-restart loop, run-lock helper, and `tee` log were
  all out of the picture. That is why the abort at 08:36 needed a manual relaunch
  and why there is no `run_log.txt` in this capture's `logs/`.

## Snapshot manifest

- `data/` — 31 files: `production_loop.jsonl` (12,167 rows, one per cycle — the
  occupancy source), `cycle_count.json`, `runtime_lifetime.json`, `heartbeat.json`,
  `final_thoughts.json`, `run_history.json`, `effect_ledger.jsonl` (259 rows),
  `failures.jsonl` (32 rows), `memory_graph.jsonl`, `aspiration_scoreboard.json`,
  `commitment_signals.json`, `comp_goals.json`, `goals_mem.json`,
  `outcome_metrics.json`, `action_reward_ema.json`, `bandit_state.json`,
  `life_ambition.json`, `life_lineage.json`, `resource_history.jsonl`,
  `production_funnel.json`, `tensions.json`, and the control-signal/entropy/
  habituation set.
- `logs/` — `crash.log` (all three session markers + the abort),
  `orrin_runtime_2026-09-02.log` (2,744 lines — **this segment only**; see the
  caveat below), `goal_progress_log.jsonl` (2,433 rows),
  `handoff_decisions.jsonl` (226 rows), `map_territory_audit.jsonl` (20 rows),
  `activity_log.txt`, `private_thoughts.txt`.

> **Caveat on the runtime log.** `brain/logs/orrin_runtime.log` is **not
> per-life** in this build. It spans `2026-08-19T19:15:16 → 2026-09-02T18:02:04`
> — 89 lines on 08-19, 3,174 on 08-20, 2,744 on 09-02 — because
> `RotatingFileHandler` never reached its 5 MB cap and nothing truncates between
> lives. The copy in `logs/` is filtered to the 09-02 segment; the unfiltered file
> in the working tree still carries August. Any future analysis that greps that
> file for "this run" without a date filter will silently pull in the previous
> life.

## Raw headlines (unjudged)

**Commitment occupancy — whole life, 12,167 cycles.** All four aspirations drove
the slot; the top share is the lowest recorded across the captured runs.

| Committed goal | Cycles | Share |
|---|---:|---:|
| `aspiration-world_knowledge` | 5,439 | **44.7 %** |
| `aspiration-self_understanding` | 3,524 | 29.0 % |
| `aspiration-output_producing` | 1,547 | 12.7 % |
| `aspiration-genuine_contact` | 1,410 | 11.6 % |
| `ltc_aspiration-self_understa_1` | 96 | 0.8 % |
| `g_d0dd312536c9` | 60 | 0.5 % |

Segment 3 alone (1,193 cycles) is slightly more concentrated:
`world_knowledge` **49.2 %**, `self_understanding` 22.7 %, `output_producing`
13.7 %, `genuine_contact` 13.0 %.

For continuity: Run 8 broke the monopoly 90.9 % → 42.6 %, Run 10 held 40.4 %,
Run 11 held 43.3 %. **Run 12's 44.7 % is in the same band** — the monopoly stays
broken, and the leader has rotated from `self_understanding` to `world_knowledge`
for the first time.

**Production funnel — read the rows, not the counters.**

| Source | Attempts | Successes |
|---|---:|---:|
| Row-level (`production_attempt` / `production_success` true) | **61** | **19** |
| Final row's cumulative counters | 15 | 1 |

The per-row cumulative counters (`production_attempt_count` etc.) **reset at
process boundaries** — the final row's 15/1 describes segment 3 only, not the
life. This is precisely the Run 8 lesson recurring, and it is still not fixed:
reading the last row as life totals undercounts attempts 4× and successes 19×.
Whole-life row-level truth is **61 attempts / 19 successes**; handoffs 4,
bookkeeping 2 (segment 3 counters).

**Other counters, whole life:**

- `goal_lens_active`: **12,167 / 12,167** — the lens was up for every cycle.
- `goal_model_hydrated`: **138 / 12,167 (1.1 %)** — the model was hydrated for
  roughly one cycle in ninety. Worth a look; no claim made here about whether
  that is the intended rate.
- `committed_goal_present`: 12,166 / 12,167 (one bare cycle, cycle 1).
- `effect_ledger.jsonl`: 259 rows. `failures.jsonl`: 32 rows.
- `handoff_decisions.jsonl`: 226 rows, spanning `1787181327` (08-19) →
  `1788386326` (09-02). The first and last rows are the **same decision** —
  `sync_proposed_goals` / `not_executable` / *"kind 'cognitive' has no v2
  handler"* — on the same goal text (*"Investigate: A strong feeling of drive."*).
  The cognitive-kind handoff gap is unchanged end to end.
- `memory_graph` live-compact ran continuously — **5,687 of the log's 8,000-odd
  lines** are `memory_graph live-compact: dropped N orphan edges, kept ~1,810`.
  Edge count sat in a narrow 1,767–1,815 band all segment: it is churning, not
  growing.

**Log health:** 0 `ERROR`, 0 `CRITICAL`, 2 `WARNING` — both `mem_guard` soft
pressure on **2026-08-20**, none on 09-02. No cognitive errors in either segment.

## Live bug LN-1 — 218 duplicate file handles on one log (fixed post-capture)

`brain/core/runtime_log.py` attached a **new `RotatingFileHandler` to the same
file for every distinct logger name**. `get_logger()` guards on `name in
_configured`, which correctly prevents double-configuring *one* logger but does
nothing across *different* ones — and there are **257 `get_logger()` call sites**.
At the stop, `pid=532` held 218 open descriptors on `orrin_runtime.log`, against
a soft `RLIMIT_NOFILE` of 10,240.

Two consequences, the second worse than the first:

1. Every handle is an independent Windows-side lock on the tree, which is what
   made the folder unreleasable while the life ran.
2. **Rotation would have corrupted the log.** `RotatingFileHandler` rolls by
   renaming the file it owns. 218 handlers each believing they own
   `orrin_runtime.log` would all attempt the rollover on the same write — and on
   Windows/drvfs a rename with open handles fails outright. The file was at
   699 KB of a 5 MB cap when the run was stopped, so **this life ended before the
   bomb went off**. The August segment reached the same cap-relative position and
   also missed it. It has never actually rotated, which is why the log spans
   three lives.

**Fix applied** (post-capture, in the working tree): one module-level handler
pair built once and attached to a single `orrin` parent logger; `get_logger()`
now returns `logging.getLogger("orrin." + name)` children that propagate to it.
One file handle for the whole process, and one handler owns rotation.

## Loose ends this capture does not resolve

- **The `Aborted` in segment 2 is unattributed.** `<no Python frame>`, CUDA
  bindings in the module list, not reproducible on retry. Needs a deliberate
  bisect, not a guess.
- **`runtime_lifetime.json` says `final_thoughts_written: false` while
  `final_thoughts.json` exists**, written at 22:02:01Z with
  `death_reason: "operator_stop"`. The lifetime file's last write is 22:01:54Z —
  **7 seconds earlier** — so the flag is stale on disk rather than wrong in logic:
  nothing re-flushes `runtime_lifetime.json` after the epilogue writes. Harmless
  this life; misleading to any future reader who trusts the flag.
- **`.orrin.instance.lock` still contains `532` after exit.** Cosmetic: the real
  guard is a `flock` on the fd, which the kernel released on process death
  (verified free post-stop — a fresh `LOCK_EX | LOCK_NB` succeeds). The stale pid
  text only feeds the *"e.g. kill &lt;pid&gt;"* hint in
  `runtime/single_instance.py`, so a future launch will not be blocked, but the
  hint would name a dead process.
- **`lifecycle_events.jsonl` is empty** — no `silent_death`, no watchdog events,
  nothing. Expected for a life with no watchdog trips, but it means the file
  offers no independent confirmation of the segment boundaries.
- **The gate is unscored.** No verdict doc accompanies this capture, because the
  life was cut short for an unrelated reason at roughly two-thirds of a typical
  captured run and never reached a natural death or a lifespan boundary.
