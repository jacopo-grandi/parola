---
license: cc-by-4.0
language:
- en
- it
library_name: ctranslate2
pipeline_tag: translation
base_model: Helsinki-NLP/opus-mt-en-it
tags:
- translation
- marian
- ctranslate2
- distillation
- speech-translation
- subtitles
- meetings
- asr
model-index:
- name: totti-en-it v1
  results:
  - task:
      type: translation
      name: Speech recognition output, English to Italian
    dataset:
      type: europarl-st
      name: Europarl-ST v1.1 en→it test, Whisper large-v3-turbo transcripts (1,105 segments)
    metrics:
    - type: chrf
      value: 58.6
    - type: bleu
      value: 27.6
  - task:
      type: translation
      name: Translation English to Italian
    dataset:
      type: transcribed-meeting-speech-en-it
      name: Transcribed meeting speech EN→IT, 406 segments (not published)
    metrics:
    - type: chrf
      value: 54.3
  - task:
      type: translation
      name: Translation English to Italian
    dataset:
      type: facebook/flores
      name: FLORES-200 devtest (eng_Latn-ita_Latn)
    metrics:
    - type: chrf
      value: 57.5
    - type: bleu
      name: spBLEU
      value: 33.6
---

# ToTTI v1 — English to Italian for transcribed meeting speech

