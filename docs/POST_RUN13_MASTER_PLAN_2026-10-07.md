# Post-Run-13 Master Plan (2026-10-07)

**Status: ACTIVE — the single plan after Run 13; bugs are tracked in `BUGS.md`.** Drafted during Run 13 (repo
run-locked), finalized 2026-10-07 at capture with the Run 13 verdict
(`Behavioral Evaluation & Runtime Diagnostics/demo_runs/2026-10-06-run/DEMO_RUN_2026-10-06.md`).

**Updated 2026-12-23, after Run 14 (2026-11-03/04): Phase B is built, its gate is NOT PASSED.**
Feed and world memory are still red (B3–B7, B11); B9, B10 and B26 are red too. B24 was scored
red by mistake and is met. B2, B18 and B19 are unproven. **What's broken now lives in
[`BUGS.md`](BUGS.md)**, with a proof number for each; this plan keeps the direction and order.
Phase C has not started. Bugs #1 (body) and #7 (core values) are built, not proven. Next: the
rest of the ranked list, then Run 15. Run `scripts/clean_core_values.py --apply` before that life.

**Governing principle (Ric, 2026-10-07): most of his memories should be about his world,
not himself** — and he should *wander* the world, not pick from lists. Every phase below
serves one of those two.

**What this is:** the single ordered list of everything still to build or verify,
assembled from a full sweep on 2026-10-07 of every live doc, the archived plans that
still had open phases, git history (several status headers are stale), and branches.
Each item links its source. **This list supersedes the open items of the plans it
names**; those plans stay as the reasoning, not the to-do list.

**Ordering rule:** dependency first, then leverage. Small independent fixes that unblock
honest measurement come before big redesigns; redesigns that share a migration are
merged into one item (§8 lists the overlaps).

---

## 1. Phase A — capture & housekeeping (tonight, 10-07)

| # | Item | Source |
|---|---|---|
| A1 | ✅ Capture + score Run 13 (done 10-07; NOT PASSED, Growth green first time) | run-analysis skill |
| A2 | ✅ `FEELING_AND_NAMING_DESIGN_2026-10-07.md` in `docs/Language & Cognition/`; pointer in `THOUGHT_OBJECT_SPEC.md` | memory `project_feeling_naming_design` |
| A3 | ✅ This plan finalized and in `docs/` | — |
| A4 | ✅ Fixed stale headers: `RUN7_FIX_PLAN` ("PROPOSED", built a63b160+bb3685a), `LIFE_AMBITION_PROPOSAL` ("PARKED", built 15b372e), `QUALITY_GROUNDING_DESIGN` ("Not started", rung 0 + ladder built), `TOPDOWN_WRITEBACK_IMPLEMENTATION_PLAN` ("proposed", `workspace_writeback.write_back` built and wired in `loop/deliberate.py`) | this sweep |
| A5 | ✅ (2026-10-08) `docs/README.md` "Start here for Phase B"; superseded plans marked with a pointer here (not moved, so verdict links keep working); wiki synced incl. `Roadmap_and_Status` through Run 13 (wiki `560f61f`); `PHASE_B_BUILD_BRIEF_2026-10-08.md` written; runtime state hard-reset and verified | `MASTER_STATUS_2026-10-04` §2–3 |
| A6 | ✅ (2026-10-08) Producer auto-start: `run_orrin.sh` starts/stops `RicsWebsite/projects/orrin/producer/push_status.py` with each life (once per wrapper, final push on stop, skips if checkout/token absent or one is already running; off with `ORRIN_STATUS_PRODUCER=0`) | memory `project_orrin_site_updates` |

## 2. Phase B — stop the bleeding (Run 14 gate-passers) — ✅ BUILT 2026-10-08 (`eadcaf5`…`6c9584e`) · gate NOT PASSED (Run 14)

Small, mostly independent fixes from the Run 13 live deep read
(`FEELING_AND_NAMING_DESIGN` §0b). Each is "broken pipe / unopposed / misaimed" classified.

