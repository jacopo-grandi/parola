# Dictation: Whisper turbo against Parakeet v3 (2026-12-02)

Step 0 of the dictation phase: which engine turns a short utterance into text fast enough to feel instant, and what the first utterance costs once the model has been released.

## Set-up

- **Audio:** 30 utterances read by one speaker from prepared prompts: 10 Italian, 10 English, 10 mixing the two in the same sentence (switches both ways, also mid-clause). 3–20 s each (median 8 s), recorded at 16 kHz mono from the Mac's built-in input with echo cancellation, noise suppression and gain control off, by holding a key for the whole utterance (`scripts/dictation_record.py`). The prompts are invented (recipes, garden, trips); audio and texts stay in `data/private/dictation/`.
- **Reference:** the prompt text as written. Where the speaker misread a word, it counts as an error for both engines.
- **Metric:** literal WER as in `parola.eval` (lowercase, no punctuation, numbers in words, fillers out). Punctuation is not scored here.
- **Systems:** `whisper-large-v3-turbo` (mlx-whisper 0.4.3, language detected, seed 0), with and without word timestamps; `parakeet-tdt-0.6b-v3` (parakeet-mlx 0.5.3). No glossary or prompt.
- **Timing:** from a wav on disk to the text, on an M4 Pro with 24 GB. *Warm*: median of 3 runs per clip with the model loaded. *Cold after release*: `release_models()` (decision 0027), then the next clip, in the same process: what the first utterance pays after an idle release. *Fresh process*: from interpreter start to the first text (imports, load, kernel compilation). Memory: MLX active memory with the model loaded, and the peak footprint of the process from `/usr/bin/time -l`.
- Command: `uv run python scripts/dictation_bench.py --repeats 3`.

## Results

| | Whisper turbo | Whisper turbo + word times | Parakeet v3 |
|---|---|---|---|
| WER Italian (284 words) | 2.1% | 2.1% | 2.1% |
| WER English (266 words) | 3.4% | 3.4% | 6.0% |
| WER mixed (270 words) | 8.9% | 8.9% | 7.4% |
| WER all (820 words) | 4.8% | 4.8% | 5.1% |
| Warm, median (min–max) | 0.86 s (0.79–1.05) | 1.24 s (1.16–1.45) | 0.15 s (0.10–0.28) |
| Warm, clips under 6 s / over 13 s | 0.81 / 0.98 s | — | 0.11 / 0.25 s |
| Cold after release | 0.89–1.12 s | 1.25–1.51 s | 0.20–0.47 s |
| Fresh process to first text | 3.8 s | 2.9 s¹ | 1.1 s |
| Model in memory (MLX active) | 1.6 GB | 1.6 GB | 1.3 GB |
| Peak footprint of the process | 3.3 GB | 4.4 GB | 6.5 GB² |

¹ Lower than the first column because the weights were already in the file cache from the previous run.
² Over the whole run (30 clips × 3 plus four reloads); MLX's own peak was 3.4 GB against 2.5 GB for Whisper. Not investigated further: the resident model is smaller.

Paired bootstrap over clips (10,000 resamples), Parakeet minus Whisper, in WER points: Italian 0.0 [−1.8, 1.8], English +2.6 [−0.5, 6.0], mixed −1.5 [−4.7, 1.9], all +0.4 [−1.4, 2.2]. On this set **the two engines cannot be told apart on accuracy**. English leans towards Whisper, but the interval includes zero.

## What the numbers say

- **Speed is the difference.** Parakeet answers in 0.1–0.3 s; Whisper takes about 0.85 s whatever the length, because it always decodes a padded 30-second window. Word timestamps add another 0.4 s to Whisper, and dictation does not need them.
- **Releasing the model costs little.** With the weights in the OS file cache, reloading after `release_models()` adds 0.05–0.3 s, not the 1–2 s assumed in decision 0062. Only a brand-new process pays seconds (1.1 s Parakeet, 3.8 s Whisper), and the engine process stays alive.
- **Errors are mostly shared.** In most clips with errors, both engines make the same mistake ("vi iscrivo" for "vi scrivo", "Fate un" for "Ho fatto il", "first love" for "first loaf"). These are probably how the speaker said the words, not engine faults. One shared error is the scorer's: "300 g" for "trecento grammi" (the abbreviation is not expanded).
- **Mixed sentences are the hard part for both** (7–9% against 2–3% for single-language speech). Whisper detects one language per utterance (Italian for all ten mixed clips) and still writes the English stretches in English.
- **Punctuation is not scored, but it matters for dictation.** Whisper returned one long mixed clip with no punctuation or capitals at all. Parakeet punctuated every clip, but once capitalised words in the middle of a sentence ("The Last Party").
- **Glossary:** Whisper accepts a prompt, so terms can be hinted. Parakeet does not. Both spelled "Fibonacci" right without one, apart from one lowercase "fibonacci" from Parakeet.

## Limits

One speaker, one microphone, read speech (more fluent than real dictation: almost no fillers), 820 words. Enough to choose on speed, which differs by a factor of 5. Not enough to rank the engines on accuracy, which they share within the noise.
