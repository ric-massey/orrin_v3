# Orrin's voice, in four steps (2026-12):
#   1. templates say real things — diary lines about events ("I tried to write
#      code 16 times, it wouldn't let me") and asking what a thing is ("What's
#      inception?"), with the answer kept;
#   2. what he says is recorded as (thought -> sentence) practice pairs;
#   3. the transformer: a tokenizer that can spell, practice trained with the
#      loss on the sentence only, a checkpoint that survives saves and lives;
#   4. the gate measures held-out practice and opens on its own.
import json

import pytest

import brain.cognition.language.conditional_render as cr
import brain.cognition.language.diary as diary
import brain.cognition.language.native_lm as nlm
import brain.cognition.language.practice as practice
import brain.cognition.language.tokenizer as tokmod


@pytest.fixture()
def lang(tmp_path, monkeypatch):
    """Every language store under tmp_path."""
    monkeypatch.setattr(diary, "_LOG_FILE", tmp_path / "diary_log.jsonl")
    monkeypatch.setattr(diary, "_CURSOR_FILE", tmp_path / "diary_cursor.json")
    monkeypatch.setattr(diary, "_IMPOSSIBLE_FILE", tmp_path / "action_impossibility.json")
    monkeypatch.setattr(diary, "_ANSWERED_FILE", tmp_path / "answered_questions.json")
    monkeypatch.setattr(diary, "_PAGES_FILE", tmp_path / "diary_pages.jsonl")
    import brain.cognition.language.acquisition as acq
    monkeypatch.setattr(acq, "_NARRATION_PAIRS_FILE", tmp_path / "narration_pairs.jsonl")
    monkeypatch.setattr(acq, "_FELT_FILE", tmp_path / "felt_experience.txt")
    monkeypatch.setattr(acq, "_last_narrate", 0.0)
    monkeypatch.setattr(cr, "_PAIRS_FILE", tmp_path / "narration_pairs.jsonl")
    import brain.symbolic.symbolic_dictionary as sd
    monkeypatch.setattr(sd, "DICT_FILE", tmp_path / "symbolic_dictionary.json")
    monkeypatch.setattr(sd, "_populated", True)
    return tmp_path


def _blocked(path, n, reason="no LLM body available — code writing needs the LLM tool"):
    path.write_text(json.dumps({"decide_to_write_code": {
        "reason": reason, "ts": 100.0, "consecutive": n, "since": 1.0}}), encoding="utf-8")


# ── 1. diary lines ────────────────────────────────────────────────────────────

def test_blocked_action_becomes_a_diary_line_with_its_count(lang):
    _blocked(lang / "action_impossibility.json", 16)
    entry = diary.next_entry("narrator")
    assert entry and "write code" in entry["line"] and "16" in entry["line"]
    assert "let me" in entry["line"]
    assert "decide_to_write_code" not in entry["line"]          # never the function name
    assert diary.next_entry("narrator") is None                  # told once
    assert diary.next_entry("speaker") is not None               # each consumer has its own cursor


def test_blocked_action_is_told_again_only_once_it_grows(lang):
    f = lang / "action_impossibility.json"
    _blocked(f, 9)
    assert diary.next_entry("n")
    _blocked(f, 11)
    assert diary.next_entry("n") is None
    _blocked(f, 14)
    assert "14" in diary.next_entry("n")["line"]


def test_answer_is_quoted_only_when_it_is_a_whole_sentence(lang):
    (lang / "answered_questions.json").write_text(json.dumps([
        {"question": "What actually is Allopurinol, beyond the mentions I keep seeing?",
         "answer": "Allopurinol is a medication used to decrease high blood uric acid levels",
         "ts": 1.0},
        {"question": "What actually is how memory works in the brain, beyond the mentions I keep seeing?",
         "answer": "corrupted by physical damage to areas of the brain that are associated",
         "ts": 2.0},
        {"question": "What actually is He repeatedly, beyond the mentions I keep seeing?",
         "answer": "He repeatedly did something", "ts": 3.0},
    ]), encoding="utf-8")
    first = diary.next_entry("n")["line"]
    assert "Allopurinol" in first and "uric acid" in first
    second = diary.next_entry("n")["line"]
    assert "how memory works in the brain" in second and "corrupted" not in second
    assert diary.next_entry("n") is None                          # junk topic is not told


