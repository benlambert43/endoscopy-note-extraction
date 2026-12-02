# Study requirements

What the study needs from each note, where that is written down, and how the program implements it. These requirements are the reason for the field definitions in the prompt and for most of the checks; [reference/extraction.md](../reference/extraction.md) describes the implementation.

## The source

Ten example endoscopy notes, annotated by the researcher on 2025-12-13:

- **five review comments**, which define what the fields must mean;
- **36 yellow highlights**, which mark the expected answer in every note: the scope, the duodenal biopsy sentence, and the marker of whether a fellow was present.

They are the only written statement of the requirements. The document is `samples/Upper Gl endoscopy Scope details.docx`, with a PDF print beside it that shows the comments in the margin. `samples/` is not in git, because the notes carry names and record numbers, and it exists only on development machines. A Markdown conversion in the same folder lost both the comments and the highlights and must not be used as the reference. Neither the note text, the comments nor the per-note answers are copied into this repository: the sections below state only the rules they set.

## The five comments

| # | What it requires |
| --- | --- |
| 1 | Whether duodenal biopsies were taken is the minimum; the count is optional. "Count unknown" must be representable and must not become 0. |
| 2 | The scope is the upper endoscope only. A colonoscope must never win, even when the same note names one. |
| 3 | Bulb biopsies are duodenal biopsies. Count them once: "6 including 2 from the bulb" is 6, not 2 and not 8. |
| 4 | No biopsies is a true zero, distinct from "unknown". A PEG placement is still in scope for the scope field. |
| 5 | As comment 2: a colonoscope is never the answer. |

## What the highlights settle

- **Acceptable scope answers include brand-only and model-only forms**, such as "Olympus gastroscope" or "GIF-H 190", as well as brand and model together.
- **Whether a fellow was present is decided by the attending's attestation, not by the word "fellow".** A "Teaching Statement", in which the attending attests that a trainee performed under supervision, means yes. A "Staff Only" attestation means no. Some of the examples never contain the word "fellow", yet the expected answer is yes: the trainee's name and the Teaching Statement are what is highlighted.

## The expected answers

The expected scope, duodenal biopsy count and fellow marker for each of the ten notes are the researcher's highlights in the source document, and are read there. `samples/notes.csv` holds the same ten notes with a known note-boundary error ([backlog.md](backlog.md), B8).

## How the program implements them

All of these are in the prompt, and were measured against the ten notes on a workstation (2026-10-13).

| Requirement | Implementation |
| --- | --- |
| The count is optional; unknown is not zero (comments 1 and 4) | `NumberOfDuodenalBiopsies` is null when biopsies were taken without a stated count and 0 when none were taken; `DuodenalBiopsiesTaken` carries the minimum. The consensus accepts an agreed null count without flagging it. |
| The upper endoscope only (comments 2 and 5) | The prompt tells the model to ignore colonoscopes; the checks reject a colonoscope by name or by model prefix; a scope name needs an upper endoscopy. |
| Brand-only and model-only scope names are answers | The prompt accepts them as the note gives them; the checks require only that the note states the name. |
| The bulb is the duodenum, counted once (comment 3) | The prompt says so, and the checks accept "6 including 2 from the bulb" as 6 and never as 8. |
| Fellow presence from the attestation | The prompt decides `FellowPresent` from the Teaching Statement, Staff Only and trainee lines. The consensus also checks the agreed answer against the note's own attestation and flags a contradiction. |
| Only a procedure performed in this note counts | The prompt, and the checks: a quoted sentence must say the procedure was carried out and must not read as history, a plan or instructions. |

**One reading still waits for the researcher's confirmation.** A sentence that counts biopsies from two parts of the duodenum separately ("4 biopsies of the duodenum and 2 from the bulb") is written as their sum, 6. The examples confirm only the part-of form ("6 including 2 from the bulb"). Until the reading is confirmed, the consensus flags every count that rests on such a sentence.

**Scope names are not canonicalised.** The researcher ruled out any lookup table or categorisation of scope types, since the full corpus may hold scopes the sample never shows. Instead the consensus writes the agreed name as the note spells it. Grouping the spellings of one scope ("Olympus H190", "GIF-H 190", "Olympus GIF-H190") stays a manual step for whoever analyses the results.

## What real input looks like

Measured on 2026-10-13 on a 5,000-note de-identified sample of the corpus:

| Fact | Value |
| --- | --- |
| Notes of type `Procedures` | 609 of 5,000; the rest are progress notes, histories and physicals, consults, discharge instructions and so on |
| Of those, upper endoscopies | about 330 |
| Notes with upper endoscopy wording | 353 of the 609 `Procedures` notes, and about twenty notes of other types |
| Note length | 15 to 40,940 characters; median 3,249; 99th percentile 23,153 |
| Notes over the 8192-token window | 111, about 2%, none of them of type `Procedures` |
| `Procedures` notes carrying a "Teaching Statement" | 193, of which 115 never contain the word "fellow" |
| `Procedures` notes carrying "Staff Only" | 66. The two markers never occur in the same note, so they partition the attested notes cleanly. |
| Identical note texts under different note ids | 69 |

Two consequences: most notes sent to the models document no procedure, which is why many failures on non-procedure notes are expected and why a relevance gate before the models would cut the work roughly tenfold ([backlog.md](backlog.md), F3); and the attestation, not the word "fellow", is the only reliable sign of a trainee.

The full study corpus is about 100,000 notes. A second sample of 275 notes is used for complete three-model runs; 7 of its notes exceed the window.

## Checking a change against the requirements

When the prompt, a check or a model changes, run the ten notes and compare every field with the highlighted answers in the source document. The comparison is done by hand today; a gold-label fixture and an `--evaluate` command are the first item of the feature list ([backlog.md](backlog.md), F1).
