# Doubtful words from Whisper's own confidence, without Parakeet (2026-12-02)

**Question.** Today a call is transcribed twice. Whisper turbo writes the text, and Parakeet v3 marks as doubtful the turbo words it does not confirm (decision 0014). Could turbo's own word probability flag the same errors, so that calls need one model only?

**Method.** The measure of `results/2026-10-16-doubt-analisi.md`, with the same files and the same code (`parola.doubt.evaluate`). The files are it-002 and en-002 with their adjudicated references: 5761 turbo words, 374 of them involved in a fidelity error. A turbo word is flagged when its probability (from mlx-whisper's word timestamps) is below a threshold. *Errors caught* = the share of turbo's errors that fall on a flagged word. *Correct flags* = the share of flagged words that are errors; flagging at random would give 6.5%. *Words flagged* = what the person has to check. Command: `uv run python scripts/doubt_confidence.py`.

| Flags | Errors caught | Correct flags | Words flagged |
|---|---|---|---|
| **Parakeet disagrees (today)** | **66%** | **35%** | 12.4% |
| turbo probability < 0.5 | 26% | 31% | 5.3% |
| turbo probability < 0.7 | 39% | 25% | 9.9% |
| turbo probability < 0.8 | 47% | 22% | 13.7% |
| turbo probability < 0.9 | 59% | 19% | 20.0% |
| Parakeet or probability < 0.5 | 71% | 31% | 15.1% |

The first row reproduces the October measurement exactly (246 of 374). The same table with turbo plus VAD, the app's current transcript, gives the same picture: Parakeet 65% / 34% / 12.3%.

## What it means

- **Turbo's confidence is a much weaker signal than a second model.** With as many words to check as Parakeet gives (about 13%), confidence catches 47% of the errors against 66%, and fewer of its flags are right (22% against 35%). Even when it flags one word in five, it catches fewer errors than Parakeet does with one in eight.
- **The two signals overlap.** Adding confidence < 0.5 to Parakeet's flags raises the catch from 66% to 71%, at the cost of a further 2.7% of the words to check.
- **So the second opinion is not dead weight.** Removing it would leave about half of the errors it finds unflagged today. A glossary catches only the terms written in it.
- In English confidence does worse than in Italian: 20% against 35% of the errors at < 0.5.

## Limits

Two files, 45 minutes. The references were built from turbo and CrisperWhisper, not from Parakeet, so Parakeet has no advantage by construction. Turbo's probabilities come from the word-timestamp alignment of mlx-whisper 0.4.3.
