"""ToTTI on Europarl-ST en->it: a public set of transcribed speech (results/2026-12-30-...).

Three steps, each writing its output under data/public-sets/europarl-st (gitignored):

  prepare  segments, gold English, Italian references, and the overlap flags against ToTTI's
           training pairs and against Europarl v8 -> test-en-it.jsonl
  asr      each speech transcribed whole by the app's Whisper (VAD on, English), the words
           assigned to the gold segments by their midpoint -> asr/*.json, test-en-it.asr.jsonl
  score    every engine on the ASR input and on the gold transcript, chrF with a paired
           bootstrap of ToTTI v1 against its base -> scores.json

Usage (repo root): uv run python training/totti/europarl_st.py prepare|asr|score
"""

from __future__ import annotations

import argparse
import json
import random
import re
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
ROOT = REPO_ROOT / "data" / "public-sets" / "europarl-st"
CORPUS = ROOT / "v1.1" / "en"
SPLIT = CORPUS / "it" / "test"
SET = ROOT / "test-en-it.jsonl"
ASR_SET = ROOT / "test-en-it.asr.jsonl"
TRAIN = REPO_ROOT / "data" / "totti-train" / "clean-train-v1.jsonl"
EUROPARL_EN = REPO_ROOT / "data" / "raw" / "europarl" / "Europarl.en-it.en"
EUROPARL_IT = REPO_ROOT / "data" / "raw" / "europarl" / "Europarl.en-it.it"
NGRAM = 8
RESAMPLES = 1000
SEED = 12345


def words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def grams(text: str, n: int = NGRAM) -> set[tuple[str, ...]]:
    w = words(text)
    return {tuple(w[i : i + n]) for i in range(len(w) - n + 1)}


def overlapping(rows: list[dict], lines_en, lines_it) -> set[int]:
    """Indexes of the rows sharing an n-gram with the given English or Italian lines."""
    index: dict[tuple[str, ...], set[int]] = {}
    for i, r in enumerate(rows):
        for side in ("en", "it"):
            for g in grams(r[side]):
                index.setdefault(g, set()).add(i)
    hit: set[int] = set()
    for lines in (lines_en, lines_it):
        for line in lines:
            w = words(line)
            for j in range(len(w) - NGRAM + 1):
                found = index.get(tuple(w[j : j + NGRAM]))
                if found:
                    hit |= found
    return hit


def prepare() -> None:
    lst = (SPLIT / "segments.lst").read_text().splitlines()
    en = (SPLIT / "segments.en").read_text().splitlines()
    it = (SPLIT / "segments.it").read_text().splitlines()
    assert len(lst) == len(en) == len(it), (len(lst), len(en), len(it))
    rows = []
    for k, (spec, e, i) in enumerate(zip(lst, en, it, strict=True)):
        audio, start, end = spec.split()
        rows.append({"id": f"epst-{k:04d}", "audio": audio, "start": float(start),
                     "end": float(end), "en": e.strip(), "it": i.strip()})  # fmt: skip
    train = [json.loads(line) for line in TRAIN.open()]
    train = [t for t in train if t["source"] == "human-europarl"]
    seen_train = overlapping(rows, (t["en"] for t in train), (t["it"] for t in train))
    with EUROPARL_EN.open() as fe, EUROPARL_IT.open() as fi:
        seen_v8 = overlapping(rows, fe, fi)
    for i, r in enumerate(rows):
        r["in_totti_train"] = i in seen_train
        r["in_europarl_v8"] = i in seen_v8
    with SET.open("w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    hours = sum(r["end"] - r["start"] for r in rows) / 3600
    print(f"{len(rows)} segments, {hours:.2f} h, {len({r['audio'] for r in rows})} speeches")
    print(f"overlap with ToTTI's Europarl pairs: {len(seen_train)}; "
          f"with Europarl v8: {len(seen_v8)}")  # fmt: skip
    print(f"main set (not in ToTTI training): {len(rows) - len(seen_train)}; "
          f"strict (not in Europarl v8): {len(rows) - len(seen_v8 | seen_train)}")  # fmt: skip


def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.open()]


def asr() -> None:
    import tempfile

    from parola.asr.mlx_whisper_backend import MLXWhisperBackend
    from parola.audio.extract import extract_audio

    rows = load(SET)
    out = ROOT / "asr"
    out.mkdir(exist_ok=True)
    backend = MLXWhisperBackend(vad=True)  # what the app uses for a call
    audios = sorted({r["audio"] for r in rows})
    t0 = time.time()
    for n, audio in enumerate(audios, 1):
        dest = out / f"{audio}.json"  # e.g. en.20080924.31.3-249: no extension to strip
        if dest.exists():
            continue
        src = CORPUS / "audios" / f"{audio}.m4a"
        with tempfile.TemporaryDirectory() as tmp:
            wav = extract_audio(src, Path(tmp) / "a.wav")
            result = backend.transcribe(wav, language="en")
        found = [{"text": w.text, "start": w.start, "end": w.end}
                 for s in result.segments for w in s.words]  # fmt: skip
        dest.write_text(json.dumps(found, ensure_ascii=False))
        print(f"{n}/{len(audios)} {audio} {len(found)} words, {time.time() - t0:.0f}s", flush=True)
    by_audio: dict[str, list[dict]] = {}
    for r in rows:
        by_audio.setdefault(r["audio"], []).append(r)
    with ASR_SET.open("w") as f:
        for audio, segs in by_audio.items():
            found = json.loads((out / f"{audio}.json").read_text())
            for r in segs:
                inside = [w["text"].strip() for w in found
                          if w["start"] is not None and w["end"] is not None
                          and r["start"] <= (w["start"] + w["end"]) / 2 < r["end"]]  # fmt: skip
                f.write(json.dumps({**r, "asr": " ".join(inside)}, ensure_ascii=False) + "\n")
    print(f"wrote {ASR_SET}")


