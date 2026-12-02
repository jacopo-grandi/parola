"""Dictation in any app: one short utterance in, its text out (decision 0062).

The native app records while the right Option key is held and posts the audio here when it is
released. Parakeet v3 transcribes it (measured as accurate as Whisper turbo on dictation and five
times faster: results/2026-12-02-dictation-engines.md), the unambiguous fillers are taken out,
and the text goes back. The audio is written to a temporary file only for the model to read and
is deleted at once: nothing is kept.

The model is loaded when the key goes down (so the person's speaking time hides the load), stays
loaded between utterances and is released after ``IDLE_RELEASE`` seconds without dictating (a
declared exception to decision 0027).

All of it runs on one worker thread with its own model instance: MLX ties arrays to the thread
that made them ("There is no Stream(cpu, 1) in current thread"), and the calls' transcription
uses the shared cached model from its own thread.
"""

from __future__ import annotations

import contextlib
import gc
import tempfile
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from parola.clean.fillers import remove_fillers

IDLE_RELEASE = 300.0
# Under 0.1 s there is nothing to transcribe; Parakeet refuses fewer than 160 samples.
MIN_FRAMES = 1600


def _frames(wav_bytes: bytes) -> int:
    import io
    import wave

    try:
        with wave.open(io.BytesIO(wav_bytes)) as w:
            return w.getnframes()
    except (wave.Error, EOFError):
        return 0


def parakeet_load() -> Any:
    """Parakeet from the disk cache, then one tiny decode of quiet noise: MLX compiles its
    kernels on the first pass, which made the first utterance of a session take 0.86 s instead
    of 0.14 (measured 2026-12-02). The key press calls this, so it happens while the person speaks.
    """
    from parakeet_mlx import from_pretrained

    from parola.asr.parakeet_backend import PARAKEET_MODEL
    from parola.models import offline_if_cached

    # Without this, from_pretrained asks the Hugging Face Hub for the latest revision on every
    # load: a network request at runtime (everything must stay local once the models are here).
    offline_if_cached([PARAKEET_MODEL])
    model = from_pretrained(PARAKEET_MODEL)
    with tempfile.TemporaryDirectory(prefix="parola-dictation-warm-") as tmp:
        wav = Path(tmp) / "warm.wav"
        wav.write_bytes(_quiet_noise(0.5))
        model.transcribe(str(wav))
    free_buffers()  # the warm-up's buffers must not leak into the first utterance (see _run)
    return model


def _quiet_noise(seconds: float) -> bytes:
    import io
    import random
    import struct
    import wave

    rng = random.Random(0)
    n = int(16000 * seconds)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(struct.pack(f"<{n}h", *(int(rng.gauss(0, 300)) for _ in range(n))))
    return buf.getvalue()


def parakeet_text(model: Any, wav: Path) -> str:
    return model.transcribe(str(wav)).text.strip()


def free_buffers() -> None:
    from parola.asr import release_buffers

    release_buffers()


class Dictation:
    def __init__(self, load: Callable[[], Any] = parakeet_load,
                 transcribe: Callable[[Any, Path], str] = parakeet_text,
                 free: Callable[[], None] = free_buffers,
                 may_free: Callable[[], bool] = lambda: True,
                 idle_release: float = IDLE_RELEASE) -> None:  # fmt: skip
        """``free`` gives MLX's buffer cache back once the model is dropped, if ``may_free``
        says nothing else is using the models at that moment."""
        self._load = load
        self._transcribe = transcribe
        self._free = free
        self._may_free = may_free
        self._idle = idle_release
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="parola-dictation")
        self._model: Any = None
        self._timer: threading.Timer | None = None
        self._last_use = 0.0

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def warm(self) -> None:
        """Load the model while the person is still speaking; returns at once."""
        self._worker.submit(self._ensure_loaded)

    def transcribe(self, wav_bytes: bytes) -> dict:
        """``{"text", "raw", "ms"}`` for a 16 kHz mono wav; the audio is not kept."""
        return self._worker.submit(self._run, wav_bytes).result()

    def close(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
        self._worker.shutdown(wait=False, cancel_futures=True)

    # -- on the worker thread

    def _ensure_loaded(self) -> None:
        if self._model is None:
            self._model = self._load()
        self._restart_timer()

    def _run(self, wav_bytes: bytes) -> dict:
        start = time.perf_counter()
        if _frames(wav_bytes) < MIN_FRAMES:
            # Nothing heard (an input that gave no audio): an empty text, not a model error.
            return {"text": "", "raw": "", "ms": 0}
        self._ensure_loaded()
        with tempfile.TemporaryDirectory(prefix="parola-dictation-") as tmp:
            wav = Path(tmp) / "utterance.wav"
            wav.write_bytes(wav_bytes)
            raw = self._transcribe(self._model, wav)
        # Measured 2026-12-02 (parakeet-mlx 0.5.3, MLX 0.32.4): with MLX's buffer cache kept,
        # a 4.1 s utterance after an 9 s one came out as "<unk><unk>…", every time; emptying
        # the cache after each utterance fixes it. The call pipeline already empties it after
        # each channel (release_models, decision 0027).
        if self._may_free():
            self._free()
        ms = round((time.perf_counter() - start) * 1000)
        self._restart_timer()
        return {"text": remove_fillers(raw), "raw": raw, "ms": ms}

    def _restart_timer(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
        self._last_use = time.monotonic()
        self._timer = threading.Timer(self._idle, self._schedule_release)
        self._timer.daemon = True
        self._timer.start()

    def _schedule_release(self) -> None:
        with contextlib.suppress(RuntimeError):  # closed meanwhile
            self._worker.submit(self._release)

    def _release(self) -> None:
        # A timer that fired just before an utterance is stale: that utterance restarted it.
        if self._model is None or time.monotonic() - self._last_use < self._idle:
            return
        self._model = None
        gc.collect()
        if self._may_free():
            self._free()
