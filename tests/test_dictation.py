import io
import threading
import time
import wave

import pytest
from fastapi.testclient import TestClient

from parola.app.server import create_app
from parola.dictation import Dictation


def wav_bytes(seconds: float = 0.5) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\0\0" * int(16000 * seconds))
    return buf.getvalue()


class FakeModel:
    """Records the thread it was loaded on and the threads it was used on (MLX needs one)."""

    def __init__(self, text="Ehm, allora, partiamo ehm."):
        self.text = text
        self.loads = []
        self.used_on = []
        self.seen = []

    def load(self):
        self.loads.append(threading.get_ident())
        return self

    def transcribe(self, model, wav):
        assert model is self
        self.used_on.append(threading.get_ident())
        self.seen.append(wav)
        assert wav.read_bytes().startswith(b"RIFF")
        return self.text


def wait_for(condition, timeout=2.0) -> bool:
    """Poll instead of a fixed sleep: under a loaded test run the worker can be late."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return condition()


def make(model, **kw) -> Dictation:
    return Dictation(load=model.load, transcribe=model.transcribe, **kw)


def test_text_without_fillers_and_audio_not_kept():
    model = FakeModel()
    d = make(model, free=lambda: None)
    out = d.transcribe(wav_bytes())
    d.close()
    assert out["text"] == "Allora, partiamo." and out["raw"] == "Ehm, allora, partiamo ehm."
    assert not model.seen[0].exists() and not model.seen[0].parent.exists()


def test_empty_audio_gives_empty_text_without_the_model():
    model = FakeModel()
    d = make(model, free=lambda: None)
    assert d.transcribe(wav_bytes(0))["text"] == ""
    d.close()
    assert model.seen == []


def test_load_and_use_on_one_thread_and_load_once():
    model = FakeModel()
    d = make(model, free=lambda: None)
    d.warm()
    results = []
    threads = [threading.Thread(target=lambda: results.append(d.transcribe(wav_bytes())))
               for _ in range(3)]  # fmt: skip
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    d.close()
    assert len(results) == 3 and len(model.loads) == 1
    assert set(model.used_on) == set(model.loads)  # never on another thread


def test_model_dropped_after_idle_time_buffers_freed_unless_busy():
    freed = []
    busy = {"on": True}
    model = FakeModel()
    d = make(model, free=lambda: freed.append(1), may_free=lambda: not busy["on"],
             idle_release=0.05)  # fmt: skip
    d.transcribe(wav_bytes())
    assert wait_for(lambda: not d.loaded)
    assert freed == []  # dropped, but a call was using MLX: cache kept
    busy["on"] = False
    d.transcribe(wav_bytes())
    # Once after the utterance (MLX's stale buffers, see Dictation._run), once at the release.
    assert wait_for(lambda: not d.loaded and freed == [1, 1])
    assert len(model.loads) == 2


def test_buffers_freed_after_every_utterance():
    freed = []
    d = make(FakeModel(), free=lambda: freed.append(1))
    d.transcribe(wav_bytes())
    d.transcribe(wav_bytes())
    d.close()
    assert freed == [1, 1]


def test_a_new_utterance_postpones_the_release():
    d = make(FakeModel(), free=lambda: None, idle_release=0.6)
    d.transcribe(wav_bytes())
    time.sleep(0.4)
    d.transcribe(wav_bytes())
    time.sleep(0.4)  # 0.8 s after the first utterance, 0.4 s after the second
    assert d.loaded
    d.close()


def test_warm_loads_in_the_background_and_starts_the_idle_clock():
    model = FakeModel()
    d = make(model, free=lambda: None, idle_release=0.05)
    d.warm()
    assert wait_for(lambda: len(model.loads) == 1)
    assert wait_for(lambda: not d.loaded)


class Models:
    def __init__(self, state="ready"):
        self.state = state

    def status(self):
        return {"state": self.state}


@pytest.fixture
def make_client(tmp_path):
    def build(models_state="ready"):
        d = make(FakeModel("Mh, ciao a tutti."), free=lambda: None)
        return TestClient(create_app(tmp_path, models=Models(models_state), dictation=d))

    return build


def test_endpoint_returns_the_clean_text(make_client):
    client = make_client()
    assert client.post("/api/dictation/warm").json() == {"ok": True}
    r = client.post("/api/dictation", content=wav_bytes(), headers={"Content-Type": "audio/wav"})
    assert r.status_code == 200
    assert r.json()["text"] == "Ciao a tutti." and r.json()["raw"] == "Mh, ciao a tutti."


def test_endpoint_rejects_non_wav_and_missing_models(make_client):
    assert make_client().post("/api/dictation", content=b"nope").status_code == 400
    assert make_client("missing").post("/api/dictation", content=wav_bytes()).status_code == 409
