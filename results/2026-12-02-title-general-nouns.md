# Titles: general nouns — 2026-12-02

A 5-minute Italian call got a suggested title of the form "X e roba". *Roba* ("stuff") names
nothing: it stands in for a thing the speakers do not name.

## Cause

The TF-IDF behaves as designed. *Roba* is Zipf 4.9 in Italian: rare in written text, which is
what wordfreq counts, and constant in speech. It sits below the spoken-hedge bar (Zipf 5.4,
[`2026-10-20-title-hedges.md`](2026-10-20-title-hedges.md)), comes after a determiner ("la
roba", "quella roba") so it counts as a noun phrase, and the tagger calls it a noun. Said 3
times in the call, it scored 37 against 26 for the next real topic. That earlier note had
named the risk: hedges below 5.4 (*stuff* 5.14, *sort* 5.00) survived the bar, with a declared
list as the fallback if one ever reached a title.

A lower bar does not work: at 4.9 it would also cut *analisi* (4.95) and *logica* (4.56).

## Choice: a closed list of general nouns

General nouns (Halliday & Hasan, 1976) are a small closed class, so they can be listed in
full: *roba, robe, robetta, robaccia, coso, cosi, cosa, cose, aggeggio*; *stuff, thing,
things, sort, sorts, kind, kinds, whatever*. They are cut like stop words, in both languages.

## Measured on 60 calls

Every call in the local calls folder (Italian work calls and trial recordings, 2 public
YouTube meetings, 2 test-set lectures), suggestion recomputed before and after. Titles of private calls are not reproduced.

| | Calls |
|---|---|
| *roba* among the two title phrases, before | 4 (5 to 43 minutes) |
| Title changed | 4: each loses *roba* for the next real topic |
| Other titles changed | 0 |
| Titles chosen by hand (7) still suggested as before | 7 |
| Only lower key phrases changed (*roba*, *botto di roba*, *sort* gone) | 6 |

Public meeting (Councils, en, 104 min): title unchanged ("Councils and region"); *sort* leaves
the top 6 phrases and *Waikato* enters.

## Left out, until measured

Quantity nouns (*botto*, *sacco*, *bit*, *lot*) and evaluative slang (*bordello*, *casino*)
reach the key phrases at times but never a title after the change, and some are real nouns
elsewhere (*bit*, *sacco*; *casino* in English).

Hand-built cases: `tests/test_keywords.py`
(`test_general_nouns_do_not_name_an_italian_call`, `..._english_call`,
`test_a_general_noun_does_not_join_a_phrase`).
