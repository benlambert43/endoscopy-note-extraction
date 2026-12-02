# The consensus

How the models' answers for a note are consolidated into one block, and when that block is flagged for a human. The code is `consensus.py`. How each model's answer is produced is in [extraction.md](extraction.md); what the resulting columns mean to a reader, with the exact wording of every review reason, is in [results-guide.md](../results-guide.md).

## Principle

The consensus is cautious, the way the study wants it: **a wrong value is worse than an empty one**, and an empty value may stand unflagged only where the empty is a true empty. A true empty is either the agreed answer (a count the note does not state, no quote behind an answer of 0, no scope without an upper endoscopy) or a row every model read and found nothing in, on a note about something else.

The consensus is derived, never edited. After the models have run, `consolidate` rebuilds it for every note from the stored answers of that run's models, so:

- it always reflects every stored answer, including after a resume;
- a hand edit to the consensus in `data.db` is lost on the next `--analyze`;
- a run with a different model set (`--location`) replaces it with that set's consensus. `Models` records which labels built each row.

It needs at least two models: a run with one model gets an empty block with `Outcome` `none` on every note.

## Voting

A model **answered** when it gave an answer the note supports. A model that failed is an abstention, not a dissent.

The models vote on six fields: `Endoscopy`, `Colonoscopy`, `ScopeType`, `DuodenalBiopsiesTaken`, `NumberOfDuodenalBiopsies` and `FellowPresent`. A null count ("taken, number not stated") and a null scope are answers the models can agree on. The four evidence fields are not voted on.

| The answering models | The field gets | The note is |
| --- | --- | --- |
| All gave the same value | That value | Not flagged for this |
| A strict majority gave one value (2 of 3) | The majority value | Flagged |
| No majority (one against one, or three different answers) | Nothing: left empty | Flagged |

**Scope names.** Names that differ only in form count as the same scope, without a flag: two names are forms of one scope when, compared without case, spaces and punctuation, one contains the other and the shorter is at least three characters (`Olympus GIF-H190`, `GIF-H190`, `GIF-H 190`). `Olympus gastroscope` against `Olympus GIF-H190` is a disagreement: one names the model and the other does not. The vote settles on the form most models gave, the fullest on a tie. The consensus then **writes that name as the note spells it**, copying the note's own text from the first place the agreed name occurs; each model's own spelling stays in its columns. The one exception is a name the note states only in parts, the brand in one place and the model number in another (`Olympus endoscope (GIF-H190)`): there is no single span to copy, so the models' joined form is kept and `Agreement` says so. No list of scope names is consulted.

**The agreed fields must agree with each other.** Separate majorities can contradict, as one model's answer must not. A contradicted field is left empty and the note is flagged:

- `FellowPresent` 1 without a procedure: `FellowPresent` is emptied.
- Duodenal biopsies without an upper endoscopy: `DuodenalBiopsiesTaken` and `NumberOfDuodenalBiopsies` are emptied.
- A scope name without an upper endoscopy: `ScopeType` is emptied.

**Evidence quotes.** Each `...Information` field is the quote of a model that gave the agreed answer: the quote most of them gave, the first model's on a tie. For the biopsy sentence, models that also gave the agreed count are preferred, since the quote states it. The field is null when its flag is not 1.

## When the row is flagged

`ManualReviewRequired (consensus)` is `true`, with every trigger in `ManualReviewReason (consensus)`, where a human must look. The flag never changes a value. No text from the note goes into the reasons, only scope names, numbers and model labels.

With a consensus (two or more models answered):

1. **The models disagreed on a field**: a majority answer was given, or there was no majority and the field was left empty.
2. **Agreed fields contradicted each other** and one was emptied.
3. **The agreed answer leaves a study field open**: an upper endoscopy without a scope name. A null count that the models agree on is "taken, count not stated", which the study accepts, so it is not flagged.
4. **The note's own attestation contradicts the agreed `FellowPresent`** ([below](#the-attestation-check)).
5. **The agreed duodenal count is the sum of two counts in one sentence.** "4 biopsies of the duodenum and 2 from the bulb" is written as 6, since the bulb is the duodenum. The researcher's examples confirm only the part-of form ("6 including 2 from the bulb" is 6), so a count that rests on a summed sentence is raised until that reading is confirmed. The value stays.

Without a consensus:

