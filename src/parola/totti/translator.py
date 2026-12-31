"""EN→IT translation for the live subtitles (ToTTI, decision 0038).

Helsinki-NLP/opus-mt-en-it converted to CTranslate2 (int8), run on the CPU so Whisper keeps
the GPU during a call. Licence of the weights, checked by hand on 2026-10-19: Apache-2.0 on
the Hugging Face model card, CC-BY 4.0 on the OPUS-MT repository; attribution kept either
way. The converted model lives under ``data/models`` (gitignored, never committed); the
conversion runs in a throwaway environment so torch and transformers stay out of this one.
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
BASE_DIR = REPO_ROOT / "data" / "models" / "opus-mt-en-it-ct2"
# ToTTI v1, shipped on 2026-10-21 (results/2026-10-21-totti-v1-alpha-sweep.md): the v1
# checkpoint (distilled + Tatoeba + Europarl anchor) interpolated with the base at alpha
# 0.5. It missed the pre-registered 54.7 gate (tc-big zero-shot stays 0.4 ahead) and ships
# as a strict improvement on v0: +0.5 chrF (98% bootstrap), council recovered, FLORES 57.5
# within the guardrail, identical speed. V0 kept as fallback for a disk without v1.
STUDENT_DIR = REPO_ROOT / "data" / "models" / "opus-mt-en-it-totti-v1-ct2"
V0_DIR = REPO_ROOT / "data" / "models" / "opus-mt-en-it-totti-a30-ct2"

# The same v1 weights, published on Hugging Face (decision 0064, CC BY 4.0) and downloaded
# with the speech models. The tag is pinned and every file is checked against these digests
# after the download: a moved tag or a changed file is refused, never loaded.
TOTTI_REPO = "jacopo-grandi/totti-en-it"
TOTTI_REVISION = "v1"
TOTTI_NAME = STUDENT_DIR.name  # one engine name wherever v1 lives, so cached translations hold
TOTTI_SHA256 = {
    "config.json": "8f6496adfc930cbfecbe8281112197705c488fab47d34b4829b06d7f478909af",
    "model.bin": "f6f27514916190a37295179a62e732804399c827241f6223429a5f5ef7192125",
    "shared_vocabulary.json": "7b6e620b328335c4ed0e1d923fa2374f4caf004425008502aab3bf336deecc47",
    "source.spm": "2efff2c37e51842c2817a6770280979b5dd803cebbe2928e576d42a888f89537",
    "target.spm": "ef5b179cd5933782af78595099807b5c0156bd67665e4c3af425c7aec6d02d34",
}
TOTTI_BYTES = 90_951_232  # the five files, to say how much will be downloaded before asking


def hub_dir() -> Path | None:
    """The ToTTI v1 snapshot in the Hugging Face cache, or None if a file is missing.

    Read from the cache only: no network (CLAUDE.md)."""
    from huggingface_hub import try_to_load_from_cache

    paths = [try_to_load_from_cache(TOTTI_REPO, f, revision=TOTTI_REVISION)
             for f in TOTTI_SHA256]  # fmt: skip
    if not all(isinstance(p, str) for p in paths):
        return None
    return Path(paths[0]).parent


def totti_on_disk() -> bool:
    """ToTTI v1 is on this Mac, in data/models or in the Hub cache: nothing to download."""
    return (STUDENT_DIR / "model.bin").exists() or hub_dir() is not None


def mismatched_files(folder: Path) -> list[str]:
    """The ToTTI files in ``folder`` whose SHA-256 is not the published one."""
    import hashlib

    bad = []
    for name, digest in TOTTI_SHA256.items():
        path = folder / name
        h = hashlib.sha256()
        try:
            with path.open("rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
        except OSError:
            bad.append(name)
            continue
        if h.hexdigest() != digest:
            bad.append(name)
    return bad


def default_model_dir() -> Path:
    """The newest accepted student on disk, otherwise the base Opus-MT."""
    if (STUDENT_DIR / "model.bin").exists():
        return STUDENT_DIR
    hub = hub_dir()
    if hub is not None:
        return hub
    if (V0_DIR / "model.bin").exists():
        return V0_DIR
    return BASE_DIR


MODEL_DIR = default_model_dir()


def chosen_model_dir() -> Path | None:
    """The translation model chosen in the app (decision 0065): ToTTI as above, a model of the
    person's own from its folder, or None when they did without translation or it is not on
    disk yet."""
    from parola import model_choice

    spec = model_choice.load()["translation"]
    if spec is None:
        return None
    if spec == TOTTI_REPO:
        return default_model_dir()
    return model_choice.folder("translation", spec)


# Small beam: ~40 ms per sentence on CPU. Decoding parameters only change after a translation
# test set exists (CLAUDE.md: measure first, then change).
BEAM_SIZE = 2


class Translator:
    """Opus-MT en-it on the CPU, loaded on first use.

    Without an explicit ``model_dir`` the engine is looked up again until it is loaded, so
    ToTTI downloaded while the app runs is used without a restart. ``model_dir`` is None when
    the person did without translation (decision 0065)."""

    def __init__(self, model_dir: Path | None = None) -> None:
        self._fixed = model_dir
        self._loaded = None
        self._translator = None
        self._source = None
        self._target = None

    @property
    def model_dir(self) -> Path | None:
        return self._loaded or self._fixed or chosen_model_dir()

    @property
    def name(self) -> str:
        """The engine's name, recorded with every translation it produces."""
        d = self.model_dir
        if d is None:
            return ""
        return TOTTI_NAME if d == hub_dir() else d.name

    def available(self) -> bool:
        d = self.model_dir
        return d is not None and (d / "model.bin").exists()

    def forget(self) -> None:
        """Let go of the loaded model: the next translation loads the one chosen now."""
        self._loaded = self._translator = self._source = self._target = None

    def _load(self) -> None:
        import ctranslate2
        import sentencepiece

        d = self.model_dir
        if d is None:
            raise RuntimeError("no translation model chosen")
        self._translator = ctranslate2.Translator(
            str(d), device="cpu", inter_threads=1, intra_threads=4
        )
        self._source = sentencepiece.SentencePieceProcessor(str(d / "source.spm"))
        self._target = sentencepiece.SentencePieceProcessor(str(d / "target.spm"))
        self._loaded = d

    def translate(self, texts: list[str]) -> list[str]:
        """The Italian for each English text, in the same order."""
        if not texts:
            return []
        if self._translator is None:
            self._load()
        tokens = [[*self._source.encode(t, out_type=str), "</s>"] for t in texts]
        results = self._translator.translate_batch(tokens, beam_size=BEAM_SIZE)
        return [self._target.decode(r.hypotheses[0]) for r in results]


