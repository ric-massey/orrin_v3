"""
language/parse.py — the one place text becomes facts.

Uses spaCy's sentence structure (who does what to whom) and noun phrases rather than
one-word patterns, which in Run 14 turned "the world is customarily understood as…"
into "world is_a customarily". Every store that learns from text calls `parse_facts`;
every caller that needs a topic calls `topic_phrase`.

Without the spaCy model it finds less, never worse: only a plain "X is a Y" sentence
survives, and only when both sides pass the same word checks.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import Any, Iterable, List, Optional, Sequence, Tuple

from brain.cognition.fact_trust import (
    LOW_CONFIDENCE, OWN_LOG, base_confidence, is_user,
)
from brain.cognition.language.casual import normalize_casual
from brain.cognition.language.known_names import known_spans
from brain.utils.content_quarantine import strip_quarantine
from brain.utils.nlp_model import get_nlp
from brain.utils.topic_clean import clean_topic, is_junk_topic, own_titles, strip_chrome

MAX_CHARS = 5000


@dataclass(frozen=True)
class Fact:
    subject: str
    relation: str
    object: str
    confidence: float = LOW_CONFIDENCE
    source: str = OWN_LOG
    gloss: str = ""              # the whole defining phrase, for a definition
    clean: bool = False          # a plain, unhedged, sentence-initial definition


# ── Word lists (closed classes; the fallback has nothing else to go on) ───────
_PRONOUNS = frozenset(
    "i me my mine you your yours he him his she her hers it its we us our ours they "
    "them their theirs this that these those there here who whom whose which what "
    "someone somebody something anyone anything everyone everything nobody nothing "
    "one ones both none others another either neither".split())
_DETERMINERS = frozenset(
    "the a an this that these those some any every each all no many most much more few "
    "several such other another various certain my your his her its our their".split())
_FUNCTION = frozenset(
    "is are was were be been being am do does did has have had will would can could may "
    "might must shall should not and or but nor if then when while because although "
    "though since whether than as of in on at by to for from with into about over under "
    "how why where below above within without between among during after before also only just very really often sometimes usually always never "
    "perhaps maybe probably however therefore thus so too".split())
# Heads that say nothing about what a thing is.
_EMPTY_HEADS = frozenset(
    "thing things way ways lot lots bit case cases reason point number result results "
    "part example one ones kind type sort form fact matter question answer time times "
    "same other something anything".split())
_KIND_HEADS = frozenset("kind type sort form variety species genre class example".split())
# Too vague to research on their own ("the field", "structures", "all names").
_VAGUE_TOPICS = frozenset(
    "study studies field level levels term terms name names structure structures attempt "
    "attempts effect effects element elements theme themes property properties product "
    "products notion concept idea ideas model models method methods system systems need "
    "needs sequence set majority behavior behaviour interpretation research work works "
    "article page paper author authors people person group groups".split()) | _EMPTY_HEADS
# "the next need", "two main types": positions in someone else's list.
_LIST_WORDS = frozenset(
    "first second third last next final same similar main major common possible current "
    "increasing two three four five recent notable".split())
_WH_WORDS = frozenset("how when what where why".split())
_HEDGES = frozenset("maybe perhaps possibly probably supposedly allegedly hardly".split())
_MODALS = frozenset("may might could would should can must".split())
_BELIEF_VERBS = frozenset("think know believe guess say mean figure".split())

_VERB_RELATIONS = {
    "create": "created", "make": "created", "build": "created", "write": "created",
    "author": "created", "develop": "created", "found": "founded", "use": "uses",
    "cause": "causes", "affect": "affects", "improve": "improves", "have": "has",
    "contain": "has", "include": "has", "enable": "enables", "prevent": "prevents",
    "require": "requires", "produce": "produces",
}
_VERB_PREP_RELATIONS = {
    ("work", "on"): "works_on", ("care", "about"): "cares_about", ("lead", "to"): "leads_to",
    ("depend", "on"): "depends_on", ("conflict", "with"): "conflicts_with",
    ("belong", "to"): "part_of", ("result", "in"): "causes",
}
# Verbs whose object is not a fact about the subject.
_LIGHT_VERBS = frozenset(
    "be do get go take give let put keep say tell ask think know want need try seem feel "
    "see look find show mean help start come call".split())

# ── Cleaning ──────────────────────────────────────────────────────────────────
_CUT_TAG_RE = re.compile(r"\[/?EXTERNAL[^\]\s]*(?:\s+source=[^\]\s]*)?\]?")
_LEAD_TAG_RE = re.compile(r"^\s*(?:\[[A-Za-z][\w :+/-]{1,40}\]\s*)*(?:[^:\n]{0,60}:\s*)?(?:Wikipedia/[^:]{1,80}:\s*)|^\s*(?:\[[A-Za-z][\w :+/-]{1,40}\]\s*)+")
_CITATION_RE = re.compile(r"\s*\[\d+\]")
_SENT_SPLIT_RE = re.compile(r"\n+|(?<=[.!?])\s+(?=[\"'(\[]?[A-Z0-9])")
# Log lines and markup: identifiers, arrows, key=value, links.
_LOGGY_RE = re.compile(r"[{}<>|=→←\[\]\\]|https?:|www\.|\w_\w|\.{3}|…")


def strip_wrappers(text: Any) -> str:
    """Trust markers removed, including one cut in half by a length limit."""
    return _CUT_TAG_RE.sub(" ", strip_quarantine(str(text or "")))


def clean_text(text: Any, *, casual: bool = False) -> str:
    """`text` without trust wrappers, page furniture, citations or log lines."""
    t = strip_wrappers(str(text or "")[:MAX_CHARS])
    if casual:
        t = normalize_casual(t)
    out: List[str] = []
    for raw in _SENT_SPLIT_RE.split(t):
        s = _CITATION_RE.sub("", _LEAD_TAG_RE.sub("", raw)).strip()
        end = s[-1:] if s[-1:] in "!?" else "."
        s = strip_chrome(s)
        if s and not _LOGGY_RE.search(s):
            out.append(s.rstrip(" .!?") + end)
    return "\n".join(out)


@lru_cache(maxsize=256)
def _doc(text: str) -> Any:
    nlp = get_nlp()
    return nlp(text) if nlp is not None and text else None


# ── Phrases ───────────────────────────────────────────────────────────────────
_SKIP_LEAD_POS = frozenset({"DET", "PRON", "PUNCT", "CCONJ", "SCONJ", "ADV", "ADP", "INTJ",
                            "SPACE", "PART", "AUX"})


class _Reader:
    """Noun phrases of one parsed text, with the names he already knows."""

    def __init__(self, doc: Any) -> None:
        self.doc = doc
        self.known = known_spans(doc, get_nlp())
        self._chunk = {t.i: c for c in doc.noun_chunks for t in c}

    def known_at(self, tok: Any) -> Any:
        return next((s for s in self.known if s.start <= tok.i < s.end), None)

    def span(self, tok: Any) -> Any:
        """The noun phrase headed by `tok`, leading function words removed."""
        chunk = self._chunk.get(tok.i)
        known = self.known_at(tok)
        if chunk is None:
            return known if known is not None else self.doc[tok.i:tok.i + 1]
        start = chunk.start
        while start < tok.i and self.doc[start].pos_ in _SKIP_LEAD_POS:
            start += 1
        span = self.doc[start:tok.i + 1]
        return known if known is not None and len(known) > len(span) else span

    def text(self, tok: Any, *, with_of: bool = False) -> str:
        text = str(self.span(tok).text)
        if with_of:
            of = next((c for c in tok.children if c.dep_ == "prep" and c.lower_ == "of"), None)
            obj = next((c for c in of.children if c.dep_ == "pobj"), None) if of is not None else None
            if obj is not None and is_name(obj, self):
                last = max([obj, *(c for c in obj.conjuncts if c.i > obj.i)], key=lambda t: t.i)
                text = str(self.doc[self.span(tok).start:self.span(last).end].text)
        return " ".join(text.split()).strip(" .,;:'\"")


def is_name(tok: Any, reader: _Reader) -> bool:
    """Can this word head a thing's name? Nouns can, and so can anything already
    known by that name; pronouns, adverbs and bare adjectives cannot."""
    if reader.known_at(tok) is not None:
        return True
    return bool(tok.pos_ in ("NOUN", "PROPN") and tok.lower_ not in _PRONOUNS
                and tok.is_alpha | ("-" in tok.text) | any(c.isalpha() for c in tok.text))


def _good_phrase(text: str) -> bool:
    words = text.lower().split()
    return bool(words and len(text) >= 2 and len(words) <= 6
                and words[0] not in _PRONOUNS and words[0] not in _DETERMINERS
                and words[0] not in _FUNCTION and words[-1] not in _FUNCTION
                and re.search(r"[A-Za-z]{2}", text))


def _subject_text(tok: Any, reader: _Reader) -> str:
    if not is_name(tok, reader):
        return ""
    # "my dog", "his theory": true of one thing in one conversation, not of dogs.
    if any(c.dep_ == "poss" and c.pos_ == "PRON" for c in tok.children):
        return ""
    if tok.lower_ in _EMPTY_HEADS and reader.known_at(tok) is None:
        return ""
    known = reader.known_at(tok)
    if known is not None and len(known) > 1 and len(known) >= len(reader.span(tok)):
        return str(known.text)      # "get out": a name he has, whatever its words look like
    text = reader.text(tok, with_of=True)
    return text if _good_phrase(text) and not is_junk_topic(text, own_titles()) else ""


def _object_text(tok: Any, reader: _Reader) -> str:
    # "a kind of X" is an X.
    if tok.lower_ in _KIND_HEADS:
        of = next((c for c in tok.children if c.dep_ == "prep" and c.lower_ == "of"), None)
        inner = next((c for c in of.children if c.dep_ == "pobj"), None) if of is not None else None
        return _object_text(inner, reader) if inner is not None else ""
    if not is_name(tok, reader) or tok.lower_ in _EMPTY_HEADS:
        return ""
    if any(c.dep_ == "poss" and c.pos_ == "PRON" for c in tok.children):
        return ""
    # "region of spacetime", "study of correct reasoning": the bare head says too little.
    for text in (reader.text(tok, with_of=True), reader.text(tok)):
        if _good_phrase(text):
            return text
    return ""


def _gloss(tok: Any) -> str:
    text = " ".join(" ".join(t.text for t in tok.subtree if not t.is_space).split())
    text = re.sub(r"\s+([,.;:!?')\]])", r"\1", text)
    return re.sub(r"\s*-\s*", "-", text).strip(" .,;:")[:160]


def _with_conjuncts(tok: Any) -> List[Any]:
    return [tok, *(c for c in tok.conjuncts if c.i > tok.i)]


# ── Clauses ───────────────────────────────────────────────────────────────────

def _asserted(verb: Any, casual: bool) -> bool:
    """Stated as so: not negated, hedged, conditional, asked, or someone's claim."""
    kids = list(verb.children)
    if any(c.dep_ == "neg" or c.lower_ in ("not", "n't", "never") for c in kids):
        return False
    if any(c.lower_ in _HEDGES for c in kids):
        return False
    if any(c.dep_ == "aux" and c.lower_ in _MODALS for c in kids):
        return False
    if any(c.dep_ in ("mark", "advmod") and c.lower_ in ("if", "whether", "when", "unless", "how", "why")
           for c in kids):
        return False
    if str(verb.sent.text).rstrip().endswith("?"):
        return False
    if verb.dep_ == "ROOT":
        return True
    if verb.dep_ in ("conj", "parataxis"):
        return _asserted(verb.head, casual) if verb.head.pos_ in ("VERB", "AUX") else True
    if casual and verb.dep_ == "ccomp":
        head = verb.head
        return bool(head.lemma_.lower() in _BELIEF_VERBS or head.pos_ in ("VERB", "AUX")) \
            and _asserted(head, casual)
    return False


