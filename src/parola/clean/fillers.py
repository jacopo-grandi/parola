"""Take the unambiguous fillers out of a dictated text (decision 0062).

Dictation writes into other apps, where "ehm" is noise. This is the smallest piece of the clean
layer (conventions §3.1, first row) that needs no judgement: it removes only the filler forms
of the closed inventory (conventions §2.2) that are never words, and fixes the commas and the
capital letter the removal leaves behind. ``eh``, ``ah`` and ``oh`` stay: they are often words
("eh? non ho sentito", "ah, sì"). A form followed by ``?`` stays too. Nothing is ever added
or reworded: the output is the input's words minus some of them (tested).
The full clean layer (Phase 6) will replace this.
"""

from __future__ import annotations

import re

# Closed inventory (conventions §2.2) minus the forms that are also words. Italian: ehm and its
# variants (ehmm, uhm, emm), mh and its variants (mmm, hmm). English: uh, um and their variants
# (uhh, umm, erm). "er" is left out: Roman Italian uses it as an article ("er più").
FILLERS = frozenset(
    {"ehm", "ehmm", "emm", "uhm", "mh", "mhm", "mmh", "mm", "mmm", "hm", "hmm",
     "uh", "uhh", "um", "umm", "erm"}
)  # fmt: skip

_EDGE = re.compile(r"^(\W*)(.*?)(\W*)$", re.S)
_SENTENCE_END = (".", "!", "?", "…")


def _is_filler(token: str) -> bool:
    lead, core, trail = _EDGE.match(token).groups()
    return core.lower() in FILLERS and not lead and "?" not in trail


def remove_fillers(text: str) -> str:
    """``"Ehm, allora, partiamo ehm."`` -> ``"Allora, partiamo."``"""
    out: list[str] = []
    capitalize_next = False
    for token in text.split():
        if not _is_filler(token):
            if capitalize_next and token[:1].islower():
                token = token[:1].upper() + token[1:]
            capitalize_next = False
            out.append(token)
            continue
        trail = _EDGE.match(token).group(3)
        sentence_start = not out or out[-1].endswith(_SENTENCE_END)
        if sentence_start and token[:1].isupper():
            # "Ehm, allora" -> "Allora": the sentence keeps its capital.
            capitalize_next = True
        if trail.endswith(_SENTENCE_END) and out:
            # "partiamo ehm." -> "partiamo.": the full stop belongs to the sentence.
            out[-1] = out[-1].rstrip(",;:") + trail[-1]
    result = " ".join(out)
    # A comma left at the very end ("sì, ehm") has nothing to separate.
    return result.rstrip(",;:")