ENGINES = {
    "opus-mt-en-it (base)": "opus-mt-en-it-ct2",
    "ToTTI v0": "opus-mt-en-it-totti-a30-ct2",
    "ToTTI v1": "opus-mt-en-it-totti-v1-ct2",
    "Opus-MT tc-big en-it": "opus-mt-tc-big-en-it-ct2",
    "MADLAD-400-3B-MT": "madlad400-3b-mt-ct2",
}


def paired_bootstrap(hyp_a, hyp_b, refs) -> dict:
    """chrF of a minus b over resampled segments: interval and share of resamples a is ahead."""
    from sacrebleu.metrics import CHRF

    metric = CHRF()
    sa = metric._extract_corpus_statistics(hyp_a, [refs])
    sb = metric._extract_corpus_statistics(hyp_b, [refs])
    rng = random.Random(SEED)
    n = len(refs)
    diffs = []
    for _ in range(RESAMPLES):
        idx = [rng.randrange(n) for _ in range(n)]
        tot_a = [sum(col) for col in zip(*(sa[i] for i in idx), strict=True)]
        tot_b = [sum(col) for col in zip(*(sb[i] for i in idx), strict=True)]
        diffs.append(metric._compute_score_from_stats(tot_a).score
                     - metric._compute_score_from_stats(tot_b).score)  # fmt: skip
    diffs.sort()
    return {"delta_low": diffs[int(0.025 * RESAMPLES)],
            "delta_high": diffs[int(0.975 * RESAMPLES) - 1],
            "ahead": sum(d > 0 for d in diffs) / RESAMPLES}  # fmt: skip


def score() -> None:
    from parola.eval.translation import score as tscore
    from parola.totti.translator import TeacherTranslator, Translator

    rows = load(ASR_SET)
    subsets = {
        "main": [r for r in rows if not r["in_totti_train"]],
        "strict": [r for r in rows if not r["in_totti_train"] and not r["in_europarl_v8"]],
        "all": rows,
    }
    models = REPO_ROOT / "data" / "models"
    cache = ROOT / "hyps.json"  # translations kept as they come: a scoring bug costs no rerun
    hyps: dict[str, dict[str, list[str]]] = json.loads(cache.read_text()) if cache.exists() else {}
    speed = json.loads((ROOT / "speed.json").read_text()) if (ROOT / "speed.json").exists() else {}
    for name, folder in ENGINES.items():
        if name in hyps:
            continue
        engine = (TeacherTranslator(models / folder) if "MADLAD" in name
                  else Translator(models / folder))  # fmt: skip
        hyps[name] = {}
        for field in ("asr", "en"):
            sources = [r[field] for r in rows]
            t0 = time.time()
            hyps[name][field] = engine.translate(sources)
            if field == "asr":
                speed[name] = len(sources) / (time.time() - t0)
        cache.write_text(json.dumps(hyps, ensure_ascii=False))
        (ROOT / "speed.json").write_text(json.dumps(speed))
        print(f"translated with {name}", flush=True)
    report: dict = {"engines": list(ENGINES), "speed_sentences_per_s": speed, "subsets": {}}
    for sub, chosen in subsets.items():
        ids = {r["id"] for r in chosen}
        keep = [i for i, r in enumerate(rows) if r["id"] in ids]
        refs = [rows[i]["it"] for i in keep]
        entry = {"segments": len(keep), "scores": {}}
        for field in ("asr", "en"):
            sources = [rows[i][field] for i in keep]
            for name in ENGINES:
                h = [hyps[name][field][i] for i in keep]
                s = tscore(sources, h, refs)
                entry["scores"].setdefault(field, {})[name] = {
                    "chrf": round(s.chrf, 2), "bleu": round(s.bleu, 2),
                    "copies": s.copies, "inflated": s.inflated}  # fmt: skip
            v1 = [hyps["ToTTI v1"][field][i] for i in keep]
            base = [hyps["opus-mt-en-it (base)"][field][i] for i in keep]
            entry.setdefault("v1_vs_base", {})[field] = paired_bootstrap(v1, base, refs)
        report["subsets"][sub] = entry
    wer_rows = subsets["main"]
    try:
        import jiwer

        report["asr_wer_main"] = round(100 * jiwer.wer(
            [" ".join(words(r["en"])) or "-" for r in wer_rows],
            [" ".join(words(r["asr"])) or "-" for r in wer_rows]), 2)  # fmt: skip
    except ImportError:
        pass
    (ROOT / "scores.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
    print(json.dumps(report, indent=2, ensure_ascii=False))


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("step", choices=["prepare", "asr", "score"])
    {"prepare": prepare, "asr": asr, "score": score}[p.parse_args().step]()


if __name__ == "__main__":
    main()