def _subjects(verb: Any, reader: _Reader, antecedent: str) -> Tuple[List[str], Any, bool]:
    """(names, head token, was a pronoun resolved?)"""
    # "breaking bad is a show": the parser sees a verb where he has a name.
    named = next((s for s in reader.known if s.end == verb.i and len(s) > 1), None)
    if named is not None:
        return [str(named.text)], named[len(named) - 1], False
    subj = next((c for c in verb.children if c.dep_ in ("nsubj", "nsubjpass")), None)
    if subj is None:
        # "Holly is a plant": a proper noun opening the sentence, read as an adverb.
        subj = next((c for c in verb.children if c.pos_ == "PROPN" and c.i == verb.i - 1
                     and c.left_edge.is_sent_start and c.dep_ in ("advmod", "npadvmod")), None)
    if subj is None and verb.dep_ == "conj":
        subj = next((c for c in verb.head.children if c.dep_ in ("nsubj", "nsubjpass")), None)
    if subj is None:
        return [], None, False
    if subj.lower_ in ("it", "that", "this", "they", "these", "those"):
        return ([antecedent] if antecedent else []), subj, True
    names = [n for n in (_subject_text(t, reader) for t in _with_conjuncts(subj)) if n]
    return list(dict.fromkeys(names)), subj, False


