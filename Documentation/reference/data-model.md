# Data model: the database and the files

What `data.db` holds, the files that appear beside it, and how the two exports are laid out. The code is `database.py` (storage) and `export.py` (the exports). What the exported columns mean to a reader is in [results-guide.md](../results-guide.md).

Everything described here contains protected health information.

## `data.db`

A SQLite file in the directory the program is run from. Two tables.

### The `notes` table

One row per ingested note.

| Column | Type | Holds |
| --- | --- | --- |
| `id` | INTEGER, autoincrement | The note's number. The run log and the exports refer to a note by it. It is assigned at ingest, so it changes if the database is rebuilt; `note_csn_id` is the stable identifier. |
| `mrn`, `encounter`, `note_csn_id`, `note_date`, `note_type` | TEXT | As in the input CSV. |
| `note` | TEXT | The note text. |

The index `notes_identity` on (`mrn`, `encounter`, `note_csn_id`) serves the ingest's duplicate check; without it each check scans the whole table and a large corpus takes hours to load.

### The `results` table

One row per note id, holding **one block of columns per model** and one **consensus block**. `results` carries no identifiers of its own, so selecting notes by CSN needs a join with `notes`; `results.csv` is that join.

**Column names.** Every column is named `<field> (<label>)`. For a model the label is its name and the context window it was called with (`llm_analysis.ModelSpec.label`), so two models, or one model at two window sizes, never share a column:

```
ScopeType (mistral-small3.2:24b-instruct-2506-q4_K_M@8192)
LLM_Failed (gpt-oss:20b@8192)
Outcome (consensus)
```

The names contain `:`, `@`, spaces and parentheses, so SQL must double-quote them.

**A model's block** has 20 columns:

