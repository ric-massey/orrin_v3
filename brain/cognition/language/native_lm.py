# brain/cognition/language/native_lm.py
#
# Orrin's NATIVE language faculty — grown from his own experience. Not an LLM.
#
# A small decoder-only TRANSFORMER (nanoGPT-style) over a subword vocabulary. It
# learns language by predicting the next token of everything he reads, thinks,
# and is told, and keeps learning for life — consolidating during sleep with
# replay so new learning doesn't erase old (complementary learning systems).
#
# Transformer + subword (vs the earlier byte-GRU) makes acquisition far more
# data-efficient: he learns words and structure much faster from the same
# reading. Small enough for an 8 GB M1. Starts as noise; becomes word-like as his
# experience accumulates. Honest: still data-bound — this is the developing
# organ, fed by the library (#1) and, optionally, a one-time schooling (pretrain).
from __future__ import annotations

import atexit
import functools
import hashlib
import os
import threading
import time
from typing import Dict, Optional, Sequence, Tuple

from brain.paths import LANGUAGE_DIR
from brain.utils.log import log_private
from brain.cognition.language import tokenizer as tok

try:
    import torch
    import torch.nn as nn
    import torch.nn.functional as F
    _TORCH = True
except Exception:
    _TORCH = False

# The organ's home (brain.paths.LANGUAGE_DIR), shared with the tokenizer and the
# library, and kept by every reset so the model carries over between lives. This
# was parents[2]/data, which ignored ORRIN_DATA_DIR: on 2026-11-02 an isolated
# smoke life trained its own tokenizer, saw a vocab change and saved a fresh model
# over the live checkpoint, so Run 14 was born at step 0 (Run 13 had left 23,931
# steps). A checkpoint is now never overwritten by a model that couldn't load it:
# it is archived first (_archive), and saves are atomic with a .bak kept.
_DIR = LANGUAGE_DIR
_CKPT = _DIR / "native_lm.pt"
_BAK = _DIR / "native_lm.pt.bak"

# Architecture (small for 8 GB M1; ~8-9M params).
_N_EMBD = 256
_N_HEAD = 4
_N_LAYER = 4
_BLOCK = 128
_DROPOUT = 0.1
_BASE_LR = 3e-4   # steady lifelong-learning rate; pretraining may schedule around it

_model = None
_opt = None
_device = "cpu"
_vocab = 0
_meta: Dict = {"steps": 0, "tokens_seen": 0, "born": None}

# B3 / P5 — repetition guard for generate(). The sampler previously had NO
# repetition control (temperature only), so a small model could loop the same
# phrase; the 06-29 run showed exactly that failure. CTRL-style penalty
# (Keskar et al. 2019): a token seen in the recent window has its logit divided
# by the penalty (positive logits) or multiplied (negative), before softmax.
# Env-tunable so the ablation panel / experiments can move it without code edits.
def _env_num(name: str, default: float) -> float:
    import os
    try:
        return float(os.environ.get(name, "") or default)
    except (TypeError, ValueError):
        return default


_REP_PENALTY = max(1.0, _env_num("ORRIN_LM_REP_PENALTY", 1.3))
_REP_WINDOW = int(max(0.0, _env_num("ORRIN_LM_REP_WINDOW", 64)))

# Checkpoint write throttle: the model+optimizer is ~50 MB, so saving every bout
# (the idle loop runs often) is needless disk churn. Save at most this often;
# call flush() to force a save at the end of a pretraining run.
_SAVE_INTERVAL_S = 90.0
_last_save = 0.0

# The model/optimizer are a single shared global, but train_on() (learning bouts,
# from acquisition) and generate()/evaluate() (inference, from voice) are reached
# from different points in the cognitive cycle and can run on different threads. A
# learning bout's loss.backward() needs the weights at the version they had during
# its forward pass; if an overlapping call runs _opt.step() (an in-place weight
# update — and head.weight is tied to tok.weight, a strided view) or flips train/
# eval mode mid-bout, the pending graph is corrupted. That surfaced once in the
# wild as: "a variable needed for gradient computation has been modified by an
# inplace operation … AsStridedBackward0, version 170". Serialize every entry point
# that touches _model/_opt so training and inference can never interleave.
_MODEL_LOCK = threading.Lock()


