"""The first download of the models: asked for, counted in bytes, refused while missing."""

import hashlib
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from parola import models
from parola.app.server import create_app


def info(name, size, cached=False):
    return SimpleNamespace(filename=name, file_size=size, will_download=not cached)


TOTTI = "jacopo-grandi/totti-en-it"
TOTTI_FILES = {"config.json": 3, "model.bin": 500, "shared_vocabulary.json": 20,
               "source.spm": 10, "target.spm": 11}  # fmt: skip


@pytest.fixture
def hub(monkeypatch, tmp_path):
    """A fake Hugging Face Hub: each file reports its bytes in two chunks, as tqdm updates.

    ToTTI's files are written into a fake cache folder, checked against fake digests."""
    import huggingface_hub

    from parola.totti import translator

    snapshot = tmp_path / "totti-snapshot"
    snapshot.mkdir()
    monkeypatch.setattr(translator, "TOTTI_SHA256", {
        name: hashlib.sha256(b"t" * size).hexdigest() for name, size in TOTTI_FILES.items()
    })  # fmt: skip
    monkeypatch.setattr(translator, "hub_dir",
                        lambda: snapshot if all((snapshot / f).exists() for f in TOTTI_FILES)
                        else None)  # fmt: skip
    repos = {
        TOTTI: [info(name, size) for name, size in TOTTI_FILES.items()]
        + [info("README.md", 9)],  # the model card: not needed by the app
        "mlx-community/whisper-large-v3-turbo": [info("config.json", 100, cached=True),
                                                 info("weights.safetensors", 1000)],
        "mlx-community/parakeet-tdt-0.6b-v3": [info("config.json", 50),
                                               info("model.safetensors", 2000),
                                               info("README.md", 7)],  # not read by parakeet
    }  # fmt: skip
    fetched = Fetched()

    def snapshot_download(repo, revision=None, dry_run=False):
        assert dry_run
        assert (revision == "v1") == (repo == TOTTI)  # ToTTI pinned to its tag
        if repo not in repos:
            raise OSError(f"{repo}: repository not found")
        return repos[repo]

    def hf_hub_download(repo, filename, revision=None, tqdm_class=None):
        size = next(i.file_size for i in repos[repo] if i.filename == filename)
        with tqdm_class(total=size) as bar:
            bar.update(size // 2)
            bar.update_transfer(size)  # network bytes: not counted twice
            bar.set_postfix_str("10 MB/s")
            bar.update(size - size // 2)
        fetched.append((repo, filename))
        if repo == TOTTI:
            (snapshot / filename).write_bytes(b"t" * size)
            return str(snapshot / filename)
        return f"/cache/{repo}/{filename}"

    monkeypatch.setattr(huggingface_hub, "snapshot_download", snapshot_download)
    monkeypatch.setattr(huggingface_hub, "hf_hub_download", hf_hub_download)
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    fetched.repos, fetched.snapshot = repos, snapshot
    return fetched


class Fetched(list):
    pass


WHISPER = "mlx-community/whisper-large-v3-turbo"
PARAKEET = "mlx-community/parakeet-tdt-0.6b-v3"


def missing(monkeypatch, hub, voices=True, second=True, translation=True):
    """Nothing on disk but what the fake hub has fetched so far (and what is left out)."""
    monkeypatch.setattr(models, "models_ready", lambda: (WHISPER, "weights.safetensors") in hub)
    if second:
        monkeypatch.setattr(models, "second_ready", lambda: (PARAKEET, "model.safetensors") in hub)
    if translation:
        from parola.totti import translator

        monkeypatch.setattr(models, "translation_ready", lambda: translator.hub_dir() is not None)
    monkeypatch.setattr(models, "_diarization_ready", lambda: not voices)
    received = []

    def ensure_models(on_bytes):
        on_bytes(models.DIARIZATION_BYTES)
        received.append(True)

    monkeypatch.setattr("parola.diarize.ensure_models", ensure_models)
    return received


def wait(download, timeout=5.0):
    end = time.monotonic() + timeout
    while download.downloading():
        if time.monotonic() > end:
            break
        time.sleep(0.01)
    return download.status()


SPEECH = [(WHISPER, "weights.safetensors")]
SECOND = [(PARAKEET, "config.json"), (PARAKEET, "model.safetensors")]
TOTTI_FETCHED = [(TOTTI, name) for name in TOTTI_FILES]


def test_nothing_is_downloaded_before_asking(monkeypatch, hub):
    from parola import model_choice

    missing(monkeypatch, hub)
    d = models.ModelDownload()
    st = d.status()
    sizes = model_choice.SUGGESTED_BYTES
    assert (st["state"], st["second"], st["translation"]) == ("missing",) * 3
    assert st["done"] == 0 and st["total"] == sum(sizes.values()) + models.DIARIZATION_BYTES
    assert st["choice"] == model_choice.SUGGESTED and st["sizes"] == sizes
    assert hub == []


def test_download_counts_the_bytes_of_the_files_still_missing(monkeypatch, hub):
    voices = missing(monkeypatch, hub)
    d = models.ModelDownload()
    d.start()
    st = wait(d)
    assert (st["state"], st["second"], st["translation"]) == ("ready",) * 3
    # The cached config, the README parakeet never reads and ToTTI's model card are skipped;
    # what a call needs comes first, then the second opinion, then ToTTI.
    assert hub == SPEECH + SECOND + TOTTI_FETCHED
    assert st["total"] == 1000 + 50 + 2000 + models.DIARIZATION_BYTES + sum(TOTTI_FILES.values())
    assert st["done"] == st["total"] and voices == [True]


def test_only_the_transcription_is_downloaded_when_the_rest_is_left_out(monkeypatch, hub):
    from parola import model_choice

    missing(monkeypatch, hub, voices=False)
    model_choice.save({"speech": WHISPER, "second": None, "translation": None})
    d = models.ModelDownload()
    st = d.status()
    assert (st["second"], st["translation"]) == ("off", "off")
    assert st["total"] == model_choice.SUGGESTED_BYTES["speech"]
    d.start()
    st = wait(d)
    assert st["state"] == "ready" and hub == SPEECH
    assert (st["second"], st["translation"]) == ("off", "off")


def test_a_model_of_ones_own_comes_from_its_repository(monkeypatch, hub):
    from parola import model_choice

    mine = "someone/whisper-small-it-mlx"
    hub.repos[mine] = [
        info("config.json", 7),
        info("weights.npz", 300),
        info("weights.safetensors", 400),
        info("pytorch_model.bin", 900),
    ]
    monkeypatch.setattr(models, "models_ready", lambda: (mine, "weights.safetensors") in hub)
    monkeypatch.setattr(models, "_diarization_ready", lambda: True)
    model_choice.save({"speech": mine, "second": None, "translation": None})
    d = models.ModelDownload()
    assert d.status()["total"] == 0 and d.status()["sizes"]["speech"] is None  # not known yet
    d.start()
    st = wait(d)
    # One weights file only, and never the PyTorch one.
    assert st["state"] == "ready" and hub == [(mine, "config.json"), (mine, "weights.safetensors")]
    assert st["total"] == 7 + 400


def test_a_repository_of_another_family_is_refused(monkeypatch, hub):
    from parola import model_choice

    hub.repos["someone/not-whisper"] = [info("config.json", 7), info("model.safetensors", 300)]
    missing(monkeypatch, hub, voices=False)
    model_choice.save({"speech": "someone/not-whisper", "second": PARAKEET, "translation": None})
    d = models.ModelDownload()
    d.start()
    st = wait(d)
    assert st["state"] == "error" and "weights.safetensors o weights.npz" in st["message"]
    assert st["second"] == "missing" and hub == []  # not tried: offered again with the retry


def test_a_wrong_second_model_never_stops_the_calls(monkeypatch, hub):
    from parola import model_choice

    hub.repos["someone/not-parakeet"] = [info("config.json", 7)]
    missing(monkeypatch, hub, voices=False)
    model_choice.save({"speech": WHISPER, "second": "someone/not-parakeet", "translation": None})
    monkeypatch.setattr(models, "second_ready", lambda: False)
    d = models.ModelDownload()
    d.start()
    st = wait(d)
    assert st["state"] == "ready" and hub == SPEECH
    assert st["second"] == "error" and "model.safetensors" in st["second_message"]


def test_progress_is_bytes_written_not_bytes_twice(monkeypatch, hub):
    from parola import model_choice

    missing(monkeypatch, hub, voices=False)
    d = models.ModelDownload()
    d._download(["speech", "second", "translation"], model_choice.load())
    assert d.done == d.total == 1000 + 50 + 2000 + sum(TOTTI_FILES.values())


def test_without_totti_on_the_hub_the_calls_still_get_their_models(monkeypatch, hub):
    missing(monkeypatch, hub, voices=False)
    del hub.repos[TOTTI]  # e.g. not uploaded yet, or the Hub refuses it
    d = models.ModelDownload()
    d.start()
    st = wait(d)
    assert st["state"] == "ready" and hub == SPEECH + SECOND
    assert st["translation"] == "error" and "not found" in st["translation_message"]


def test_a_changed_totti_file_is_refused_and_removed(monkeypatch, hub):
    from parola.totti import translator

    missing(monkeypatch, hub, voices=False)
    translator.TOTTI_SHA256["model.bin"] = "0" * 64  # the tag moved to other weights
    d = models.ModelDownload()
    d.start()
    st = wait(d)
    assert st["state"] == "ready" and st["translation"] == "error"
    assert "model.bin" in st["translation_message"]
    assert not (hub.snapshot / "model.bin").exists() and translator.hub_dir() is None


def test_an_install_with_the_speech_models_gets_totti_alone(monkeypatch, hub):
    from parola.totti import translator

    monkeypatch.setattr(models, "translation_ready", lambda: translator.hub_dir() is not None)
    d = models.ModelDownload()  # conftest: the speech models are on disk
    assert d.status()["state"] == "ready" and d.status()["translation"] == "missing"
    assert d.status()["total"] == translator.TOTTI_BYTES
    st = d.start()
    assert st["state"] == "ready"  # calls are never held up by the translation
    st = wait(d)
    assert st["translation"] == "ready" and hub == TOTTI_FETCHED
    assert st["done"] == st["total"] == sum(TOTTI_FILES.values())


def test_failure_can_be_retried(monkeypatch, hub):
    missing(monkeypatch, hub, voices=False)
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    d = models.ModelDownload()
    d.start()
    st = wait(d)
    assert st["state"] == "error" and "HF_HUB_OFFLINE" in st["message"]
    assert st["translation"] == "missing"  # not tried: offered again with the retry
    monkeypatch.delenv("HF_HUB_OFFLINE")
    d.start()
    st = wait(d)
    assert st["state"] == "ready" and st["translation"] == "ready"


def test_ready_models_need_no_download(hub):
    d = models.ModelDownload()  # conftest: the models are on disk
    assert d.start()["state"] == "ready" and hub == []


def test_the_app_will_not_record_or_import_without_the_models(monkeypatch, tmp_path, hub):
    missing(monkeypatch, hub)
    client = TestClient(create_app(tmp_path))
    assert client.get("/api/record/status").json()["models"] == "missing"
    assert client.post("/api/record/start", json={}).status_code == 409
    r = client.post("/api/import?filename=a.wav", content=b"RIFF")
    assert r.status_code == 409
    assert client.get("/api/models").json()["state"] == "missing"


def test_the_app_saves_a_choice_and_refuses_a_bad_one(tmp_path, hub, model_choice_file):
    import json

    client = TestClient(create_app(tmp_path))
    r = client.post("/api/models/choice", json={"speech": "not a name", "second": None,
                                                "translation": None})  # fmt: skip
    assert r.status_code == 400 and "proprietario/nome" in r.json()["detail"]
    assert not model_choice_file.exists()  # nothing written
    r = client.post("/api/models/choice", json={"speech": WHISPER, "second": None,
                                                "translation": TOTTI})  # fmt: skip
    assert r.status_code == 200 and r.json()["second"] == "off"
    assert json.loads(model_choice_file.read_text())["second"] is None


def test_progress_follows_the_network_while_the_file_is_reassembled():
    reports = []
    bar = models._progress_class(reports.append, 1000)(total=1000)
    bar.update_transfer(400)  # received, not written yet
    bar.update(300)  # written: still behind what was received
    bar.update(500)
    bar.update_transfer(700)  # more received than the file: compressed chunks re-sent
    assert reports == [0, 400, 400, 800, 1000]


def test_totti_alone_failing_never_marks_the_speech_models_broken(monkeypatch, hub):
    from parola.totti import translator

    monkeypatch.setattr(models, "translation_ready", lambda: translator.hub_dir() is not None)
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    d = models.ModelDownload()
    d.start()
    st = wait(d)
    assert st["state"] == "ready" and st["translation"] == "error"
    assert "HF_HUB_OFFLINE" in st["translation_message"] and hub == []