def _as_typed(name: str, raw: str) -> str:
    """Undo the sentence capital that tidying adds: "inception?" names "inception"."""
    if name in raw:
        return name
    lowered = name[:1].lower() + name[1:]
    return lowered if lowered in raw else name


def _clause_facts(verb: Any, reader: _Reader, antecedent: str, casual: bool) -> List[Fact]:
    if not _asserted(verb, casual):
        return []
    subjects, head, resolved = _subjects(verb, reader, antecedent)
    if not subjects:
        return []
    lemma = verb.lemma_.lower()
    out: List[Fact] = []

    def add(relation: str, tok: Any, *, clean: bool = False, whole: bool = False) -> None:
        for t in ([tok] if whole else _with_conjuncts(tok)):
            obj = _gloss(t) if whole else _object_text(t, reader)
            for s in subjects:
                if obj and s.lower() != obj.lower():
                    out.append(Fact(s, relation, obj, gloss=_gloss(t), clean=clean))

    # "The company is…" points back at something; "A cell is…" / "Sisu is…" defines.
    generic = resolved or not any(
        c.dep_ == "det" and c.lower_ not in ("a", "an") for c in head.children)
    opens = resolved or not any(
        t.pos_ in ("NOUN", "PROPN", "VERB") for t in verb.sent if t.i < reader.span(head).start)
    if lemma == "be":
        attr = next((c for c in verb.children if c.dep_ == "attr"), None)
        if casual and (attr is None or attr.lower_ in _WH_WORDS):
            # "photosynthesis is how plants make food": a meaning, given as a clause.
            clause = next((c for c in verb.children if c.dep_ in ("ccomp", "advcl")
                           and next(iter(c.subtree)).lower_ in _WH_WORDS), None)
            if clause is not None:
                add("means", clause, whole=True)
            return out
        if attr is None:
            return []
        if attr.lower_ == "part":
            of = next((c for c in attr.children if c.dep_ == "prep" and c.lower_ == "of"), None)
            whole_of = next((c for c in of.children if c.dep_ == "pobj"), None) if of is not None else None
            if whole_of is not None:
                add("part_of", whole_of, clean=generic and opens)
            return out
        add("is_a", attr, clean=generic and opens)
        return out
    preps = [c for c in verb.children if c.dep_ == "prep"]
    if any(c.dep_ == "nsubjpass" for c in verb.children):
        # "is defined as a Y"
        if lemma in ("define", "classify"):
            for p in preps:
                obj = next((c for c in p.children if c.dep_ == "pobj"), None)
                if p.lower_ == "as" and obj is not None:
                    add("is_a", obj, clean=generic and opens)
        return out
    dobj = next((c for c in verb.children if c.dep_ in ("dobj", "obj")), None)
    if lemma == "mean":
        if dobj is not None and is_name(dobj, reader):
            add("means", dobj, clean=generic and opens, whole=True)
        return out
    if dobj is not None:
        if lemma not in _LIGHT_VERBS:
            add(_VERB_RELATIONS.get(lemma, lemma), dobj)
        return out
    for p in preps:
        obj = next((c for c in p.children if c.dep_ == "pobj"), None)
        if obj is not None and (lemma not in _LIGHT_VERBS):
            add(_VERB_PREP_RELATIONS.get((lemma, p.lower_), f"{lemma}_{p.lower_}"), obj)
            break
    return out


