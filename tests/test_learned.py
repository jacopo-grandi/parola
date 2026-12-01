"""The glossary learned from corrections, on made-up calls: it starts empty and only suggests."""

from datetime import UTC, datetime

from parola import editing
from parola.learned import (
    MIN_CORRECTIONS,
    changes,
    combine,
    hints,
    is_term,
    learn,
    sound,
    suggest,
)
from parola.schema import Metadata, Segment, Transcript, Word


def call(*lines: str) -> Transcript:
    segments, t = [], 0.0
    for line in lines:
        words = []
        for tok in line.split():
            words.append(Word(text=tok, start=t, end=t + 0.3, doubtful=True))
            t += 0.4
        segments.append(Segment(start=words[0].start, end=words[-1].end, text=line, words=words))
    meta = Metadata(audio_file="x.wav", duration=t, created_at=datetime(2026, 10, 16, tzinfo=UTC),
                    parola_version="0")  # fmt: skip
    return Transcript(metadata=meta, segments=segments)


def corrected(lines, fixes) -> Transcript:
    """A call where each (segment, start, end, text) was corrected by the person."""
    t = call(*lines)
    for seg, start, end, text in fixes:
        editing.correct(t, seg, start, end, text)
    return t


def test_it_starts_empty():
    assert learn([]) == {}
    assert suggest("fibo nacci", learn([])) == []


def test_terms_are_names_acronyms_and_rare_words_not_grammar():
    assert is_term("Fibonacci") and is_term("e-book") and is_term("QX")
    assert is_term("mulching") and is_term("Q4")
    assert not is_term("ha") and not is_term("perché") and not is_term("la riunione")


def test_rarity_is_measured_in_the_language_of_the_call():
    assert is_term("baking soda", "it")  # English business words in Italian speech
    assert not is_term("baking soda", "en")


def test_a_term_is_suggested_only_after_enough_corrections():
    once = [corrected(["parliamo di fibo nacci"], [(0, 2, 4, "Fibonacci")])]
    assert suggest("fibo nacci", learn(once)) == []
    twice = [*once, corrected(["il fibo nacci va"], [(0, 1, 3, "Fibonacci")])]
    terms = learn(twice)
    assert terms["fibonacci"].count == MIN_CORRECTIONS
    (s,) = suggest("fibo nacci", terms)
    assert (s.text, s.term, s.exact) == ("Fibonacci", "Fibonacci", True)


def test_grammar_fixes_are_not_learned():
    t = [corrected(["lui a detto"], [(0, 1, 2, "ha")]) for _ in range(3)]
    assert learn(t) == {}


def test_a_close_spelling_is_suggested_too():
    t = [corrected(["il beking soda"], [(0, 1, 3, "baking soda")]) for _ in range(2)]
    t += [corrected(["i ki"], [(0, 1, 2, "QX")]) for _ in range(2)]
    (s, *_) = suggest("bakin soda", learn(t))
    # Only "beking" was wrong, and "soda" is an Italian word too: the term is "baking".
    assert (s.term, s.text, s.exact) == ("baking", "baking soda", False)


def test_the_suggestion_replaces_only_the_matching_words():
    t = [corrected(["il fibo nacci"], [(0, 1, 3, "Fibonacci")]) for _ in range(2)]
    (s,) = suggest("il fibo nacci", learn(t))
    assert s.text == "il Fibonacci"


def test_a_term_differing_only_in_case_and_dots_is_still_suggested():
    # "parola" corrected to "P.A.R.O.L.A.": same letters, but the correction IS the spelling.
    t = [corrected(["parliamo di parola adesso"], [(0, 2, 3, "P.A.R.O.L.A.")]) for _ in range(2)]
    terms = learn(t)
    assert terms["parola"].count == 2
    (s,) = suggest("parola", terms)
    assert (s.term, s.exact) == ("P.A.R.O.L.A.", True)
    assert suggest("P.A.R.O.L.A.", terms) == []  # already written that way
    assert suggest("P.A.R.O.L.A.,", terms) == []  # even with punctuation attached


def test_a_case_only_brand_correction_is_learned():
    # "zentrix" -> "Zentrix": same letters and sounds, but the brand's casing is the point.
    t = [corrected(["usiamo zentrix qui"], [(0, 1, 2, "Zentrix")]) for _ in range(2)]
    (s,) = suggest("zentrix", learn(t))
    assert (s.term, s.exact) == ("Zentrix", True)
    assert suggest("Zentrix", learn(t)) == []  # already written that way


def test_nothing_is_suggested_for_what_is_already_right():
    t = [corrected(["il fibo nacci"], [(0, 1, 3, "Fibonacci")]) for _ in range(2)]
    assert suggest("Fibonacci", learn(t)) == []


def test_an_undone_correction_is_forgotten():
    t = corrected(["il fibo nacci"], [(0, 1, 3, "Fibonacci")])
    editing.undo(t)
    assert learn([t, t]) == {}


