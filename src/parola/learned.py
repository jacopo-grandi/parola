"""A personal glossary learned from the person's corrections: it suggests, it never corrects.

Every correction made in the app is logged in the transcript with the words the model had
written (``Edit.before``) and what the person typed (``Edit.text``). The glossary is read from
those logs each time, so there is nothing extra to keep in sync, an undone correction is
forgotten with it, and it lives only where the calls live (``data/private/``, never in git):
every install starts empty and learns from its own user. Only corrections that are terms are
kept: names, acronyms, words with digits or hyphens, or words rare in the language the
sentence was said in ("Fibonacci", "QX", "mulching", and "baking soda" in an Italian call); fixing
"a" into "ha" is grammar, not a term.

A term is suggested once it was corrected ``MIN_CORRECTIONS`` times. When the person opens a
doubtful word, the terms it resembles are offered: first those whose misheard form it is
exactly ("fibo nacci" was corrected to "Fibonacci" before), then those whose spelling is close.
The person accepts one or not (decision 0025).
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from functools import cache
from pathlib import Path

from wordfreq import zipf_frequency

from parola.schema import Transcript
from parola.search import fold

MAX_TERM_WORDS = 4
# Corrections before a term is suggested: one could be a slip, two are a habit.
MIN_CORRECTIONS = 2
# Rarer than this in the sentence's language (about 3 per million words): a term to remember.
RARE_ZIPF = 3.5
# Spellings this close (difflib ratio on the letters) are offered as suggestions.
SIMILAR = 0.75
# Punctuation that may cling to a word's edges without changing its spelling.
EDGE = '.,;:!?…"“”«»()'


@dataclass
class Term:
    text: str  # as the person wrote it: "Fibonacci"
    heard: Counter = field(default_factory=Counter)  # what the model had written, folded
    count: int = 0  # corrections that taught it
    added: bool = False  # written in the glossary by the person: suggested from the start


@dataclass
class Suggestion:
    text: str  # the whole replacement for the span: "il Fibonacci"
    term: str
    count: int
    exact: bool  # the span is a form already corrected to this term
    added: bool = False  # from the glossary the person wrote, not (only) from corrections


@cache
def _zipf(word: str, lang: str) -> float:
    return zipf_frequency(word, lang if lang in ("it", "en") else "it")


def is_term(text: str, lang: str = "it") -> bool:
    """A name, an acronym, a word with digits or a hyphen, or a word rare in ``lang``: English
    terms in Italian speech ("baking soda") are what the model gets wrong."""
    words = [w.strip(EDGE) for w in text.split()]
    words = [w for w in words if w]
    if not words or len(words) > MAX_TERM_WORDS:
        return False
    for w in words:
        if len(w) >= 2 and (w.isupper() or any(c.isupper() for c in w[1:])):
            return True  # QX, ABC, CamelCase
        if any(c.isdigit() for c in w) or "-" in w:
            return True
        if _zipf(fold(w), lang) < RARE_ZIPF:
            return True
    return False


def _letters(text: str) -> str:
    return re.sub(r"[\W_]+", "", fold(text))


# How a word sounds, roughly, in Italian and English: what Whisper gets wrong is the spelling
# of a sound ("fibo nacci" for "Fibonacci", "brick well" for "Brickwell"), so terms are compared on
# this key too. Order matters: digraphs before their letters, voicing last.
_SOUND = (("ph", "f"), ("sch", "sk"), ("ch", "k"), ("ck", "k"), ("qu", "k"), ("gh", "g"),
          ("x", "ks"), ("h", ""), ("c", "k"), ("q", "k"), ("y", "i"), ("w", "u"), ("j", "g"),
          ("b", "p"), ("d", "t"), ("g", "k"), ("v", "f"), ("z", "s"))  # fmt: skip


@cache
def sound(text: str) -> str:
    """A rough phonetic key: "brick well" and "Brickwell" both become "prikuel"."""
    s = _letters(text)
    for a, b in _SOUND:
        s = s.replace(a, b)
    return re.sub(r"(.)\1+", r"\1", s)


def _as_written(span: str, term: str) -> bool:
    """The span already shows the term's exact spelling (edge punctuation aside). Compared as
    displayed, not by letters: "parola" is not "P.A.R.O.L.A.", the correction IS the case and
    the dots."""
    return [w.strip(EDGE) for w in span.split()] == [w.strip(EDGE) for w in term.split()]


def _compared(word: str, lang: str) -> str:
    """A word as two versions of a sentence are compared: accents and edge punctuation aside
    ("e" and "è" are grammar), case aside for common words ("il" and "Il" at the start of a
    sentence) but not for rare ones ("zentrix" and "Zentrix": the brand's spelling)."""
    w = unicodedata.normalize("NFKD", word.strip(EDGE))
    w = "".join(c for c in w if not unicodedata.combining(c))
    return w.casefold() if _zipf(fold(word), lang) >= RARE_ZIPF else w


def changes(before: list[str], after: list[str], lang: str = "it") -> list[tuple[str, str]]:
    """(heard, written) for each stretch of words a correction changed. Fixing one word often
    means retyping the sentence around it ("il macinino e pronto" → "il mulching è pronto"):
    only "macinino" → "mulching" is what the person taught."""
    a = [_compared(w, lang) for w in before]
    b = [_compared(w, lang) for w in after]
    ops = SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
    kept = [False] * len(after)  # words of ``after`` left as they were
    for op, _, _, j1, j2 in ops:
        if op == "equal":
            kept[j1:j2] = [True] * (j2 - j1)

    def part_of_term(j: int) -> bool:
        # A word kept around the change belongs to the term when it is a rare word ("soda"
        # in "beking soda" → "baking soda"), not a common one ("praticamente") or a number.
        w = fold(after[j])
        return kept[j] and w.isalpha() and _zipf(w, lang) < RARE_ZIPF

    out = []
    for op, i1, i2, j1, j2 in ops:
        if op not in ("replace", "insert"):
            continue
        # One word on each side at most: "raised bed" from "raise bed", not the names
        # that happened to be next to the change.
        if j1 > 0 and i1 > 0 and part_of_term(j1 - 1):
            i1, j1 = i1 - 1, j1 - 1
        if j2 < len(after) and i2 < len(before) and part_of_term(j2):
            i2, j2 = i2 + 1, j2 + 1
        out.append((" ".join(fold(w) for w in before[i1:i2]), " ".join(after[j1:j2])))
    return out


def learn(transcripts: list[Transcript]) -> dict[str, Term]:
    """Terms by their folded form, from every correction in ``transcripts``: only the words
    each correction changed, not the ones retyped as they were around them."""
    terms: dict[str, Term] = {}
    for t in transcripts:
        for edit in t.edits:
            if edit.kind != "correct" or not edit.text:
                continue
            lang = t.segments[edit.segment].lang if edit.segment < len(t.segments) else None
            lang = lang or "it"
            # Case- or punctuation-only corrections teach too: a brand's exact spelling
            # ("zentrix" -> "Zentrix") is precisely what no model knows.
            for heard, text in changes([w.text for w in edit.before], edit.text.split(), lang):
                if not is_term(text, lang):
                    continue
                key = _letters(text)
                term = terms.setdefault(key, Term(text))
                term.text = text  # the latest spelling wins
                term.heard[heard] += 1
                term.count += 1
    return terms


def suggest(text: str, terms: dict[str, Term], limit: int = 3) -> list[Suggestion]:
    """Terms the words of ``text`` may be, as whole replacements for ``text``."""
    words = text.split()
    found: dict[str, tuple[float, Suggestion]] = {}
    for i in range(len(words)):
        for j in range(i + 1, min(len(words), i + MAX_TERM_WORDS) + 1):
            span = " ".join(words[i:j])
            heard, letters = " ".join(fold(w) for w in words[i:j]), _letters(span)
            if not letters:
                continue
            for key, term in terms.items():
                if not usable(term) or _as_written(span, term.text):
                    continue  # not learned yet, or already written that way
                exact = term.heard[heard] > 0
                ratio = max([SequenceMatcher(None, letters, key).ratio(),
                             SequenceMatcher(None, sound(span), sound(term.text)).ratio()]
                            + [SequenceMatcher(None, letters, _letters(h)).ratio()
                               for h in term.heard])  # fmt: skip
                if not exact and ratio < SIMILAR:
                    continue
                replacement = " ".join([*words[:i], term.text, *words[j:]])
                rank = (2.0 if exact else ratio) + term.count / 100
                if key not in found or rank > found[key][0]:
                    found[key] = (rank, Suggestion(replacement, term.text, term.count, exact,
                                                   term.added))  # fmt: skip
    ranked = sorted(found.values(), key=lambda x: -x[0])
    return [s for _, s in ranked[:limit]]


def load_terms(folder: Path) -> dict[str, Term]:
    """Terms learned from every call in ``folder``. Other JSON files live there too
    (``projects.json``, ``glossary.json``): only the calls' transcripts are read."""
    transcripts = []
    for p in sorted(folder.glob("*.json")):
        if p.name.endswith((".capture.json", ".asr.json")):
            continue
        try:
            transcripts.append(Transcript.load(p))
        except Exception:  # not a transcript, or one that does not load: nothing to learn
            continue
    return learn(transcripts)


def usable(term: Term) -> bool:
    """Suggested: written in the glossary by the person, or corrected often enough."""
    return term.added or term.count >= MIN_CORRECTIONS


def combine(learned: dict[str, Term], added: list[str], dismissed: list[str]) -> dict[str, Term]:
    """The glossary: the terms learned from corrections, less those the person dismissed
    ("not a term"), plus those the person wrote. A written term keeps what corrections taught
    about it (how often, the forms heard)."""
    gone = {_letters(d) for d in dismissed}
    terms = {k: t for k, t in learned.items() if k not in gone}
    for text in added:
        key = _letters(text)
        if not key:
            continue
        term = terms.get(key) or Term(text)
        terms[key] = Term(text, Counter(term.heard), term.count, added=True)
    return terms


# A glossary term flags a word on its own only when it sounds this close: here nothing was
# doubtful and the person did not ask, so a false alarm costs more than in ``suggest``.
HINT_SIMILAR = 0.8
# Shorter terms ("QX", "DOP") would sound like half the language: suggested only when opened.
MIN_HINT_SOUND = 5


_VOWELS = frozenset("aeiou")


def _same_onset(a: str, b: str) -> bool:
    """Both keys start with the same consonant, or both with a vowel: a misheard term keeps
    its first sound ("Sentrix" for "Zentrix"), a different word usually does not ("ventri")."""
    return a[:1] == b[:1] or (a[:1] in _VOWELS and b[:1] in _VOWELS)


def hints(t: Transcript, terms: dict[str, Term]) -> list[tuple[int, int, int, str]]:
    """(segment, start, end, term) of the words that sound like a glossary term but are not
    written as it. Nothing is changed: the app shows them to review, the person decides.

    Measured on 59 recordings (147k words) with a 12-term glossary: 81 spans, 66 of them on
    words already doubtful. Three filters keep false alarms out: the same first sound, a
    difference beyond case ("fibonacci" is fine), and at least one word that is rare in the
    sentence's language: a misheard term comes out as a non-word ("Fibonaci", "Sentrix"),
    while common words that merely sound close are other words ("brick well")."""
    keys = []
    for term in terms.values():
        key = sound(term.text)
        if usable(term) and len(key) >= MIN_HINT_SOUND:
            parts = [w.strip(EDGE).lower() for w in term.text.split()]
            keys.append((term.text, key, parts))
    out = []
    for si, seg in enumerate(t.segments):
        words = seg.words
        if not keys or not words:
            continue
        lang = seg.lang or t.metadata.language_detected or "it"
        sounds = [sound(w.text) for w in words]
        rare = [_zipf(fold(w.text), lang) < RARE_ZIPF if fold(w.text) else False for w in words]
        found = []
        for i in range(len(words)):
            for text, key, parts in keys:
                if not _same_onset(sounds[i], key):
                    continue
                for j in range(i + 1, min(len(words), i + len(parts) + 1) + 1):
                    if words[j - 1].checked:
                        break  # the person already said these words are right
                    heard = "".join(sounds[i:j])
                    if len(heard) > 1.3 * len(key):
                        break  # longer spans only drift further away
                    if len(heard) < 0.7 * len(key) or not any(rare[i:j]):
                        continue
                    shown = [w.text.strip(EDGE).lower() for w in words[i:j]]
                    if any(shown[a : a + len(parts)] == parts for a in range(len(shown))):
                        continue  # the term is already there, as written (case aside)
                    ratio = SequenceMatcher(None, heard, key).ratio()
                    if ratio >= HINT_SIMILAR:
                        found.append((ratio, i, j, text))
        taken: set[int] = set()
        for _, i, j, text in sorted(found, key=lambda f: (-f[0], f[2] - f[1])):
            if taken.isdisjoint(range(i, j)):
                taken.update(range(i, j))
                out.append((si, i, j, text))
    return sorted(out)
