# Orrin bug list

**The plan says where he's going; this list says what's broken.**
Plan: `POST_RUN13_MASTER_PLAN_2026-10-07.md`. Built 2026-12-23 from every run write-up
(June 16 → Run 14), then checked against the code at `cca769f` and the Run 14 capture.

**Rules**
- One line per bug. Update it after every run (it is a step in the `run-analysis` skill).
- A bug leaves the open list only when a run or a test proves it fixed. "Built" is not "fixed".
- Statuses: **open**, **built** (code is in, no proof yet), **fixed** (proof named), **accepted** (Ric's call).
- "First seen" is the earliest write-up that mentions it. Run 14 numbers are from
  `demo_runs/2026-11-03-run/` unless a line says otherwise.

## 1. The ones that matter most, in order

| # | Bug | First seen | Status | What proves it fixed |
|---|---|---|---|---|
| 1 | **He can't feel his body.** `resource_self_monitor.py` waits for four vitals to settle, but `read_vitals()` never supplies the fourth (`latency_ms`), so he stays in "infancy" and reports "clear": 14,879 of 14,879 readings, through 103 memory spikes over 2.2 GB. The tests feed latency by hand, so they pass. | 06-18 | **built 2026-12-23** | `somatic_infancy` false; `body_converged` 1.0; some states other than "clear" in Run 15. (The test through the real `read_vitals()` exists.) |
| 2 | **Drives are relieved by activity, not results.** `substrate.py` lowers a drive because a function ran, scaled by reward with a floor of 0.1. `leave_note` relieves connection whether or not anyone reads it. | 06-17 | **built 2026-12-24** | A drive falls only when its outcome happened; the same function with no outcome leaves it up. In the next life: `drive_expectations.json` has rows, and connection falls only after a person writes |
| 3 | **Most of his completed goals are one self-made template.** "Strengthen SOCIAL / TECHNICAL / … symbolic reasoning" is 240 of 395 counted closures and 83 of 254 completed-goal records (Run 13: 8 of 184). In the record inspected, two steps, no milestones: look outward once, write one line down. Not in the Run 14 verdict. Source: `symbolic_cognition.py` `generate_goals`. | Run 14 (as a share) | open | No title over 5 % of closures; closing one requires the domain's score to have moved |
| 4 | **Two habits take 45 % of his choices.** `repair_contradictions` 24.6 % + `narrative_update` 20.4 %, while `generate_intrinsic_goals`, `seek_novelty` and `look_around` are inhibited. A different habit has taken over in most runs. | Run 2 (as a pattern) | open | No single function over 15 %; the three outward ones actually run |
| 5 | **Too little about his world gets in.** World findings are 7.3 % of long memory. `research_topic` does nothing ~86 % of the time (B7), and all 37 failed research goals died on "no URLs to fetch". | Run 3 | search failures built, see below; the rest open | World share ≥ 25 %; research no-op < 20 % |
| 6 | **Junk words become concepts, topics and opinions.** ~25 of 60 concepts are junk, including his own safety wrapper (`external`, `untrusted`, `source`). Half the neighbour topics are sentence fragments. Opinion topics include `lightly`, `valueerror`, `behind`, `actually`. | 06-16 | open (B4) | 0 junk concepts; 0 wrapper tokens; opinion topics are real subjects |
| 7 | **His core values are being overwritten with junk.** "growth" is now "growth, without suppressing routine" with the last part repeated 12 times, and that text went out as a Wikipedia search. Values like "look outward-driven impasse signal rises" sit beside "honesty". `value_evolution.py:271` adds the phrase each time without checking whether it's already there. Not in the Run 14 verdict. | Run 14 (one junk value since 07-18) | **built 2026-12-23** | In Run 15: no repeated phrase in any value; no value made of signal or function names |
| 8 | **What he learned doesn't change what he does.** Answers informed 1 decision and changed 0: the only route compared facts about the world with definitions of his own functions. | Run 13 | **built 2026-12-24** | In a real life: knowledge-changed decisions > 0, audited by hand, and better than the pick without the knowledge. (The learning gate, E9 and E6, passed on held-out for two routes: `NEXT_RUN_TESTS.md`.) |

### Causes traced (2026-12-23, by replaying Run 14's data through the current code)

**#1, the body.**
- `read_vitals()` promises `latency_ms` and never returns it. Nothing else supplies it, so the
  fourth band is never created, and `in_infancy()` needs all four.
- The number already exists: `think_module.py` puts `last_cycle_duration` in the context.
- Replay of 14,672 rows. As built: infancy never ends, "clear" every time. With the time between
  rows standing in for latency: infancy ends at row 293, then heavy 208, sluggish 411,
  strained 270, spacious 2. Stressed in 5.5 % of cycles, longest streak 16, so it doesn't
  swing to constant distress.
- Second broken wire: `introspection.py:299` reads `body_sense["states"]`, but the key is
  `body_states`. "Overwhelm" would stay deaf even with the first wire fixed.

**#7, the values.** Four faults in a chain, plus a separate source of junk:
- *Contentment reads as conflict.* `goal_competition.py` scores a conflict as the average of two
  drive strengths. High motivation and high stability came out as "urgency vs. routine" at 0.75 or
  more in 97 % of Run 14's cycles, and 0.75 is the level that triggers a rewrite.
- *The wrong value is chosen.* "stability" has no hint words, and the hint "useful" doesn't match
  the value "usefulness". Everything scores 0, so the first value in the list, "growth", wins.
- *The phrase is added without a check* (`value_evolution.py:271`), at most once every 90 minutes: 12 times.
- *It spreads.* `wikipedia_search.py` falls back to the first core value as a search topic.
- *Why only now:* Run 14 is the first captured life in which `propose_value_revision` ran (108 picks;
  0 in Runs 12 and 13).
- *The other junk values* come from `derive_core_value()`, which names a value after the strongest
  cause-and-effect link ("look outward-driven impasse signal rises").
- *It outlives him.* `reset_orrin.py` keeps `core_values`, so the next life is born with all of this
  unless the live file is cleaned too.

**What was built for #1 and #7 (2026-12-23).**
- *Body:* `read_vitals(context)` supplies the last cycle's duration, `introspection.py` reads
  `body_states`, and `resource_history.jsonl` logs `latency_ms`. A 40-cycle isolated life had
  latency arriving from cycle 2. Tests: `test_felt_body_live_wire.py`.
- *Side effect to watch in Run 15:* the introspection reading was dead, so "clear" now also
  leans his perceived state toward confidence and exploration, as that code always intended.
- *Values:* a satisfied stability drive no longer counts as opposition when a value is up for
  revision; values are matched by word root and left alone if nothing matches; a value carries at
  most one added clause; no value is minted from a causal link. Tests: `test_core_value_integrity.py`.
- *Before Run 15, on Orrin's machine, with him stopped:* `python3 scripts/clean_core_values.py`,
  then again with `--apply`. Rehearsed on a copy of Run 14's file: nine values become the four seeds.

**#5, research that finds nothing (traced and fixed 2026-12-23; no run yet).** 39 of 229 research goals failed on
"no URLs to fetch" (37 in the verdict). Two causes in the search step, and one separate:

1. **Wikipedia refused the search (34 of 39).** Every query in those goals got "429 Too Many Requests".
   Research goals start in bursts, each sending 2–3 searches at once. `web_fetch._get` turns a refusal into
   `None`, the search step records it as "0 results" and finishes DONE, so it is never retried; the fetch step
   then fails 3 times on the empty list and the goal dies. The other 5 got a real empty answer.
2. **He searches with his whole question.** 58 goals sent text like "What actually is Mathematical logic,
   beyond the mentions I keep seeing? open problems". 33 of 362 results (9 %) had a subject word in the title,
   against 731 of 1,493 (49 %) for plain subjects; that one returned "Critique of Pure Reason". `goal_io.py`
   strips "Understand … more deeply" from a title but not the question templates. These count as successes.
3. **`research_topic` is picked while it is resting.** 275 picks, 39 searches. 149 picks came inside its own
   90 s limit; the rest are not traced.

**The fix.** `web_fetch._get` spaces requests to one site by 1 s across threads, rests the site after a 429/503
(5 s doubling to 120 s, or what `Retry-After` asks), and raises `WebRefused`. A goal's search waits up to 45 s per
query; if nothing answers, the step is retried instead of finishing empty. A refused `research_topic` no longer
marks the topic as tried. Follow-on rounds search the subject (`subject_terms.asked_subject`). `research_topic` is not
offered while it rests. `tests/brain/test_research_survives_refusals.py`. Checked once against the real
Wikipedia from a cloud machine: refused, `Retry-After: 11`, waited, and the same search came back at 12 s. **Run 15 should show:** no goal dead on
"no URLs to fetch" beside a 429, no query starting "What actually is" or "What is there about", and no
`research_topic` pick within 90 s of the last.

**Junk subjects (Run 14, fixed 2026-12-23; no run yet).**

- **Research goals.** `_neighbour_topics` takes new subjects from sentences on pages he read, and the sentence
  pattern can start mid-clause: "He repeatedly", "may specifically", "you end up showing". Claims now count how
  often the subject is named in the reading; under 3 is dropped. On Run 14's 61 candidates this and a few word
  rules keep 25. Real ones lost: Cosmogony, Probability theory, Mean squared error. Vague ones kept: "function and evolution".
- **`wikipedia_search`.** With no thread or question it looked up his first core value: 31 good lookups, all the
  article "Growth", and 955 failed, about 805 of them "growth, without suppressing routine". It rested only after a success. It now
  picks a subject the way `research_topic` does, skips recent ones, rests after every lookup, and is not offered
  while resting.
- **Both** looked up his own events ("💔 Goal failed: …"). `topic_clean.world_subject` strips task wording and
  returns nothing when no world subject is left. `tests/brain/test_no_fragment_subjects.py`.

**Run 15 should show:** no fragment in a research title, no `[wikipedia_search] Growth`, most lookups on
different subjects, and still enough research goals (the filter is stricter, so watch for a dry pool).

**What was built for #2 and #8 (2026-12-24; no run yet).**
- *#2:* a drive falls by what the function brought: new information, a verified product or
  milestone, a real change, a person writing back. Nothing brought, nothing relieved. A message to
  someone waits 30 minutes for the reply before it counts as no relief. The measured drop goes to
  `demand_expectations.record_outcome`, and what each action usually relieves is a small bounded
  term in selection. `outcome_relief.py`, `test_outcome_relief.py`.
- *#8, seven routes, each recording the choice it would have made without the knowledge:* a real
  code run is skipped on a confident predicted failure (learned by the new act `probe_code_world`);
  answers, Ric's labels and expected relief in selection; a confirmed answer closes its question
  and its unknown terms go next; an answer predicts what the next text will mention; an answer is
  said when Ric asks. A stored fragment is not treated as an answer (7 of Run 14's 58 pass).
- *Left alone:* `runtime_coupling/demand_engine.py` keeps a separate "social" drive that still
  falls 0.15 for speaking or leaving a note.

## 2. Open

### Goals and planning
| Bug | First seen | Run 14 evidence | Proof |
|---|---|---|---|
| A finished aspiration-named goal is re-minted and re-closed | 06-17 | 'understand the world more deeply' 28×; 29 repairs | 0 repairs |
| Goals close too fast to mean much | Run 4 | median 60 s (Nov 3), 43 s (Nov 2) | median rises, and closures carry a result |
| The goal model rarely reaches the loop (`goal_model_hydrated`) | Run 5 (0.2 %) | 1.5 % of cycles, with a goal committed in 100 % | > 50 %, or delete the gauge |
| "Make things" never finishes anything | Run 14 | 75 generated, 59 attempted, 0 completed | ≥ 1 completed |
| Follow-on rounds run too long (B5) | Run 13 | max round 7 | ≤ 4 |
| Goals daemon goes silent (B6) | Run 9 | 61 min | ≤ 30 min |
| "Characterize" goals flood the goal log (B11) | Run 13 | 42.6 % of rows | < 5 % |
| Stuck-step alarms are mostly ignored | Run 6 (17 % honored) | 26 of 69 honored (38 %) | > 80 %, or fewer false alarms |

| Goals complete with none of their own milestones met | Run 14 | 20 of 85 completed goals that had milestones | 0 |

### Making and playing
| Bug | First seen | Run 14 evidence | Proof |
|---|---|---|---|
| **His Python tool only runs prewritten scripts.** One prints "Orrin is exploring:" and the goal title, the other "Exploring:" and the topic (`tool_runner.py`). Nothing he runs depends on what he wants to find out | Run 14 (found by Ric) | 9 runs, all failed before starting (see §3) | scripts whose code differs with the question, and whose output he uses later |
| **The other sandbox can't fail.** `produce_and_check.py` picks one of five fixed templates by keyword, and each asserts something already known to be true. It earns making credit and closes "understand" goals | Run 14 (found by Ric) | 30 of 30 passed; logic proved De Morgan's laws 11 times. "Understand function and evolution" was checked with a gcd and a sort | some checks fail; the check is about the goal's own claim |

### Reward and learning
| Bug | First seen | Run 14 evidence | Proof |
|---|---|---|---|
| Most delayed rewards are thrown away unresolved | Run 5 | 348 of 500 resolved rows are "pruned" (70 %) | < 30 % |
| Rules in use are decayed as idle. The idle clock reads `rule_firings.jsonl`, which holds 1 row; reinforcing a rule never writes to it | Run 14 | top rule decayed as "18.1 weeks idle" | no rule hit this life is called idle |
| Most rules never fire | Run 5 (70 %) | 56 of the 61 live rules are at 0 hits, counted across all lives (22 more are already retired) | < 40 %, or prune them |
| Attention weights stay at the floor | Run 3 | highest weight 0.04; most at the 0.01 floor | spread above the floor |
| His predictions are poor | Run 4 | mean mismatch 0.64, same as Runs 4–6 | falls over a life |
| A rule can't be retired for being idle. `rule_forgetting.py` stops the decay 0.01 above the line that retires it, so that branch never runs. Rules do get retired other ways (22 so far) | 06-17 | 0 idle retirements | a test that a long-idle rule retires |
| Attention learning and rule verification score the last function's reward against this cycle's context | Phase B build | not re-checked | a test that lines the two up |

### Feelings and pressure
| Bug | First seen | Run 14 evidence | Proof |
|---|---|---|---|
| Valence barely moves (B26) | Run 13 (0.58–0.71) | **0.597–0.727** over 14,670 cycles; see §5 | range ≥ 0.3 |
| `allostatic_load` is always 0. It arms above resource deficit 0.60, and fatigue peaked at 0.27 | 06-29 | 0.000 all life | moves under real load. Fix #1 first: a body that always says "clear" lowers that deficit |
| Avoidance breaker fires too often (B10) | Run 12 (66 %) | 33.4 % of cycles | < 10 % |
| Inhibition pumps frustration (B9) | Run 13 (~170/h) | 621/h, each tiny (+0.003) | falls sharply |
| Tension detector finds nothing | Run 6 | 0 tensions | > 0 when goals conflict |
| Contentment also counts as conflict in the per-cycle loop. `apply_drive_tensions` raises uncertainty every cycle, and after 6 cycles lowers motivation and stability. Left alone on purpose: with stability removed, the top conflict becomes curiosity vs. usefulness in 94 % of cycles, so the same push-down would land on curiosity | 2026-12-23 | "urgency vs. routine" was the top conflict in 92 % of cycles, recomputed from telemetry | needs a design; top conflict varies over a life |

### Mind and memory
| Bug | First seen | Run 14 evidence | Proof |
|---|---|---|---|
| What he knows about cause and effect is about himself | Run 3 (252 of 258) | 487 of 500 links; the graph is full | world share ≥ 25 % |
| His reflections repeat one sentence | Run 5 | 1,374 of 1,574 (87 %) | < 10 % |
| His most-mentioned entity is the computer he runs on | Run 4 | 2,935 mentions; next is 99 | host kept out of the world graph |
| Most entities have no type | Run 3 (64 %) | 219 of 375 unknown (58 %) | < 20 % |
| Long memories carry almost no tags | Run 3 | 18 of 1,254 | > 80 % |
| Dreams consolidate nothing | 06-25 | the consolidation and recombination fields were empty in all 8 logged dreams | non-empty in most |
| Proper-noun page titles pass the concept cleaner | Phase B build | not counted separately | 0 |

### Speech and identity
| Bug | First seen | Run 14 evidence | Proof |
|---|---|---|---|
| He answers people with his own search logs | 06-18 | "how are you" → "I searched myself for…" | no log text in replies |
| The language model's tokenizer drops letters (W, Q, G, T, q, z) | Run 13 | not re-measured; needs a vocab fix and a retrain | round-trip test on every letter |
| Final words and identity text are debug scaffolding | 07-02 | no natural death; the mid-life record opens "I am [symbolic] Orrin (AI): role=self; version=v3" | readable final words at a natural death |
| One answer keeps recurring | Run 13 (1,546×) | 1,327× | ≤ decision windows |

### Machine and measurement
| Bug | First seen | Run 14 evidence | Proof |
|---|---|---|---|
| Memory spikes with no known cause | 06-24 | 103 over 2.2 GB; hourly peak 1.2 → 3.7 GB | cause named; peak flat |
| `score_life.py` misreads daemon silence (live and compacted log only) | Run 14 | said 21.2 min, really 61.0 | matches the `[step_exec]` lines |
| Orrin dies if the app hosting his terminal closes | Run 14 | killed at 23.9 h of 27.8 h | next life runs in its own terminal and dies naturally |
| The regulator calls `reflect_on_cognition_rhythm`, which needs the LLM, when the LLM is off | Run 14 | 10 "missing prompt" errors | 0 |
| Wikipedia search gets rate-limited | Run 14 | 13 "too many requests" errors | backs off; 0 repeats |
| Refractories and the saturation alarm count cycles, not time | Phase B build | not re-checked | uses seconds (Phase E) |

## 3. Built, not proven yet

| What | First seen | What's in the code now | Proof needed |
|---|---|---|---|
| **Python tool dead during a locked run** (found by Ric): it wrote its script into `brain/`, which the run lock makes read-only. 9 of 9 failed with "Permission denied". A quote in a goal title also broke the second script | Run 14 | the script goes in a scratch folder (`sandbox_runner.py`); titles are quoted safely; `test_python_tool_under_run_lock.py` | successful runs, 0 "Permission denied", in a locked life |
| **"Leave Ric a note" goals closed with no note** (found by Ric): of 10 completed, none had left one. Two closed on a sandbox maths check, eight on a summary filed only in his own ledger | Run 14 | only a delivered note, for that goal and about its topic, closes one (`note_goals.py`); the plan is now to leave the note, from a finding on that topic. Replayed on Run 14's memory, all 10 get an on-topic note; `test_note_goals.py` | every completed note goal has its note in `outbox/notes.json` |
| He left you the same note over and over | Run 14 | 211 sent, 26 different. A finding already in the outbox is skipped for the next one, or no note is sent; no note goal is made for a finding already told (`leave_note.py`); `test_notes_do_not_repeat.py` | no finding in `outbox/notes.json` twice |
| **Paid for goal closes that were refused**: the completion signal went out before the check | Run 14 | 40 refused closes were rewarded, beside 156 real ones; the signal now comes after the check; `test_refused_close_pays_nothing.py` | no completion signal in a cycle whose close was refused |
| **He never noticed his own broken tools**: nothing read `incidents.jsonl`, and a tool that returned `success: False` was logged as a success | Run 14 | the second identical failure in a row rests the tool (1 h, then 2, 4, 6), he gets a working-memory entry, and the failure review writes one memory per repeated error (`incident_review.py`). At Run 14's times, 9 tries become 4 | a standing fault is tried ≤ 6 times in a life, and appears in the failure review |
| **You couldn't read him**: no plain record of an hour | Run 14 (Ric's request) | `brain/data/diary.txt`, one entry per finished hour, translated from records he already keeps (`diary.py`); `scripts/read_diary.py` makes it for any captured run; nothing in him reads it back | an entry for every hour of Run 15 |
| Appraisal reacting to his own alarm text (B2) | Run 13 | built | something must record which text caused a change |
| Reason for death mislabelled "operator_stop" (B18) | Run 11 | built | a natural death that says "lifespan" |
| Reply uses this turn's read of the person (B19) | Phase B build | built | ToM timestamp before the reply |
| Evaluator credits only later, real completions | Run 4 | `evaluator_daemon.py` checks order and effect | an ordering check on a life's data |
| A refused completion is no longer recorded as done | Run 4 | `goals.py` `maybe_complete_goals` guard | a test that a refusal isn't archived |
| Long-form plans gather before composing | Run 5 | `goal_comprehension.py` | a long-form goal that finishes |
| Research steps need research-type memory growth | Run 5 | `env_snapshot.py` | no research goal closes with no finding |
| Autobiography chapters every 2–8 h (was 26 h) | 06-17 | `autobiography.py` | ≥ 3 chapters in one life |
| Survival goals no longer recruited over and over | 06-25 (627×) | refractory in `survival_goals.py` | ≤ 1 open per alert |
| Self-audit no longer repeats hourly | Run 6 | monthly in `map_territory_audit.py` | one report per finding |
| Problem-refocus only claims recovery after a check passes, and remembers repeats | Run 6 | `recovery_probe` and `bump_recurrence` in `problem_refocus.py` | a recovery claim matched to a passing check |

## 4. Fixed, with proof

| Bug | First seen | Proof |
|---|---|---|
| One rule soaking up hits every cycle (B24) | Run 5 | Run 14: at most 0.73 hits per cycle. **The verdict's red is a misreading; see §5** |
| One goal holding all his attention (99.9 %) | Run 5 | Run 14: top goal 46.3 % |
| Paid for code he can't write | Run 9 | Run 14: 8 picks, reward 0.000 (B8/B21) |
| Memory full of his own logs (74 %) | Run 13 | Run 14: 4.1 % |
| Reuse with nobody reusing it (14 % had a citer) | Run 13 | Run 14: 549 of 549 have a citer |
| Aspiration value stuck at 0.9999 | Run 13 | Run 14: 0.7725 |
| Write-back pushing motivation nonstop | Run 4 | Run 14: 19.2 % of cycles, 0 % motivation (B25) |
| Satiety closures never counted | Run 5 | Run 14: 38 counted |
| Goal cooldown shared by every goal | Run 5 | per goal in `goal_execution.py`; Run 14 skips are counted |
| Attention weights falling to zero | Run 3 | Run 14 minimum is the 0.01 floor (still low; see §2) |
| Speech intent blank | Run 13 | Run 14: 0 of 44 (B27) |
| Private log lost most of a life | Run 13 | Run 14: birth to death (B22) |
| Memory log growing forever | June | Run 14: rotated segments; `memory/wal.py` keeps 8 |
| Computer sleep unnoticed | Run 12 | Runs 13 and 14: 0 suspensions |
| Hangs at shutdown | Run 11 | Runs 12 and 13 exited cleanly |
| Test lives overwriting the trained model | Run 14 | `tests/brain/test_data_dir_isolation.py` |
| Failure reasons logged as `['?','?']` | 06-25 | Run 14: all 65 goal failures carry a real reason |
| Phantom action debt | 06-18 | peak 2,251 → 5 |
| Two copies running at once | 06-19 | not seen in Runs 1–14 |

## 5. Corrections to the Run 14 verdict

Found while checking this list. The verdict file itself has not been edited.

- **B24 is green, not red.** `reset_orrin.py` keeps `symbolic_rules.json`, so `hits` adds up
  across every life since June 30. The top rule went 100,591 (Run 12) → 110,813 (Run 13)
  → 121,552 (Run 14): 0.66 per cycle in Run 13 and at most 0.73 in Run 14, against a pass
  line of 1. The 7.2 and 8.29 figures divided the all-lives total by one life's cycles.
- **B26 is red, not a thin green.** It was scored on `0.13–0.46` from 30 log samples. The
  gauge Run 13 used (`valence` in telemetry) has 14,670 rows: 0.597–0.727, the same
  narrow band as Run 13.
- **The knowledge graph holds 375 entities, not 3.** Three is the number of top-level keys.

The gate result doesn't change: feed and memory were red without these.

**Not bugs after all** (second pass, 2026-12-23):
- The signal→function map having no negative values (F3). Each value is an average reward,
  and a failure lowers it. Run 14's values run from 0.10 to 0.64, so it does tell them apart.
- `consolidation_queue.json` and `proposed_goals.json` being empty. The first is a queue that
  gets drained; the code resets the second to empty on purpose.

Second pass result: no fix is waiting on another branch, and `main` has had no fix for an open
bug since Run 14.

## 6. Accepted (Ric's call)

- `submit_finetune_job` and `run_pipeline` stay selectable.
- Self-records that aren't commentary stay in long memory (2026-11-02).
- Waiting on Ric: two golden exemplars that are word-for-word `research_topic` memos.

## Next: a labeling channel (Ric, not started)

A way for Ric to mark what Orrin did as good, wrong or pointless, and for that to change
what he does. Waits until the diary and the incident wiring are in and Ric is reading the
diary regularly: the lines he wants to mark there should decide what the labels are.

## 7. Not checked

Reported in older runs and not verified against today's code. Check one before working on it.

- "Evaluating myself makes stuck fade" as a self-soothing link (Run 6).
- Rules written by internal peers that spawn at death (Run 5).
- What a person says turning into one of his goals (Run 4).
- Different counters disagreeing on completions (07-15).
- Notes to people sitting undelivered in the outbox (Run 3).
- Templated questions, and questions closed but not answered (Run 11).
- Investigation report items F5–F10 (Phase B build).
- `symbolic_plans.json` is always empty (06-25; empty again in Run 14, cause not traced).