def test_glossary_command(tmp_path, capsys):
    from parola.cli import main

    assert main(["glossary", "--dir", str(tmp_path)]) == 0
    assert "empty" in capsys.readouterr().out
    for i in range(2):
        corrected(["il fibo nacci"], [(0, 1, 3, "Fibonacci")]).save(tmp_path / f"c{i}.json")
    assert main(["glossary", "--dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "Fibonacci" in out and "suggested" in out and "fibo nacci (2)" in out


# ---------------------------------------------------------------- the written glossary (0061)


def plain(*lines: str, lang: str = "it") -> Transcript:
    """A call as Whisper wrote it, nothing doubtful: hints must find terms on their own."""
    t = call(*lines)
    for seg in t.segments:
        seg.lang = lang
        for w in seg.words:
            w.doubtful = False
    return t


def written(*terms: str) -> dict:
    return combine({}, list(terms), [])


def test_sound_keys_meet_where_whisper_misspells():
    assert sound("brick well") == sound("Brickwell") == "prikuel"
    assert sound("Fibonaci") == sound("Fibonacci") and sound("Sentrix") == sound("Zentrix")


def test_a_written_term_is_suggested_from_the_start_by_its_sound():
    (s,) = suggest("brick well", written("Brickwell"))
    assert (s.term, s.count, s.added) == ("Brickwell", 0, True)
    assert suggest("riunione", written("Brickwell")) == []


def test_a_written_term_keeps_what_corrections_taught_and_a_dismissed_one_is_gone():
    learned = learn([corrected(["il fibo nacci"], [(0, 1, 3, "Fibonacci")])] * 2)
    terms = combine(learned, ["fibonacci"], [])
    (term,) = terms.values()
    assert term.text == "fibonacci" and term.added and term.count == 2
    assert combine(learned, [], ["Fibonacci"]) == {}


def test_hints_find_a_misheard_term_without_changing_anything():
    t = plain("abbiamo studiato Fibonaci ieri", "uso il concime Sentrix")
    before = t.model_dump_json()
    found = hints(t, written("Fibonacci", "Zentrix"))
    assert found == [(0, 2, 3, "Fibonacci"), (1, 3, 4, "Zentrix")]
    assert t.model_dump_json() == before


def test_hints_leave_alone_common_words_other_sounds_and_mere_case():
    terms = written("Ventrix", "Brickwell", "Fibonacci", "Zentrix")
    t = plain("il ventre è pieno", "studiamo fibonacci ogni giorno", "usiamo Zentrix")
    assert hints(t, terms) == []
    assert hints(plain("the brick well is deep", lang="en"), terms) == []


def test_hints_skip_short_terms_and_words_already_checked():
    assert hints(plain("il QXX va bene"), written("QX")) == []
    t = plain("abbiamo studiato Fibonaci ieri")
    editing.confirm(t, 0, 2, 3)
    assert hints(t, written("Fibonacci")) == []


def test_a_term_corrected_once_is_not_hinted_until_written_or_learned():
    once = learn([corrected(["uso il concime sentriks"], [(0, 3, 4, "Zentrix")])])
    t = plain("uso il concime Sentrix")
    assert hints(t, combine(once, [], [])) == []
    assert hints(t, combine(once, ["Zentrix"], [])) == [(0, 3, 4, "Zentrix")]


def test_the_glossary_command_reads_past_other_json_files(tmp_path, capsys):
    from parola.cli import main

    corrected(["il fibo nacci"], [(0, 1, 3, "Fibonacci")]).save(tmp_path / "c.json")
    (tmp_path / "projects.json").write_text('{"projects": [], "calls": {}}')
    (tmp_path / "glossary.json").write_text('{"added": ["Zentrix"], "dismissed": []}')
    assert main(["glossary", "--dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "Zentrix" in out and "added" in out and "Fibonacci" in out


def test_only_the_words_a_correction_changed_are_learned():
    """Retyping the sentence around the wrong word used to teach the whole sentence."""

    def ch(before: str, after: str) -> list[tuple[str, str]]:
        return changes(before.split(" "), after.split(" "))

    assert ch("il macinino e pronto", "il mulching è pronto") == [("macinino", "mulching")]
    assert ch("fibonaci 2", "Fibonacci 2") == [("fibonaci", "Fibonacci")]  # the number was right
    assert ch("fibo nacci con loro", "Fibonacci con loro") == [("fibo nacci", "Fibonacci")]
    assert ch("il qu ics 1", "Il QX1") == [("qu ics 1", "QX1")]
    # A rare word kept beside the change is part of the term: "bed" is not Italian.
    assert ch("raise bed", "raised bed") == [("raise bed", "raised bed")]
    assert ch("zentrix", "Zentrix") == [("zentrix", "Zentrix")]  # the brand's own case
    assert ch("la riunione", "La riunione") == []  # a capital letter is not a term
    terms = learn([corrected(["il macinino e pronto"], [(0, 0, 4, "il mulching è pronto")])])
    assert [(t.text, dict(t.heard)) for t in terms.values()] == [("mulching", {"macinino": 1})]
