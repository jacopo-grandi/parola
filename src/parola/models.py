"""Keep model loading offline once the weights are cached.

huggingface_hub contacts the Hub every time a model is loaded, even when it is already cached,
to look for updates. CLAUDE.md allows the network only for the first download, so parola switches
the Hub to offline mode whenever every model it needs is already on disk.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def is_cached(repo: str) -> bool:
    from huggingface_hub import snapshot_download

    try:
        snapshot_download(repo, local_files_only=True)
    except Exception:
        return False
    return True


def offline_if_cached(repos: list[str]) -> bool:
    """Set HF_HUB_OFFLINE=1 if all ``repos`` are cached; otherwise allow the first download.

    Returns True when offline. An explicit HF_HUB_OFFLINE set by the user is respected."""
    if "HF_HUB_OFFLINE" in os.environ:
        return os.environ["HF_HUB_OFFLINE"] not in ("", "0", "false")
    missing = [r for r in repos if not is_cached(r)]
    if missing:
        print(f"downloading models (first use only): {', '.join(missing)}", file=sys.stderr)
        return False
    os.environ["HF_HUB_OFFLINE"] = "1"
    # huggingface_hub reads the variable at import: update the already imported constant too.
    try:
        from huggingface_hub import constants

        constants.HF_HUB_OFFLINE = True
    except ImportError:
        pass
    return True


# ---------------------------------------------------------------- the first download

# What a transcription needs, with the files each library reads. mlx-whisper loads the whole
# snapshot; parakeet-mlx only these two files.
SPEECH_FILES = {
    "mlx-community/whisper-large-v3-turbo": None,
    "mlx-community/parakeet-tdt-0.6b-v3": ["config.json", "model.safetensors"],
}
# Measured on 2026-10-16, to say how much will be downloaded before asking (no network yet):
# Whisper 1.61 GB, Parakeet 2.51 GB, the two voice models 33.5 MB. ToTTI (91 MB) is counted
# apart (parola.totti.translator.TOTTI_BYTES): it is not needed for a call.
APPROX_BYTES = 1_613_980_000 + 2_508_533_000 + 33_489_000
DIARIZATION_BYTES = 33_489_000


def _speech_ready() -> bool:
    from huggingface_hub import try_to_load_from_cache

    for repo, files in SPEECH_FILES.items():
        for f in files or ["config.json"]:
            if not isinstance(try_to_load_from_cache(repo, f), str):
                return False
        if files is None and not is_cached(repo):
            return False
    return True


def _diarization_ready() -> bool:
    from parola import diarize

    return not diarize.installed() or diarize.available()


def models_ready() -> bool:
    """Every model a call needs is on disk: nothing will be downloaded."""
    return _speech_ready() and _diarization_ready()


def translation_ready() -> bool:
    """ToTTI v1 is on disk. Calls never wait for it: the translation is an extra (0064)."""
    from parola.totti.translator import totti_on_disk

    return totti_on_disk()


class ModelDownload:
    """The first download, run when the person agrees to it, with its progress for the UI.

    ``state`` is about what a call needs (speech and voice models): ``missing`` (nothing asked
    yet), ``downloading``, ``error`` (it can be retried; what was already downloaded stays),
    ``ready``. ``translation`` follows ToTTI on its own, with the same values: it rides along
    with the first download, can be fetched alone by an install that predates it, and its
    failure never stops a call. ``done``/``total`` count the bytes of the download running."""

    def __init__(self) -> None:
        import threading

        self._lock = threading.Lock()
        self.state = "ready" if models_ready() else "missing"
        self.translation = "ready" if translation_ready() else "missing"
        self.done = 0
        self.total = self._approx()
        self._finished = 0
        self.message = ""
        self.translation_message = ""

    def _approx(self) -> int:
        from parola.totti.translator import TOTTI_BYTES

        speech = APPROX_BYTES if self.state != "ready" else 0
        return speech + (TOTTI_BYTES if self.translation != "ready" else 0)

    def status(self) -> dict:
        with self._lock:
            if self.state == "missing" and models_ready():
                self.state = "ready"  # downloaded meanwhile, e.g. by `parola transcribe`
            if self.translation == "missing" and translation_ready():
                self.translation = "ready"
            if "downloading" not in (self.state, self.translation):
                self.total = self._approx() or self.total
            return self._status()

    def _status(self) -> dict:
        return {"state": self.state, "done": self.done, "total": self.total,
                "message": self.message, "translation": self.translation,
                "translation_message": self.translation_message}  # fmt: skip

    def start(self) -> dict:
        import threading

        self.status()  # refresh what is on disk
        with self._lock:
            if "downloading" in (self.state, self.translation):
                return self._status()
            speech = self.state != "ready"
            translation = self.translation != "ready"
            if not (speech or translation):
                return self._status()
            if speech:
                self.state, self.message = "downloading", ""
            if translation:
                self.translation, self.translation_message = "downloading", ""
            self.done = self._finished = 0  # bytes of the files already downloaded
        threading.Thread(target=self._run, args=(speech, translation), daemon=True).start()
        return self.status()

    def _partial(self, n: int) -> None:
        """``n`` bytes of the file being downloaded now."""
        with self._lock:
            self.done = self._finished + n

    def _file_done(self, size: int) -> None:
        with self._lock:
            self._finished += size
            self.done = self._finished

    def _run(self, speech: bool = True, translation: bool = True) -> None:
        try:
            self._download(speech, translation)
        except Exception as e:  # shown in the UI, with a retry button
            if not speech:  # ToTTI alone: the speech models are fine
                self._translation_failed(e)
            else:
                with self._lock:
                    self.state, self.message = "error", str(e) or e.__class__.__name__
                    if self.translation == "downloading":
                        self.translation = "missing"  # not tried: offered again with the retry
        with self._lock:
            if "downloading" not in (self.state, self.translation):
                self.done = self.total

    def _translation_failed(self, e: Exception) -> None:
        with self._lock:
            self.translation = "error"
            self.translation_message = str(e) or e.__class__.__name__

    def _download(self, speech: bool = True, translation: bool = True) -> None:
        from huggingface_hub import hf_hub_download, snapshot_download

        from parola import diarize
        from parola.totti import translator as totti

        if os.environ.get("HF_HUB_OFFLINE") not in (None, "", "0", "false"):
            raise RuntimeError("HF_HUB_OFFLINE is set: the models cannot be downloaded")
        plan = []  # (repo, filename, size) still to download
        if speech:
            for repo, files in SPEECH_FILES.items():
                for info in snapshot_download(repo, dry_run=True):
                    if (files is None or info.filename in files) and info.will_download:
                        plan.append((repo, info.filename, info.file_size or 0))
        totti_plan = []
        if translation:
            try:
                for info in snapshot_download(totti.TOTTI_REPO, revision=totti.TOTTI_REVISION,
                                              dry_run=True):  # fmt: skip
                    if info.filename in totti.TOTTI_SHA256 and info.will_download:
                        totti_plan.append((info.filename, info.file_size or 0))
            except Exception as e:  # e.g. the Hub unreachable: the speech models still come
                self._translation_failed(e)
                translation = False
        voices = DIARIZATION_BYTES if speech and not _diarization_ready() else 0
        with self._lock:
            self.total = (sum(size for *_, size in plan) + voices
                          + sum(size for _, size in totti_plan))  # fmt: skip
        if speech:
            for repo, filename, size in plan:
                hf_hub_download(repo, filename, tqdm_class=_progress_class(self._partial, size))
                self._file_done(size)
            if voices:
                received = 0

                def on_bytes(n: int) -> None:
                    nonlocal received
                    received += n
                    self._partial(min(received, voices))

                diarize.ensure_models(on_bytes)
                self._file_done(voices)
            with self._lock:
                self.state = "ready"  # calls can start while ToTTI finishes
        if translation:
            try:
                path = None
                for filename, size in totti_plan:
                    bar = _progress_class(self._partial, size)
                    path = hf_hub_download(
                        totti.TOTTI_REPO, filename, revision=totti.TOTTI_REVISION, tqdm_class=bar
                    )
                    self._file_done(size)
                folder = totti.hub_dir() or (Path(path).parent if path else None)
                if folder is None:
                    raise RuntimeError("ToTTI was not found in the cache after the download")
                bad = totti.mismatched_files(folder)
                if bad:
                    for name in bad:  # never loaded: the next lookup falls back to the base
                        (folder / name).unlink(missing_ok=True)
                    raise RuntimeError(f"ToTTI files differ from the published v1: "
                                       f"{', '.join(bad)}")  # fmt: skip
                with self._lock:
                    self.translation = "ready"
            except Exception as e:
                self._translation_failed(e)


def _progress_class(report, size: int):
    """A stand-in for tqdm that reports how much of a ``size``-byte file has arrived.

    huggingface_hub's Xet downloads give two counts: bytes received from the network
    (``update_transfer``, steady) and bytes written to the file (``update``, which can stall for
    a minute and then jump while chunks are reassembled). The larger of the two, capped at the
    file's size, moves steadily and never counts a byte twice."""

    class Progress:
        def __init__(self, *args, total=None, initial=0, **kwargs):
            self.total, self.n, self.received = total, initial, 0
            self._report()

        def _report(self):
            report(min(size, max(self.n, self.received)))

        def update(self, n=1):
            self.n += n or 0
            self._report()

        def update_transfer(self, n=1):
            self.received += n or 0
            self._report()

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def __getattr__(self, name):  # set_postfix_str, refresh, close...: nothing to draw
            return lambda *args, **kwargs: None

    return Progress
