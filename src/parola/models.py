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
    repos = [r for r in repos if not r.startswith("/")]  # a folder of the person's own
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

# The models of each role are chosen in the app (parola.model_choice, decision 0065). The voice
# models are not chosen: they ride along with the speech model, which a call cannot do without.
# Measured on 2026-10-16: the two voice models weigh 33.5 MB.
DIARIZATION_BYTES = 33_489_000


def _diarization_ready() -> bool:
    from parola import diarize

    return not diarize.installed() or diarize.available()


def models_ready() -> bool:
    """Every model a call needs is on disk: the chosen speech model and the voices."""
    from parola import model_choice

    return model_choice.ready("speech", model_choice.load()["speech"]) and _diarization_ready()


def second_ready() -> bool:
    """The chosen second opinion is on disk. Calls never wait for it: without it the doubtful
    words come from Whisper's confidence and dictation runs on Whisper (decision 0065)."""
    from parola import model_choice

    return model_choice.chosen_ready("second") is not None


def translation_ready() -> bool:
    """The chosen translator is on disk. Calls never wait for it: the translation is an extra
    (0064). For ToTTI only v1 counts, so an install with the base alone is offered ToTTI."""
    from parola import model_choice
    from parola.totti.translator import TOTTI_REPO, totti_on_disk

    spec = model_choice.load()["translation"]
    if spec == TOTTI_REPO:
        return totti_on_disk()
    return model_choice.ready("translation", spec)


READY = {"speech": "models_ready", "second": "second_ready", "translation": "translation_ready"}