| # | Item | Class | Observable (Run 13 baseline) |
|---|---|---|---|
| B1 | ✅ BUILT `827f611` (cluster 3) — **F0** — telemetry, selection logs, chunk/compaction notices, threshold alarms out of working memory (trace only) | broken pipe | WM `🧠 Chose:` = 0; self-log summaries < 10 % of LTM (79 %) |
| B2 | ✅ BUILT `827f611` (cluster 3) — **F1** — `appraisal.py` appraises structured events (ledger, failures, goal steps), adds `about`; text path only for real textual input | broken pipe | appraisal no longer fed by his own alarm text; agency ≠ self on world failures |
| B3 | ✅ BUILT `827f611` (cluster 3) — **Most memories about his world** (Ric's principle): LTM eviction protects world findings from self-log summaries (capped at 2,001); self-observation gets a bounded share | misaimed | world findings ≥ 25 % of LTM (2.8 % at death); self-log summaries ≤ 10 % (74 %) |
| B4 | ✅ BUILT `2d95798` (cluster 2) — Knowledge-graph concept extraction: no fragments, no page chrome, no own titles | broken pipe | 0 concepts like "round the sun" / "See More Results Suggestions" (25 concepts, many junk) |
| B5 | ✅ BUILT `2d95798` (cluster 2) — Real brake on follow-on rounds; angles don't repeat | unopposed | max round ≤ 4 (16) |
| B6 | ✅ BUILT `2d95798` (cluster 2) — Goal generation earns value when the research pool is thin (antagonist to starvation, not a clamp) | unopposed | WAL silence ≤ 30 min (161 min) |
| B7 | ✅ BUILT `2d95798` (cluster 2) — A no-op action (`research_topic` "no fresh topic") earns nothing and isn't goal service | broken pipe | research no-op rate < 20 % (98 %) |
| B8 | ✅ BUILT `251b9c0` (cluster 4) — `decide_to_write_code` marked impossible at its `code_writer` bail-out (4th run red) | broken pipe | 0 picks while no LLM body (207) |
| B9 | ✅ BUILT `decc1f9` (cluster 5) — Inhibition cost habituates for a repeatedly-unchosen want | unopposed | frustration pumps per hour ↓ (≈170/h overnight) |
| B10 | ✅ BUILT `decc1f9` (cluster 5; no direct change; drivers removed by B11/B13/B7) — Breaker duty | — | fires < 10 % of cycles (~50 %) |
| B11 | ✅ BUILT `eadcaf5` (cluster 1) — **Daemon-owned waiting goals are not brain goals** (verdict §4b A): a characterize goal waiting on telemetry is never brain-committed, brain-researched, satiety-closed or step-failed; the deferring check step doesn't write a WAL row per tick; characterization re-asks over a life | broken pipe | 0 orphan-RUNNING repairs on characterize (18); characterize WAL rows < 5 % (96 %); no waiting goal > 10 % focus (78 %); ≥ 4 predictions/life (3) |
| B12 | ✅ BUILT `6c9584e` (cluster 7; first rung: clock + dt, affect queue and staleness by seconds; refractories/tripwire remain) — **CT-A** clock time instead of cycle time (subsumes Run 13 item 5's detector) | — | cadence-invariance test |
| B13 | ✅ BUILT `2d95798` (cluster 2) — **Remove the one-cycle debt gate on goal generation** (`intrinsic_goals.py:199`, `action_debt > 0` blocks origination; verdict §4b B). Clamp → oppose with the feed's own antagonist, not a threshold | unopposed (clamp) | generation skips < 10 % of calls (~90 %); no WAL silence > 30 min (247) |
| B14 | ✅ BUILT `36c4da3` (cluster 6) — `citing_goal_id` on every `mark_reused_path` caller (web_research, library, goal_io spec refs) | broken pipe | citer coverage 100 % (14 %) |
| B15 | ✅ BUILT `251b9c0` (cluster 4) — Exemplar gate: self-talk on any internal tag and single-paragraph artifacts; copy veto on `source: research_topic` memos; corrupted-text check | broken pipe | 0 junk promotions (3 of 5) |
| B16 | ✅ BUILT `251b9c0` (cluster 4) — **Native-LM drafts are not production** until the organ passes its fluency gate and its corpus excludes his logs (verdict §4b D: 75 credited babble sections; the "dropped letters" are the LM) | misaimed | 0 credited tracked-work sections failing the fluency/self-talk checks (75) |
| B17 | ✅ BUILT `251b9c0` (cluster 4) — Value headroom guard on commitment EMAs (direct aspiration credit + item-11 propagation; verdict §4b F) | unopposed | no aspiration value ≥ 0.99 (self 0.9999) |
| B18 | ✅ BUILT `36c4da3` (cluster 6) — Death-reason label: natural lifespan death recorded as such, not "operator_stop" | broken pipe | final-words reason = lifespan |
| B20 | ✅ BUILT `eadcaf5` (cluster 1) — **Follow-up "Answer:" goals route through the daemon** (`spawn_followup_goal` → proposed goals → `sync_proposed_goals`; verdict §4b C) | broken pipe | 0 "Answer:" goals failed as steps-unreachable (51) |
| B21 | ✅ BUILT `251b9c0` (cluster 4) — **Impossible actions earn no cycle reward** (verdict §4b E: per-cycle reward pays `decide_to_write_code` 0.54 mean) — pairs with B8 | broken pipe | its EMA → floor |
| B22 | ✅ BUILT `36c4da3` (cluster 6) — Instruments: private-thoughts log retained for a whole life; capture includes `brain/data/tracked_work/` (run-analysis skill) | instrument | private log covers birth→death |
| B23 | ✅ BUILT `251b9c0` (cluster 4) — Growth counts dedupe by question: ladder and close-out credit one rung/stamp per distinct question; citations count once per question per decision window (verdict §4c) | instrument | rung climbs = distinct answered questions; citation counts ≤ decisions |
| B24 | ✅ BUILT `251b9c0` (cluster 4) — Rule-hit refractory covers the **hit counter**, not only reinforcement (110,813 hits ≈ 7.2/cycle) | unopposed | top rule hits ≤ ~1/cycle |
| B25 | ✅ BUILT `decc1f9` (cluster 5) — Binding write-back pressure: 66 % of cycles, 36 % pushing `motivation` +0.06; give the write-back an antagonist (decay/habituation per situation) | unopposed | write-back < 20 % of cycles; motivation share < 15 % |
| B26 | ✅ BUILT `decc1f9` (cluster 5; gauge correctly wired (fatigue max 0.21 < 0.60 arming line); valence range left to Run 14) — Affect dynamic range: `valence` 0.58–0.71 all life, `stability` ≥ 0.95 62 %; `allostatic_load` dead (0.000 all life) — wire or delete | broken pipe + instrument | valence range ≥ 0.3; no gauge flat all life |
| B27 | ✅ BUILT `36c4da3` (cluster 6) — Stamp typed `intent` in `speech_log` (speech-grounding check is dead) | instrument | 0 speech rows with intent None |
| B28 | ✅ BUILT `36c4da3` (cluster 6) — Cooldown truth: production attempts vs producer runs (1,275 vs 164) reconciled; executive `compose_section` 3,765 recognitions mostly cooldown-skipped | instrument | attempts ≈ producer runs |
| B19 | ✅ BUILT `36c4da3` (cluster 6) — Cherry-pick the ToM timing fix from `claude/orrin-dmn-equivalence-zzlw5q` (fast reply read the previous turn's ToM) | broken pipe | ToM computed before the reply that uses it |

**Gate:** Run 14, symbolic-only, observables above, scored per run-analysis.
**Result: NOT PASSED.** Rows in `NEXT_RUN_TESTS.md` ("Run 14 result"); corrections to B24 and B26 in
`BUGS.md` §5. ✅ BUILT in the table means the code is in, not that the bug is gone.

**Voice build (2026-12).** Orrin's voice, in the order Ric set:
1. *Templates say real things.* `brain/cognition/language/diary.py` turns events into
   diary lines ("I tried to write code 16 times, it wouldn't let me"; "I looked up
   Allopurinol: …"). The narrator writes those instead of "something present but hard to
   name" (129 of 129 Run 14 narrations); "how are you" and self-initiated speech tell the
   latest one. "What's inception?" is asked by `term_learning.py` (this branch's own
   `asking.py` did the same and was dropped at the merge); question and answer both go in
   the diary, and the answer in the symbolic dictionary.
2. *Practice pairs.* Every clean thing he says is kept as a (thought → sentence) pair
   (`practice.py` keeps Run 14's junk out) in `narration_pairs.jsonl`.
3. *The transformer.* Pairs train through `native_lm.train_pairs` with the loss on the
   sentence only (the scaffold carries no target, the sentence ends in `<eos>`) — the fix
   for the 2026-06-30 contamination that kept them out. Tokenizer fixed (above). The
   organ lives in `LANGUAGE_DIR` and carries over between lives: atomic saves with a
   `.bak`, saved at exit, a checkpoint from another tokenizer archived rather than
   overwritten, and both resets keep it. The library grows during sleep (Run 14 read the
   same 179 KB all life) and one book in ten is held out.
4. *The gate.* Measured on held-out thoughts: practice perplexity ≤ 6 **and** ≥ 60 % of
   its renderings faithful (topic/act kept whole, count kept, no invented numbers, its own
   event's wording, no cause other than the thought's). Two fixes found by simulating a
   life of practice: digits are single tokens (a count is copied, not memorised), and
   renders run without the repetition penalty (it counted the prompt and pushed the organ
   away from copying the count: 13/37 faithful with it, 31/37 without). In the simulation
   (592 diary pairs, 8 practice steps per idle bout) the gate stayed shut through the first
   life (pass rate 0.1 → 0.5 by 1,200 steps), the organ resumed from its checkpoint, and
   the gate opened on its own at ~1,600 steps; it then said 28/38 held-out thoughts in its
   own words, all faithful. Diary lines are then rendered by the organ; each page in
   `diary_pages.jsonl` records `voice: own|template`. Free-generation (`voice.lm_ready`)
   now measures perplexity on held-out books, not training text.
Next-run observables: 0 "hard to name" narrations; diary pages per hour; pairs recorded;
`organ_fluent` perplexity and `render_pass` (in `_fluent_cache`); `voice: own` share;
`native_lm.status()` steps/lives carried over from the previous life.

**Phase B build notes (2026-10-08).** Observables with Run 13 baselines are in the
"Run 14 gate" section of `NEXT_RUN_TESTS.md`. Found while building, not yet acted on:
- **Two committed golden exemplars are verbatim `source: research_topic` memos**
  (`research-memo-consciousness-…`, `research-memo-evolutionary-biology-…`, auto-promoted
  in Run 9). B15's new veto would refuse them as candidates; removing them from the
  golden set is Ric's call.
- **The native LM's tokenizer drops characters** (capital W/Q/G/T, `q`, `z`: "hat",
  "uestion", "oal", "magaine") and emits U+FFFD. B16 gates its drafts; the organ itself
  needs a vocabulary fix + retrain (Phase D/F). **Fixed 2026-12 (voice build):** the BPE
  trainer had no initial alphabet, so any byte its corpus lacked was dropped. It now
  carries all 256 bytes with no `<unk>`; `tokenizer.sound()` round-trips a probe of every
  letter and mark, and an unsound saved vocabulary is retrained once the library can
  (the old checkpoint is archived, never overwritten). See "Voice build" below.
- **B26:** `allostatic_load` is wired; it arms only above fatigue 0.60 and Run 13 peaked
  at 0.21. Whether that line is right is a decision with evidence, not a bug.
- **B12 remainder (CT-A A.2):** deliberation-gate, knowledge-formation and trigger-7
  refractories and the saturation tripwire still count cycles.
- **B4 residue:** proper-noun page titles ("High Road", "Once More Round") still pass the
  cleaner; they read as ordinary names.
- **F1/F2 learning-contract fixes (2026-11-02), ahead of Run 14.** From the read-only
  investigation `analysis/2026-10-17-cognitive-learning-investigation/REPORT.md`:
  goal progress now credits only consequential action, and as a shift around neutral
  (an unrelated or failed call keeps its own reward); every learner fed by think()'s
  finalizer is keyed on the function that actually ran, and cognition history writes a
  row once that row's own reward is known. **F3 (same day):** the signal→function map
  holds each function's average reward under each signal (a failure lowers it),
  keeps up to 20 per signal, and has one writer (`execute_cognition_function`); the
  Hebbian copy in `runtime_coupling/adaptation.py`, `action_gate`'s outcome-free
  nudge and the A4.2 share cap are gone, and a lone association is scored by its
  value, not given full weight. **F4/F12 (same day):** the "answer citation" is
  renamed to what it measures, `topic_recurrences` — overlap noticed after the pick,
  not answer use — and dropped from the Run 14 Growth greens; the gate now says a
  pass is operational only, with a separate learning gate (E5/E6/E9, frozen code,
  matched controls) that nothing has passed, and `run-analysis` forbids scoring an
  intermediate event as learning. No code yet lets an answer change a selection.
  **E5 built (same day):** `scripts/run_e5.py`; first result FAIL, zero effect (0/200
  trials flipped) — the baseline any answer-use mechanism has to move. **Answers
  inform selection (same day):** `brain/cognition/answer_use.py` + a counterfactual
  rescore in `select_function`; E5 PASS on held-out (relevant 1.000 vs 0.500, irrelevant
  no effect), and 0 of Run 13's 17 real answers fire. Limits in `NEXT_RUN_TESTS.md`.
  **Registry leak (fixed same day, Ric: "Fix the registry leak"):** every public
  function in a `brain/cognition` module was a selectable cognitive function — the pool
  of 285 was half plumbing, and Run 13 picked `cpu_count` 35 times. Only declared
  cognition is selectable now (`selection/candidates._is_declared_cognition`): a
  capability-manifest entry, authored by Orrin (`_merge_custom` marks it), or the short
  `_DECLARED_WITHOUT_DESCRIPTION` list. Pool 285 → 147; of Run 13's 76 picks only
  `cpu_count`, `cadence_multiplier`, `heavy_cycle_frequency` drop out.
  `submit_finetune_job` and `run_pipeline` stay selectable on merit, never forced
  (Ric, 2026-11-02: "Keep them"). Rows added to the Run 14 gate. Still open
  from that report: attention learning and rule verification in the same
  finalizer still score the previous function's reward against this cycle's context;
  and the report's F5–F10 (controller authority, four-bucket task context, delayed
  credit and replay, belief-evidence identity), none touched.
  **Memory about his world (same day, Ric: "Fix memory first"):** self-commentary no
  longer reaches long memory beyond 10 % (not promoted from WM; held on every write),
  self-searches dedup despite their ids. Smoke 4 + replay: summaries 41 % → 0 %, world
  9.1 % → 21.0 %. The rest of the gap to 25 % is non-commentary self-bookkeeping —
  regret notes, unanswered questions, self-reviews, underperformer warnings — all kept
  (Ric, 2026-11-02: "Keep them all"); the 25 % row is scored as is, and the lever for it
  is world intake, not filtering (`NEXT_RUN_TESTS.md`, Memory fix + smoke life 4). **Exemplar leak (fixed
  same day, Ric: "Fix the exemplar leak"):** promotion wrote into the committed golden
  set whatever `ORRIN_DATA_DIR` said, and the self-talk veto missed an incubation-babble
  note because its tags were capitalised (`[Incubation]`, `[Chunk:`). An isolated life now
  writes to `<data dir>/promoted_exemplars` (`paths.QUALITY_EXEMPLARS_WRITE_DIR`; readers
  use `paths.exemplar_dirs()`); the named tags match in any case.
- **Sentence parser and meaning (2026-12-23, branch `claude/parser-meaning`).** Gate rows
  P1–P8, G1 and W1 in `NEXT_RUN_TESTS.md`.
  - *Built.* One spaCy parser (`cognition/language/parse.py`) turns text into facts for the
    knowledge graph, world model and concept memory. It replaces the regexes and the
    "appeared in one sentence" links. Boot, `run_orrin.sh`, CI and a pre-push hook all
    report a missing model. Every fact has a source and a confidence
    (`cognition/fact_trust.py`): a person 0.90, a clean web definition 0.60, the rest 0.35.
    Under 0.50 a fact is kept but not used until a second source or a person confirms it.
    A clash is flagged, never overwritten. Casual text is tidied first, "it" is resolved,
    and known names help the parse. An unfamiliar word gets "What's X?"
    (`cognition/term_learning.py`); the answer is stored and the word becomes a research goal.
  - *Replay of Run 14's long memory:* `related_to` relations 116 → 0; all relations 201 → 49.
    Far fewer facts, so watch that neighbour topics do not run dry.
  - *Web limits.* `utils/polite_http.py` follows Retry-After per host. A rate-limited research
    goal waits instead of failing.
  - *Grounding is live.* `probe_code_world` predicts, runs and grades six new commands at a
    time. In a 450-command trial it was right 89 % of the time against 51 % by chance. Its
    ledger credit is priced by its own prediction error, so an act that has stopped
    teaching stops paying.
  - *`brain/eval/demand_expectations.py` deleted, not wired* (back on 2026-12-24 with a
    measured relief, see the next entry). Relief was not measured: it is a
    fixed table times the reward (`motivation/substrate.py`). Learning from it would
    re-learn that table and send the reward-prediction error into affect a second time.
    F6 in §6 needs a measured relief first.
  - *Registry audit* (functions dropped by the November fix that could be dispatched: 110,
    nearly all plumbing). Re-declared: `find_unexpected_link` and
    `assess_innovation_outcomes`, both already named in the selector's own tables. Real acts
    left undeclared: `ask_llm_for_research` and `ask_llm_about_conversation` (need a
    model), `handle_thread_continue` (`thread_continue` covers it), `detect_and_synthesize`
    (runs in idle consolidation), `reflect_on_cognition_rhythm`,
    `reflect_on_cognition_schedule` and `reflect_on_rules_used` (the reflection router
    reaches the last two).
  - *Left to another branch.* The code sandbox's permission error, the unread
    `incidents.jsonl` and the diary are finished on `claude/gifted-volta-iq5mjr`, not merged
    here.
  - *Open.* (a) Old facts keep their old text; the new parser does not re-read them, so
    start the next life from a hard reset. (b) Titles that parse as ordinary words
    ("everything everywhere all at once") are only found once he knows them. (c) "What's X?"
    is limited to one per five minutes, a guess to check against real chats.
  - *Contact address (Ric, 2026-12-24).* Page requests name https://ricmassey.com as the
    contact, from one constant (`utils/polite_http.USER_AGENT`). It replaces an email
    address that `scrape_text` had been sending.
- **Deciding what is worth looking into (2026-12-24, step 3b).** Gate rows D1–D5.
  - *Built.* `cognition/topic_worth.py` ranks candidates for `research_topic`,
    `wikipedia_search` and research goals, and declines when none beats the effort.
    `cognition/topic_reasons.py` reads the reasons from live files. Every reason kind starts
    at weight 1 and moves with outcomes: question answered, finding reused, decision
    informed, demand relieved. Weights are in `topic_worth.json`. The fallback list and
    `_seed_topic_goals` are gone.
  - *Declining* tells no learner anything: no reward, no bandit update, no demand relief.
    He looks again after five minutes.
  - *Payoff.* `exploration_value._info_gain` counts checked facts about the question's own
    subject, in the sense he was told, that he did not already have (`cognition/findings.py`).
  - *Step 2 and step 4 were not in the repo.* Built the part 3b needs. Relief is now the
    measured fall in a demand (`motivation/demand_expectations.py`; it feeds nothing into the
    control signals). The shared record is `cognition/decision_record.py` →
    `decision_record.jsonl`; the diary prints it. Step 4 should extend that file.
  - *Merged in* `claude/gifted-volta-iq5mjr` for its value matcher and diary. Both branches had
    fixed the Wikipedia refusals; one limiter is kept (`utils/polite_http.py`).
  - *Set by hand:* the strength of each measurement, the effort (0.5) and the learning step
    (0.15). Only the weights are learned.
  - *"Understand the world" is no reason for any topic,* since every topic serves it.
  - *For Ric.* A new life now starts with no topics at all and declines until reading,
    headlines or a person give him one. With web feeds blocked, a 100-second trial life
    found none. If D5 is too long in a real life, the fix is something to read at birth,
    not a topic list.
- **Knowledge to action (2026-12-24, BUGS #8 and #2; branch `claude/knowledge-to-action`, no run yet).**
  Seven routes from something learned to something done, all writing `knowledge_decisions.jsonl`
  (`brain/utils/knowledge_decisions.py`): `code_run`, `selector_answer`, `selector_label` (D4),
  `selector_expectation`, `research_topic`, `prediction`, `speech`. New act `probe_code_world`
  (8 small commands, rests 10 min, paid only for accuracy above his own best). E9 and E6 built and
  passed on held-out for the code and reading routes; limits in `NEXT_RUN_TESTS.md`. A 22-cycle
  isolated life ran the probe once and wrote expectation and decision rows, with no crash.
  - *`demand_expectations`: connected, not deleted.* It had to be fed by outcomes first, which is
    BUGS #2. Its floor went 0.10 → 0.05: with every mapped function reporting, 0.10 raised
    `reward_negative` for ever on a function that never relieves its drive.
  - *Choices made without asking, for Ric to overrule:* a confident failure is skipped rather than
    rewritten (he has no code reviser without an LLM); every 4th one runs anyway so a wrong belief
    can be corrected; reading functions report no outcome yet, so they learn "no relief"; the label
    parser is a few patterns, with a TODO for `claude/parser-meaning`.
  - *For Ric to decide:* `reset_orrin.py` wipes `grounded_concepts.json`, `action_labels.json` and
    `answered_questions.json`, so each life starts without them. Keep any across lives?
- **The branches merged (2026-12-24).** Several had built the same things, so one of each is kept:
  - *`probe_code_world`:* the `knowledge-to-action` one (`grounding/code_world.py`), because
    `execute_python_code` asks it and E9 was scored on it. `grounding/live_probe.py` is gone, and with
    it the rule that stops the probe after a spent budget without beating chance.
  - *Relief:* measured by outcome (`motivation/outcome_relief.py`, learned in
    `eval/demand_expectations.py`). Topic choice reads that; `motivation/demand_expectations.py` is gone.
  - *Topics:* `topic_worth.py` decides, and may decline. Stored answers take answered subjects out of
    the field, and what an answer opened is now a reason (`opened`) with a learned weight, no longer
    an automatic first place.
  - *Two decision files stay:* `decision_record.jsonl` is why he chose or declined;
    `knowledge_decisions.jsonl` is what he would have picked without what he learned.
- **Before Run 14:** smoke lives 3 and 4 done 2026-11-02 (`NEXT_RUN_TESTS.md`). Still to do: hard
  reset + restore the two seeds, launch with the staged band (build brief §3).

## 3. Phase C — a world to wander (design first)

Merges `FEELING_AND_NAMING_DESIGN` §10 (Ric 10-07: "it shouldn't be a list"),
`ORRIN_WORLD_DESIGN_2026-07-18` §3 (internet as houses), memory `project_internet_as_world`.

| # | Item |
|---|---|
| C0 | **Write the Wandering design doc** (pages as places, links/terms/unknown words as roads, curiosity picks, trail, satiety stops; arrival as signal) |
| C1 | Keep roads: fetched pages retain links and defined terms (today discarded) |
| C2 | Wander step: curiosity-chosen next road, trail, interest-based stopping; lists become starting points only |
| C3 | World root ≠ his own repo; `_WORLD_WATCH_DIRS` populated with safe sources: `/usr/share/dict/words`, man pages, machine facts |
| C4 | Consent tiers (Ric's decision): website repo, personal folders — closed by default, opened folder by folder |

## 4. Phase D — a structured mind (one migration, not three)

Merges `FEELING_AND_NAMING_DESIGN` F2–F5, Run 11 backlog §4 T1 stages 2–4 + T2
(`RUN11_IMPLEMENTATION_PLAN` Slice 1), and `THOUGHT_OBJECT_SPEC` amendments.

| # | Item |
|---|---|
| D1 | Shared lexicon seed (10–15 core feeling words + background language; license check) + attention-gated naming via `introspection.felt_affect` |
| D2 | Vocabulary as its own semantic store: word hubs, recently-met buffer, dream consolidation; `vocabulary.json` populated (words met while wandering, C) |
| D3 | Working-memory records (feelings first, then observations/intents/findings) with a text shadow; migrate the ~12 string readers; drop the shadow; T2 world events enter as structure |
| D4 | Ric-labeling channel + miss review; labeling → `regulation.py` damping, measured |
| D5 | **The DMN branch** `claude/orrin-dmn-equivalence-zzlw5q` (Sept 27–28, ~730 lines, "Run 12.5" gate), split three ways (Ric, 2026-10-07): **(a)** ToM timing bug fix → cherry-picked in Phase B (B19); **(b)** state awareness (energy shift, felt absence, ToM misread offered only *when it shifts or persists*) → re-land with D1 naming, as structured records; **(c)** the default-mode → workspace wiring → re-land **after** B1/B3 and Phase C, so mind-wandering replays *world* memories (what he read, the wander trail) rather than his logs, and its routes can go outward (chase a loose thread, `find_unexpected_link`, imagine a next step = F2) not only to `narrative_update`/self-reflection. Today its fragments are templates ("That unfinished thing — {goal} — surfaces again") fed by self-talk |

## 5. Phase E — continuous time (after D's records exist)

`CONTINUOUS_TIME_DESIGN_2026-10-04`: CT-B.0 StateHub (single state owner) → CT-B
interruptible stream → CT-C activities with duration (+ ablation-retire clamps).
CT-A already moved to B12.

## 6. Phase F — accelerators & self-checks

| # | Item | Source |
|---|---|---|
| F1 | 2.0 `origin` field (cheap; may pull earlier, overlaps D3 provenance) | `RUN12_IMPLEMENTATION_PLAN` Layer 2 |
| F2 | 2.1 prospection / means-end in goal origination | same |
| F3 | 2.2 accelerators: passion, play, anger | same |
| F4 | 2.3 self-checks: source epistemology, self-testing, audience, counterfactual regret | same |
| F5 | 2.4 reasoning ratchet (design note) | same |
| F6 | Creativity Issue D / N2: drain-fast/recover-slow symmetry from demand-relief learning | `CREATIVITY_NOVELTY_PROPOSAL`, `RUN11_IMPLEMENTATION_PLAN` 2C |
| F7 | Creativity Issue B re-check: audit the 4 remaining `_LLM_TOOL_CALLERS` (tool-use stays, understanding migrates) | same |
| F8 | Quality grounding soundness passes on sources of good #2–5 | `QUALITY_GROUNDING_DESIGN` |

## 7. Phase G — the Predictive Core program, and evidence

| # | Item | Source |
|---|---|---|
| G1 | Predictive Core (generative-model/error loop), absorbing Grounded Cognition Phase 4B fork + Phase 5 hierarchical skills and the novelty-drive root fix | `RUN11_BACKLOG` §11, `GROUNDED_COGNITION_IMPLEMENTATION_PLAN` |
| G2 | Decay-authority sweep (affect core; deferred from Run 11 L1 task 3) | `RUN11_IMPLEMENTATION_PLAN` |
| G3 | Benchmarks B8–B18 (offline claims-vs-evidence battery) | `RUN11_BACKLOG` L4 |
| G4 | Butlin-14 experiment hooks (E1/E3/E7a run on flags today; rest need hooks) | `BUTLIN14_EXPERIMENTAL_MATRIX` |

**Verification only (no build):** Core Architecture T1.G closure (Run 13 effectively
is it; score in A1), **T0.5 exemplars (Ric authors)**, TE.0 measurements;
Companion & Presence staged verification (built 07-10, never staged); desktop builds on
real machines.

## 8. Overlaps merged (so nothing gets built twice)

| Merged item | Was in |
|---|---|
| D3 working-memory records | Feeling F4 · Run 11 T1 stages 2–4 · Run 11 T2 · Thought Object spec §5 |
| Phase C wandering | Feeling §10 · ORRIN_WORLD_DESIGN §3 · internet-as-world memory |
| G1 Predictive Core | Run 11 §11 · Grounded Cognition 4B/5 · novelty-drive root cause (D3 interim) |
| B12 CT-A | Continuous Time CT-A · Run 13 item 5 detector |
| B1/B2 | Feeling F0/F1 · Run 13 deep-read fixes 3 |

## 9. Parked on purpose / not code

Native-LM Phase-2 schooling (multi-month GPU arc), vector cortex, Seam #4
developmental-arc fork (parked: coherent-but-adult), desktop signing/notarization and
auto-update hosting (needs Apple Developer + Windows certs, hosting), old June stash on
`convergence-layer` (inspect, then drop).

## 10. Decisions only Ric can make

1. **T0.5 exemplars:** write the positive quality exemplars (blocks the shared predicate's calibration).
2. **World consent tiers** (C4): website repo / personal folders, open or closed.
3. **Lexicon source** (D1): hand-curated seed (recommended) vs a published list.
4. **DMN branch** (D5): merge, re-land through records, or drop.
5. **Phase order after B:** C (wander) before D (structured mind) is recommended, since
   wandering feeds the vocabulary.

## 11. Supersedes (archive at finalization)

Open-item lists of: `RUN11_BACKLOG_2026-07-19`, `RUN11_IMPLEMENTATION_PLAN_2026-07-19`,
`RUN12_IMPLEMENTATION_PLAN_2026-07-21` (Layer 2), `CREATIVITY_NOVELTY_PROPOSAL`,
`QUALITY_GROUNDING_DESIGN` (sequencing), `GROUNDED_COGNITION_IMPLEMENTATION_PLAN`
(4B/5), `MASTER_STATUS_2026-10-04` (replace with a status line pointing here). Design
reasoning in each stays authoritative.
