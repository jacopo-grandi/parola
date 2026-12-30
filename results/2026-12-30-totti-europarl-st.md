# ToTTI on a public speech set: Europarl-ST en→it (2026-12-30)

**Why.** Every ToTTI number on transcribed speech so far comes from the 406-pair private set.
Jacopo (2026-12-30): the model card needs a public, repeatable number on speech recognition
output, where ToTTI can be compared with the model it was fine-tuned from in its own domain.
No public EN→IT set of transcribed *meetings* exists (searched 2026-12-30: FLEURS is read
speech, MuST-C is TED talks, CoVoST 2 has no Italian). The closest is **Europarl-ST**: real
speeches in the European Parliament, with audio, English transcripts and the official Italian
translations. Formal, partly read, partly spontaneous: close to the council slice of the
private set, not to the team meeting.

## Gate, fixed before measuring

Written before any translation of the set was scored.

- **Set.** Europarl-ST v1.1, English audio → Italian, `test` partition (1,130 segments, 2.7 h,
  119 speeches), **minus every segment that overlaps ToTTI's training data**: a segment is
  dropped if its English or Italian side shares a run of 8 words (lowercased, punctuation
  ignored) with any of the 10,000 Europarl pairs in `clean-train-v1.jsonl`.
- **Input.** What the app produces: each speech transcribed whole by the app's Whisper
  (large-v3-turbo, VAD on, language English), and the recognised words assigned to the gold
  segments by the midpoint of their timestamps. The gold English transcript is scored too, as
  a second input, without a gate.
- **Metric.** Corpus chrF (sacrebleu), CTranslate2 int8, beam 2, the same harness as every
  ToTTI report; BLEU, copies and inflated counts alongside.
- **Claim tested.** ToTTI v1 scores above `opus-mt-en-it` (the base) on the ASR input, ahead in
  at least 95% of 1,000 paired bootstrap resamples (seed 12345). If it does, the model card can
  say ToTTI beats its base on a public speech set; if it does not, the result is reported as it
  is and the card says so.
- **Expectation, written down so it cannot move:** a small gain at most. On the private set
  ToTTI's gain is largest on fast conversational speech (+7.3 on the team meeting) and smallest
  on formal procedure (+0.3 on the council meeting), and Europarl-ST is the formal kind.

**Known bias, declared.** The base and Opus-MT tc-big were trained on OPUS, which includes all
of Europarl v8 (1996–2011); Europarl-ST covers 2008–2012. They may have seen many of these
sentences; ToTTI inherits that through its base. A second, stricter subset drops every segment
that shares 8 words with Europarl v8 itself (1.9M pairs), so no model saw it: reported, no gate.

## Results

Run on 2026-12-30 (`training/totti/europarl_st.py`; outputs in
`data/public-sets/europarl-st/`, gitignored). Of the 1,130 segments, **25** shared 8 words with
ToTTI's Europarl pairs and were dropped: **main set 1,105**. 1,055 share 8 words with Europarl
v8, so the strict subset is only **75** segments. Whisper on the main set: WER 13.3% against
the official transcripts, which are edited parliamentary text, not verbatim, so part of that is
the transcript tidying speech, not recognition error.

### Main set (1,105 segments), chrF / BLEU

| engine | ASR input | gold transcript | ASR cost | sentences/s (CPU) |
|---|---|---|---|---|
| opus-mt-en-it (base) | 57.9 / 27.1 | 62.0 / 31.9 | −4.1 | 47 |
| ToTTI v0 | 57.5 / 26.5 | 61.0 / 30.7 | −3.5 | 49 |
| **ToTTI v1** | **58.6** / 27.6 | 62.1 / 32.0 | **−3.4** | 45 |
| Opus-MT tc-big en-it | 58.9 / 28.0 | 62.5 / 32.3 | −3.6 | 16 |
| MADLAD-400-3B-MT (teacher) | 61.1 / 30.9 | 64.4 / 34.8 | −3.3 | 2.1 |

Copies ≤ 1 and inflated ≤ 3 for every engine on either input.

**ToTTI v1 − base, paired bootstrap (1,000 resamples):**

| input | Δ chrF | 95% interval | ahead in |
|---|---|---|---|
| **ASR** | **+0.7** | **[+0.3, +1.1]** | **100%** |
| gold transcript | +0.1 | [−0.3, +0.4] | 64% |

### Strict subset (75 segments no model can have seen), chrF

| engine | ASR input | gold transcript |
|---|---|---|
| opus-mt-en-it (base) | 57.9 | 63.9 |
| ToTTI v1 | 59.1 | 64.7 |
| Opus-MT tc-big en-it | 59.7 | 65.0 |
| MADLAD-400-3B-MT | 60.7 | 65.2 |

ToTTI v1 − base on ASR: +1.2, interval [−1.0, +4.2], ahead in 80%: same direction, too few
segments to say more.

## Verdict

**Gate passed.** On public transcribed speech ToTTI v1 beats its base by +0.7 chrF, ahead in
every resample. On the gold transcript the gain is gone (+0.1, within noise): **what the
fine-tuning taught is robustness to speech recognition output, not better translation of clean
text** — recognition errors cost the base 4.1 points and ToTTI 3.4. That is the claim the model
card can make, and the size of it: small on formal parliamentary speech, as expected; the
private set puts it at +2.1 overall and +7.3 on fast conversational speech.

Opus-MT tc-big stays 0.3 ahead on ASR input at a third of the speed, as on the private set.
v0 (no human anchor) is below the base here: the Europarl anchor of v1 is what made the
difference on this register.

**Limits.** One register (formal, partly read speeches); segment boundaries come from the gold
segmentation, with the ASR words assigned by time, which costs a word at some boundaries for
every engine alike; the base and tc-big may have seen most of these sentences in training
(Europarl v8 in OPUS), which favours them, not ToTTI.