def _locked(fn):
    """Serialize a native-LM entry point on _MODEL_LOCK (see note above)."""
    @functools.wraps(fn)
    def _w(*a, **k):
        with _MODEL_LOCK:
            return fn(*a, **k)
    return _w


def available() -> bool:
    return _TORCH


# ── model ─────────────────────────────────────────────────────────────────────
def _build(vocab: int):
    class Block(nn.Module):
        def __init__(self):
            super().__init__()
            self.ln1 = nn.LayerNorm(_N_EMBD)
            self.attn = nn.MultiheadAttention(_N_EMBD, _N_HEAD, dropout=_DROPOUT, batch_first=True)
            self.ln2 = nn.LayerNorm(_N_EMBD)
            self.mlp = nn.Sequential(
                nn.Linear(_N_EMBD, 4 * _N_EMBD), nn.GELU(),
                nn.Linear(4 * _N_EMBD, _N_EMBD), nn.Dropout(_DROPOUT),
            )

        def forward(self, x, mask):
            T = x.size(1)
            h = self.ln1(x)
            a, _ = self.attn(h, h, h, attn_mask=mask[:T, :T], need_weights=False)
            x = x + a
            return x + self.mlp(self.ln2(x))

    class GPT(nn.Module):
        def __init__(self):
            super().__init__()
            self.tok = nn.Embedding(vocab, _N_EMBD)
            self.pos = nn.Embedding(_BLOCK, _N_EMBD)
            self.drop = nn.Dropout(_DROPOUT)
            self.blocks = nn.ModuleList([Block() for _ in range(_N_LAYER)])
            self.lnf = nn.LayerNorm(_N_EMBD)
            self.head = nn.Linear(_N_EMBD, vocab, bias=False)
            self.head.weight = self.tok.weight  # weight tying: fewer params, better small-LM data-efficiency
            mask = torch.triu(torch.full((_BLOCK, _BLOCK), float("-inf")), diagonal=1)
            self.register_buffer("mask", mask)

        def forward(self, idx):
            T = idx.size(1)
            pos = torch.arange(T, device=idx.device)
            x = self.drop(self.tok(idx) + self.pos(pos)[None, :, :])
            for b in self.blocks:
                x = b(x, self.mask)
            return self.head(self.lnf(x))
    return GPT()


def _tok_fingerprint() -> str:
    """Identity of the tokenizer the model's embedding rows are tied to. Vocab
    SIZE alone is not enough: a retrained tokenizer of the same size maps ids to
    different pieces."""
    try:
        return hashlib.sha1(tok._PATH.read_bytes()).hexdigest()[:16]
    except OSError:
        return ""


def _archive(tag: str) -> None:
    """Move the current checkpoint aside instead of letting a fresh model
    overwrite it — a trained organ is never destroyed by a mismatch."""
    if not _CKPT.exists():
        return
    steps = "x"
    try:
        sd = torch.load(_CKPT, map_location="cpu")
        steps = str(int((sd.get("meta") or {}).get("steps", 0)))
    except Exception:  # intentional: an unreadable checkpoint is archived all the same
        pass
    dest = _DIR / f"native_lm.{tag}.{steps}steps.{int(time.time())}.pt"
    try:
        os.replace(_CKPT, dest)
        log_private(f"[native_lm] archived checkpoint → {dest.name}")
    except OSError as e:
        log_private(f"[native_lm] could not archive checkpoint: {e}")


def _load_checkpoint(v: int) -> bool:
    """Load the newest readable checkpoint (main, then .bak) if it was trained on
    this tokenizer. Returns True if weights were loaded."""
    global _meta
    fp = _tok_fingerprint()
    for path in (_CKPT, _BAK):
        if not path.exists():
            continue
        try:
            sd = torch.load(path, map_location=_device)
        except Exception as e:
            log_private(f"[native_lm] {path.name} unreadable ({e}) — trying the next")
            continue
        same_tok = (sd.get("tok_fp") == fp) if sd.get("tok_fp") else int(sd.get("vocab", -1)) == v
        if not same_tok:
            log_private("[native_lm] checkpoint was trained on another tokenizer — archiving it")
            _archive("othertok")
            return False
        _model.load_state_dict(sd["model"])
        _opt.load_state_dict(sd["opt"])
        _meta = sd.get("meta", _meta)
        return True
    return False


