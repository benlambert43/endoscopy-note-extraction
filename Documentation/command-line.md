# Running the program

The command line of `app.py`: its options, the input it accepts, what a run does and prints, how it stops and resumes, and its exit codes. It behaves the same on a workstation and inside an Argon job; what Argon adds around it (the job script, the chain of jobs) is in [argon/running-jobs.md](argon/running-jobs.md).

Run every command from the project directory: the database is always `data.db` in the current directory, and `output/` is created there too.

## Commands

```bash
python app.py                                    # help text and a status report; changes nothing
python app.py --csv notes.csv                    # ingest only (no model needed)
python app.py --analyze --csv notes.csv          # ingest, analyse, build the consensus, export
python app.py --analyze                          # resume: analyse what is still pending
python app.py --analyze --location local         # the same run with the small stand-in models
python app.py --clean                            # delete data.db and the exports
python app.py --clean --analyze --csv notes.csv  # start over from scratch
python app.py --work-left                        # what is still pending; changes nothing
```

## Options

| Option | Effect |
| --- | --- |
| *(none)* | Prints the help text and a status report, then exits 0: whether Ollama is reachable (a 3-second probe that starts nothing) and its version, whether each model is pulled, what `data.db` holds and how far each model has got, whether a run holds the database, when it was last backed up, and whether each export exists. |
| `--csv FILE` | Ingests the notes in `FILE` into `data.db`, skipping rows identical to a stored note or to an earlier row of the file. Reports rows read, notes added and duplicates skipped. A missing file is an error before anything else happens. |
| `--analyze` | Runs each model on every note that has no result from it yet, rebuilds the consensus for every note, then writes `output/results.csv` and `output/results-review.csv`. |
| `--location {server,local}` | Which model set to run: `server` (the default) is the three study models, `local` the three stand-ins. Each model's answers go to columns under its own label, so a local test never mixes with study results. |
| `--clean` | Before anything else, and without a prompt, deletes what earlier runs generated: `data.db` with its `-journal`, `-wal` and `-shm` files, `data.db.backup`, both exports, any `.partial` leftovers, and `output/` if that leaves it empty. Discards every stored result. Refused (exit 3) while another run holds the database. |
| `--stop-after DURATION` | Stops starting new notes once this much time has passed since the run began. Accepts `23.5`, `23h30m`, `90m`, `5400s`, `1d`; a bare number is hours. Default: the `NLP_STOP_AFTER` variable, else no limit. Set it below a batch job's walltime. |
| `--work-left` | Read-only: prints each model's pending notes and whether each export is written. Exits 0 when `--analyze` has work and 4 when it has none. Combine with `--location` to ask about the other model set. |