def test_unsayable_function_names_are_skipped():
    assert diary.act_phrase("decide_to_write_code") == "write code"
    assert diary.act_phrase("compose_v2_section") == ""            # digits: not a plain phrase
    assert diary.render({"kind": "blocked", "act": "x_9_y", "tries": 5}) == ""


def test_narrator_writes_diary_lines_not_hard_to_name(lang):
    import brain.cognition.language.acquisition as acq
    _blocked(lang / "action_impossibility.json", 16)
    line = acq.narrate_experience({"perceived_affect_state": {"curiosity": 0.5}})
    assert "16" in line and "write code" in line
    rec = json.loads((lang / "narration_pairs.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert rec["thought"]["intent"] == "diary"
    assert rec["thought"]["facts"]["tries"] == 16
    pages = (lang / "diary_pages.jsonl").read_text(encoding="utf-8")
    assert '"voice": "template"' in pages


def test_narrator_says_nothing_rather_than_hard_to_name(lang, monkeypatch):
    import brain.cognition.language.acquisition as acq
    import brain.control_signals.signal_summary as ss
    monkeypatch.setattr(ss, "describe_dominant_signal", lambda p: "something present but hard to name")
    ctx = {"perceived_affect_state": {"x": 0.5}, "last_decision": {"picked": "look_around"}}
    assert acq.narrate_experience(ctx) == ""


# ── 1. asking what a thing is, and keeping the answer ─────────────────────────

def test_inception_conversation_end_to_end(lang, monkeypatch):
    from brain.cognition import term_learning as tl
    from brain.utils.nlp_model import parser_available
    if not parser_available():
        pytest.skip("requires spaCy en_core_web_sm")
    import brain.cognition.concept_memory as cm
    import brain.cognition.knowledge_graph_core as kgc
    monkeypatch.setattr(tl, "TERM_QUESTIONS_FILE", lang / "term_questions.json")
    monkeypatch.setattr(kgc, "KNOWLEDGE_GRAPH_FILE", lang / "knowledge_graph.json")
    monkeypatch.setattr(cm, "_CONCEPTS_PATH", lang / "concepts.json")
    cm._invalidate()
    from brain.symbolic.symbolic_dictionary import define
    from brain.think.speech_generator import generate_speech
    aff = {"core_signals": {"curiosity": 0.5}}

    def say(text, n):
        return generate_speech(text, "", aff, {"cycle_count": {"count": n}})
    assert "What's inception?" in say("inception?", 1)
    assert "inception is" in say("a movie about dreams", 2)
    assert "movie" in define("inception")
    kinds = [json.loads(ln)["kind"] for ln in (lang / "diary_log.jsonl").read_text().splitlines()]
    assert kinds == ["asked", "taught"]
    assert "movie" in say("what is inception?", 3)
    pairs = cr.practice_pairs(held_out=False) + cr.practice_pairs(held_out=True)
    assert any("inception" in s.lower() for _, s in pairs)          # practice recorded as he talks
    cm._invalidate()


# ── speech-builder fixes found on the way ─────────────────────────────────────

def test_reply_keeps_its_period_and_capital_i():
    from brain.think.speech_builder import build_reply
    r = build_reply({"response_type": "diary", "tone": "neutral", "length": "medium",
                     "primary": "I tried to write code 16 times, it wouldn't let me."}, {"topics": []})
    assert r.endswith("let me.")
    assert "Honestly, i " not in r


# ── 2. practice pairs ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("junk", [
    'Something relevant — Working memory summary: - Spoke: "x" (felt neutral) {action}',
    "In a more general sense: Rics-MacBook-Air-3.local (tool): 24.5.0; load_1m=2.",
    "I learned something: Wikipedia/Logic: Logic is the study of correct reasoning.",
    "say express_state curiosity about the thing",
    "ok",
])
def test_run14_junk_is_never_practised(junk):
    assert not practice.fit_to_practise(junk)