def _ensure() -> bool:
    """Build/load the model once a tokenizer exists. Returns False if no tokenizer
    (caller must seed one from a corpus first)."""
    global _model, _opt, _device, _vocab, _meta
    if not _TORCH:
        return False
    if _model is not None:
        return True
    v = tok.vocab_size()
    if v <= 0:
        return False  # no tokenizer yet — can't tie the model's vocabulary
    try:
        # MPS deadlocks when torch is entered from the brain's background
        # thread (synchronous Metal dispatch never returns). Run on CPU —
        # the native LM is small enough that CPU is fast and thread-safe.
        _device = "cpu"
        _DIR.mkdir(parents=True, exist_ok=True)
        _vocab = v
        _model = _build(v).to(_device)
        _opt = torch.optim.AdamW(_model.parameters(), lr=_BASE_LR)
        _meta = {"steps": 0, "tokens_seen": 0, "born": None}
        _load_checkpoint(v)
        if not _meta.get("born"):
            _meta["born"] = time.time()
        _meta["lives"] = int(_meta.get("lives", 0)) + 1     # processes it has lived through
        return True
    except Exception as e:
        log_private(f"[native_lm] init failed: {e}")
        return False


def _save(force: bool = False):
    """Persist the checkpoint, throttled so frequent idle bouts don't thrash the
    disk. `force=True` always writes (end of pretraining, process exit). Atomic:
    written to a temp file and renamed, with the previous checkpoint kept as .bak,
    so a kill mid-save (Run 14 ended that way) can't leave a corrupt organ."""
    global _last_save
    now = time.time()
    if _model is None or (not force and (now - _last_save) < _SAVE_INTERVAL_S):
        return
    tmp = _CKPT.with_suffix(".pt.tmp")
    try:
        torch.save({"model": _model.state_dict(), "opt": _opt.state_dict(),
                    "meta": _meta, "vocab": _vocab, "tok_fp": _tok_fingerprint()}, tmp)
        if _CKPT.exists():
            os.replace(_CKPT, _BAK)
        os.replace(tmp, _CKPT)
        _last_save = now
    except Exception as e:
        log_private(f"[native_lm] save failed: {e}")


def flush() -> None:
    """Force an immediate checkpoint save (end of pretraining, process exit)."""
    if _model is not None:
        with _MODEL_LOCK:
            _save(force=True)


atexit.register(flush)


def reset() -> None:
    """Drop the in-memory model so the next call rebuilds it from disk (after a
    tokenizer retrain, or in tests)."""
    global _model, _opt, _vocab, _meta
    _model, _opt, _vocab = None, None, 0
    _meta = {"steps": 0, "tokens_seen": 0, "born": None}


def set_lr(lr: float) -> None:
    """Override the optimizer learning rate (used by pretraining to warm up then
    decay). The continual loop leaves it at _BASE_LR for steady lifelong learning."""
    if _opt is None:
        return
    for g in _opt.param_groups:
        g["lr"] = float(lr)


# ── learning ──────────────────────────────────────────────────────────────────
def train_tokenizer_on_library(vocab_size: int = 8192, min_chars: int = 200000,
                               extra_texts: Optional[list] = None) -> bool:
    """Train the subword vocabulary on the ENTIRE library at once — the right way
    to seed it. A rich, stable corpus yields good merges and far better
    data-efficiency for life, instead of a stunted vocabulary frozen from whatever
    small block happened to be read first. `extra_texts` folds in Orrin's OWN
    experience (his conversations/memories) so his vocabulary is represented too.
    No-op if there isn't enough text."""
    try:
        from brain.cognition.language import library
    except ImportError:  # intentional: library module optional — can't seed vocab
        return False
    texts = []
    try:
        for f in sorted(library._LIB.glob("*.txt")):
            try:
                texts.append(f.read_text(encoding="utf-8", errors="ignore"))
            except OSError:  # intentional: unreadable book → skip it
                continue
    except OSError:  # intentional: library dir unreadable → can't seed
        return False
    if extra_texts:
        texts += [t for t in extra_texts if isinstance(t, str) and t.strip()]
    texts += [tok._PROBE] * 2          # every letter and mark is a merge candidate
    if sum(len(t) for t in texts) < min_chars or not texts:
        return False
    ok = tok.train(texts, vocab_size=vocab_size)
    if ok:
        log_private(f"[native_lm] tokenizer trained: vocab={tok.vocab_size()}")
    return ok


