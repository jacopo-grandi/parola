"""Which model fills each role: the suggested ones, or any of the same family (decision 0065).

Three roles. ``speech`` transcribes and is required: an MLX Whisper. ``second`` is optional: a
Parakeet MLX that gives the second opinion on doubtful words and runs dictation. ``translation``
is optional: a CTranslate2 Marian EN->IT model with its SentencePiece files. A model is named by
its Hugging Face repository (``owner/name``) or by a folder on this Mac.

The choice is kept in one small JSON file. Without the file the suggested models are the choice,
so an install that predates this module keeps working unchanged. ``None`` for an optional role
means the person did without it.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from parola.totti.translator import TOTTI_REPO, TOTTI_REVISION

ROLES = ("speech", "second", "translation")
OPTIONAL = ("second", "translation")
SUGGESTED = {
    "speech": "mlx-community/whisper-large-v3-turbo",
    "second": "mlx-community/parakeet-tdt-0.6b-v3",
    "translation": TOTTI_REPO,
}
# Measured on 2026-10-16 (ToTTI on 2026-10-21): what the suggested models weigh, to say how much
# will be downloaded before asking. A model of the person's own is only sized once they agree.
SUGGESTED_BYTES = {"speech": 1_613_980_000, "second": 2_508_533_000, "translation": 90_951_232}

# What each family's library reads. Each inner tuple is one need, met by any of its names.
REQUIRED = {
    "speech": (("config.json",), ("weights.safetensors", "weights.npz")),
    "second": (("config.json",), ("model.safetensors",)),
    "translation": (("model.bin",), ("source.spm",), ("target.spm",)),
}
# Fetched with the required files when the repository has them: CTranslate2 reads its config and
# vocabulary next to model.bin. Nothing else is downloaded (model cards, PyTorch weights...).
EXTRA = {"speech": (), "second": (), "translation": ("config.json", "shared_vocabulary.json",
         "shared_vocabulary.txt", "source_vocabulary.json", "target_vocabulary.json")}  # fmt: skip

_REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")


def choice_file() -> Path:
    override = os.environ.get("PAROLA_MODELS_FILE")
    if override:
        return Path(override)
    return Path.home() / "Library" / "Application Support" / "P.A.R.O.L.A." / "models.json"


def load() -> dict[str, str | None]:
    """The model of each role; the suggested ones where nothing was chosen."""
    choice: dict[str, str | None] = dict(SUGGESTED)
    try:
        saved = json.loads(choice_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return choice
    if isinstance(saved, dict):
        for role in ROLES:
            if role in saved and (saved[role] is None or isinstance(saved[role], str)):
                choice[role] = saved[role]
    if not choice["speech"]:
        choice["speech"] = SUGGESTED["speech"]
    return choice


class ChoiceError(ValueError):
    """A model that cannot fill its role. The message is shown in the app, so it is Italian."""


def normalize(spec: str | None) -> str | None:
    if spec is None:
        return None
    spec = spec.strip()
    if spec.startswith("~"):
        spec = str(Path(spec).expanduser())
    return spec or None


def local_path(spec: str) -> Path | None:
    """The folder ``spec`` names, or None when it names a Hugging Face repository."""
    return Path(spec) if spec.startswith("/") else None


def missing_files(role: str, names: set[str]) -> list[str]:
    """The needs of ``role`` that ``names`` does not meet, as "a o b"."""
    return [" o ".join(need) for need in REQUIRED[role] if not names & set(need)]


def check(role: str, spec: str | None) -> str | None:
    """``spec`` normalized, or ChoiceError if it cannot be this role's model."""
    spec = normalize(spec)
    if spec is None:
        if role not in OPTIONAL:
            raise ChoiceError("Serve un modello per la trascrizione.")
        return None
    folder = local_path(spec)
    if folder is None:
        if not _REPO.match(spec):
            raise ChoiceError(f"«{spec}» non è un nome di Hugging Face (proprietario/nome) né "
                              "una cartella (che inizia con / o ~).")  # fmt: skip
        return spec
    if not folder.is_dir():
        raise ChoiceError(f"La cartella {folder} non esiste.")
    lacking = missing_files(role, {p.name for p in folder.iterdir()})
    if lacking:
        raise ChoiceError(f"Nella cartella {folder} mancano {', '.join(lacking)}: non è un "
                          f"modello {FAMILY[role]}.")  # fmt: skip
    return spec


FAMILY = {"speech": "Whisper MLX", "second": "Parakeet MLX",
          "translation": "CTranslate2 da inglese a italiano"}  # fmt: skip


def save(choice: dict[str, str | None]) -> dict[str, str | None]:
    """Check every role, then write the file. Raises ChoiceError before writing anything."""
    clean = {role: check(role, choice.get(role, SUGGESTED[role])) for role in ROLES}
    path = choice_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(clean, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    return clean


def revision(spec: str) -> str | None:
    """ToTTI is pinned to its published tag (decision 0064); other repositories follow main."""
    return TOTTI_REVISION if spec == TOTTI_REPO else None


def wanted(role: str, names: list[str]) -> list[str]:
    """The files of a repository listing that ``role`` needs: one per need, plus the extras."""
    present = set(names)
    out = []
    for need in REQUIRED[role]:
        for name in need:  # the first name the repository has: never two weight files
            if name in present:
                out.append(name)
                break
    return out + [n for n in EXTRA[role] if n in present and n not in out]


def _cached(spec: str, filename: str) -> str | None:
    from huggingface_hub import try_to_load_from_cache

    path = try_to_load_from_cache(spec, filename, revision=revision(spec))
    return path if isinstance(path, str) else None


def folder(role: str, spec: str) -> Path | None:
    """Where the model's files are on this Mac, or None if a required one is missing.

    Read from disk and the Hugging Face cache only: no network (CLAUDE.md)."""
    if role == "translation" and spec == TOTTI_REPO:
        from parola.totti.translator import STUDENT_DIR, hub_dir

        return STUDENT_DIR if (STUDENT_DIR / "model.bin").exists() else hub_dir()
    path = local_path(spec)
    if path is not None:
        ok = path.is_dir() and not missing_files(role, {p.name for p in path.iterdir()})
        return path if ok else None
    found = None
    for need in REQUIRED[role]:
        hits = [p for p in (_cached(spec, n) for n in need) if p]
        if not hits:
            return None
        found = Path(hits[0]).parent
    return found


def ready(role: str, spec: str | None) -> bool:
    return spec is not None and folder(role, spec) is not None


def chosen_ready(role: str) -> str | None:
    """The chosen model of ``role`` if it is on disk, else None (left out, or not downloaded)."""
    spec = load()[role]
    return spec if ready(role, spec) else None


def label(spec: str) -> str:
    """A short name for the app: the repository or folder name."""
    return spec.rstrip("/").rsplit("/", 1)[-1]