def test_plain_sentences_are_practised():
    assert practice.fit_to_practise("I tried to write code 16 times, it wouldn't let me.")
    assert practice.fit_to_practise("What's inception? I don't know it yet.")


def test_practice_pairs_split_is_stable_and_disjoint(lang):
    import brain.cognition.language.acquisition as acq
    for i in range(60):
        acq._append_narration_pair({"intent": "diary", "facts": {"event": "read"}},
                                   f"I read some of book number {chr(97 + i % 26)}{chr(97 + i // 26)}.")
    train = cr.practice_pairs(held_out=False)
    held = cr.practice_pairs(held_out=True)
    assert train and held
    assert not ({s for _, s in train} & {s for _, s in held})
    assert all(p.startswith("<say diary") for p, _ in train)


def test_serialized_diary_thought_carries_its_facts_and_render_must_keep_them():
    t = diary.thought_for({"kind": "blocked", "act": "decide_to_write_code", "tries": 16})
    prefix = cr.serialize_thought(t)
    assert "write code" in prefix and "16" in prefix
    assert cr._reconstruction_ok(t, "I tried to write code 16 times and it refused.")
    assert not cr._reconstruction_ok(t, "I tried to write code 3 times and it refused.")


# ── 3. the transformer ────────────────────────────────────────────────────────

_tok_available = tokmod._try_import() is not None


@pytest.fixture()
def tok_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(tokmod, "_PATH", tmp_path / "tokenizer.json")
    monkeypatch.setattr(tokmod, "_tok", None)
    yield tmp_path


@pytest.mark.skipif(not _tok_available, reason="tokenizers unavailable")
def test_tokenizer_never_drops_characters(tok_tmp):
    # A corpus with no capitals, q or z — the Run 13 vocabulary dropped them.
    corpus = ("the cat sat on the mat and looked at the hat. " * 200)
    assert tokmod.train([corpus], vocab_size=400)
    s = "What Question? Goal: The magazine has a quiz. Zebra — “ok” 42%"
    assert tokmod.decode(tokmod.encode(s)).strip() == s
    assert tokmod.sound()
    assert tokmod.eos_id() >= 0


@pytest.mark.skipif(not _tok_available, reason="tokenizers unavailable")
def test_alphabet_less_tokenizer_is_not_sound(tok_tmp):
    from tokenizers import Tokenizer, models, trainers, pre_tokenizers, decoders
    t = Tokenizer(models.BPE(unk_token="<unk>"))
    t.pre_tokenizer = pre_tokenizers.ByteLevel(add_prefix_space=True)
    t.decoder = decoders.ByteLevel()
    t.train_from_iterator(["the cat sat on the mat. " * 50],
                          trainers.BpeTrainer(vocab_size=300, special_tokens=["<pad>", "<unk>", "<eos>"]))
    t.save(str(tokmod._PATH))
    tokmod.reset()
    assert not tokmod.sound()


@pytest.mark.skipif(not _tok_available, reason="tokenizers unavailable")
def test_broken_tokenizer_is_repaired_once_the_shelf_is_big_enough(tok_tmp, monkeypatch):
    # The live organ's tokenizer drops letters and its 184 KB shelf is short of the
    # 200 KB retrain. One failed try used to end it for the whole life.
    from tokenizers import Tokenizer, models, trainers, pre_tokenizers, decoders
    import brain.cognition.language.library as lib
    t = Tokenizer(models.BPE(unk_token="<unk>"))
    t.pre_tokenizer = pre_tokenizers.ByteLevel(add_prefix_space=True)
    t.decoder = decoders.ByteLevel()
    t.train_from_iterator(["the cat sat on the mat. " * 50],
                          trainers.BpeTrainer(vocab_size=300, special_tokens=["<pad>", "<unk>", "<eos>"]))
    t.save(str(tokmod._PATH))
    tokmod.reset()
    shelf = tok_tmp / "library"
    shelf.mkdir()
    monkeypatch.setattr(lib, "_LIB", shelf)
    monkeypatch.setattr(nlm, "_CKPT", tok_tmp / "native_lm.pt")
    monkeypatch.setattr(nlm, "_tok_checked", False)
    monkeypatch.setattr(nlm, "_tok_retry_at", -1)
    tries = []
    real = nlm.train_tokenizer_on_library
    monkeypatch.setattr(nlm, "train_tokenizer_on_library",
                        lambda **k: tries.append(1) or real(**k))
    (shelf / "a.txt").write_text("A short book about Questions and Goals. " * 100)
    assert nlm.ensure_tokenizer("") and not tokmod.sound()
    assert nlm.ensure_tokenizer("") and len(tries) == 1          # same shelf: not tried again
    (shelf / "b.txt").write_text("Zebras quietly graze; the Wind turns. " * 6000)
    assert nlm.ensure_tokenizer("")
    assert len(tries) == 2 and tokmod.sound()