def _last_name(sent: Any, reader: _Reader) -> str:
    """The most recent thing named in this sentence, for a following "it"."""
    for tok in reversed(list(sent)):
        chunk = reader._chunk.get(tok.i)
        head = chunk is not None and chunk.root.i == tok.i
        span = reader.known_at(tok)
        if head or (span is not None and span.end - 1 == tok.i):
            text = _subject_text(tok, reader)
            if text:
                return text
    return ""


def parse_facts(text: Any, source: str = OWN_LOG, *, antecedent: str = "") -> List[Fact]:
    """Facts stated in `text`, each with its source and confidence.

    For text a person typed (`user:…`) casual spelling is tidied first and it/that/this
    is resolved to the last thing named in the message, or to `antecedent` (the thing
    under discussion in the previous turn).
    """
    casual = is_user(source)
    raw = str(text or "")
    cleaned = clean_text(raw, casual=casual)
    if not cleaned:
        return []
    out: List[Fact] = []
    seen: set[Any] = set()
    for line in cleaned.split("\n"):
        doc = _doc(line)
        if doc is None:
            found = _fallback_facts(line)
        else:
            found = []
            reader = _Reader(doc)
            for sent in doc.sents:
                resolved = False
                for tok in sent:
                    if tok.pos_ not in ("VERB", "AUX") or tok.dep_ in ("aux", "auxpass"):
                        continue
                    found.extend(_clause_facts(tok, reader, antecedent if casual else "", casual))
                    subj = next((c for c in tok.children if c.dep_ == "nsubj"), None)
                    if tok.dep_ == "ROOT" and subj is not None and subj.lower_ in ("it", "that", "this"):
                        resolved = True
                if casual and not (resolved and antecedent):
                    antecedent = _last_name(sent, reader) or antecedent
        for f in found:
            key = (f.subject.lower(), f.relation, f.object.lower())
            if key in seen:
                continue
            seen.add(key)
            if casual:
                f = replace(f, subject=_as_typed(f.subject, raw))
            out.append(replace(f, source=source,
                               confidence=base_confidence(source, clean_definition=f.clean)))
    return out


