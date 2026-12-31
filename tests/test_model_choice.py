"""The model of each role (decision 0065): suggested, of one's own, or left out."""

import json
from datetime import UTC, datetime

import pytest

from parola import model_choice
from parola.schema import Segment, Transcript, Word
from parola.schema.transcript import Metadata


def whisper_folder(tmp_path, weights="weights.npz"):
    d = tmp_path / "my-whisper"
    d.mkdir()
    (d / "config.json").write_text("{}")
    (d / weights).write_bytes(b"w")
    return d


def test_without_a_file_the_suggested_models_are_the_choice():
    assert model_choice.load() == model_choice.SUGGESTED


def test_a_saved_choice_is_read_back(model_choice_file, tmp_path):
    folder = whisper_folder(tmp_path)
    saved = model_choice.save({"speech": str(folder), "second": None,
                               "translation": model_choice.SUGGESTED["translation"]})  # fmt: skip
    assert saved["speech"] == str(folder) and saved["second"] is None
    assert model_choice.load() == saved
    assert json.loads(model_choice_file.read_text()) == saved


def test_a_damaged_file_falls_back_to_the_suggested_models(model_choice_file):
    model_choice_file.write_text("{not json")
    assert model_choice.load() == model_choice.SUGGESTED
    model_choice_file.write_text(json.dumps({"speech": None, "second": 3}))
    assert model_choice.load() == model_choice.SUGGESTED  # speech is never left out


@pytest.mark.parametrize("spec", ["whisper", "a/b/c", "/", "owner/ name", "https://hf.co/a/b"])
def test_a_name_that_is_neither_repository_nor_folder_is_refused(spec):
    with pytest.raises(model_choice.ChoiceError):
        model_choice.check("speech", spec)


def test_the_transcription_cannot_be_left_out():
    with pytest.raises(model_choice.ChoiceError, match="trascrizione"):
        model_choice.check("speech", "  ")
    assert model_choice.check("second", "") is None
    assert model_choice.check("translation", None) is None


def test_a_folder_must_hold_its_familys_files(tmp_path):
    folder = whisper_folder(tmp_path)
    assert model_choice.check("speech", str(folder)) == str(folder)
    with pytest.raises(model_choice.ChoiceError, match=r"model\.safetensors"):
        model_choice.check("second", str(folder))  # a Whisper is not a Parakeet
    with pytest.raises(model_choice.ChoiceError, match="non esiste"):
        model_choice.check("speech", str(tmp_path / "nowhere"))


def test_a_folder_under_home_is_accepted_with_a_tilde(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    whisper_folder(tmp_path)
    assert model_choice.check("speech", "~/my-whisper") == str(tmp_path / "my-whisper")


def test_nothing_is_written_when_one_role_is_wrong(model_choice_file):
    with pytest.raises(model_choice.ChoiceError):
        model_choice.save({"speech": model_choice.SUGGESTED["speech"], "second": "bad name",
                           "translation": None})  # fmt: skip
    assert not model_choice_file.exists()


def test_one_file_per_need_and_the_extras_the_library_reads():
    names = ["README.md", "weights.safetensors", "weights.npz", "config.json"]
    assert model_choice.wanted("speech", names) == ["config.json", "weights.safetensors"]
    marian = ["model.bin", "source.spm", "target.spm", "shared_vocabulary.json", "config.json",
              "pytorch_model.bin"]  # fmt: skip
    assert set(model_choice.wanted("translation", marian)) == set(marian) - {"pytorch_model.bin"}


def test_a_local_folder_is_ready_while_its_files_are_there(tmp_path):
    folder = whisper_folder(tmp_path, weights="weights.safetensors")
    assert model_choice.ready("speech", str(folder))
    (folder / "weights.safetensors").unlink()
    assert not model_choice.ready("speech", str(folder))
    assert not model_choice.ready("second", None)


def test_only_the_chosen_and_downloaded_second_opinion_is_used(tmp_path, monkeypatch):
    monkeypatch.setattr(model_choice, "ready", lambda role, spec: spec is not None)
    assert model_choice.chosen_ready("second") == model_choice.SUGGESTED["second"]
    model_choice.save({"speech": model_choice.SUGGESTED["speech"], "second": None,
                       "translation": None})  # fmt: skip
    assert model_choice.chosen_ready("second") is None


# ------------------------------------------------------------ what changes without a model


def transcript(probabilities):
    words = [Word(text=f"w{i}", start=i, end=i + 0.5, probability=p)
             for i, p in enumerate(probabilities)]  # fmt: skip
    seg = Segment(start=0, end=len(words), text=" ".join(w.text for w in words), words=words)
    meta = Metadata(audio_file="a.wav", duration=10, parola_version="0",
                    created_at=datetime(2026, 12, 31, tzinfo=UTC))  # fmt: skip
    return Transcript(metadata=meta, segments=[seg])


def test_without_a_second_opinion_whispers_unsure_words_are_doubtful():
    from parola.capture.recorder import mark_doubts
    from parola.doubt import UNSURE_BELOW, unsure_words

    t = transcript([0.95, 0.79, None, 0.8, 0.2])
    assert unsure_words(t) == {1, 4}  # no probability (a reference, a gap repair): not flagged
    assert mark_doubts(t, None, UNSURE_BELOW) == 2
    assert [w.doubtful for w in t.segments[0].words] == [False, True, False, False, True]
    assert mark_doubts(transcript([0.1]), None) == 0  # `parola record --no-doubt`: none at all


def test_the_calls_use_the_chosen_models(monkeypatch):
    from parola.capture import session

    monkeypatch.setattr("parola.models.offline_if_cached", lambda repos: True)
    monkeypatch.setattr(model_choice, "ready", lambda role, spec: spec is not None)
    whisper, second = session.default_backends()
    assert whisper.model == model_choice.SUGGESTED["speech"]
    assert second.model == model_choice.SUGGESTED["second"]
    model_choice.save({"speech": "someone/whisper-it", "second": None, "translation": None})
    whisper, second = session.default_backends()
    assert whisper.model == "someone/whisper-it" and second is None


def test_no_translator_when_translation_is_left_out(tmp_path):
    from parola.totti.translator import Translator

    model_choice.save({"speech": model_choice.SUGGESTED["speech"], "second": None,
                       "translation": None})  # fmt: skip
    t = Translator()
    assert t.model_dir is None and not t.available() and t.name == ""


def test_dictation_runs_on_whisper_without_a_second_opinion(monkeypatch):
    from parola import dictation

    monkeypatch.setattr(dictation, "parakeet_load", lambda spec: f"parakeet {spec}")
    monkeypatch.setattr(dictation, "whisper_load", lambda spec: f"whisper {spec}")
    monkeypatch.setattr(model_choice, "ready", lambda role, spec: spec is not None)
    assert dictation.chosen_load() == ("parakeet", f"parakeet {model_choice.SUGGESTED['second']}")
    model_choice.save({"speech": "someone/whisper-it", "second": None, "translation": None})
    assert dictation.chosen_load() == ("whisper", "whisper someone/whisper-it")
