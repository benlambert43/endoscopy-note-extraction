# Code map

What each source file is for, what it exposes, and the implementation decisions that are not obvious from reading it. **The source files carry no comments or docstrings; this page and the reference pages are where their explanations live.** The rules for changing the code are in [guidelines.md](guidelines.md).

## Files at a glance

| File | Role | Behaviour described in |
| --- | --- | --- |
| `app.py` | Entry point | this page |
| `cli.py` | Arguments, the order of the steps, the run lock, signals, exit codes, the run header and closing summary | [command-line.md](../command-line.md) |
| `database.py` | The schema, ingest, per-model storage, statistics, integrity check and backup | [reference/data-model.md](../reference/data-model.md) |
| `data_worker.py` | The analysis loop: one model at a time, one note at a time, retries | [reference/extraction.md](../reference/extraction.md) |
| `llm_analysis.py` | The models, the prompt, the model call, parsing, and the checks of an answer against the note | [reference/extraction.md](../reference/extraction.md), [reference/models.md](../reference/models.md) |
| `note_shortening.py` | Shortens a note too long for the context window | [reference/extraction.md](../reference/extraction.md#shortening-a-long-note) |
| `review.py` | One model's review flag | [reference/extraction.md](../reference/extraction.md#the-models-own-review-flag) |
| `consensus.py` | Consolidates the models' answers and sets the consensus review flag | [reference/consensus.md](../reference/consensus.md) |
| `export.py` | Writes the two CSV exports | [reference/data-model.md](../reference/data-model.md#files-in-output) |
| `reporter.py` | Everything the program shows while it runs | [command-line.md](../command-line.md#what-a-run-prints) |
| `run_lock.py` | One run at a time per database | [command-line.md](../command-line.md#stopping-resuming-and-long-runs) |
| `migrate_db.py` | The database step of the 2.0 to 2.1 migration | [argon/migration-2.0-to-2.1.md](../argon/migration-2.0-to-2.1.md#migrate_dbpy-reference) |
| `migrate.sh` | The 2.0 to 2.1 migration of an Argon install | [argon/migration-2.0-to-2.1.md](../argon/migration-2.0-to-2.1.md#migratesh-reference) |
| `setup.sh` | Builds and repairs the Argon install; generates the job, env and preflight scripts | [argon/setup-and-preflight.md](../argon/setup-and-preflight.md) |
| `tests/test_robustness.py` | The unit tests | [guidelines.md](guidelines.md#tests) |
| `requirements.txt`, `.python-version` | The pinned dependencies and Python version | [guidelines.md](guidelines.md#dependencies) |

How they depend on each other: `llm_analysis`, `database` and `run_lock` import nothing from the project when they load. `review`, `note_shortening` and `reporter` build on `llm_analysis`; `data_worker`, `consensus` and `export` build on those and on `database`; `cli` ties everything together, and `app.py` calls `cli.main`.

## `app.py`

Calls `cli.main()`, after switching stdout to line buffering. Without that, Python buffers stdout in blocks when it is a file, and a job log would not show each line as it happens.

## `cli.py`

`main()` parses the arguments, handles `--work-left` and the no-option status report without taking the lock, then takes the run lock and calls `run()`, which returns the exit code.

- **The help text is program output.** `DESCRIPTION` and `EPILOG` are what `python app.py` prints; they interpolate the model names, paths and constants from the code so that they cannot drift from it.
- **Stop signals** (TERM, HUP, USR1, USR2) raise `Stopped`, a subclass of `KeyboardInterrupt`, so one `except` handles a signal and Ctrl-C alike. The handler first sets all four signals to be ignored: one stop is enough, and a repeat must not cut the clean-up short.
- **Why the analysis stopped** is passed around as text. `TIME_LIMIT_REASON` and `LOCK_LOST_REASON` are the beginnings the closing summary recognises to word the next step, so change the constants, not the strings at the call sites.
- **A run that lost its lock** returns before the consensus and the export: another run owns the database now, and both are that run's to build.
- **The work plan** counts a note over the window as a call to be made, since it is shortened and sent. A model's own time per note from stored results is used for the run estimate only once it has 5 results (`STORED_RATE_MIN_NOTES`).
- **Result columns without a label** belong to the first study model whatever model a run uses, which is why `LEGACY_LABEL` is `MODELS[0].label` and not the current run's first model.
- **Text from the other modules is escaped** before it is logged: the log lines are `rich` markup, and the modules report plain text.
- **`--work-left` opens the database read-only** and never creates it. A model with no block in the table yet has every note pending.

## `database.py`

- **`RESULT_FIELDS`, `REVIEW_FIELDS`, `INPUT_FIELDS`, `DEBUG_FIELDS`** are the single definition of a model's block; `CONSENSUS_FIELDS` completes the consensus block. The table schema, the insert, the statistics and the export are all built from these tuples. `RESULT_FIELDS` is in the prompt's order; the export has its own reading order.
- **`column_name`, `column_label`, `quoted`** build and parse the `<field> (<label>)` column names and quote them for SQL.
- **The csv field limit** is raised as far as the platform allows when the module is imported: it starts at `sys.maxsize` and divides by ten until the csv module accepts it. The default limit is 128 KiB, and a note can be longer.
- **`match_csv_columns`** maps a header to the required columns: the name itself in any spelling first, then its aliases in order.
- **`ingest_csv`** reads the file twice, never whole. Lines are decoded as UTF-8 with replacement as they are needed, counting replaced bytes and dropping NUL bytes. To recognise a row the file repeats, it keeps a SHA-256 digest of every row stored from the file rather than the rows themselves, so memory stays flat. Rows go in transactions of `INGEST_BATCH` (1,000); progress is reported every `INGEST_PROGRESS_EVERY` (100) rows.
- **`create_db`** creates the tables and index, sets the journal mode, labels unlabelled columns (`_label_legacy_columns`, by rebuilding the table), adds missing columns and blocks (`_add_missing_result_columns`), and fills review columns that stored results lack (`_backfill_manual_review`). That last function imports `review` inside its body rather than at the top of the module; `review` itself depends only on `llm_analysis`.
- **`check_and_back_up`** runs the integrity check and writes the backup through SQLite's backup API to a `.partial` name, removing leftovers of an interrupted copy first, then renames it into place.
- **`pending_notes`** returns ids and lengths only. The text of each note is fetched when its turn comes (`note_text`), so the list for a large corpus costs a few bytes per note.
- **`insert_result`** writes one model's block for one note in its own transaction. `_write_block` commits nothing itself; the caller holds the transaction.
- **`model_answers`** yields every note's answers for the consensus, reading `ANSWERS_PAGE` (500) notes at a time and fetching each page whole before yielding any of it. No cursor is open while the caller works, which is what lets `consolidate` write to the same table between notes.
- **`model_statistics`** and **`database_status`** add up a model's stored results for the closing tables and the status report. `database_status` opens the file read-only and never creates it.

## `data_worker.py`

- **`data_worker`** loops over the models. Before each: the stop check, whether Ollama is reachable, whether the model is served. It returns a `WorkerOutcome` (notes processed, models skipped, why it stopped), from which the CLI derives the exit code and whether to export.
- **`_run_model`** loads the model first, so the first note does not pay for the load silently; a failed load is only a warning, because the first call will load it. Then, per note: the stop check, the analysis, the review, the insert, and the reporting.
- **`analyze_note`** decides whether to shorten, runs the attempts, and sorts failures into rejections (retried), failed calls and unexpected errors (both recorded at once, with the failed-call beginning so that the stop rule and the review reasons treat the note as one the model never answered). `KeyboardInterrupt` is re-raised, never swallowed.
- **An `Analysis`** carries two forms of every error: the full message, which names the rejected value and goes only to the database, and a `brief` form without the value, which is safe to log and to tally.
- Constants: `MAX_ATTEMPTS` 5, `SUMMARY_EVERY` 10, `CALL_FAILURES_BEFORE_STOP` 3.

## `llm_analysis.py`

- **`LOCAL_MODEL`, `MODELS`, `LOCAL_MODELS`, `LOCATIONS`** define the model sets. Their layout is read by shell scripts: see [reference/models.md](../reference/models.md#how-the-list-is-defined-and-how-to-change-it).
- **`EXPECTED_FIELDS`, `BOOL_FIELDS`, `RESPONSE_SCHEMA`** describe an answer. The schema sent to Ollama mirrors `EXPECTED_FIELDS`, minus `id`, which the program adds.
- **`SYSTEM_PROMPT`, `USER_PROMPT`, `RETRY_PROMPT`** are the prompt. The system prompt encodes the study's definitions and is the authority for them.
- **`llm_analysis()`** makes one streamed call and returns the validated fields and the raw text. `observer`, when given, receives every chunk, which is how the reporter follows the model. `source`, when given, is the stored note that the text sent was shortened from; the answer is checked against it too.
- **`_parse_and_check`** is the pipeline from text to fields; **`verify_against_note`** holds the checks against the note; the `..._RE` constants above it are the term lists.
- **Three exception classes.** `LLMAnalysisError`: the call failed. `RetryableLLMError`: the answer was rejected and another attempt may fix it; it carries `brief` (the message without the rejected value) and `raw` (the model's text, for audit). `PromptCutError`: the server counted the prompt as too long; not retried.
- **Keep `except Exception` in `llm_analysis()`, never `except BaseException`.** The preflight's timeout is a `BaseException` subclass precisely so that this wrapper cannot swallow it.
- **An error in the stream that mentions a repeat limit** is Ollama stopping a model that keeps repeating itself. It is turned into a retryable rejection, since that loop is what the retries exist for.
- **`failure_kind`, `TOO_LONG_PREFIX`, `CALL_FAILED_PREFIX`** classify a stored failure by the beginning of its reason. The beginnings are a contract: `review.py`, `consensus.py`, `reporter.py` and `migrate_db.py` all read them, and results already stored carry them.
- **`LOOP_REJECTION_RE`** recognises the two repetition-loop messages so that the review flag does not count them. Its wording must match the messages raised in `_parse_and_check` and `llm_analysis`, including in databases written earlier.
- **`squash`** lower-cases text and drops everything but letters and digits; it is how a quote and a note are compared. **`scope_as_stated`** maps a match in the squashed note back to the original text through `_squash_offsets`, which falls back to character-by-character work if lower-casing ever changes the text's length.
- **`ollama_status`** probes the server without loading a model, bounded by a 3-second timeout, and reads its version when the server offers one. **`load_model`** loads a model with a chat call that has no messages, which Ollama answers once the model is in memory, then asks the server where it put it. A server too old to say leaves the version or the placement unknown; neither is an error.
- **The Ollama client is created per call** and reads `OLLAMA_HOST` at that moment. Do not create a client with a hard-coded host or port: on Argon the port is random per job.

## `note_shortening.py`

`shorten_note(note, context_length)` returns a `Shortened` (the text, the steps that changed it, the original length) or `None`. The three steps are `remove_boilerplate`, `keep_relevant_sections` and `keep_keyword_passages`; `_tidy` restores line breaks, `_sections` splits on headers, and `_join` inserts the `[...]` gap lines. The regular expressions at the top are the term and header lists. A header is at most six words (`_MAX_HEADER_WORDS`) and 49 characters.

## `review.py`

One function, `manual_review`, returning `(required, reason)`. Its reasons point at other columns by their export titles (`see Failure reason`, `see Rejected attempts`), because the export is where they are read. `data_worker` passes it the text the model was sent, so a shortened note counts as fitting the window. Two branches word results that only a database older than 2.0 can hold (an accepted retry with no recorded rejections, and a note sent although it exceeds the window); current runs never reach them.

## `consensus.py`

- **`consensus(answers, ...)`** builds one note's block from `ModelAnswer` tuples. **`consolidate(conn, models, ...)`** runs it over the database, stores the rows in batches of `CONSENSUS_BATCH` (1,000), reports progress every `CONSENSUS_PROGRESS_EVERY` (100) notes, and returns a `ConsensusSummary`.
- **`VOTED_FIELDS`** is the list of fields voted on, in the order `Agreement` lists them. **`EVIDENCE_FOR_FLAG`** (from `llm_analysis`) pairs each flag with its quote field. A new field must be added to one or the other.
- **`_vote`, `_clusters`, `_scope_clusters`, `_same_scope`** implement the vote and the grouping of scope names.
- **`procedure_marks`, `attestation_conflicts`** are the two checks that read the note; `PROCEDURE_NOTE_TYPE_RE`, `EGD_LANGUAGE_RE`, `TEACHING_ATTESTATION_RE` and `NO_TRAINEE_LINE_RE` are their term lists.
- **`REASON_KEYS`** maps each review reason to the category it is tallied under in the run summary: the first marker found in the reason wins, so the order of the list matters, and a new reason needs an entry.
- The function ends with an assertion that the block has exactly the columns `database.CONSENSUS_COLUMNS` declares.
- Two review reasons exist only for results stored before 2.0: an agreed 1 with no quote behind it, and a count that is one of two counts in a sentence rather than their sum. Current runs never produce either.

## `export.py`

`export_results` writes both files from one pass. `CONSENSUS_LAYOUT`, `MODEL_LAYOUT` and `AUDIT_LAYOUT` define the order and titles; two assertions at import time tie them to the database's column lists. `export_columns` assembles the columns for a given database, `review_columns` picks the subset for the small file, and `cell` formats a value. Both files are flushed and synced before they are renamed, the small file first.

## `reporter.py`

One `Reporter` receives every event. `Reporter.create()` picks live mode for a terminal and plain mode otherwise, or when `NLP_PLAIN=1`.

- **`CallProgress`** follows one note: it is fed every streamed chunk, counts tokens, tracks the phase (sending, thinking, answering, checking, storing), and accumulates Ollama's own counts over the note's attempts. **`ModelRun`** holds the running totals of one model's pass. **`ModelPlan`** is one model's share of the run, for the run-level time estimate.
- **In a log, lines are never wrapped**, so a job log stays greppable, and the console is given a width of at least 120 so that tables are not folded at 80 columns. Tables are printed as blocks without timestamps.
- **The live panel** redraws `LIVE_REFRESH_PER_SECOND` (10) times a second. A failure while drawing it is shown in the panel instead of being raised, so a display slip can never kill the refresh thread.
- **The spinner** is driven by the token stream. `TokenSpinner` keeps its own clock, because `rich`'s spinner derives its frame from the wall clock at one fixed speed and would jump about if the speed changed. At 20 tokens per second it turns at its normal pace; the pace scales with the square root of the rate, between a quarter and three times normal, and it crawls at the minimum while nothing arrives. The rate is measured over the last 5 seconds: short enough that a stall shows quickly, long enough that a large model on a CPU, under one token a second, still registers. Only the reader prunes that window, so the stream's appends never race it.
- **The heartbeat thread** (plain mode) writes a line when a model call has been running for `HEARTBEAT_SECONDS` since the last line.
- **Notices on a note's line**: a call whose load time reaches one second reloaded the model, and the line says so; an answer cut at the output token cap is marked.
- **The time left for the run** adds, to this model's time left, each later model's pending notes at that model's own stored rate, or at this model's rate when it has none, in which case the figure is marked "at this speed".
- **Tallies.** `REVIEW_REASON_KEYS` and `rejection_key` reduce a review reason or a rejection to a category for the summaries: the first matching beginning, or the first sentence with its numbers replaced by `N`. A trailing "see ..." pointer is not counted as a reason.

## `run_lock.py`

`RunLock(db_path)` with `acquire()`, `check()` and `release()`; `status()` gives the line for the status report.

- The lock file is created with `O_EXCL`, so two runs cannot both create it.
- A background thread refreshes its modification time every `BEAT_SECONDS` (30). An error there is ignored: either the lock is lost, which `check()` reports, or it is a transient NFS error, which the next beat retries.
- A lock is stale after `STALE_SECONDS` (180) without a refresh, or when its owner is a dead process on this host. A pid that exists under another user, or cannot be read, is assumed alive. An unreadable or half-written lock file is judged by its age alone.
- Breaking a stale lock renames it aside first. If the file that was moved is not the one that was judged stale (its token differs), another run broke the lock first and created a fresh one: it is put back, unless the path is already taken again.
- `release()` removes the file only if it is still this run's.

## `migrate_db.py`

`Plan` reads the database and works out the changes without making any; `show()` prints them, `apply()` makes them in one transaction, `back_up()` writes and checks the copy. `DESCRIPTION` is the `--help` text. The script recognises data written by 2.0 by its shape (no `InputReduced` column or value); there is no schema-version table.

## `migrate.sh`

Records a plan in arrays, prints it, asks, then applies it. `classify_untracked` decides what an untracked path in the checkout is; `detect_model` reads the model list from the commit about to be deployed; `run_db_step` runs `migrate_db.py` with the venv's Python. The plan is made with a temporary copy of the target commit's tree, and applied with the checkout's own code once the checkout is at that commit.

One detail: if `migrate.sh` or `migrate_db.py` was copied into the checkout by hand, it is an untracked file that git must overwrite, so the script removes the copy first. Removing a running script is safe, because bash keeps reading the file it already opened and git writes a new one.

## `setup.sh`

Functions first, then the main flow in numbered sections. Each resource has `verify_<name>`, `destroy_<name>` and `create_<name>` functions, and `ensure_resource` drives them. `write_preflight_script` and `write_runtime_scripts` hold the generated scripts as here-documents; `usage` holds the `--help` text.

- `detect_repo_models` reads the model names; `model_parts` splits a name into registry host, namespace, name and tag; `manifest_blobs` lists a manifest's blobs with a short Python program, run with the venv's interpreter or `python3`, never `python`, which is Python 2.7 on CentOS 7.
- `atomic_write` is how every generated file is written.
- Directories for the image, the models and the Apptainer caches are created up front, but not the repository or venv directories: the clone and the venv creation own those.
- `ENV_VERSION` must be raised whenever the shape of the generated env or job script changes ([guidelines.md](guidelines.md#platform)).
- `NLP_SETUP_LIB_ONLY=1 source setup.sh` loads the functions and returns before the main flow.

The generated scripts carry no comments either. What each does is described in [argon/setup-and-preflight.md](../argon/setup-and-preflight.md#the-generated-scripts) and [argon/running-jobs.md](../argon/running-jobs.md#what-a-job-does).