_tok_checked = False
_tok_retry_at = -1          # library size at the last failed repair


def ensure_tokenizer(seed_text: str = "") -> bool:
    """Ensure a SOUND tokenizer exists before building the model. Prefer a
    vocabulary learned from the whole library; fall back to the seed text only if
    the library isn't big enough yet.

    A saved tokenizer that drops characters (the pre-2026-12 alphabet-less one)
    is replaced once the library can retrain it. That changes the vocabulary, so
    the old checkpoint is archived (never overwritten) and the model starts over
    on a tokenizer that can spell."""
    global _tok_checked, _tok_retry_at
    if tok.exists():
        if _tok_checked or tok.sound():
            _tok_checked = True
            return True
        # Tried once per shelf size, not once per process: the shelf grows in sleep,
        # and Run 14's 184 KB was short of the retrain's 200 KB at boot.
        from brain.cognition.language import library
        size = library.size_chars()
        if size == _tok_retry_at:
            return True
        _tok_retry_at = size
        old = tok._PATH.read_bytes() if tok._PATH.exists() else b""
        if train_tokenizer_on_library(extra_texts=[seed_text] if seed_text else None):
            _tok_checked = True
            log_private("[native_lm] tokenizer dropped characters — retrained with the full alphabet")
            _archive("brokentok")
            reset()
            return True
        if old:                       # retrain impossible: keep the old one working
            tok._PATH.write_bytes(old)
            tok.reset()
        return True
    if train_tokenizer_on_library():
        return True
    if not seed_text or len(seed_text) < 2000:
        return False
    return tok.train([seed_text])


@_locked
def train_on(data, steps: int = 60, batch: int = 16) -> Optional[float]:
    """One bout of learning on his experience. Returns avg loss.

    `data` is either a plain ``str`` (legacy: one block, weight 1.0) or a list of
    ``(text, weight)`` blocks (grounding plan P2a — reward-filtered diet). With
    weighted blocks, each training window's SOURCE block is chosen in proportion to
    its weight, so reward-/grounding-weighted experience is sampled MORE often than
    book prose — the diet is *filtered*, not merely concatenated. The realised mix
    is stored on `_meta["last_mix"]` and surfaced by `status()`."""
    if not _TORCH:
        return None
    # Normalise to (text, weight) blocks; keep the old str signature working.
    if isinstance(data, str):
        blocks = [(data, 1.0)] if data.strip() else []
    else:
        blocks = [(str(t), float(w)) for (t, w) in (data or [])
                  if t and str(t).strip() and float(w) > 0.0]
    if not blocks:
        return None
    combined = "\n".join(t for t, _ in blocks)
    if not ensure_tokenizer(combined):
        return None
    if not _ensure():
        return None
    # Tokenise each block; keep those long enough to yield at least one window.
    tensors: list = []
    weights: list = []
    for text, w in blocks:
        ids = tok.encode(text)
        if len(ids) >= _BLOCK + 2:
            tensors.append(torch.tensor(ids, dtype=torch.long))
            weights.append(max(1e-6, float(w)))
    if not tensors:
        return None
    wt = torch.tensor(weights, dtype=torch.float)
    wt = wt / wt.sum()                         # source-block sampling distribution
    _model.train()
    total, n, toks = 0.0, 0, 0
    for _ in range(steps):
        # Choose each window's source block in proportion to its (reward) weight,
        # then a random window within that block.
        src = torch.multinomial(wt, batch, replacement=True)
        xs, ys = [], []
        for b in range(batch):
            t = tensors[int(src[b])]
            i = int(torch.randint(0, len(t) - _BLOCK - 1, (1,)).item())
            xs.append(t[i:i + _BLOCK])
            ys.append(t[i + 1:i + _BLOCK + 1])
        x = torch.stack(xs).to(_device)
        y = torch.stack(ys).to(_device)
        logits = _model(x)
        loss = F.cross_entropy(logits.reshape(-1, _vocab), y.reshape(-1))
        _opt.zero_grad()
        loss.backward()
        torch.nn.utils.clip_grad_norm_(_model.parameters(), 1.0)
        _opt.step()
        total += float(loss.item())
        n += 1
        toks += batch * _BLOCK
    _meta["steps"] = int(_meta.get("steps", 0)) + steps
    _meta["tokens_seen"] = int(_meta.get("tokens_seen", 0)) + sum(len(t) for t in tensors)
    _meta["last_mix"] = {
        "blocks": len(tensors),
        "weights": [round(float(x), 3) for x in wt.tolist()],
        "reward_weighted": len({round(w, 3) for w in weights}) > 1,
        "sampled_tokens": toks,
    }
    _save()
    return total / max(1, n)


