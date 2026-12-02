"""Measure speech engines on the dictation test set (PLAN Phase 10, step 0; decision 0062).

For each system: the time from "the key is released" (a 16 kHz wav on disk) to the text, with
the model already in memory (warm, median of ``--repeats`` runs per clip) and after
``release_models()`` in a process that stays alive (cold: what the first utterance pays after
5 idle minutes); the time to the first text in a brand-new process; the WER on the read
prompts, per group (it, en, mix); and the memory (MLX active memory with the model loaded,
MLX peak, and the process' peak footprint from ``/usr/bin/time -l``).

    uv run python scripts/dictation_bench.py [--dir data/private/dictation] [--repeats 3]

Each system runs in its own process (``--one SYSTEM``), so the footprints do not mix.
Writes ``dictation-bench.json`` (with every hypothesis) next to the takes; the text of the
prompts and hypotheses stays there, in data/private.
"""

from __future__ import annotations

import time

T_START = time.perf_counter()  # before any heavy import: the fresh-process measure starts here

import argparse  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import statistics  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

# The models are already on disk: no request to the Hugging Face Hub (everything local).
os.environ.setdefault("HF_HUB_OFFLINE", "1")

SYSTEMS = ("whisper-turbo", "whisper-turbo-wordtimes", "parakeet-v3")
WHISPER = "mlx-community/whisper-large-v3-turbo"
SEED = 0


def transcriber(system: str):
    """A function wav path -> (text, detected language or None)."""
    if system.startswith("whisper"):
        import mlx.core as mx
        import mlx_whisper

        word_times = system.endswith("wordtimes")

        def run(wav: Path) -> tuple[str, str | None]:
            mx.random.seed(SEED)
            r = mlx_whisper.transcribe(str(wav), path_or_hf_repo=WHISPER, language=None,
                                       word_timestamps=word_times)  # fmt: skip
            return r["text"].strip(), r.get("language")

        return run
    from parola.asr.parakeet_backend import PARAKEET_MODEL, _load

    def run(wav: Path) -> tuple[str, str | None]:
        r = _load(PARAKEET_MODEL).transcribe(str(wav))
        return r.text.strip(), None

    return run


def wer_counts(ref: str, hyp: str, lang: str):
    """Literal WER counts (fillers and punctuation out, numbers in words) as in parola.eval."""
    from parola.eval.metrics import align
    from parola.eval.normalize import tokenize
    from parola.schema import Word

    # Mixed prompts have an Italian matrix: digits in them are read as Italian numbers.
    tl = "it" if lang == "mix" else lang

    def words(text: str) -> list[Word]:
        return [Word(text=w, start=0.0, end=0.0) for w in text.split()]

    counts, _ = align(tokenize(words(ref), tl, "literal", "ref"),
                      tokenize(words(hyp), tl, "literal", "hyp"))  # fmt: skip
    return counts


def one(system: str, folder: Path, repeats: int) -> dict:
    """Everything for one system, in this process."""
    import mlx.core as mx

    from parola.asr import release_models

    prompts = [json.loads(x) for x in (folder / "prompts.jsonl").read_text().splitlines() if x]
    run = transcriber(system)

    # Fresh process: imports, load, kernel compilation and the first short clip.
    first = folder / f"{prompts[0]['id']}.wav"
    run(first)
    fresh = time.perf_counter() - T_START

    clips = []
    for p in prompts:
        wav = folder / f"{p['id']}.wav"
        times, text, lang = [], "", None
        for _ in range(repeats):
            t = time.perf_counter()
            text, lang = run(wav)
            times.append(time.perf_counter() - t)
        import wave

        with wave.open(str(wav)) as w:
            seconds = w.getnframes() / w.getframerate()
        c = wer_counts(p["text"], text, p["lang"])
        clips.append({"id": p["id"], "group": p["lang"], "audio_s": round(seconds, 2),
                      "warm_s": round(statistics.median(times), 3), "hyp": text,
                      "detected": lang, "ref_words": c.ref_words, "errors": c.errors,
                      "sub": c.substitutions, "del": c.deletions,
                      "ins": c.insertions})  # fmt: skip
    active = mx.get_active_memory()

    # Cold after release: the engine process stays, the model is dropped (decision 0027) and
    # loaded again by the next utterance. Short, medium and long clips, each after a release.
    cold = {}
    for pid in ("it-01", "it-05", "it-09", "mix-04"):
        release_models()
        t = time.perf_counter()
        run(folder / f"{pid}.wav")
        cold[pid] = round(time.perf_counter() - t, 3)
    release_models()
    return {"system": system, "fresh_process_s": round(fresh, 3), "cold_after_release_s": cold,
            "active_memory_gb": round(active / 1e9, 2),
            "mlx_peak_gb": round(mx.get_peak_memory() / 1e9, 2),
            "after_release_gb": round(mx.get_active_memory() / 1e9, 2),
            "clips": clips}  # fmt: skip


def footprint(stderr: str) -> float | None:
    m = re.search(r"(\d+)\s+peak memory footprint", stderr)
    return round(int(m.group(1)) / 1e9, 2) if m else None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dir", type=Path, default=Path("data/private/dictation"))
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--one", choices=SYSTEMS, help="internal: run one system, print JSON")
    parser.add_argument("--systems", nargs="+", choices=SYSTEMS, default=list(SYSTEMS))
    args = parser.parse_args()
    if args.one:
        print(json.dumps(one(args.one, args.dir, args.repeats), ensure_ascii=False))
        return
    results = []
    for system in args.systems:
        print(f"{system}…", file=sys.stderr, flush=True)
        cmd = ["/usr/bin/time", "-l", sys.executable, __file__, "--one", system,
               "--dir", str(args.dir), "--repeats", str(args.repeats)]  # fmt: skip
        p = subprocess.run(cmd, capture_output=True, text=True, check=True)
        r = json.loads(p.stdout.strip().splitlines()[-1])
        r["peak_footprint_gb"] = footprint(p.stderr)
        results.append(r)
    out = args.dir / "dictation-bench.json"
    out.write_text(json.dumps(results, ensure_ascii=False, indent=1))
    for r in results:
        clips = r["clips"]
        line = [r["system"], f"fresh {r['fresh_process_s']} s",
                f"cold {r['cold_after_release_s']}", f"peak {r['peak_footprint_gb']} GB",
                f"active {r['active_memory_gb']} GB"]  # fmt: skip
        for g in ("it", "en", "mix"):
            cs = [c for c in clips if c["group"] == g]
            wer = sum(c["errors"] for c in cs) / sum(c["ref_words"] for c in cs)
            warm = statistics.median(c["warm_s"] for c in cs)
            line.append(f"{g}: WER {wer:.1%} warm {warm:.2f} s")
        print(" | ".join(line))
    print(f"-> {out}")


if __name__ == "__main__":
    main()