| Group | Column | Type | Holds |
| --- | --- | --- | --- |
| The ten fields | `ScopeType` | TEXT | [extraction.md](extraction.md#the-ten-fields). All ten are null when the model failed. |
| | `Colonoscopy`, `Endoscopy`, `DuodenalBiopsiesTaken`, `FellowPresent` | INTEGER | 0 or 1 |
| | `NumberOfDuodenalBiopsies` | INTEGER | A count, or null for "taken, not stated" |
| | `ColonoscopyInformation`, `EndoscopyInformation`, `DuodenalBiopsiesInformation`, `FellowInformation` | TEXT | The evidence quotes |
| Review | `ManualReviewRequired` | TEXT | `"true"` or `"false"`: the model's own flag |
| | `ManualReviewReason` | TEXT | Every trigger, separated by `; `, when true |
| Input | `InputReduced` | TEXT | `"true"` when the model was sent a shortened note, `"false"` when it was sent whole; null for answers carried over from version 2.0 |
| | `InputReduction` | TEXT | The shortening steps and the lengths, when true. No note text. |
| Debugging | `LLM_Failed` | INTEGER | 1 when no attempt gave an answer the note supports, the call failed, or the note could not be sent; 0 when an answer was accepted. **Null means the model has not analysed the note**: this is what "pending" means. |
| | `LLM_Attempts` | INTEGER | Model calls made for the note. 0 for a note that was not sent. |
| | `LLM_Seconds` | REAL | Wall-clock seconds, all attempts included |
| | `LLM_Error` | TEXT | Why the note failed: the last attempt's rejection, or the error |
| | `LLM_Rejections` | TEXT | Why each rejected attempt was rejected, one per line, for accepted and failed notes alike |
| | `RawResponse` | TEXT | The model's text verbatim: the accepted response, or the last rejected one when the note failed |

**The consensus block**, labelled `consensus`, has 18 columns: the same ten fields, `ManualReviewRequired` and `ManualReviewReason` for the consensus, and `Summary`, `Outcome`, `Answered` (INTEGER), `Models`, `Disputed` and `Agreement` ([consensus.md](consensus.md#the-columns-that-describe-the-consensus)).

**How the table grows.** The table starts with the note id only. When a run opens the database:

- a model that has not run on it before gets a whole new block, and so does the consensus;
- a column that a block lacks is added, empty for existing rows;
- review columns that are empty beside a stored result are computed;
- columns without a label (bare field names such as `ScopeType`) become the block of the first study model. The table is rebuilt by copying, because SQLite's `RENAME COLUMN` needs 3.25, which the Argon Python may not have.

Nothing else is changed automatically: renaming or retyping a column, changing `notes`, removing or reordering a block. The move from 2.0 to 2.1 needs such changes and has its own step, `migrate_db.py` ([argon/migration-2.0-to-2.1.md](../argon/migration-2.0-to-2.1.md)).

**How it is written.**

- Each note's result for a model is committed in its own transaction.
- The journal mode is the rollback journal, never WAL: WAL needs shared memory that a network filesystem such as Argon's NFS scratch does not provide. The mode sticks to a file once set (by a `sqlite3` shell, say), so every run sets it back.
- A write waits up to 300 seconds for a reader to let go, so a `sqlite3` shell counting progress during a run does not stop it.

### Files beside `data.db`

| File | Content |
| --- | --- |
| `data.db.lock` | Present while a run uses the database: the owner's host, pid, SGE job id, start time and a random token, refreshed every 30 s ([command-line.md](../command-line.md#stopping-resuming-and-long-runs)). |
| `data.db.backup` | A copy of `data.db` taken after a passing integrity check at the start of the latest run. PHI. `--clean` deletes it. |
| `data.db.backup.partial` | The backup while it is being written; a leftover is from an interrupted copy and is replaced. |
| `data.db-journal` | SQLite's rollback journal: present during a write, and after a kill until the next open rolls it back. Never delete it by hand. |

## Files in `output/`

| File | Content | Size at 100,000 notes |
| --- | --- | --- |
| `results.csv` | One row per note with everything: the identifiers, the consensus block, every model's block, the audit text and the note. | about 670 MB (about 6.7 KB per row, 71% of it the note text) |
| `results-review.csv` | The same rows with only the identifiers, the consensus block and the note length: columns A to X exactly as in `results.csv`, then the length. | about 30 MB, about 4% of the other |

`results.csv` is beyond Google Sheets' 100 MB import limit at the full corpus and slow in Excel; `results-review.csv` is the one to open in a spreadsheet. `data.db` is about 0.8 GB at that size, and its backup as much again.

**Write-once, together.** The pair is written only when neither file exists. If either exists, neither is written and a message names the file in the way; move both aside and run `--analyze` again to regenerate them from the database. They are written only by a complete run, so a partial file never blocks the complete one. While being written they are named `results.csv.partial` and `results-review.csv.partial`; a leftover `.partial` is overwritten by the next export.

### Layout of `results.csv`

The database keeps machine names, 0/1 flags and `"true"`/`"false"` review flags. The export presents the same data for a researcher in a spreadsheet. Nothing is changed: a cell is empty exactly where the database holds NULL.

| Columns (three study models) | Block | Titles |
| --- | --- | --- |
| A to F | Identifiers | `Note id`, `MRN`, `Encounter`, `NoteCsnID`, `NoteDate`, `NoteType` |
| G to X | Consensus, each titled `<what> (consensus)` | `Needs human review` (column G: the review queue), `Review reasons`, `Outcome`, `Models answered`, `Summary`, the ten fields in reading order, `Models consulted`, `Disputed fields`, `How the models voted` |
| Y to AP, AQ to BH, BI to BZ | One block of 18 columns per model, in the order the blocks sit in the table, each titled `<what> (<label>)` | `Failed`, the ten fields, `Needs review`, `Review reasons`, `Input shortened`, `How the input was shortened`, `Attempts`, `Seconds`, `Failure reason` |
| CA to CF | Audit text of every model | `Rejected attempts`, `Raw model response` |
| CG, CH | The note | `Note length (characters)`, `Note` |

That is 86 columns with three models. The bulky, multi-line audit text sits after all the model blocks so that it does not come between the columns a reader compares. A run with a different number of models shifts every letter after X.

The ten fields appear in reading order (what was done, with what, what was taken, who took part), not the storage order:

| Export title | Database column |
| --- | --- |
| `Upper endoscopy performed`, `Scope type`, `Upper endoscopy evidence quote` | `Endoscopy`, `ScopeType`, `EndoscopyInformation` |
| `Duodenal biopsies taken`, `Number of duodenal biopsies`, `Duodenal biopsies evidence quote` | `DuodenalBiopsiesTaken`, `NumberOfDuodenalBiopsies`, `DuodenalBiopsiesInformation` |
| `Colonoscopy performed`, `Colonoscopy evidence quote` | `Colonoscopy`, `ColonoscopyInformation` |
| `Fellow present`, `Fellow evidence quote` | `FellowPresent`, `FellowInformation` |
| `Needs human review` (consensus), `Needs review` (model), `Review reasons` | `ManualReviewRequired`, `ManualReviewReason` |
| `Summary`, `Outcome`, `Models answered`, `Models consulted`, `Disputed fields`, `How the models voted` | `Summary`, `Outcome`, `Answered`, `Models`, `Disputed`, `Agreement` |
| `Input shortened`, `How the input was shortened` | `InputReduced`, `InputReduction` |
| `Failed`, `Attempts`, `Seconds`, `Failure reason`, `Rejected attempts`, `Raw model response` | `LLM_Failed`, `LLM_Attempts`, `LLM_Seconds`, `LLM_Error`, `LLM_Rejections`, `RawResponse` |

How values are written:

- **Every yes/no value is `TRUE` or `FALSE`**, which Google Sheets and Excel read as a boolean. This covers the 0/1 flags, `Failed`, the review flags and `Input shortened`.
- **Empty means NULL**: no consensus, a failed model, a count the note does not state.
- **Text that a spreadsheet would read as a formula gets one leading space**: a cell that starts with `=`, `+`, `-`, `@`, a tab or a carriage return (a quote such as "- 4 biopsies were taken"). The database holds the text as it was. This is the only presentation change.

The layout is defined by three tables at the top of `export.py`. When the module is imported it checks that every stored column has exactly one title, so a column added to the database cannot silently go missing from the export or appear twice. A result column the table lacks is skipped, so a database without it still exports.

The export reports the rows, columns and size of each file, which column holds the review flag, how many rows it marks, and how many rows have no consensus built at all.
