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
model-index:
- name: totti-en-it v1
  results:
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

# ToTTI v1 — English to Italian for transcribed speech

ToTTI (Tool To Translate in Italian) is the translation engine of
[P.A.R.O.L.A.](https://github.com/jacopo-grandi/parola), a local transcription app for Apple
Silicon Macs. It translates English speech recognition output into Italian, one sentence at a
time, for an Italian view of English calls and for live subtitles. It is small on purpose: it
runs on the CPU at about 40 sentences per second, so the speech recogniser keeps the GPU.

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

chrF (sacrebleu 2.6.0, CTranslate2 int8, beam 2). **Domain**: 406 English segments of
transcribed speech, as the app produces them, translated by hand into Italian by one
translator: two of the author's own English recordings (a lecture and a conversation, used
with consent) and two public meetings published on YouTube (a GitLab team meeting and a
council meeting). This set is not published.

| model | domain | FLORES-200 devtest | NTREX-128 | Tatoeba test* | sentences/s (CPU) |
|---|---|---|---|---|---|
| opus-mt-en-it (base) | 52.2 | 57.6 | 60.1 | 73.2 | 42 |
| **ToTTI v1** | **54.3** | 57.5 | 60.3 | **75.9** | 40 |
| Opus-MT tc-big en-it | 54.7 | 58.9 | 62.1 | 74.4 | 19.6 |
| MADLAD-400-3B-MT (teacher) | 55.8 | 60.4 | — | — | 2.1 |

\* Tatoeba-Challenge test eng-ita, with the 1,888 sources that also appear in the training
anchor removed (27,324 pairs).

- **+2.1 chrF over the base on the domain set** (paired bootstrap, 1,000 resamples: interval
  [+1.1, +3.1], ahead in every resample), +7.3 on the fast native-speech meeting.
- General register unchanged: FLORES-200 57.5 against 57.6, NTREX-128 60.3 against 60.1.
- Opus-MT tc-big is 0.4 ahead on the domain set with no training at all, at half the speed
  and 2.6 times the size. ToTTI v1 did not clear that bar, which was fixed before training; it
  is the best model measured at its speed.

Method and every report: [TOTTI.md](https://github.com/jacopo-grandi/parola/blob/main/TOTTI.md).

## Limits

- **Subtitle-style output.** The teacher drops fillers and repetitions, so the model does
  too: it translates what was meant, not every hesitation. Not suited to verbatim translation.
- **It can smooth over garbled input.** A badly recognised English sentence can come out as
  fluent Italian that says something else. In the 50-pair review of the training data, 5
  teacher translations were rejected and 6 corrected.
- **Small, single-translator meter**: 406 pairs, four recordings, one translator.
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
