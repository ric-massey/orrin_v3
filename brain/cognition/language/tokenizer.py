# brain/cognition/language/tokenizer.py
#
# Orrin's subword tokenizer — the unit of his language.
#
# Byte-level was honest but slow: he had to learn spelling before words. A
# byte-level BPE tokenizer lets him learn in word-ish pieces, so meaning forms
# far faster from the same amount of reading — while still handling ANY text
# (unseen words fall back to sub-pieces), so it never breaks on something new.
#
# Trained ONCE from whatever corpus is available (his experience, or the library
# during pretraining), then frozen — the model's vocabulary is tied to it.
from __future__ import annotations

from typing import Iterable

from brain.paths import LANGUAGE_DIR
from brain.utils.failure_counter import record_failure

# The organ's home (LANGUAGE_DIR) outlives a life: tokenizer, checkpoint and
# library are kept together because the model's vocabulary is tied to this file.
_PATH = LANGUAGE_DIR / "tokenizer.json"
_VOCAB_SIZE = 8192
EOS = "<eos>"

# Every letter, digit and common mark must survive encode→decode. The tokenizer
# trained before 2026-12 had no initial alphabet, so any byte its corpus lacked
# was silently dropped ("hat", "uestion", "oal", "magaine" — Run 13).
_PROBE = ("ABCDEFGHIJKLMNOPQRSTUVWXYZ abcdefghijklmnopqrstuvwxyz 0123456789 "
          ".,;:!?'\"()-—–“”‘’…/&%$#@*+=<>[]{}_|~`^")

_tok = None


def _try_import():
    try:
        from tokenizers import Tokenizer, models, trainers, pre_tokenizers, decoders
        return Tokenizer, models, trainers, pre_tokenizers, decoders
    except ImportError:  # intentional: tokenizers optional — caller degrades
        return None


def exists() -> bool:
    return _PATH.exists()


def get():
    """Return the loaded tokenizer, or None if not trained yet."""
    global _tok
    if _tok is not None:
        return _tok
    if not _PATH.exists():
        return None
    imp = _try_import()
    if not imp:
        return None
    Tokenizer = imp[0]
    try:
        _tok = Tokenizer.from_file(str(_PATH))
        return _tok
    except Exception as exc:  # saved tokenizer won't load — record, treat as untrained
        record_failure("tokenizer.get", exc)
        return None


def train(text_iter: Iterable[str], vocab_size: int = _VOCAB_SIZE) -> bool:
    """Train a byte-level BPE tokenizer on a corpus and persist it. One-time."""
    imp = _try_import()
    if not imp:
        return False
    Tokenizer, models, trainers, pre_tokenizers, decoders = imp
    try:
        # Byte-level with the full 256-byte initial alphabet and no <unk>: every
        # input is representable, so nothing is ever dropped. Digits are single
        # tokens: a count ("16 times") is then copied digit by digit from the
        # thought instead of being one rare merged token the organ must memorise
        # (in a simulated life it got the count wrong in most renderings). No
        # prefix space — ByteLevel would add one to every digit piece.
        tok = Tokenizer(models.BPE())
        tok.pre_tokenizer = pre_tokenizers.Sequence([
            pre_tokenizers.Digits(individual_digits=True),
            pre_tokenizers.ByteLevel(add_prefix_space=False),
        ])
        tok.decoder = decoders.ByteLevel()
        trainer = trainers.BpeTrainer(
            vocab_size=vocab_size,
            special_tokens=["<pad>", "<unk>", EOS],
            initial_alphabet=pre_tokenizers.ByteLevel.alphabet(),
            min_frequency=2,
        )
        tok.train_from_iterator(text_iter, trainer)
        _PATH.parent.mkdir(parents=True, exist_ok=True)
        tok.save(str(_PATH))
        global _tok
        _tok = tok
        return True
    except Exception as exc:  # tokenizer training failed — record, report failure
        record_failure("tokenizer.train", exc)
        return False


def vocab_size() -> int:
    t = get()
    return t.get_vocab_size() if t is not None else 0


def encode(text: str):
    t = get()
    return t.encode(text).ids if t is not None else []


def decode(ids) -> str:
    t = get()
    return t.decode(list(ids)) if t is not None else ""


def eos_id() -> int:
    t = get()
    if t is None:
        return -1
    i = t.token_to_id(EOS)
    return int(i) if i is not None else -1


def sound() -> bool:
    """True if the saved tokenizer round-trips every letter, digit and common
    mark exactly, and keeps digits as single tokens. False for the old
    alphabet-less vocabulary (or none at all)."""
    t = get()
    if t is None:
        return False
    try:
        if t.decode(t.encode(_PROBE).ids) != _PROBE:
            return False
        return len(t.encode("1234567890").ids) == 10
    except Exception as exc:  # a tokenizer that can't round-trip is not sound
        record_failure("tokenizer.sound", exc)
        return False


def reset() -> None:
    """Forget the loaded tokenizer (after a retrain, or in tests)."""
    global _tok
    _tok = None
