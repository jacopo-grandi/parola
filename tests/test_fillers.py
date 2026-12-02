import re

import pytest

from parola.clean.fillers import FILLERS, remove_fillers


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Ehm, allora, partiamo dalla ricetta.", "Allora, partiamo dalla ricetta."),
        ("Allora, ehm, partiamo.", "Allora, partiamo."),
        ("Partiamo ehm.", "Partiamo."),
        ("Sì, ehm", "Sì"),
        ("Fatto. Mh, poi vediamo.", "Fatto. Poi vediamo."),
        ("So, um, I think uh we should go.", "So, I think we should go."),
        ("Uhm Fibonacci parte da zero.", "Fibonacci parte da zero."),
        ("Mmm... ok", "Ok"),
        ("ehm", ""),
        ("", ""),
    ],
)
def test_removes_the_unambiguous_fillers(text, expected):
    assert remove_fillers(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Eh? Non ho sentito.",  # interrogative eh: a word
        "Ah, sì, ho capito.",  # ah of understanding: a word
        "Oh, che bello.",
        "Eh, partiamo.",  # eh: often a filler, but ambiguous, so it stays
        "Hmm? Davvero?",  # a filler form asking something stays
        "Er più bello der quartiere.",  # Roman article
        "Umbria, umami, humming.",  # filler forms inside words never match
        "Il numero è (mh) giusto.",  # with leading punctuation: not touched
    ],
)
def test_leaves_words_alone(text):
    assert remove_fillers(text) == text


def _words(text: str) -> list[str]:
    return [re.sub(r"\W", "", w).lower() for w in text.split() if re.sub(r"\W", "", w)]


@pytest.mark.parametrize(
    "text",
    [
        "Ehm, allora, ehm, partiamo dalla ricetta, uh, e poi mh vediamo.",
        "Um, the first loaf, umm, was a bit flat, erm, però il secondo, ehm, è venuto bene.",
        "Hmm. Hm, mh, mm. Ok?",
        "Tipo, ehm, costa dieci euro, eh?",
    ],
)
def test_never_adds_or_rewords(text):
    # The output's words are the input's words in order, minus inventory fillers only.
    before, after = _words(text), _words(remove_fillers(text))
    it = iter(before)
    assert all(w in it for w in after), "output is not a subsequence of the input"
    removed = list(before)
    for w in after:
        removed.remove(w)
    assert all(w in FILLERS for w in removed)
