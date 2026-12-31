# Methodology

How P.A.R.O.L.A. decides what a transcript should be, how it is measured and why each model and
setting was chosen. Each number links to the report it comes from in [`results/`](results/).

## Summary

P.A.R.O.L.A. transcribes Italian and English speech, calls and imported files, entirely on an
Apple Silicon Mac. It keeps what was said, as it was said: repetitions, truncations and false
starts stay, and grammar is not fixed. Whisper large-v3-turbo writes the transcript (fidelity
WER 4.8% in Italian and 5.3% in English on adjudicated references), a second model, Parakeet v3,
marks the words it does not confirm (66% of turbo's errors flagged by marking 12% of the words),
and the person reviews only those. The second model is optional: without it the words Whisper
itself gave a probability under 0.8 are marked instead, a weaker signal (47% of the errors for
14% of the words). Every correction is logged next to what the model had
written, and these logs become a personal glossary that suggests the next corrections. Titles
come from TF-IDF key phrases scored against the language, without a language model. English
calls can be read in Italian: an 87 MB local model translates each line, a student distilled from
a larger teacher on meeting speech (chrF 52.2 to 54.3 on 406 hand-translated pairs). Calls are recorded on two channels, so "me" and "the others"
are never guessed; within a channel, voices are told apart by sherpa-onnx with our own spectral
clustering (diarization error 30% on two AMI meetings). An hour of audio takes about 8 minutes on
an M4 Pro, with a memory peak of about 6 GB. The test set is small (0.76 hours of adjudicated
references), and the limitations are listed at the end.

## Pipeline

Each stage, with what it costs on an hour of audio (en-001, M4 Pro):

| Stage | What it does | Time per hour |
|---|---|---|
| Capture or import | Two channels from Core Audio taps, or any audio or video file, to 16 kHz mono | real time / seconds |
| Language | Italian or English, from 5 windows spread over the audio, unless the person chose it | 2 s |
| Voice activity | Finds the stretches with sound; text over silence is dropped | seconds |
| Transcript | Whisper large-v3-turbo, word timestamps; the text is shown as it grows | 3:00 |
| Doubtful words | Parakeet TDT 0.6B v3 as a second opinion, aligned word by word | 1:14 |
| Echo, segments | Drops the others' voice leaking into the microphone; joins short segments | seconds |
| Who speaks | sherpa-onnx pieces, regrouped by spectral clustering | 3:23 |
| Title, storage | Key-phrase title; lossless FLAC | seconds |

## Principles

- **Everything runs on the Mac.** The network is used once, to download the models. No cloud API,
  no telemetry.
- **The verbatim transcript is the source of truth.** Anything derived from it (a clean version,
  key phrases, a title) can only remove or normalise, never add, and every word traces back to a
  timestamp in the audio.
- **Fidelity over pure verbatim.** Losing an "ehm" is acceptable; rewriting what was said is not.
  Grammar mistakes stay as spoken.
- **The machine flags, the person decides.** Words the model may have got wrong are marked, and
  only the person corrects them. Nothing is corrected automatically.
- **Measure before changing.** No model or parameter changes without numbers on the test set.

## Test set and references

- Four recordings with the speakers' consent: it-001 (85 min), it-002 (17 min), en-001 (60 min)
  and en-002 (29 min). They are never committed. Only the manifest is in the repository, with
  each source and its licence.
- The transcription conventions (fillers, truncated words, repetitions, overlaps) are in
  [`docs/conventions.md`](docs/conventions.md). The annotation workflow is in
  [`docs/annotation.md`](docs/annotation.md).
- **References are "silver"**: a model draft checked word by word by a person.
  The drafts came from Whisper turbo, which
  biases the comparison in turbo's favour. To reduce that bias, it-002 and en-002 were
  **adjudicated**: wherever turbo and CrisperWhisper disagreed, a person listened and chose.
  Clear cases (repetitions, truncated words, extra words actually spoken) were accepted by a
  rule, which was itself checked on samples. In a 30-clip listening audit, 93% of the words
  CrisperWhisper added were really spoken
  ([audit](results/2026-10-15-audit-crisper.md)).
- Current numbers use the two adjudicated files: 0.76 hours. That is small, so the confidence
  intervals are wide and the report shows them.

## Metrics

Three word error rates, from strictest to most lenient:

| Metric | What counts as an error |
|---|---|
| **Fidelity WER** (primary) | Words that are not the ones spoken. Fillers, repetitions, truncated words and false starts are ignored. |
| Literal WER | Like fidelity, but repetitions and truncated words count. |
| Verbatim WER | Everything counts, fillers included, mapped to one spelling per filler. |

Plus filler recall and precision, the share of substitutions (the direct sign of rewording) and
the real-time factor. Numbers are normalised the same way on both sides (for example digits to
words). Confidence intervals come from bootstrapping over segments. Every metric has
hand-built unit tests.

## Models

On the adjudicated references ([report](results/2026-10-15-adjudicated.md); fidelity WER, 95% CI):

| System | Italian | English | Speed (RTF, M4 Pro) | Licence |
|---|---|---|---|---|
| **Whisper large-v3-turbo** (default) | **4.8** [3.6–6.3] | 5.3 [4.3–6.5] | 0.047 | MIT |
| CrisperWhisper 2.0 turbo | 8.5 [6.4–10.7] | **2.7** [2.0–3.6] | 0.159 | non-commercial |
| Parakeet TDT 0.6B v3 | 16.7 | 10.1 | 0.013 | CC BY 4.0 |
| Whisper large-v3 | 27.2 | 21.9 | 0.138 | MIT |

- **Turbo is the default**: the best in
  Italian, close in English, fast and freely licensed. It drops almost all fillers, which the
  fidelity metric accepts.
- **CrisperWhisper is optional**: the best in English and the most verbatim (96% filler recall),
  but its weights are non-commercial and it is worse in Italian.
- **What did not help:** a "disfluency" prompt (fidelity WER from 5.1 to 7.8 overall) and a
  personal glossary given to Whisper as a prompt (5.1 to 8.6–9.5,
  [report](results/2026-10-16-glossary.md)). The glossary fixed about half of the domain terms
  but made everything else worse. Model runs use a fixed random seed, because Whisper's
  temperature fallback otherwise samples at random.
- **Fine-tuning is parked.** The plan is an English-first LoRA on freely licensed data.

## Language

Whisper picks one language and transcribes the whole file in it. If it picks wrong, it does not
transcribe: an hour of English came out as an Italian translation. Its own guess looks at the
first 30 seconds only, and our earlier probe (the first 30 seconds of speech glued together)
said Italian for an Italian speaking English. Now the guess is the average of Whisper's language
probabilities on 5 raw 30-second windows that start on speech, spread over the whole recording,
and only Italian and English can win. On the four test-set files: 4 of 4 right, against 3 of 4,
in 1.9 seconds; the language of it-002 and en-002 does not change, so their error rates do not
either ([report](results/2026-10-16-language-detection.md)). When a file is imported the app asks its
language first (Italiano, English or detect), since the person usually knows it.

## Doubtful words and the correction loop

The core idea: two models that fail in different places point at the words to check, the person
checks only those, and every correction is kept, so the corrections become a corpus that suggests
the next ones.

### Two transcripts, their disagreements flagged

Each call is transcribed by Whisper large-v3-turbo (the transcript the person reads) and by
Parakeet TDT 0.6B v3, a second opinion with a different architecture (a transducer) and different
training data.

1. **Same tokens as the metric.** Both transcripts are cut into fidelity tokens: fillers and
   repetitions are left out and numbers and spellings are normalised as in the fidelity WER.
   A disagreement on an "ehm" is not a doubt.
2. **Alignment.** The two token sequences are aligned by edit distance, with the same alignment
   the WER uses.
3. **Flags.** A turbo word is doubtful when Parakeet replaces it or does not have it, and both
   turbo words around a place where Parakeet has extra words are doubtful (something may be
   missing there). No window around the flags by default.

Which second opinion was measured against the adjudicated references of it-002 and en-002, where
6.5% of turbo's words are errors (374 of 5761), so random flags would be right 6.5% of the time
([report](results/2026-10-16-doubt-analisi.md)):

| Second opinion | Licence | Turbo errors caught | Flags that are errors | Words to check |
|---|---|---|---|---|
| turbo, another seed | MIT | 2–29% | 48–53% | 0.3–4% |
| turbo with a prompt | MIT | 40% | 38% | 6.9% |
| **Parakeet v3** (chosen) | CC BY 4.0 | **66%** | **35%** | **12.4%** |
| Whisper large-v3 | MIT | 57% | 25% | 14.7% |
| Parakeet and turbo with a prompt | free | 79% | 31% | 16.3% |

Parakeet catches two errors out of three by marking one word in eight, its flags are five times
better than chance, and it adds about a minute per hour of audio. About a third of the errors
stay invisible: the places where both models make the same mistake. On a real 30-minute call,
recorded with consent, every error noticed in review had been flagged.

### Review

In the app the person jumps from one doubtful passage to the next (N and P), hears just that
excerpt (until one second after its last word), and confirms it (Enter on the unchanged text) or
types the correction. Any other word can be edited with a double click, and everything can be
undone.

### Corrections become a corpus

Every edit is logged in the transcript with what the model had written (`before`), what the
person wrote (`text`), where, and its kind (correction, confirmation, voice change); the model's
untouched output is kept next to it as `<name>.asr.json`. So each reviewed call adds pairs of
"what the model heard" and "what was said", and labels its flags as right or wrong.

Today this corpus feeds a personal glossary, together with the terms the person writes in the
app's Glossario page:

| Step | Rule | Parameter |
|---|---|---|
| Which corrections | Only the words a correction changed: the sentence before and after is aligned word by word (accents and edge punctuation aside, case aside for common words but not for rare ones), and each changed stretch is kept, widened by at most one unchanged rare word on each side ("raise bed" → "raised bed"); numbers and common words retyped around it are left out | — |
| Which of those | Only terms: a name or acronym (a capital inside the word, or all capitals with two letters or more), a word with digits or a hyphen, or a word rare in the language of its sentence | rare: Zipf < 3.5 (wordfreq); up to 4 words |
| When it is learned | After the same term was corrected that many times: once may be a slip. A term written in the Glossario page counts at once; one dismissed there ("not a term") never comes back | 2 corrections |
| When it is suggested | When the person opens a doubtful word: first the terms whose misheard form it is exactly ("fibo nacci" was corrected to "Fibonacci" before), then terms that are close in spelling or in sound | similarity ≥ 0.75 (difflib) on the letters or on a rough Italian/English sound key |
| When a word is flagged for it | A stretch that sounds like a term (same first sound, at least one word rare in its language) but is not written as it, case aside, is shown as doubtful with the term offered; terms shorter than 5 sounds only when opened | sound similarity ≥ 0.8 |
| What is shown | The whole span with the term in place, best first; the person accepts one or not | up to 3 |

The learned part is read from the edit logs each time, so an undone correction is forgotten with
it; the written and dismissed terms are in a file next to the calls. Both start empty on every
install, live only next to the calls (never in git), and never change the text by itself: the
flags are computed when a call is shown, the transcript file stays as it was. On 59 recordings
(147k words) with a 12-term glossary, the flags without the first-sound and rare-word filters
were 247, many on ordinary words that merely sound alike; with them 81, of which 66 on words
already doubtful, so 15 more words to review in all. Giving the same terms to Whisper as a prompt
was measured and rejected: it fixed about half of the domain terms but raised the fidelity WER
from 5.1 to 8.6–9.5 ([report](results/2026-10-16-glossary.md)).

Not measured yet, and the reason to keep the corpus: the confirmations measure the flags'
precision on real calls instead of on the test set; reviewed calls can become references; with
the participants' consent, the pairs are training data for the fine-tuning that is parked.

## Recording calls

- **Capture:** Core Audio process taps record the microphone ("Io") and the system audio
  ("Altri") into two files, so speakers are told apart by channel rather than guessed. No
  virtual audio driver is needed.
- **Echo:** a microphone segment whose words are mostly the same as the other channel's at the
  same time (60% or more) is your speakers leaking into the microphone, and is dropped.
- **Device changes:** headphones plugged in or out, or AirPods dropping from 48 to 24 kHz when
  their microphone starts, restart that side on the device in use. The files keep the format
  they started with (the new audio is converted) and the restart's moments are filled with
  silence, so the two files stay aligned with each other and with the clock.
- **Long digital silence:** the system side is exact zeros whenever no app plays anything,
  and Whisper skipped the speech that came after 23 s of it. Runs of exact zeros over 3 s are
  shortened to 1 s before decoding and the times mapped back. Microphone audio never holds
  them (the test set's longest run is 0.04 s), so the measured error rates do not change
  ([report](results/2026-10-18-digital-silence.md)).
- **Voice activity detection:** only stretches with sound are transcribed, to keep Whisper from
  inventing text over silence. Fidelity is unchanged: 5.1 with and without VAD
  ([report](results/2026-10-15-vad.md)). Earlier versions that shifted decoding windows lost
  speech (up to 27.9%) and were dropped ([analysis](results/2026-10-15-vad-analisi.md)).

## Who speaks

The others' channel and imported files can hold several voices. After transcription, sherpa-onnx
(pyannote segmentation 3.0, MIT; WeSpeaker VoxCeleb ResNet34-LM, CC BY 4.0; about 70 MB in all,
CPU only) finds where someone speaks; its pieces are regrouped by our own spectral clustering
(NME-SC) over 3-second voice prints. On two AMI test meetings this gets the diarization error
rate from 47% (sherpa-onnx alone) to 30%; pyannote reports 17-19% on the whole AMI test set.
Voices show as "Altri 1", "Altri 2"..., can be named, and every turn can be moved to another
voice and undone ([results](results/2026-10-16-diarization-sherpa.md)).

## Time and memory

An hour of audio takes about 7 minutes 50 seconds on an M4 Pro (stages in "Pipeline"). Only one
speech model is in memory at a time, and none between calls: for a 6-minute file the peak goes
from 11.5 GB to 6.1 GB and the waiting server from 10 GB to 0.27 GB, with the same time and the
same transcript.

The person does not wait for the end to read. Each 30-second window Whisper decodes is shown as
soon as it is done, then the doubtful words, then the voices; the text can be corrected once it is
final. The windows are read from Whisper's own decoding loop without changing it: on en-002 the
final transcript is identical, word for word with the same times, doubtful words and voices,
to the one made before.

## Storage

After transcription each channel is stored as FLAC at 16 kHz mono 16-bit: the very signal the
models get, losslessly, at about 100 MB per hour of call instead of about 2 GB. A lossy codec
was measured and rejected: re-encoding the test set as AAC at 32-48 kbps raised turbo's fidelity
WER from about 5% to 9-12%.

Clicking a word plays the audio from there, so the player must land on the right second. The
native app's window is WebKit, and WebKit cannot seek in FLAC: on an hour-long test file with a
beep on every minute, after a jump the beep came tens of seconds late or not at all, with or
without a FLAC seek table, while in WAV it came where expected; Chrome was exact (±0.02 s) on
both. Calls stay FLAC on disk, and the player gets a WAV copy decoded when the call is opened
(0.6 s per hour), of which only the last three are kept
([report](results/2026-10-16-flac-seeking.md)).

## Imported files

An audio or video file dropped into the app goes through the same pipeline as a recording:
conversion to 16 kHz mono, VAD, turbo, Parakeet for the doubtful words, segment merging and the
title, after the language question above. Every voice is on one track (channel `mixed`), so
there is no "Io / Altri" split and no echo removal; the voices are told apart as in "Who speaks".

## Derived layers

- **Clean version:** only removes material (fillers, repetitions, false starts) by explicit rules,
  never rewrites. A trained classifier is paused.
- **Title:** see the next section.
- **Italian translation:** see "Translation into Italian (ToTTI)".

## Titles from key phrases

A call gets a suggested title from its own words, without a language model: a RAKE-style
extraction (Rose et al., 2010) with TF-IDF against the language. Every rule is general: lists of
closed classes and frequency thresholds, nothing tuned on a particular call. The parameters were
chosen by hand and are declared here; none was tuned on the six transcripts used to check them,
except the spoken-frequency bar, revised later with the measurement procedure of §5 (see there).

### 1. Candidate phrases

The text is cut into runs at every word that cannot belong to a topic:

| Cut at | Detail |
|---|---|
| Closed classes, Italian and English | Articles, prepositions (articulated ones too), pronouns, conjunctions, the forms of *essere, avere, stare, potere, dovere, volere* and of *be, have, do* and the modals, listed in full |
| Fillers and discourse markers | The fillers of [`docs/conventions.md`](docs/conventions.md); markers such as *allora, quindi, cioè, insomma, praticamente, basically, anyway*; greetings (*ciao, salve, hello, goodbye*): they carry the flow of a call, never its subject |
| Number words | *uno, due, … mille, primo*; *one, two, … first* |
| Adverbs | Words ending in *-mente* (over 7 letters) or *-ly* (over 5 letters, so "Italy" stays) |
| Very frequent words | Zipf ≥ 6 in Italian **or** English (more than one in a thousand words: *cosa, think, because*), the frequency-based stop list RAKE itself suggests; either language, because calls mix them |
| Spoken hedges | Zipf ≥ 5.4 in the language of the segment itself. wordfreq counts written text, and the hedges of meeting speech (*kind, things, look*; *lavoro, momento*) sit at Zipf 5.4–6 while said constantly, so their term frequency beats any real topic. Topic words sit below the bar (*data* 5.34, *sicurezza* 5.30) |
| General nouns | Nouns that stand in for a thing without naming it (Halliday & Hasan, 1976), listed in full: *roba, robe, robetta, robaccia, coso, cosa, aggeggio*; *stuff, thing, sort, kind, whatever* (with their plurals). Some sit below the spoken bar (*roba* 4.9, *stuff* 5.14) and a bar low enough to catch them would cut topics (*analisi* 4.95) |
| Other | Punctuation, words with digits, words under 3 letters unless an acronym, and doubtful words |

A doubtful word is kept only if it was transcribed the same way at least 3 times: once it may be
a mistake, ten identical "baking soda" are the subject of the call.

Consecutive repeats of one word count as one saying: a decode loop ("Ciao Ciao Ciao…", seen on a
real call's goodbyes) must not inflate a word's frequency, nor lend it the mid-sentence capital
that would make it pass for a name.

A run keeps 1 to 3 content words. "di"/"of" (and the articulated forms of "di") may join two
content words inside it ("raccolta delle olive", "number of seeds"); elided forms are split
("dell'impatto" gives "impatto"). A run longer than 3 content words counts word by word, and the
stretches of two or more content words inside a run also count ("vaso rialzato" inside "vaso
rialzato di ottobre").

### 2. Only noun phrases

A phrase counts as a topic if at least 10% of the times it is said it comes right after a
determiner (article, articulated preposition, demonstrative, possessive, quantifier: "il basilico",
"the ripest tomato"), or if it is a name or an acronym, which go without one ("Portogallo",
"DOP"). This keeps out discourse words such as "esatto" or "ciao" without listing them.

### 2-bis. Grammar, where frequency cannot tell

Frequency cannot separate the furniture of meetings from topics — measured on real calls, the
bands overlap fully (*attimo* 4.62 vs *crescita* 4.89; *prossima* 4.92 vs *product* 4.95). Two
small part-of-speech taggers close the gap, run locally once per call: spaCy `en_core_web_sm`
(MIT, installed with the app) and `it_core_news_sm` (CC BY-NC-SA 3.0, **non-commercial**, so
offered at install and never a default).

- A phrase is dropped when a tagged word in it is not a noun, proper noun, adjective or
  foreign word: the verbs of running a meeting (*mando*, *scrivo*) never title.
- A phrase of adjectives alone (*prossima*) stays ranked — a longer phrase may replace it
  (*legal* carries *legal reasoning* up) — but on its own never reaches the title.
- A phrase that is nothing but a person's name (*Maria*) is dropped; a person may still
  specify a topic (*progetto di Maria*).
- Sentences mix the two languages, so a tagger only judges the words that are more its
  language's than the other's (by Zipf): *kick off* in an Italian sentence keeps the benefit
  of the doubt rather than taking a junk tag from the Italian model.

Without the taggers the titles fall back to the frequency filters alone.

### 3. Score

Singular and plural are counted together (a final vowel after a consonant, or a final *s*, is
dropped for counting: *pomodoro/pomodori*, *seed/seeds*). Then:

score(phrase) = n × Σ over its content words w of f(w) × (9 − Zipf(w))

where n is how many times the phrase is said, f(w) how many times the word is said in the call
(the TF), and 9 − Zipf(w) is −log₁₀ of the word's frequency in the language it was mostly said in
(Zipf is log₁₀ per billion words), the IDF against the language. So "basil" or "DOP" beat
"realtà" or "lavoro" with no list of generic words. Ties go to the phrase said more often.

The phrases are taken best first, skipping one contained in a phrase already taken; a longer
phrase said at least twice replaces a better one it contains ("pizza margherita" over "pizza").

### 4. The title

| Rule | Parameter |
|---|---|
| Too short to tell: no title | under 60 content words |
| Phrases that can enter | said at least twice; the best 6 |
| Built like a title, not a tag list | the 2 best phrases joined by "e" or "and" (the call's main language) |
| Same head, different modifier, coordinated | "peperoni rossi" + "peperoni gialli" → "Peperoni rossi e gialli" |
| One coordination at most, and short | at most 60 characters, otherwise the first phrase alone |
| Spelling | an acronym in capitals if written so at least once (2–6 letters); a capital initial for a word always written with one; lowercase otherwise |

The rules were checked on six transcripts: the test set and the author's own trial
recordings. Their titles are not reproduced, since the conversations are private; with
invented calls, the rules give titles such as "Mulching naturale e semi antichi", "Ripest tomato and
variety of seeds" or "Peperoni rossi e gialli" (the examples in `tests/test_keywords.py`).

### 5. Measuring it on new calls

Each call keeps the suggested title (`title_suggested`) apart from the one the person chose
(`title`), and `parola titles` lists how many suggestions were kept and, for the others, the
suggestion next to the chosen title. The rules stay frozen until there are enough new calls to
judge them. This procedure already forced one revision: on the first imported real meeting the
top phrases were the hedges of meeting speech ("Kind and things") and the spoken-frequency bar
above was added, chosen by comparing candidates on the whole title set
([`results/2026-10-20-title-hedges.md`](results/2026-10-20-title-hedges.md)): it fixes the
measured case, reproduces word for word the one title chosen by hand, and leaves the kept
titles equal or better. A second revision followed on 60 recorded calls, where *roba*
("stuff", Zipf 4.9) was one of the two title phrases in 4: the general nouns above were added
([`results/2026-12-02-title-general-nouns.md`](results/2026-12-02-title-general-nouns.md)).
Only those 4 titles changed, each to the next real topic; the 7 titles chosen by hand are
suggested as before. Word frequencies come from
[wordfreq](https://github.com/rspeer/wordfreq) by Robyn Speer (code Apache-2.0, data
CC BY-SA 4.0).

## Translation into Italian (ToTTI)

English calls can be followed in Italian: an "IT" toggle in the call view shows an Italian
translation under each English line, and the same engine writes live subtitles. The
translation is a derived layer like the clean version and the title: computed from the
verbatim transcript, cached apart from it, re-derived when the transcript changes, and never
written into it.

The engine, ToTTI v1, is Opus-MT en-it (78M parameters, 87 MB in CTranslate2 int8) distilled
from MADLAD-400-3B-MT on public meeting transcripts, with a human anchor from Tatoeba and
Europarl, and interpolated with its base. It translates about 40 sentences per second on the
CPU, so Whisper keeps the GPU during a call. It is measured like the transcript: 406
hand-translated pairs from the app's own verbatim output, chrF and BLEU with counters for
copied and inflated output, FLORES-200 as the general-register guard, and gates fixed before
measuring. It scores chrF 54.3, +2.1 over its base; the slower teacher and Apple Translation
score higher, and the live subtitles show final text about 3.4 seconds after it is spoken.

How it was built, every engine compared on the same meter, speed, live latency and what did
not ship: [`TOTTI.md`](TOTTI.md).

## Limitations

- **A small test set.** The error rates come from 0.76 hours on two files, one per language;
  the confidence intervals are wide. it-001 and en-001 have no
  reference yet.
- **Silver references.** The references started as turbo drafts. Adjudication against
  CrisperWhisper reduces the bias towards turbo but does not remove it.
- **Same mistakes are invisible.** About a third of turbo's errors are not flagged, because
  Parakeet makes the same mistake. On accented English (en-001, an Italian speaker) 24% of the
  words are flagged, twice the test-set rate; this has not been analysed yet.
- **Voices measured on English meetings only.** The diarization error comes from two AMI
  meetings recorded in a room in 2005: no Meet audio, no Italian, and no reference on real calls.
  On en-001, a lecture, the voices alternate as if there were two speakers; not checked yet.
- **Language on four files.** The 5-window detection is checked on four recordings, none of them
  mixed Italian and English.
- **Translation measured on four recordings.** The 406 reference pairs come from a lecture, a
  conversation and two public meetings, all translated by one person, and the shipped gain over
  the base engine is +2.1 chrF ([details](TOTTI.md#limits)).
  The references fix recognition errors that every system translates alike, so part of the
  measured gap is source noise. Italian to English does not exist yet.
- **Device changes untried on real hardware.** The conversion and the silence filling are
  checked in a test (24 kHz mono audio into a 48 kHz stereo file: right pitch, level and
  length); the restarts themselves still have to be tried with AirPods during a real call.
- **One machine.** Times and memory are measured on an M4 Pro with 24 GB. Macs with 8 GB and
  Windows are not covered.
- **Playback precision.** Seeking in WebKit was measured with Web Audio inside the page, which
  adds a variable delay at start; the WAV lands "where expected" (within about a second), not
  "to the hundredth".

## Third-party models and data

| What | Used for | Licence | Size |
|---|---|---|---|
| Whisper large-v3-turbo (MLX conversion) | transcript | MIT | 1.6 GB |
| Parakeet TDT 0.6B v3 (MLX conversion) | doubtful words | CC BY 4.0 | 2.5 GB |
| pyannote segmentation 3.0 (sherpa-onnx export) | who speaks | MIT | 6 MB |
| WeSpeaker VoxCeleb ResNet34-LM | who speaks | CC BY 4.0 | 27 MB |
| wordfreq | titles, glossary | Apache-2.0 (data CC BY-SA 4.0) | in the package |
| ToTTI v1 (ours, CTranslate2 int8) | translation: Opus-MT en-it fine-tuned on distilled and human pairs, α = 0.5 interpolation; on Hugging Face as `jacopo-grandi/totti-en-it` | CC BY 4.0 | 91 MB |
| Opus-MT en-it (CTranslate2 conversion) | translation: the base of ToTTI, and the fallback when ToTTI is not on disk | Apache-2.0 (model card; CC BY 4.0 on the OPUS-MT repository) | not downloaded |
| MADLAD-400-3B-MT (training only) | distillation teacher | Apache-2.0 | not bundled |
| Qwen3-4B-Instruct (evaluation only) | teacher comparison | Apache-2.0 | not bundled |
| AMI and ICSI transcripts (training only) | distillation sources | CC BY 4.0 | not bundled |
| Tatoeba and Europarl (training only) | human anchor of the v1 student | Tatoeba CC BY 2.0 FR (OPUS package); Europarl: reuse authorised with the source acknowledged (European Parliament legal notice) | not bundled |
| FLORES-200 devtest (evaluation only) | translation regression set | CC BY-SA 4.0 | not bundled |
| CrisperWhisper 2.0 (optional, evaluation only) | comparison | non-commercial | not bundled |

The models are downloaded once, when the person agrees in the app; the two voice models are
checked by SHA-256.

## Reproducing the numbers

```bash
uv run parola eval                      # all systems on the references in the manifest
uv run parola eval --systems turbo,turbo-vad
uv run --group baselines parola eval --systems crisper-turbo-lang
```

Reports are written to `results/` with the commit they were produced from.
