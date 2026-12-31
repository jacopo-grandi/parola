"""Doubtful words from Whisper's own word confidence, against Parakeet as a second opinion.

Same measure as results/2026-10-16-doubt-analisi.md (``parola.doubt.evaluate`` on the adjudicated
references): how many of Whisper turbo's errors fall on flagged words (recall), how many flagged
words are errors (precision), how many words are flagged (burden). Here the flags come either
from Parakeet disagreeing (today's app), or from turbo's word probability below a threshold (no
second model), or from both.

    uv run python scripts/doubt_confidence.py [--primary turbo] [--ids it-002 en-002]
"""

from __future__ import annotations

import argparse
from pathlib import Path

from parola.doubt import DoubtScore, doubtful_words, evaluate
from parola.schema import Transcript

TESTSET = Path("data/private/testset")
HYP = Path("data/private/hyp")
THRESHOLDS = (0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)


def low_confidence(t: Transcript, threshold: float) -> set[int]:
    flagged, i = set(), 0
    for seg in t.segments:
        for w in seg.words:
            if w.probability is not None and w.probability < threshold:
                flagged.add(i)
            i += 1
    return flagged


def row(name: str, s: DoubtScore) -> str:
    return (f"| {name} | {s.recall:.0%} | {s.precision:.0%} | {s.burden:.1%} | "
            f"{s.caught}/{s.errors} |")  # fmt: skip


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--primary", default="turbo")
    p.add_argument("--ids", nargs="+", default=["it-002", "en-002"])
    args = p.parse_args()
    data = []
    for i in args.ids:
        primary = Transcript.load(HYP / args.primary / f"{i}.json")
        data.append((i, primary, Transcript.load(HYP / "parakeet-v3" / f"{i}.json"),
                     Transcript.load(TESTSET / f"{i}.ref.json")))  # fmt: skip

    def total(flags) -> DoubtScore:
        return sum((evaluate(pr, flags(pr, pk), ref) for _, pr, pk, ref in data),
                   DoubtScore(0, 0, 0, 0))  # fmt: skip

    def per_file(flags) -> str:
        return ", ".join(f"{i} {evaluate(pr, flags(pr, pk), ref).recall:.0%}"
                         for i, pr, pk, ref in data)  # fmt: skip

    print(f"Primary: {args.primary}. Files: {', '.join(args.ids)}.\n")
    print("| Flags | Errors caught | Correct flags | Words flagged | Caught |")
    print("|---|---|---|---|---|")
    parakeet = lambda pr, pk: doubtful_words(pr, pk)  # noqa: E731
    print(row("Parakeet disagrees (today)", total(parakeet)))
    for t in THRESHOLDS:
        conf = lambda pr, pk, t=t: low_confidence(pr, t)  # noqa: E731
        print(row(f"turbo probability < {t}", total(conf)))
    for t in (0.3, 0.5):
        both = lambda pr, pk, t=t: doubtful_words(pr, pk) | low_confidence(pr, t)  # noqa: E731
        print(row(f"Parakeet or probability < {t}", total(both)))
    print(f"\nRecall per file, Parakeet: {per_file(parakeet)}")
    for t in (0.5, 0.7):
        print(f"Recall per file, probability < {t}: "
              f"{per_file(lambda pr, pk, t=t: low_confidence(pr, t))}")  # fmt: skip


if __name__ == "__main__":
    main()