@pytest.mark.skipif(not _tok_available, reason="tokenizers unavailable")
def test_his_own_text_counts_toward_the_repair(tok_tmp, monkeypatch):
    import brain.cognition.language.library as lib
    tokmod.train(["the cat sat on the mat. " * 50], vocab_size=300)
    monkeypatch.setattr(tokmod, "sound", lambda: tokmod._PATH.stat().st_size > 30_000)
    monkeypatch.setattr(lib, "_LIB", tok_tmp / "library")
    (tok_tmp / "library").mkdir()
    monkeypatch.setattr(nlm, "_CKPT", tok_tmp / "native_lm.pt")
    monkeypatch.setattr(nlm, "_tok_checked", False)
    monkeypatch.setattr(nlm, "_tok_retry_at", -1)
    assert nlm.ensure_tokenizer("I read about Quartz and Zinc today. " * 6000)
    assert tokmod.vocab_size() > 300


@pytest.fixture()
def organ(tok_tmp, monkeypatch):
    """A fresh tiny organ whose checkpoint lives under tmp."""
    monkeypatch.setattr(nlm, "_DIR", tok_tmp)
    monkeypatch.setattr(nlm, "_CKPT", tok_tmp / "native_lm.pt")
    monkeypatch.setattr(nlm, "_BAK", tok_tmp / "native_lm.pt.bak")
    monkeypatch.setattr(nlm, "_model", None)
    monkeypatch.setattr(nlm, "_opt", None)
    monkeypatch.setattr(nlm, "_meta", {"steps": 0, "tokens_seen": 0, "born": None})
    monkeypatch.setattr(nlm, "_last_save", 0.0)
    monkeypatch.setattr(nlm, "_tok_checked", True)
    tokmod.train(["I tried to write code and it would not let me. I read a book. " * 100],
                 vocab_size=300)
    yield tok_tmp
    nlm.reset()


_torch_ok = nlm._TORCH and _tok_available


@pytest.mark.skipif(not _torch_ok, reason="torch/tokenizers unavailable")
def test_pair_loss_is_on_the_sentence_only(organ):
    X, Y = nlm._pair_tensors([("<say diary | blocked>", "I tried to write code.")])
    n_prefix = len(tokmod.encode("<say diary | blocked>"))
    row = Y[0].tolist()
    assert all(v == -100 for v in row[: n_prefix - 1])             # scaffold carries no target
    targets = [v for v in row if v != -100]
    assert targets[-1] == tokmod.eos_id()                          # learns to stop
    assert tokmod.decode(targets[:-1]).strip() == "I tried to write code."


@pytest.mark.skipif(not _torch_ok, reason="torch/tokenizers unavailable")
def test_practice_lowers_held_out_perplexity(organ):
    import torch
    torch.manual_seed(0)
    pairs = [(f"<say diary | write code | blocked {n} refused>",
              f"I tried to write code {n} times, it wouldn't let me.") for n in range(3, 40)]
    held = pairs[::6]
    train = [p for p in pairs if p not in held]
    before = nlm.evaluate_pairs(held)
    nlm.train_pairs(train, steps=60, batch=16)
    after = nlm.evaluate_pairs(held)
    assert after < before / 3