TEACHER_DIR = REPO_ROOT / "data" / "models" / "madlad400-3b-mt-ct2"


class TeacherTranslator:
    """google/madlad400-3b-mt (CT2 int8): the teacher, for whole-call batch translation only.

    Heavier and slower than the student (~3.5 GB of RAM while loaded, ~1.6 sentences/s), so
    it is loaded on first use and let go with ``unload()`` when the batch is done — the
    spirit of decision 0027: nothing stays in memory between jobs. Decision 0038 keeps it
    out of the live path; the batch view is outside that ban (extension of 2026-10-20).
    """

    name = "madlad400-3b-mt"

    def __init__(self, model_dir: Path = TEACHER_DIR) -> None:
        self.model_dir = model_dir
        self._translator = None
        self._source = None

    def available(self) -> bool:
        return (self.model_dir / "model.bin").exists()

    def _load(self) -> None:
        import ctranslate2
        import sentencepiece

        self._translator = ctranslate2.Translator(
            str(self.model_dir), device="cpu", inter_threads=1, intra_threads=8
        )
        self._source = sentencepiece.SentencePieceProcessor(str(self.model_dir / "spiece.model"))

    def translate(self, texts: list[str]) -> list[str]:
        """The Italian for each English text; MADLAD takes a ``<2it>`` target token."""
        if not texts:
            return []
        if self._translator is None:
            self._load()
        tokens = [[*self._source.encode(f"<2it> {t}", out_type=str), "</s>"] for t in texts]
        results = self._translator.translate_batch(tokens, beam_size=2, max_batch_size=32,
                                                   max_decoding_length=256)  # fmt: skip
        return [self._source.decode(r.hypotheses[0]) for r in results]

    def unload(self) -> None:
        """Free the ~3.5 GB: the next translate() loads again."""
        self._translator = None
        self._source = None


def _check_hub() -> int:
    """Download ToTTI v1 into a throwaway cache, as a fresh install would, and check it."""
    import tempfile

    from huggingface_hub import hf_hub_download

    with tempfile.TemporaryDirectory() as cache:
        for name in TOTTI_SHA256:
            path = hf_hub_download(TOTTI_REPO, name, revision=TOTTI_REVISION, cache_dir=cache)
        bad = mismatched_files(Path(path).parent)
        if bad:
            print(f"{TOTTI_REPO}@{TOTTI_REVISION}: SHA-256 mismatch: {', '.join(bad)}")
            return 1
        names = Translator(Path(path).parent).translate(["Good morning, everyone."])
        print(f"{TOTTI_REPO}@{TOTTI_REVISION}: the five files match; test sentence: {names[0]}")
    return 0


if __name__ == "__main__":
    import sys

    if sys.argv[1:] != ["--check-hub"]:
        sys.exit("usage: python -m parola.totti.translator --check-hub")
    sys.exit(_check_hub())
