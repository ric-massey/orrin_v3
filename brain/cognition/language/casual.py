"""
language/casual.py — tidy chat text before it is parsed.

"well..   i like star wars.  its a tv show." is easy for a person and hard for a
parser trained on edited prose. This restores the punctuation and contractions the
parser relies on. Only used on what a person typed, never on web text, where "its"
almost always means "belonging to it".
"""
from __future__ import annotations

import re

# "its" is "it's" only in front of something that can follow "it is".
_ITS_RE = re.compile(
    r"\bits(?=\s+(?:a|an|the|not|my|your|called|just|really|so|very|about|from|like|"
    r"when|where|how|one|something|some|kind|sort|also|basically|probably|maybe)\b)", re.IGNORECASE)

_WORDS = {
    "im": "I'm", "ive": "I've", "i": "I", "u": "you", "ur": "your",
    "youre": "you're", "theyre": "they're", "idk": "I don't know", "dont": "don't",
    "doesnt": "doesn't", "didnt": "didn't", "isnt": "isn't", "arent": "aren't",
    "wasnt": "wasn't", "cant": "can't", "wont": "won't", "thats": "that's",
    "whats": "what's", "hes": "he's", "shes": "she's", "theres": "there's",
    "tho": "though", "bc": "because", "cuz": "because", "coz": "because",
    "pls": "please", "plz": "please", "thx": "thanks", "ty": "thanks", "r": "are",
    "wanna": "want to", "gonna": "going to", "gotta": "have to", "kinda": "kind of",
}
_WORD_RE = re.compile(r"(?<![\w'])(" + "|".join(sorted(_WORDS, key=len, reverse=True))
                      + r")(?![\w'])", re.IGNORECASE)
# "ur a star" is "you're a star"; "ur dog" is "your dog".
_UR_BE_RE = re.compile(r"(?<![\w'])ur(?=\s+(?:a|an|the|not|so|very|really)\b)", re.IGNORECASE)
_ELLIPSIS_RE = re.compile(r"\s*(?:\.{2,}|…)\s*")
# "X is a Y and Z is a W" is two statements; the parser otherwise reads "Y and Z".
_JOINED_RE = re.compile(r"(\b(?:is|are)|'s)(\s[^.!?]{1,60}?),?\s+(?:and|but)\s+(?=[\w' ]{1,40}?(?:\s(?:is|are)|'s)\s)",
                        re.IGNORECASE)
_OPENER_RE = re.compile(
    r"^(?:(?:well|ok|okay|oh|um|uh|hmm+|yeah|yep|yes|no|nah|lol|haha+|hey|hi)\b[\s,.!]*)+",
    re.IGNORECASE)


def _swap(m: "re.Match[str]") -> str:
    word = m.group(1)
    # An all-caps "IM" or "R" in chat is an abbreviation, not a contraction.
    if word.isupper() and word != "I" and word != "U":
        return word
    return _WORDS[word.lower()]


def normalize_casual(text: str) -> str:
    """Chat text with contractions, spacing and sentence breaks restored."""
    t = _ELLIPSIS_RE.sub(". ", str(text or "").replace("\u2019", "'"))
    t = _ITS_RE.sub("it's", t)
    t = _UR_BE_RE.sub("you're", t)
    t = _WORD_RE.sub(_swap, t)
    t = re.sub(r"\s+", " ", t).strip()
    t = _JOINED_RE.sub(r"\1\2. ", t)
    sentences = []
    for s in re.split(r"(?<=[.!?])\s+", t):
        s = _OPENER_RE.sub("", s).strip()
        if s.strip(" .,!?"):
            sentences.append(s[0].upper() + s[1:])
    return " ".join(sentences)