# ── Without the model ─────────────────────────────────────────────────────────
_PLAIN_DEFINITION_RE = re.compile(
    r"^(?:an?\s+|the\s+)?([A-Za-z][\w'-]*(?:\s+[\w'-]+){0,3}?)\s+(?:is|are)\s+an?\s+"
    r"([a-z][\w-]*(?:\s+[a-z][\w-]*){0,2}?)(?=\s*(?:[.,;!]|$|\s(?:of|that|which|who|in|for|with|from)\b))",
    re.IGNORECASE)


def _plain_words(phrase: str) -> bool:
    words = phrase.lower().split()
    return bool(words) and not any(
        w in _PRONOUNS or w in _DETERMINERS or w in _FUNCTION or w in _HEDGES
        or (w.endswith("ly") and len(w) > 4) for w in words) and words[-1] not in _EMPTY_HEADS


def _fallback_facts(line: str) -> List[Fact]:
    """"X is a Y" and nothing else. "is" with no article ("is widely", "is quantum")
    was the source of Run 14's one-word junk and is never read here."""
    m = _PLAIN_DEFINITION_RE.match(line.strip())
    if not m or line.rstrip().endswith("?"):
        return []
    subj, obj = (" ".join(g.split()) for g in m.groups())
    if not (_plain_words(subj) and _plain_words(obj)) or is_junk_topic(subj, own_titles()):
        return []
    return [Fact(subj, "is_a", obj, gloss=line[m.start(2):].strip(" .!")[:160], clean=True)]


# ── Phrases for callers that need topics rather than facts ────────────────────

def is_noun_phrase(text: str) -> bool:
    """Is the whole of `text` one noun phrase ("a movie about dreams")?"""
    doc = _doc(text.strip())
    if doc is None:
        return False
    root = next((t for t in doc if t.dep_ == "ROOT"), None)
    return root is not None and root.pos_ in ("NOUN", "PROPN") and \
        not any(c.dep_ in ("nsubj", "aux", "cop") for c in root.children)