def _pair_tensors(pairs: Sequence[Tuple[str, str]]):
    """Encode (prefix, sentence) pairs as fixed-length (x, y) rows where only
    the sentence's tokens (and the closing <eos>) carry a target; the prefix and
    padding are -100, ignored by the loss. The organ learns to SAY the sentence
    given the thought, and never to emit the conditioning scaffold — the
    contamination that kept these pairs out of training until now."""
    eos = tok.eos_id()
    xs, ys = [], []
    for prefix, sentence in pairs:
        p_ids = tok.encode(prefix)
        t_ids = tok.encode(sentence) + ([eos] if eos >= 0 else [])
        if not p_ids or not t_ids:
            continue
        seq = (p_ids + t_ids)[-(_BLOCK + 1):]
        n_target = min(len(t_ids), len(seq) - 1)
        x = seq[:-1]
        y = [-100] * (len(seq) - 1 - n_target) + seq[-n_target:]
        pad = _BLOCK - len(x)
        xs.append(x + [0] * pad)
        ys.append(y + [-100] * pad)
    if not xs:
        return None, None
    return torch.tensor(xs, dtype=torch.long), torch.tensor(ys, dtype=torch.long)


@_locked
def train_pairs(pairs: Sequence[Tuple[str, str]], steps: int = 20,
                batch: int = 16) -> Optional[float]:
    """Practice: learn to say each sentence from its thought prefix (loss on the
    sentence only). Returns the average loss, or None if nothing to train on."""
    if not _TORCH or not pairs or not tok.exists() or not _ensure():
        return None
    X, Y = _pair_tensors(pairs)
    if X is None:
        return None
    _model.train()
    total, n = 0.0, 0
    for _ in range(steps):
        ix = torch.randint(0, X.size(0), (min(batch, X.size(0)),))
        x, y = X[ix].to(_device), Y[ix].to(_device)
        logits = _model(x)
        loss = F.cross_entropy(logits.reshape(-1, _vocab), y.reshape(-1), ignore_index=-100)
        _opt.zero_grad()
        loss.backward()
        torch.nn.utils.clip_grad_norm_(_model.parameters(), 1.0)
        _opt.step()
        total += float(loss.item())
        n += 1
    _meta["steps"] = int(_meta.get("steps", 0)) + steps
    _meta["pair_steps"] = int(_meta.get("pair_steps", 0)) + steps
    _meta["pairs_seen"] = int(_meta.get("pairs_seen", 0)) + steps * min(batch, X.size(0))
    _save()
    return total / max(1, n)


@_locked
def evaluate_pairs(pairs: Sequence[Tuple[str, str]]) -> Optional[float]:
    """Perplexity on the SENTENCE tokens of held-out pairs, given their prefix —
    how well the organ says a thought it never practised. Lower is better."""
    if not _TORCH or not pairs or not tok.exists() or not _ensure():
        return None
    X, Y = _pair_tensors(pairs)
    if X is None:
        return None
    import math
    _model.eval()
    with torch.no_grad():
        logits = _model(X.to(_device))
        loss = F.cross_entropy(logits.reshape(-1, _vocab), Y.to(_device).reshape(-1),
                               ignore_index=-100)
    return math.exp(min(20.0, float(loss.item())))