The steps run in this order whatever order the options are given in: `--clean`, then `--csv`, then `--analyze`. No command prints notes or results; use the exports or query the database ([below](#inspecting-the-data)).

## The input CSV

A UTF-8 file with a header row that contains these six columns. Extra columns are ignored.

| Column | Other spellings accepted |
| --- | --- |
| `MRN` | `PatientMRN`, `MedicalRecordNumber` |
| `Encounter` | `EncounterID`, `EncounterCSN`, `EncounterCsnID`, `EncID` |
| `NoteCsnID` | `NoteCSN`, `CsnID`, `CSN` |
| `NoteDate` | `DateOfService`, `ServiceDate`, `Date` |
| `NoteType` | `Type` |
| `Note` | `NoteText`, `Text` |

How the file is read:

- **Header names** are matched without regard to case, spaces, underscores or dashes, so `note_csn_id` and `Note CSN ID` are both `NoteCsnID`. A column's own name is tried first, then its other spellings in the order shown; one header column serves at most one required column, and the first of two columns with the same spelling wins. The log says which header name was read as which column.
- **A UTF-8 byte-order mark** (Excel's "CSV UTF-8" export) is skipped and reported.
- **Bytes that are not valid UTF-8** are replaced with U+FFFD and **NUL bytes** are dropped; each is counted and reported. A quote that spans a replaced character cannot match its note, so that note's answers may be rejected; if the count is large, re-export the file as UTF-8.
- **A row with fewer cells than the header** is stored with the missing cells empty, and reported.
- **A note may be any length**, and may span lines if the field is quoted. CRLF line endings are fine.
- **An empty note** is stored and analysed; it comes out as no procedure documented.
- **Duplicates** are rows whose six values all equal a stored note's or an earlier row's. A change to any field, a trailing space included, makes a new note with a new id.

The program stops only when a column is really absent, naming the columns it could not find and the header it did find:

```
Error: CSV is missing the column(s) NoteDate. Required: MRN, Encounter, NoteCsnID, NoteDate, NoteType, Note (any case; spaces, underscores and dashes are ignored; EncounterID, note_csn_id and the like are accepted). Header found: MRN, EncounterID, NoteCsnID, NoteType, Note
```

The file is read row by row in two passes: one to count the rows for the progress display, one to store them in batches of 1,000. A corpus of any size takes the memory of one batch, and an interrupted ingest keeps the batches it stored (the next run skips them as duplicates).

## What `--analyze` does

1. **Takes the run lock** `data.db.lock`, so no other run can use the database.
2. **Checks and backs up the database** if one exists: `PRAGMA quick_check`, then a copy to `data.db.backup`.
3. **Opens the database**, creating the tables on a first run and adding a block of columns for any model that has not run on it before.
4. **Ingests** the CSV if `--csv` was given, then reports the note types read and how many new notes exceed the context window.
5. **Analyses, one model at a time**, so Ollama holds a single model in memory. Before each model the program checks that Ollama is reachable (otherwise the run stops) and that the model is pulled (otherwise that model is skipped and its notes stay pending), then loads the model and reports where the server placed it. For each pending note it calls the model, checks the answer against the note, retries a rejected answer, and stores the result ([reference/extraction.md](reference/extraction.md)).
6. **Builds the consensus** for every note from the stored answers of this run's models ([reference/consensus.md](reference/consensus.md)).
7. **Writes the two exports**, but only when the run is complete and neither file exists ([reference/data-model.md](reference/data-model.md#files-in-output)).

A model's pass stops early after three consecutive notes whose model call itself failed, since that means the server rather than the notes is the problem. The program then probes the server to say whether it died, lost the model, or is up but failing, and leaves the remaining notes pending.

## Stopping, resuming and long runs

The study's 100,000 notes are 300,000 model calls, weeks of model time, so a run can be stopped and restarted at any point.

**Resuming.** Run `python app.py --analyze` again. A note is pending for a model while that model has no result for it. The consensus is rebuilt for every note on every `--analyze`, so it never goes stale.

Resuming does not redo a note recorded as failed, including one whose model call failed because the server died, and changing the prompt does not reprocess notes a model has already answered. To have a model analyse notes again, clear its result for them ([troubleshooting.md](troubleshooting.md#a-model-failed-on-many-notes-and-i-want-them-analysed-again)).

**Stopping.** Each of these ends a run without losing stored work:

| How it stops | What happens | Exit code |
| --- | --- | --- |
| `--stop-after` limit reached | The note in progress is finished and stored, the consensus is rebuilt, the export is skipped. | 2 |
| Ctrl-C | The note in progress is dropped (it is analysed again on resume); every stored result is kept; the run lock is released. | 130 |
| TERM, HUP, USR1 or USR2 (what a batch system sends: eviction, `qdel`, a dropped session, warnings before a suspend or kill) | The same as Ctrl-C. A second signal during the clean-up is ignored. | 128 + the signal number (143 for TERM) |
| KILL, power loss | Cannot be caught. At most the note in progress is lost: every note is committed in its own transaction, and SQLite rolls back a half-written one on the next open. The lock file stays behind and the next run takes it over. | none |

**One run per database.** Two runs on one database would send the same notes twice and, on a network filesystem where SQLite's own locking cannot be relied on across machines, risk corrupting the file. So every run that writes takes `data.db.lock` first. The file names its owner (host, pid, SGE job id, start time, a random token) and is refreshed every 30 seconds.

- A second run waits, announcing whom it is waiting for, and is refused with exit 3 if the lock is still being refreshed after 3.5 minutes.
- A lock not refreshed for 3 minutes, or whose owner is a dead process on the same host, is stale and is taken over (`Taking over the run lock ...`). A job chained right after a killed one therefore goes ahead.
- A run checks before every note that the lock is still its own. A run suspended long enough to lose it stops before its next note and writes nothing more, not even the consensus: the run that took over builds it.
- If you are certain no run is active and a lock still blocks you, delete `data.db.lock`.

**Integrity check and backup.** Before a run changes an existing database it runs `PRAGMA quick_check` and, when that passes, copies the database to `data.db.backup`. The copy is written under a temporary name and renamed into place, so the backup is always a whole, checked database. A damaged database is refused (exit 1) with the commands that set it aside and restore the backup, which costs at most the work since the previous run started.

**Exports.** They are written under `.partial` names, flushed to disk, and renamed into place only when both are whole, so a run killed mid-export leaves no truncated file. They are written only by a complete run, and never over an existing file.

## What a run prints

Two layers. Neither shows note text or the model's prose: only identifiers, counts, timings, token counts, the structured fields, and rejection reasons with the rejected value removed.

### The log

Timestamped lines, the same whether stdout is a terminal, a pipe or a job log, so `tail -f` always shows where the run is.

| Line begins | What it carries |
| --- | --- |
| `lock` | The run holds `data.db.lock`. |
| `Checked data.db ...` | The integrity check passed and the backup was written, with the time each took. |
| `database`, `Ollama`, `models`, `steps`, `feedback` | The run header: the database path and note count; the Ollama version and address; each model with its parameter count, quantization and size on disk, or `(not pulled)`; the steps to come; what feedback to expect. |
| `limit` | With `--stop-after`: when the run will stop starting notes. |
| `== Step n of m: ... ==` | The start of a phase. |
| `ingest`, `Read N row(s) ...`, `types` | Ingest progress every 1,000 rows (in a terminal the panel shows it instead), the summary, and the note types read. A warning says how many new notes exceed the context window and will be shortened. |
| `work` | The model calls to come: per model, the pending notes, how many must be shortened first, and the model's time per note so far once it has at least five stored results. |
| `== Analyse · model i of n: <label> ==` | The start of a model's pass, followed by `model` (its details, window and `think` setting) and `notes` (stored, already analysed, to process). |
| `load` | The model is being loaded; then how long that took and where the server put it: `100% GPU`, `100% CPU`, or a split such as `40%/60% CPU/GPU`, with the loaded size. **This is the first line to read when a model runs slowly.** A warning follows if the server loaded a different context window than asked. |
| `ok` | One per note the model answered: the time taken, the attempt that was accepted, the prompt and answer token counts with the generation speed, the structured fields, and the review reason when the model's own flag is set. |
| `FAILED` | One per note the model failed: after how many attempts, or `without a model call`, and the reason. |
| `retry` | One per rejected attempt: the reason and that attempt's token counts. |
| `progress`, `fields` | Every 10 notes: done, ok, failed, flagged, rejected attempts, seconds per note overall and over the last 10, elapsed, the time left for this model and for the run; then the tally of the fields extracted so far and the most common rejection reasons. |
| `...` | Only when stdout is not a terminal: a heartbeat every 60 seconds during a model call, saying whether the model is still reading the prompt or already answering, how many tokens it has produced at what speed, and how long the attempt and the note have taken. |
| `Finished` | The end of a model's pass, followed by the field tally, `Failed note id(s)`, `Review reasons` and `Rejection reasons`. |
| `Nothing to do`, `SKIPPED`, `STOPPED` | A model with no pending notes; a model that is not pulled; a pass that stopped early, with the reason and how many notes stay pending. |
| `Consensus of N model(s) ...` | The consensus summary: the outcomes, the fields the models disputed, each model's agreement with the consensus, the review reasons. |
| `Wrote ...` | The export lines: rows, columns and size of each file, and the size of the review queue. |
| *(two tables)* | Every model's stored results over all runs so far (analysed, ok, failed, flagged, rejected attempts, seconds per note, model time) and its field tallies. |
| `elapsed`, `outcome`, `export`, `next` | The closing lines: `complete`, `paused` (the time limit), `stopped early` or `incomplete` (a model was skipped), and what to do next. |

### The live panel

In a terminal, a panel at the bottom of the screen is redrawn ten times a second while the log lines scroll above it. It shows the note and attempt in progress; what the model is doing (waiting for the first token, thinking, or answering, with the token count and the speed over the last five seconds); a progress bar; the running totals and rates; the time left for the model and for the run; where the model is placed; and the field tally. Its spinner turns faster the more tokens a second arrive.

`NLP_PLAIN=1` turns the panel off and gives the heartbeat lines instead; `NLP_HEARTBEAT_SECONDS` sets their interval ([reference/environment-variables.md](reference/environment-variables.md)).

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | Complete. Also: the help and status report, an ingest alone, `--clean` alone, and `--work-left` when there is work. A run in which every note failed on content still exits 0. |
| 1 | Bad input (a missing CSV file, a missing column) or a damaged database. |
| 2 | Incomplete: the `--stop-after` limit was reached, a model was skipped because it is not pulled, or the run stopped early (Ollama unreachable, three model calls in a row failed, the run lock was lost). `--analyze` resumes. |
| 3 | Another run holds the database. |
| 4 | `--work-left` only: nothing is left for `--analyze` to do. |
| 130 | Interrupted with Ctrl-C. |
| 128 + n | Stopped by signal n: 143 for TERM, 129 for HUP. |

## Inspecting the data

Use the exports ([results-guide.md](results-guide.md)), or query `data.db` directly; reading it while a run is in progress is safe. The result columns carry the model label, so SQL must double-quote them. How far a model has got:

```bash
sqlite3 data.db 'select count(*) notes, (select count(*) from results where "LLM_Failed (mistral-small3.2:24b-instruct-2506-q4_K_M@8192)" is not null) done, (select count(*) from results where "LLM_Failed (mistral-small3.2:24b-instruct-2506-q4_K_M@8192)"=1) failed from notes;'
```

Which notes a model failed on, and why:

```bash
sqlite3 data.db 'select id, "LLM_Error (mistral-small3.2:24b-instruct-2506-q4_K_M@8192)" from results where "LLM_Failed (mistral-small3.2:24b-instruct-2506-q4_K_M@8192)" = 1;'
```

The tables and columns are described in [reference/data-model.md](reference/data-model.md).