6. **A model has not analysed the note.** Run `--analyze` again.
7. **Fewer than two models answered**, unless the row is a true empty ([next section](#rows-without-a-consensus)).

**A model's failure alone does not flag a row.** When the models that answered agree on every field, the row is not flagged; the failure stays on record in `Models` (`(failed)`), in `Agreement` and in `Outcome` (`agreed`). The reason "X failed on this note; the consensus rests on the other N models" is added only to a row flagged for another reason.

**A model's own review flag does not carry over.** It describes how that model reached its answer; the consensus is judged on whether the models agree.

### Rows without a consensus

Fewer than two answers is no consensus: every field stays empty. Whether the row is flagged depends on whether the models read the note.

| The note | Flagged? | Why |
| --- | --- | --- |
| A model never read it: it was too long to send, or the model call failed | Always, whatever its type | It may hold study data nobody has checked. |
| Every model read it, and something suggests it documents a procedure | Yes | The empty row may be a miss. |
| Every model read it, and nothing suggests a procedure | **No**: released | The models were asked and the note refuted every claim, so the empty row is the answer for a note about something else. `Agreement` says so, for the audit. |

What suggests that a note documents a procedure:

- **its type** is a procedure type: `Procedures`, the `Upper Endoscopy` / `PED Endoscopy` / `PEG Placement` family, `Brief Op Note` and other operative notes, `OR PostOp`, `OR Nursing`;
- **its text** has upper endoscopy wording: the esophagus intubated, the endoscope or gastroscope advanced or passed, an Olympus, Pentax or Fuji scope, `GIF-`, `H190`, `Q180`, `XP190`, esophagoscopy;
- **the one model that answered found a procedure**: a flag of 1, or a scope name.

These marks never decide a value; they only decide whether an empty row is sent to a human. A note a model never read is flagged before the marks are looked at, because the notes too long to send are mostly of non-procedure types and would otherwise be released unread.

The reason says how the models came to give no answer (the note too long to send, a failed call, or answers the note did not support), and `Agreement` names what suggests a procedure, so a reviewer can take the likely ones first.

### The attestation check

The note's own attestation of who performed the procedure is checked against the agreed `FellowPresent`. It is never used to set the value.

| The note has | It means | Flagged when `FellowPresent` is |
| --- | --- | --- |
| `Teaching Statement`, `Teaching Physician Statement`, "was present and actively participated", a `RES/FEL` presence statement, or "was present for the entire procedure" with a first-person subject or right after a fellow's signature | A trainee performed under supervision | 0 or empty |
| `Staff Only`, `Fellow: None`, `RESIDENT/FELLOW: None` | No trainee took part | 1 or empty |

"Was present for the entire procedure" needs that first-person subject or trainee context because the same words describe the sedation monitor in some notes. A note that carries both wordings gets the reason for whichever the consensus contradicts.

The check runs only when the consensus has a procedure: a teaching statement in a progress note is about the visit, and `FellowPresent` is rightly 0 there.

## The columns that describe the consensus

| Column | Holds |
| --- | --- |
| `Outcome` | `unanimous`: every model answered and they agree on every field. `agreed`: every model that answered agrees on every field, but a model failed. `majority`: every field has a value, but one was settled by a strict majority. `partial`: a field was left empty, by a split or a contradiction. `none`: no consensus. |
| `Answered` | How many of the models consulted gave an answer the note supports. |
| `Models` | The labels consulted, in run order, each marked `(failed)` or `(not analysed)` when it gave no answer. |
| `Disputed` | The voted fields the answering models did not all agree on, each marked `(majority answer given)` or `(no majority, left empty)`. Null when they agreed on every field. |
| `Agreement` | How many answered and, for every field they did not simply agree on, each model's value and how it was settled. For a row without a consensus, which of the three cases above it is. |
| `Summary` | One line in plain words of what the consensus found, built from the consensus values only: `Upper endoscopy with Olympus H190; 4 duodenal biopsies; fellow present`, `No procedure documented`, `No consensus: 1 of 3 models answered`. A field left empty is called "undecided". |

Where a review reason points at another column it uses that column's title in the export (`see Failure reason`, `see How the models voted`), and it names the fields by their short names (`FellowPresent`), which [results-guide.md](../results-guide.md#33-what-the-ten-fields-mean) maps to the column titles.

## What a shared blind spot looks like

One thing the consensus cannot catch, by design: every model agreeing on the same wrong value. Such a row is unanimous and unflagged. The attestation check exists because `FellowPresent` is the field where this was seen: two of the study's example notes carry a Teaching Statement and never use the word "fellow" ([project/study-requirements.md](../project/study-requirements.md)).

## The run summary

After building the consensus, the run log reports: how many notes came out unanimous, agreed, by majority, partial and without consensus, and how many are flagged; how many rows without consensus were released as true empties; the fields the models did not all agree on, with counts; each model's agreement with the consensus; and the review reasons, tallied.

The consensus streams: notes are read 500 at a time and written 1,000 at a time, so a corpus of any size takes the memory of one batch.