def _apply_repetition_penalty(logits, recent_ids, penalty: float):
    """CTRL-style repetition penalty (Keskar et al. 2019), in place: a token in
    the recent window becomes less likely — divide a positive logit by the
    penalty, multiply a negative one. penalty <= 1.0 is a no-op."""
    if penalty <= 1.0 or not recent_ids:
        return logits
    for t in set(int(i) for i in recent_ids):
        if 0 <= t < logits.shape[-1]:
            v = float(logits[t])
            logits[t] = v / penalty if v > 0 else v * penalty
    return logits


@_locked
def generate(prompt: str = "", length: int = 80, temperature: float = 0.8,
             repetition_penalty: float = _REP_PENALTY, stop_at_eos: bool = False,
             continuation_only: bool = False) -> str:
    """Sample text in his own voice — however crude — from what he's learned.
    `stop_at_eos` ends at the <eos> that practised sentences close with;
    `continuation_only` returns just the new text, not the prompt."""
    if not _ensure():
        return ""
    _model.eval()
    ids = tok.encode(prompt) if prompt else [0]
    ids = ids[-_BLOCK:]
    start = len(ids)
    eos = tok.eos_id() if stop_at_eos else -1
    with torch.no_grad():
        for _ in range(length):
            x = torch.tensor([ids[-_BLOCK:]], dtype=torch.long, device=_device)
            logits = _model(x)[0, -1] / max(1e-3, temperature)
            _apply_repetition_penalty(
                logits, ids[-_REP_WINDOW:] if _REP_WINDOW else [], repetition_penalty)
            p = F.softmax(logits, dim=-1)
            nxt = int(torch.multinomial(p, 1).item())
            if eos >= 0 and nxt == eos:
                break
            ids.append(nxt)
    return tok.decode(ids[start:] if continuation_only else ids)


@_locked
def evaluate(text: str, blocks: int = 24, batch: int = 16) -> Optional[float]:
    """Held-out PERPLEXITY: average next-token surprise on text he is NOT training
    on, with no gradient. This is how you tell real language learning from mere
    memorisation — lower is better; ~vocab at random, dropping as he learns."""
    if not _TORCH or not text or not _ensure():
        return None
    ids = tok.encode(text)
    if len(ids) < _BLOCK + 2:
        return None
    import math
    t = torch.tensor(ids, dtype=torch.long)
    _model.eval()
    total, n = 0.0, 0
    with torch.no_grad():
        for _ in range(blocks):
            ix = torch.randint(0, len(t) - _BLOCK - 1, (batch,))
            x = torch.stack([t[i:i + _BLOCK] for i in ix]).to(_device)
            y = torch.stack([t[i + 1:i + _BLOCK + 1] for i in ix]).to(_device)
            logits = _model(x)
            loss = F.cross_entropy(logits.reshape(-1, _vocab), y.reshape(-1))
            total += float(loss.item())
            n += 1
    avg = total / max(1, n)
    return math.exp(min(20.0, avg))


def status() -> Dict:
    if not _TORCH:
        return {"available": False, "reason": "torch missing"}
    if not tok.exists():
        return {"available": True, "tokenizer": False, "note": "no tokenizer yet (no learning has occurred)"}
    if not _ensure():
        return {"available": True, "ready": False}
    age_h = (time.time() - (_meta.get("born") or time.time())) / 3600.0
    return {
        "available": True,
        "device": _device,
        "vocab": _vocab,
        "params": sum(p.numel() for p in _model.parameters()),
        "train_steps": _meta.get("steps", 0),
        "tokens_seen": _meta.get("tokens_seen", 0),
        "age_hours": round(age_h, 2),
        # P2a — the realised training mix of the last bout: per-source-block sampling
        # weights and whether the diet was reward-weighted (vs flat concatenation).
        "training_mix": _meta.get("last_mix"),
        "pair_steps": _meta.get("pair_steps", 0),
        "lives": _meta.get("lives", 1),
        "tokenizer_sound": tok.sound(),
    }