ToTTI (Tool To Translate in Italian) is a drop-in replacement for
[opus-mt-en-it](https://huggingface.co/Helsinki-NLP/opus-mt-en-it) in speech pipelines:
**fine-tuned specifically to translate speech recognition output** in the "business" register of
team, project and council meetings, where the English comes with fillers, false starts,
repetitions and recognition errors. General-purpose translation models learn mostly from clean
written text; this one also learned from verbatim transcripts of real meetings.

Same size and speed as the model it started from, a little more robust on transcribed speech,
no better on clean text. If you can afford a bigger or slower model, the ones in the last table
below translate better.

It is the translation engine of [P.A.R.O.L.A.](https://github.com/jacopo-grandi/parola), a local
transcription app for Apple Silicon Macs, where it translates one sentence at a time for an
Italian view of English calls and for live subtitles. It is small on purpose: it runs on the
CPU at about 40 sentences per second, so the speech recogniser keeps the GPU.

This repository holds the **CTranslate2 int8** model the app loads (91 MB).

| | |
|---|---|
| Architecture | Marian transformer, 78M parameters (same as the base) |
| Base | [Helsinki-NLP/opus-mt-en-it](https://huggingface.co/Helsinki-NLP/opus-mt-en-it) |
| Teacher | [google/madlad400-3b-mt](https://huggingface.co/google/madlad400-3b-mt) (distillation data only) |
| Format | CTranslate2, int8 weights, SentencePiece source and target models |
| Licence | CC BY 4.0, with the attributions below |

## Use

```python
import ctranslate2
import sentencepiece as spm
from huggingface_hub import snapshot_download

path = snapshot_download("jacopo-grandi/totti-en-it", revision="v1")
translator = ctranslate2.Translator(path, device="cpu")
source = spm.SentencePieceProcessor(f"{path}/source.spm")
target = spm.SentencePieceProcessor(f"{path}/target.spm")

text = "so, uh, we move the pots inside before the frost"
tokens = [*source.encode(text, out_type=str), "</s>"]
result = translator.translate_batch([tokens], beam_size=2)
print(target.decode(result[0].hypotheses[0]))
```

The app uses beam 2. Input should be one sentence at a time: Marian merges and reorders
sentences that are concatenated.

## How it was made

1. **Distillation data.** MADLAD-400-3B-MT translated English meeting speech from the AMI and
   ICSI transcripts (text only): 77,088 sentences of 4–60 words, with fillers, truncations and
   restarts kept, because that is what the model will see. Declared filters on the teacher's
   output (length ratio outside [0.4, 1.6], source left untranslated) and a 50-pair review by
   hand left **72,522 pairs**, split by meeting series so no speaker is in both train and dev.
2. **A human anchor.** **15,000 Tatoeba** and **10,000 Europarl** pairs, sampled with a fixed
   seed and with no overlap with the test set, were added (26% of the mix) so the model keeps
   its general Italian.
3. **Fine-tuning** from the base on the 97,522 pairs: 6 epochs, best checkpoint by dev chrF.
4. **Interpolation with the base**, θ = 0.5 · student + 0.5 · base, chosen by an α sweep: the
   fully trained student gains on speech but loses general register; the midpoint keeps both.

Full fine-tunes without the anchor lost 3 to 6 chrF on FLORES-200; the interpolation and the
anchor are what keep the general register within 0.1 of the base.

## Evaluation

chrF / BLEU (sacrebleu 2.6.0, CTranslate2 int8, beam 2).

### On public speech recognition output: Europarl-ST

[Europarl-ST](https://mllp.upv.es/europarl-st/) v1.1, English→Italian test: real speeches in
the European Parliament with their official Italian translations. Each speech was transcribed
by Whisper large-v3-turbo, as the app does; the 25 segments that overlap the Europarl pairs in
ToTTI's training were removed (1,105 left). The gate (beat the base, ahead in ≥ 95% of
bootstrap resamples) was written before measuring.

| model | Whisper transcript | official transcript |
|---|---|---|
| opus-mt-en-it (base) | 57.9 / 27.1 | 62.0 / 31.9 |
| **ToTTI v1** | **58.6** / 27.6 | 62.1 / 32.0 |

- **+0.7 chrF over the base on speech recognition output** (paired bootstrap, 1,000
  resamples: interval [+0.3, +1.1], ahead in every resample).
- **+0.1 on the clean official transcript** (within noise): the gain is robustness to
  recognition errors, not better translation in general. Errors cost the base 4.1 points and
  ToTTI 3.4.
- Formal parliamentary speech is the register where ToTTI helps least; the base may also have
  seen these sentences, since Europarl is part of OPUS.

Europarl-ST: J. Iranzo-Sánchez et al., ICASSP 2020, CC BY-NC 4.0, used for evaluation only.
Full report: [results/2026-12-30-totti-europarl-st.md](https://github.com/jacopo-grandi/parola/blob/main/results/2026-12-30-totti-europarl-st.md).

### On meeting speech: what it was trained for

406 English segments of transcribed speech, exactly as the app produced them, translated by
hand into Italian by one translator: two public meetings published on YouTube (a GitLab team
meeting and a council meeting) and two of the author's own English recordings (a lecture and a
conversation, used with consent). This set is not published.

| model | all | GitLab team meeting | council meeting | conversation | lecture |
|---|---|---|---|---|---|
| opus-mt-en-it (base) | 52.2 | 40.4 | 52.0 | 51.6 | 60.3 |
| **ToTTI v1** | **54.3** | **47.7** | **52.3** | **53.2** | **61.1** |

+2.1 overall (interval [+1.1, +3.1], ahead in every resample) and **+7.3 on the fast,
native-speaker team meeting**, where the base struggles most; +0.3 on the formal council
meeting, in line with Europarl-ST.

### On clean written text: kept level

| model | FLORES-200 devtest | NTREX-128 (news) | Tatoeba test* |
|---|---|---|---|
| opus-mt-en-it (base) | 57.6 | 60.1 | 73.2 |
| **ToTTI v1** | 57.5 | 60.3 | **75.9** |

\* Tatoeba-Challenge test eng-ita, with the 1,888 sources that also appear in the training
anchor removed (27,324 pairs).

### Bigger models translate better

| model | Europarl-ST (Whisper) | meeting set | size | sentences/s (CPU) |
|---|---|---|---|---|
| **ToTTI v1** | 58.6 | 54.3 | 91 MB | **40–45** |
| Opus-MT tc-big en-it | 58.9 | 54.7 | 227 MB | 16–20 |
| MADLAD-400-3B-MT (the teacher) | 61.1 | 55.8 | 2.8 GB | 2.1 |

ToTTI is for when the translator must run next to a speech recogniser on a laptop, live or in a
few seconds for a whole call: among the models measured at its speed it is the best on
transcribed speech.

Method, gates and every report: [TOTTI.md](https://github.com/jacopo-grandi/parola/blob/main/TOTTI.md).

## Limits

- **Subtitle-style output.** The teacher drops fillers and repetitions, so the model does
  too: it translates what was meant, not every hesitation. Not suited to verbatim translation.
- **It can smooth over garbled input.** A badly recognised English sentence can come out as
  fluent Italian that says something else. In the 50-pair review of the training data, 5
  teacher translations were rejected and 6 corrected.
- **Small meters**: the meeting set is 406 pairs from four recordings and one translator;
  the public number is one register, formal parliamentary speech.
- **English to Italian only.**

## Licence and attribution

The weights are released under **[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)**.
They derive from the following works, all of which allow redistribution with attribution:

- **opus-mt-en-it** by Helsinki-NLP (Language Technology Research Group, University of
  Helsinki): Apache-2.0 on its model card, CC BY 4.0 in the OPUS-MT repository. Tiedemann and
  Thottingal, *OPUS-MT — Building open translation services for the World*, EAMT 2020.
- **AMI Meeting Corpus** (University of Edinburgh and the AMI consortium) and **ICSI Meeting
  Corpus** (International Computer Science Institute, Edinburgh distribution): transcripts
  under CC BY 4.0, used as English sources.
- **MADLAD-400-3B-MT** by Google: Apache-2.0; its translations of the AMI and ICSI
  sentences are the distillation targets.
- **Tatoeba** (tatoeba.org, its contributors): CC BY 2.0 FR, through the OPUS package
  v2023-04-12.
- **Europarl**: © European Union, 1996–2011 – Source: European Parliament. Corpus by
  P. Koehn, *Europarl: A Parallel Corpus for Statistical Machine Translation*, MT Summit 2005
  (statmt.org/europarl), through the OPUS package v8. Reuse authorised with the source
  acknowledged (European Parliament legal notice).
- OPUS packages: J. Tiedemann, *Parallel Data, Tools and Interfaces in OPUS*, LREC 2012.

No private recording or transcript was used for training.

## Citation

```bibtex
@misc{totti2026,
  title  = {ToTTI: English to Italian translation for transcribed speech},
  author = {Grandi, Jacopo},
  year   = {2026},
  url    = {https://huggingface.co/jacopo-grandi/totti-en-it}
}
```
