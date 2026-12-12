# Development guidelines

What to hold in mind while changing the code: the platform it must run on, the rules around the models, the semantics the pipeline relies on, the handling of PHI, the checklists for common changes, and the tests. What each file does is in [code-map.md](code-map.md).

## Conventions

- **The source carries no comments and no docstrings**, in any language or configuration file. Explanations live in this folder. When you change behaviour, update the page that owns the fact in the same change; [the index](../README.md#pages) says which page that is.
- **Text a program prints is not documentation.** The `--help` text of `app.py`, `migrate_db.py`, `setup.sh`, `migrate.sh` and the generated preflight are string constants or here-documents in the code, and stay there.
- **Two kinds of `#` line are not comments and must stay**: the `#!` line that starts a script, and the `#$` lines in the generated job script, which are directives to the scheduler.
- **The code carries no linter suppressions**, so `shellcheck`, `flake8` or `ruff` report six intended findings; expect exactly these, or configure the linter to ignore the codes. In `setup.sh` and `migrate.sh`: SC1090 and SC1091 (files sourced from paths known only at run time: module initialisation, the venv's `activate`, the env script), and SC2086 and SC2046 (deliberate word splitting, where a list of process ids is passed to `kill` and where the candidate interpreters are looped over). In the Python files: E402 on the test module's imports, which must follow the line that puts the project on the import path, and E731 where a small function is assigned from a `lambda`.

## Platform

1. **The target is CentOS 7**: glibc 2.17, GCC 4.8, Bash 4.2, git 1.8.3.1, Apptainer 1.3.2. No source builds of C extensions.
2. **Python 3.12 on Argon is a user build, not a module.** `.python-version` pins 3.12.16, the version of the Argon venv; `setup.sh` reads only the major and minor version. Keep the code compatible with 3.10 and newer, which is what the installer accepts, unless you also tighten `check_python` in `setup.sh`.
3. **Compute nodes may have no internet.** Anything that downloads must happen in `setup.sh` on a login node. Nothing in the program downloads at run time; if you add a dependency that does, give `setup.sh` a step that fetches it.
4. **Login nodes allow one CPU and 16 GB, and kill what exceeds it.** Nothing that touches a model may run there. `nlp_start_ollama` enforces this by host name and SGE variables. Keep the host-name check if you touch that function; `NLP_ALLOW_INFERENCE` deliberately does not override it.
5. **Apptainer 1.3 has no pull-time option for `mksquashfs`.** The cap is a generated wrapper placed first on `PATH`, which works only while Apptainer resolves the tool through `PATH`.
6. **Shell scripts must stay safe for Bash 4.2 and git 1.8.3.**
   - No `"${arr[@]}"` on a possibly-empty array under `set -u`; use `${arr[@]+"${arr[@]}"}`.
   - No `git -C`; use the `git_in` helper, which changes directory in a subshell.
   - No `mapfile -d`.
   - Mind `${VAR-default}` against `${VAR:-default}`: `PIP_INSTALL_ARGS=""` must mean "no flags", so some variables use the first form on purpose.
   - `set -Eeuo pipefail` is on. Sourcing `activate` or the module initialisation needs `set +u` around it.
   - Under `pipefail`, do not write `git ... | grep -q`: grep's early exit makes git fail with SIGPIPE. Pipe into `grep ... >/dev/null`, or use a git command that answers the question itself.
   - Outside the venv, `python` on CentOS 7 is Python 2.7. Helper code must call `python3` or the venv's interpreter.
7. **`NLP_SETUP_LIB_ONLY=1 source setup.sh`** loads the functions and returns before the main flow. Use it to test shell functions instead of running the script.
8. **Raise `ENV_VERSION`** in `setup.sh` whenever the shape of the generated env or job script changes, because `setup.sh --preflight` refuses an env script with a different version.
9. **One setup run per scratch tree.** Any new long-running step belongs inside the locked region, and anything that writes a file a job may be sourcing must go through `atomic_write`.
10. **The dependency stamp assumes that a package's import name is its package name.** A package for which that is false disables the "packages vanished, rebuild the venv" check for everything. Prefer packages where the names match, or extend the check.
11. **Scratch is ephemeral.** Never treat `/nfsscratch` as the only copy of results.
12. **Scripts copied from Windows need `dos2unix`.**

## Dependencies

`requirements.txt` pins `rich`, `ollama`, `httpx` and `pydantic` to the versions of the Argon venv, as recorded on 2026-09-14. `rich` and `ollama` are the direct dependencies; `httpx` and `pydantic` are dependencies of `ollama`. Other transitive dependencies are resolved by pip.

Every pin must have a `manylinux2014` (glibc 2.17) wheel for CPython 3.12 on x86_64, because Argon installs with `--only-binary=:all:`; `manylinux_2_28` wheels do not install there. Check before changing a pin or adding a package:

```bash
pip download --only-binary=:all: --platform manylinux2014_x86_64 --python-version 3.12 --implementation cp --abi cp312 -d /tmp/wheels <package>==<version>
```

Any edit to `requirements.txt`, even of whitespace, changes its hash, so the next `./setup.sh` on Argon runs pip once more. With the pins already installed that downloads nothing, but it needs a node with internet.

## Models and Ollama

13. **The model list is read by `sed`.** The layout rules, and the steps for changing a model, are in [reference/models.md](../reference/models.md#how-the-list-is-defined-and-how-to-change-it).
14. **A model must fit a 24 GB card alone with its cache, and load on Ollama 0.24.0**, the pinned container tag ([reference/models.md](../reference/models.md#constraints-on-any-model)).
15. **Do not hard-code an Ollama host or port.** The client is created per call and reads `OLLAMA_HOST` then; on Argon the port is random per job. Everything binds to `127.0.0.1`: never expose the Ollama port on a node's other interfaces.
16. **Decoding is greedy and constrained to the schema** on the first attempt, and sampled with a seed on retries ([reference/extraction.md](../reference/extraction.md#how-a-model-is-called)). Run the tier 1 preflight after any change to the call.
17. **The on-disk model store is Ollama's own layout**, written by `setup.sh` with curl. If Ollama changes that layout, `create_model`, `verify_model`, `prune_model_store` and `remove_incompatible_models` in `setup.sh`, the model-store section of `migrate.sh`, and the preflight's model check all need updating together.

## Pipeline semantics

18. **Failures are recorded, not raised.** A change to the schema, the prompt or a model can make every answer fail without crashing anything. Follow it with a tier 1 preflight and a look at a real run's `Rejection reasons`.
19. **Every rejection is retried, up to five attempts, each a full generation.** Budget runtime accordingly, and prefer fixing the prompt or a check to raising the attempt count.
20. **Opening a database adds columns; it does not migrate.** A new field or a new model appears as new columns. Renaming or retyping a column, changing `notes`, or removing or reordering a block needs a fresh database or a written migration, as `migrate_db.py` is for 2.0 to 2.1.
21. **Resume is keyed on a model's result existing, not on its freshness.** A note is pending for a model while that model's `LLM_Failed` is null. Changing the prompt does not reprocess anything. A new model name, or a new context window, gets a new block and processes every note.
22. **Paths are relative to the current directory.** `data.db` and `output/` are resolved from where the program is run.
23. **The exports are write-once and written together.**
24. **Ingest treats two rows as the same note only when all six values are equal.** A trailing space makes a second note; identical note texts under different CSN ids are analysed twice.
25. **The consensus is derived, never edited**, and needs two models ([reference/consensus.md](../reference/consensus.md#principle)).
26. **The beginnings of the failure reasons are a contract**: `the note is too long for the model` and `LLM call failed`. Stored results, the review reasons, the consensus and the migration all read them. So do the wordings that `consensus.REASON_KEYS`, `reporter.REVIEW_REASON_KEYS` and `llm_analysis.LOOP_REJECTION_RE` match: change a message and its matcher together.

## Operations and PHI

27. **Do not add output that shows note content.** Log lines carry the note id, timings, token counts and the structured fields (the scope name, the flags, the counts). A rejection is logged in its brief form, without the rejected value; the full message goes only to the database and the export. Never print evidence sentences, note text, raw model output or CSV rows.
28. **The logs are not free of identifiers.** Note ids and scope names are in them, and they live in `$HOME` on Argon. Ollama at its default log level does not log prompts.
29. **Never write PHI under a path git tracks.** `.gitignore` covers every CSV, TSV, spreadsheet, Word and PDF file, every SQLite database and its side files (`*.db*`, `*.sqlite*`), `*.partial` files, `output/`, `samples`, `sample-inputs`, `preserved/`, `environment-notes`, `.venv` and `__pycache__`. `setup.sh` restores preserved files into a fresh checkout only when the checkout has no file of that name, so a committed `notes.csv` or `data.db` would also break that.
30. **The job sends mail at its end.** Do not put identifiers in the job name or in anything that reaches the end of the job's output.
31. **Documentation holds no PHI either**: no note text, record numbers or names from notes.

## Checklists

### Adding a field

Update all of these together:

1. The prompt's schema text and rules in `SYSTEM_PROMPT`.
2. `EXPECTED_FIELDS`, and `BOOL_FIELDS` if it is a flag, in `llm_analysis.py`; `normalize_llm_result` if it is an integer; the response schema.
3. `verify_against_note`, if the note can confirm or refute it.
4. `RESULT_FIELDS` in `database.py`. The table, the insert and the export query are built from it, and opening an existing database adds the column.
5. The layout tables in `export.py`. The module refuses to import if a stored column has no title.
6. `VOTED_FIELDS` in `consensus.py`, or `EVIDENCE_FOR_FLAG` in `llm_analysis.py` for a quote field; the `Summary` line if it belongs there.
7. The synthetic note and its expected values in the preflight (`HARD` and `SOFT` in `setup.sh`).
8. [results-guide.md](../results-guide.md), [reference/extraction.md](../reference/extraction.md) and [reference/data-model.md](../reference/data-model.md): the column letters shift.
9. A test.

### Changing a model, the prompt or a check

- A model: the steps in [reference/models.md](../reference/models.md#how-the-list-is-defined-and-how-to-change-it).
- The prompt or a check: run the tests, then the ten example notes against the expected answers in [project/study-requirements.md](../project/study-requirements.md#the-expected-answers), then the tier 1 preflight on Argon.
- Either way, results already stored are not recomputed.

### Changing a generated script

Edit the here-document in `setup.sh`, raise `ENV_VERSION` if the env or job script changed shape, and update [argon/setup-and-preflight.md](../argon/setup-and-preflight.md) or [argon/running-jobs.md](../argon/running-jobs.md). To see the result without an install, source `setup.sh` with `NLP_SETUP_LIB_ONLY=1` and a throwaway `HOME`, set the path variables, and call `write_preflight_script` and `write_runtime_scripts`.

## Tests

`tests/test_robustness.py`: 44 cases with the standard library's `unittest`. No model, server or network is needed; the tests replace the Ollama client, the model call and the server probe with fakes. Run them from the project directory, inside the venv, on any machine or node:

```bash
python -m unittest discover -s tests -v
```

They guard the pipeline against input the sample never showed. **Add a case for every new input shape.** There is no gold-label fixture and no accuracy evaluation yet ([project/backlog.md](../project/backlog.md), F1).

| Class               | Cases | What it covers                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| ------------------- | ----- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `IngestTests`       | 8     | A byte-order mark with an `EncounterID` header; a lower-case header with an extra column; a missing column named in the error; the exact name winning over an alias; short rows and empty notes; invalid UTF-8 and NUL bytes; a note longer than the csv module's default limit; duplicate rows.                                                                                                                                                                                                                                               |
| `StreamingTests`    | 3     | The ingest counts rows first and stores in batches, with a repeated row and a NUL byte in the middle of the file; the consensus streams and writes every note (with no model run, every row waits, flagged); the length estimate accepts a length as well as a text.                                                                                                                                                                                                                                                                           |
| `VerifierTests`     | 6     | A scope model the sample never showed is accepted, also in another form of the note's name; the RES/FEL attestation is accepted as fellow evidence, with or without its heading; a laryngoscope is not an upper endoscope; a Pentax-style colonoscope prefix is rejected; a range supports either end and is not a sum; `scope_as_stated` returns the note's spelling, or nothing when the brand and model are stated apart.                                                                                                                   |
| `PromptCutTests`    | 3     | An answer from a prompt the server counted as cut is discarded, not retried, and flagged; an answer within the window is kept; missing token counts never fail a note.                                                                                                                                                                                                                                                                                                                                                                         |
| `ExportTests`       | 1     | Text that looks like a formula gets a leading space; flags become `TRUE` and `FALSE`; NULL becomes empty.                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `ExportFilesTests`  | 2     | The review-sized copy matches `results.csv` on columns A to X; an existing review file blocks both exports.                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `ConsensusTests`    | 4     | The RES/FEL attestation flags a no-fellow consensus; a fellow's signature followed by a presence line flags, but a sedation monitor's line does not; operative note types count as procedure notes; the too-long wording covers notes that were sent and cut as well as notes not sent.                                                                                                                                                                                                                                                        |
| `ResumeSafetyTests` | 5     | A second run is refused and a stale lock is taken over, after which the first run must stop writing and must leave the second run's lock alone; the stop check ends a pass between notes; an export cut short leaves no results file; a damaged database is refused and a sound one backed up; durations parse.                                                                                                                                                                                                                                |
| `LongNoteTests`     | 10    | A note that fits is sent as it is; a long note is shortened the same way for every model; shortening alone does not flag a note; boilerplate with a study term is kept; the steps run in order until the note fits; a long note without study terms is still not sent; a quote across a gap is rejected; notes flattened into runs of spaces still have their headers found, where a header's own "present" and "vitamin D3" do not protect a section; step 3 takes procedure lines before staff lines; `InputReduced` is stored and exported. |
| `MigrationTests`    | 2     | A database shaped as 2.0 left it (medgemma's block first, no `InputReduced`) ends up laid out exactly as a fresh 2.1 one; a note 2.1 could not shorten is not requeued, and a current consensus is kept.                                                                                                                                                                                                                                                                                                                                       |