@pytest.mark.skipif(not _torch_ok, reason="torch/tokenizers unavailable")
def test_checkpoint_saves_atomically_and_reloads(organ):
    nlm.train_pairs([("<say a>", "I read a book.")] * 4, steps=2, batch=2)
    nlm.flush()
    assert (organ / "native_lm.pt").exists()
    nlm.flush()
    assert (organ / "native_lm.pt.bak").exists()                   # previous kept
    steps = nlm._meta["steps"]
    nlm.reset()
    assert nlm._ensure()
    assert nlm._meta["steps"] == steps                             # carried over
    assert nlm._meta["lives"] >= 2


@pytest.mark.skipif(not _torch_ok, reason="torch/tokenizers unavailable")
def test_checkpoint_from_another_tokenizer_is_archived_not_overwritten(organ):
    nlm.train_pairs([("<say a>", "I read a book.")] * 4, steps=2, batch=2)
    nlm.flush()
    nlm.reset()
    tokmod.train(["completely different words here, many of them. " * 100], vocab_size=300)
    assert nlm._ensure()
    assert nlm._meta["steps"] == 0                                 # fresh model
    assert list(organ.glob("native_lm.othertok.*steps.*.pt"))       # old one kept aside


@pytest.mark.skipif(not _torch_ok, reason="torch/tokenizers unavailable")
def test_generate_can_return_only_the_continuation(organ):
    out = nlm.generate("<say diary>", length=5, continuation_only=True, stop_at_eos=True)
    assert "<say" not in out


def test_library_holds_books_out_of_training(tmp_path, monkeypatch):
    import brain.cognition.language.library as lib
    monkeypatch.setattr(lib, "_LIB", tmp_path)
    for i in range(40):
        (tmp_path / f"pg{i}.txt").write_text(f"book {i} " * 50, encoding="utf-8")
    held = set(lib._shelf(train=False))
    train = set(lib._shelf(train=True))
    assert held and train and not (held & train)
    for _ in range(30):
        assert lib.read_text(100).split()[1] not in {f.stem[2:] for f in held}
    assert lib.held_out_text(100)


def test_library_growth_is_off_in_the_suite():
    import brain.cognition.language.library as lib
    assert lib.grow(force=True) == {"skipped": "disabled"}


def test_newborn_wipe_keeps_the_organ(tmp_path):
    from runtime.newborn import wipe_language_keep_organ
    lang_dir = tmp_path / "language"
    (lang_dir / "library").mkdir(parents=True)
    keep = ["native_lm.pt", "native_lm.pt.bak", "tokenizer.json", "narration_pairs.jsonl",
            "native_lm.brokentok.100steps.1.pt", "library/pg11.txt"]
    gone = ["felt_experience.txt", "diary_log.jsonl", "diary_cursor.json", "replay_corpus.txt"]
    for name in keep + gone:
        (lang_dir / name).write_text("x", encoding="utf-8")
    wipe_language_keep_organ(lang_dir)
    assert all((lang_dir / n).exists() for n in keep)
    assert not any((lang_dir / n).exists() for n in gone)


# ── 4. the gate ───────────────────────────────────────────────────────────────

def test_gate_stays_shut_without_enough_held_out_practice(lang, monkeypatch):
    monkeypatch.setattr(cr, "_fluent_cache", {"ts": 0.0, "value": 0.0})
    monkeypatch.setattr(nlm, "evaluate_pairs", lambda pairs: 1.0)
    assert cr.organ_fluent() is False                              # no pairs yet


def test_gate_opens_on_held_out_practice_perplexity(lang, monkeypatch):
    import brain.cognition.language.acquisition as acq
    for i in range(400):
        acq._append_narration_pair({"intent": "diary"}, f"I read some of book {i:03d} today, slowly {chr(97 + i % 26)}{chr(97 + (i // 26) % 26)}.")
    monkeypatch.setattr(cr, "_fluent_cache", {"ts": 0.0, "value": 0.0})
    monkeypatch.setattr(nlm, "available", lambda: True)
    monkeypatch.setattr(nlm, "evaluate_pairs", lambda pairs: 50.0)
    assert cr.organ_fluent() is False
    monkeypatch.setattr(cr, "_fluent_cache", {"ts": 0.0, "value": 0.0})
    monkeypatch.setattr(nlm, "evaluate_pairs", lambda pairs: 2.5)
    monkeypatch.setattr(cr, "_held_out_thoughts", lambda n: [{"concept_refs": [1]}] * 10)
    monkeypatch.setattr(cr, "_render", lambda t, attempts=1: None)
    assert cr.organ_fluent() is False                              # low perplexity, unfaithful renders
    monkeypatch.setattr(cr, "_fluent_cache", {"ts": 0.0, "value": 0.0})
    monkeypatch.setattr(cr, "_render", lambda t, attempts=1: "a faithful sentence")
    assert cr.organ_fluent() is True
    assert cr._fluent_cache["render_pass"] == 1.0