def _used_as_a_name(tok: Any, doc: Any) -> bool:
    """"i like star wars", not "i have a meeting" or "they sell shoes"."""
    if any(c.dep_ in ("det", "poss", "nummod") for c in tok.children):
        return False
    return bool(tok.pos_ == "PROPN" or tok.tag_ != "NNS") or len([t for t in doc if t.is_alpha]) <= 2


def noun_phrases(text: Any, *, source: str = OWN_LOG, names_only: bool = False) -> List[str]:
    """Things named in `text`, in order, without determiners or pronouns.
    `names_only` keeps those used the way a name is used, with no "a", "the" or "my"."""
    cleaned = clean_text(text, casual=is_user(source))
    out: List[str] = []
    for line in cleaned.split("\n"):
        doc = _doc(line)
        if doc is None:
            continue
        reader = _Reader(doc)
        heads = {c.root.i for c in doc.noun_chunks} | {s.end - 1 for s in reader.known}
        for i in sorted(heads):
            if names_only and not _used_as_a_name(doc[i], doc):
                continue
            name = _subject_text(doc[i], reader)
            if name:
                out.append(_as_typed(name, str(text)))
    return list(dict.fromkeys(out))


def topic_phrase(name: Any, own: Optional[Iterable[str]] = None) -> Optional[str]:
    """`name` as a researchable topic, or None. Leading determiners are dropped
    ("these studies" → "studies"); anything that is not a noun phrase is refused."""
    titles: Sequence[str] = tuple(own) if own is not None else own_titles()
    s = strip_quarantine(str(name or "")).strip()
    words = s.split()
    while words and words[0].lower() in _DETERMINERS:
        words = words[1:]
    topic = clean_topic(" ".join(words), titles)
    if not topic or not _good_phrase(topic):
        return None
    words = topic.lower().split()
    # The head noun decides: "notion of X" and "term X" are about words, not things.
    head = topic.lower().split(" of ")[0].split()[-1]
    if head in _VAGUE_TOPICS and (len(words) == 1 or " of " in topic.lower()):
        return None
    if words[0] in _LIST_WORDS or words[0] in ("term", "topic", "word"):
        return None
    if len(topic.split()) == 1:
        # One word alone gives the tagger nothing to go on; read it in a sentence.
        framed = _doc(f"This page is about {topic}.")
        if framed is None:
            return topic if _plain_words(topic) else None
        ok = all(t.pos_ in ("NOUN", "PROPN", "PUNCT") for t in framed[4:])
        return topic if ok or topic[:1].isupper() else None
    doc = _doc(topic)
    if doc is None:
        return topic if _plain_words(topic) else None
    reader = _Reader(doc)
    if any(len(k) == len(doc) for k in reader.known):
        return topic
    if any(t.pos_ in ("PRON", "AUX", "SCONJ", "INTJ") for t in doc):
        return None
    if any(t.pos_ == "VERB" and not (t.tag_ in ("VBG", "VBN") and t.dep_ in ("amod", "compound"))
           for t in doc):
        return None
    if doc[0].pos_ in ("DET", "ADV", "CCONJ", "ADP", "PART", "PUNCT"):
        return None
    root = next((t for t in doc if t.dep_ == "ROOT"), doc[0])
    return topic if root.pos_ in ("NOUN", "PROPN") else None


def clause_subject(sentence: str, before: int) -> Optional[str]:
    """The noun phrase that is the subject of the clause whose verb starts at
    character `before` — what a sentence is actually about, for the claims reader."""
    doc = _doc(sentence)
    if doc is None:
        return None
    reader = _Reader(doc)
    for tok in doc:
        if tok.idx < before or tok.pos_ not in ("VERB", "AUX"):
            continue
        head = tok.head if tok.dep_ in ("aux", "auxpass") else tok
        subj = next((c for c in head.children if c.dep_ in ("nsubj", "nsubjpass")), None)
        if subj is None or not is_name(subj, reader):
            return None
        return _subject_text(subj, reader) or None
    return None