class ModelDownload:
    """The models' download, run when the person agrees to it, with its progress for the UI.

    One state per role, under the role's name (``state`` for speech, kept for the native app):
    ``off`` (the person did without it), ``missing`` (not on disk, nothing asked yet),
    ``downloading``, ``error`` (it can be retried; what was already downloaded stays),
    ``ready``. The speech model and the voices come first: calls can start as soon as they are
    on disk, while the optional models follow, and an optional model failing never stops a
    call. ``done``/``total`` count the bytes of the download running."""

    def __init__(self) -> None:
        import threading

        self._lock = threading.Lock()
        self.states: dict[str, str] = {}
        self.messages = {role: "" for role in READY}
        self.done = 0
        self.total = 0
        self._finished = 0
        self._refresh()

    # Kept as attributes for the code that predates the optional roles.
    @property
    def state(self) -> str:
        return self.states["speech"]

    @property
    def translation(self) -> str:
        return self.states["translation"]

    def _on_disk(self, role: str, spec: str | None) -> str:
        if spec is None:
            return "off"
        return "ready" if globals()[READY[role]]() else "missing"

    def _refresh(self) -> None:
        """Bring the states in line with the disk and the choice (under the lock)."""
        from parola import model_choice

        choice = model_choice.load()
        for role in READY:
            if self.states.get(role) == "downloading":
                continue
            st = self._on_disk(role, choice[role])
            if self.states.get(role) == "error" and st == "missing":
                continue  # the failure stays on screen until a retry
            self.states[role] = st
        if "downloading" not in self.states.values():
            self.total = self._approx(choice) or self.total  # a finished download keeps its own

    def _approx(self, choice: dict) -> int:
        """What the suggested models still to download weigh; a model of the person's own is
        sized only once they agree to the download (no network before)."""
        from parola import model_choice

        total = 0
        for role in READY:
            if self.states[role] in ("missing", "error"):
                if choice[role] == model_choice.SUGGESTED[role]:
                    total += model_choice.SUGGESTED_BYTES[role]
                if role == "speech" and not _diarization_ready():
                    total += DIARIZATION_BYTES
        return total

    def status(self) -> dict:
        with self._lock:
            self._refresh()
            return self._status()

    def _status(self) -> dict:
        from parola import model_choice

        choice = model_choice.load()
        sizes = {role: model_choice.SUGGESTED_BYTES[role]
                 if choice[role] == model_choice.SUGGESTED[role] else None
                 for role in READY}  # fmt: skip
        return {"state": self.states["speech"], "second": self.states["second"],
                "translation": self.states["translation"], "done": self.done,
                "total": self.total, "message": self.messages["speech"],
                "second_message": self.messages["second"],
                "translation_message": self.messages["translation"], "choice": choice,
                "suggested": model_choice.SUGGESTED, "sizes": sizes,
                "suggested_bytes": model_choice.SUGGESTED_BYTES,
                "voices": 0 if _diarization_ready() else DIARIZATION_BYTES}  # fmt: skip

    def downloading(self) -> bool:
        with self._lock:
            return "downloading" in self.states.values()

    def start(self) -> dict:
        import threading

        from parola import model_choice

        with self._lock:
            self._refresh()
            if "downloading" in self.states.values():
                return self._status()
            todo = [r for r in READY if self.states[r] in ("missing", "error")]
            if not todo:
                return self._status()
            for role in todo:
                self.states[role], self.messages[role] = "downloading", ""
            self.done = self._finished = 0  # bytes of the files already downloaded
            choice = model_choice.load()
        threading.Thread(target=self._run, args=(todo, choice), daemon=True).start()
        return self.status()

    def _partial(self, n: int) -> None:
        """``n`` bytes of the file being downloaded now."""
        with self._lock:
            self.done = self._finished + n

    def _file_done(self, size: int) -> None:
        with self._lock:
            self._finished += size
            self.done = self._finished

    def _set(self, role: str, state: str, message: str = "") -> None:
        with self._lock:
            self.states[role], self.messages[role] = state, message

    def _failed(self, role: str, e: Exception) -> None:
        self._set(role, "error", str(e) or e.__class__.__name__)

    def _run(self, todo: list[str], choice: dict) -> None:
        try:
            self._download(todo, choice)
        except Exception as e:  # shown in the UI, with a retry button
            if "speech" not in todo:  # optional models alone: each one failed, calls are fine
                for role in todo:
                    if self.states[role] == "downloading":
                        self._failed(role, e)
            else:
                self._failed("speech", e)
                with self._lock:
                    for role in todo:
                        if self.states[role] == "downloading":
                            self.states[role] = "missing"  # not tried: offered with the retry
        with self._lock:
            if "downloading" not in self.states.values():
                self.done = self.total

    def _plan(self, role: str, spec: str) -> list[tuple[str, int]]:
        """The files of ``spec`` still to download for ``role``, with their sizes."""
        from huggingface_hub import snapshot_download

        from parola import model_choice

        if model_choice.local_path(spec) is not None:
            raise RuntimeError(f"La cartella {spec} non c'è più o non ha i file del modello.")
        listing = list(snapshot_download(spec, revision=model_choice.revision(spec),
                                         dry_run=True))  # fmt: skip
        names = [i.filename for i in listing]
        lacking = model_choice.missing_files(role, set(names))
        if lacking:
            raise RuntimeError(f"{spec}: mancano {', '.join(lacking)}, non è un modello "
                               f"{model_choice.FAMILY[role]}.")  # fmt: skip
        keep = set(model_choice.wanted(role, names))
        return [(i.filename, i.file_size or 0) for i in listing
                if i.filename in keep and i.will_download]  # fmt: skip

    def _fetch(self, spec: str, files: list[tuple[str, int]]) -> str | None:
        from huggingface_hub import hf_hub_download

        from parola import model_choice

        path = None
        for filename, size in files:
            path = hf_hub_download(spec, filename, revision=model_choice.revision(spec),
                                   tqdm_class=_progress_class(self._partial, size))  # fmt: skip
            self._file_done(size)
        return path

    def _download(self, todo: list[str], choice: dict) -> None:
        from parola import diarize

        if os.environ.get("HF_HUB_OFFLINE") not in (None, "", "0", "false"):
            raise RuntimeError("HF_HUB_OFFLINE is set: the models cannot be downloaded")
        plans: dict[str, list[tuple[str, int]]] = {}
        for role in todo:
            try:
                plans[role] = self._plan(role, choice[role])
            except Exception as e:
                if role == "speech":
                    raise
                self._failed(role, e)  # e.g. not a Parakeet: the call still gets its model
        voices = DIARIZATION_BYTES if "speech" in plans and not _diarization_ready() else 0
        with self._lock:
            self.total = voices + sum(size for files in plans.values() for _, size in files)
        if "speech" in plans:
            self._fetch(choice["speech"], plans["speech"])
            if voices:
                received = 0

                def on_bytes(n: int) -> None:
                    nonlocal received
                    received += n
                    self._partial(min(received, voices))

                diarize.ensure_models(on_bytes)
                self._file_done(voices)
            self._set("speech", "ready")  # calls can start while the rest finishes
        for role in ("second", "translation"):
            if role not in plans:
                continue
            try:
                path = self._fetch(choice[role], plans[role])
                if role == "translation":
                    _check_totti(choice[role], path)
                self._set(role, "ready")
            except Exception as e:
                self._failed(role, e)


def _check_totti(spec: str, path: str | None) -> None:
    """ToTTI's files must be the published v1 (decision 0064): a changed one is removed."""
    from parola.totti import translator as totti

    if spec != totti.TOTTI_REPO:
        return
    folder = totti.hub_dir() or (Path(path).parent if path else None)
    if folder is None:
        raise RuntimeError("ToTTI was not found in the cache after the download")
    bad = totti.mismatched_files(folder)
    if bad:
        for name in bad:  # never loaded: the next lookup falls back to the base
            (folder / name).unlink(missing_ok=True)
        raise RuntimeError(f"ToTTI files differ from the published v1: {', '.join(bad)}")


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