def test_open_gate_lets_him_tell_the_diary_in_his_own_words(lang, monkeypatch):
    import brain.cognition.language.acquisition as acq
    monkeypatch.setattr(cr, "organ_fluent", lambda: True)
    monkeypatch.setattr(nlm, "generate", lambda prompt="", **kw:
                        "They kept refusing when I tried to write code, 16 times.")
    _blocked(lang / "action_impossibility.json", 16)
    line = acq.narrate_experience({})
    assert line == "They kept refusing when I tried to write code, 16 times."
    page = json.loads((lang / "diary_pages.jsonl").read_text().splitlines()[-1])
    assert page["voice"] == "own"
    assert not (lang / "narration_pairs.jsonl").exists()           # his own words aren't re-practised


def test_unfaithful_rendering_falls_back_to_the_template(lang, monkeypatch):
    import brain.cognition.language.acquisition as acq
    monkeypatch.setattr(cr, "organ_fluent", lambda: True)
    monkeypatch.setattr(nlm, "generate", lambda prompt="", **kw: "I tried to write code 3 times.")
    _blocked(lang / "action_impossibility.json", 16)
    line = acq.narrate_experience({})
    assert "16" in line                                            # the count can't be lost


def test_rendering_cannot_borrow_another_events_story_or_invent_numbers():
    asked = diary.thought_for({"kind": "asked", "topic": "memory"})
    assert cr._reconstruction_ok(asked, "I didn't know what memory was, so I asked.")
    assert not cr._reconstruction_ok(asked, "I didn't know what memory was, so I tried to run code 211.")
    blocked = diary.thought_for({"kind": "blocked", "act": "run_code", "tries": 39})
    assert cr._reconstruction_ok(blocked, "I kept trying to run code, 39 times now, and it wouldn't let me.")
    assert not cr._reconstruction_ok(blocked, "I tried to run code 39 times, 7 of them today.")
    taught = diary.thought_for({"kind": "taught", "topic": "inception"})
    assert cr._reconstruction_ok(taught, "I didn't know what inception was, so I asked. I was told it's a movie.")
    assert not cr._reconstruction_ok(asked, "I asked what memory.")
    needs = diary.thought_for({"kind": "answered", "topic": "the hierarchy of needs"})
    assert not cr._reconstruction_ok(needs, "I went and read about the hierarchy of time.")


def test_rendering_names_only_the_cause_its_thought_holds():
    t = diary.thought_for({"kind": "blocked", "act": "decide_to_write_code", "tries": 16,
                           "reason": "no LLM body available"})
    assert t["facts"]["why"] == "nomodel"
    assert "nomodel" in cr.serialize_thought(t)
    assert cr._reconstruction_ok(t, "I tried to write code 16 times, it wouldn't let me.")
    assert cr._reconstruction_ok(
        t, "I tried to write code 16 times — there's no language model connected to do it with.")
    assert not cr._reconstruction_ok(
        t, "I tried to write code 16 times — the tool it needs wasn't there.")


def test_render_does_not_penalise_copying_from_the_thought(monkeypatch):
    seen = {}

    def fake_generate(prompt="", **kw):
        seen.update(kw)
        return "I tried to write code 16 times, it wouldn't let me."
    monkeypatch.setattr(nlm, "generate", fake_generate)
    t = diary.thought_for({"kind": "blocked", "act": "decide_to_write_code", "tries": 16})
    assert cr._render(t) == "I tried to write code 16 times, it wouldn't let me."
    assert seen["repetition_penalty"] == 1.0
