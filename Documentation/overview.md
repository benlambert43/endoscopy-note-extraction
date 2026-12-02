# Overview

What the program is, how a note moves through it, and the rules it is built around. Every other page goes deeper on one part; the [index](README.md) says which.

## What it does

`endoscopy-note-extraction` is a local, offline pipeline that extracts structured study data from endoscopy procedure notes with large language models served by [Ollama](https://ollama.com) on the same machine.

1. **Ingest.** Notes are loaded from a CSV into a local SQLite database, `data.db` (`database.py`).
2. **Extract.** Every note is sent once to each of three models, one model at a time (`data_worker.py`, `llm_analysis.py`). A note too long for the context window is shortened first (`note_shortening.py`).
3. **Check.** Each answer is checked against the note's own text. An answer the note does not support is rejected and the model is asked again, up to five attempts; a model that never gives a supportable answer is recorded as failed for that note. Nothing is guessed.
4. **Store.** Each model's answers are stored next to the note in their own labelled columns, with the model's own review flag (`review.py`).
5. **Consolidate.** The three answers become a cautious consensus: a value only where at least two models agree, a review flag wherever a human should look (`consensus.py`).
6. **Export.** Two CSV files are written (`export.py`): `output/results.csv` (everything) and `output/results-review.csv` (the consensus only, small enough for Google Sheets).

The fields and the checks are in [reference/extraction.md](reference/extraction.md); the rules of the consensus are in [reference/consensus.md](reference/consensus.md).

## Design goals

- **Runs entirely on one machine**: a workstation, or a compute node of the University of Iowa Argon cluster.
- **No protected health information leaves the machine.** The models are local files, and the program talks to Ollama on the loopback address only.
- **Accuracy before completeness.** The study prefers a missing answer to a wrong one. An unsupported answer becomes a recorded failure with its reason, and an empty consensus field is flagged for a human unless the empty is itself the answer.
- **Auditable.** The raw model response, every rejected attempt and the reason for every failure are kept in the database and in `results.csv`.
- **Safe to stop and restart.** Each note's result is committed on its own, a run resumes from whatever the database holds, only one run may use a database at a time, and exports are never overwritten or left half written ([command-line.md](command-line.md#stopping-resuming-and-long-runs)).
- **The same answer on every run.** The first attempt at a note decodes greedily (temperature 0) with a fixed seed.

## Where it runs

| Place | Models | How |
| --- | --- | --- |
| Argon (the study runs) | The three study models, about 47 GB, each on a 24 GB GPU | [argon/quick-start.md](argon/quick-start.md) |
| A workstation | The same three, or three small stand-ins (`--location local`, about 12 GB) for exercising the pipeline | [workstation-setup.md](workstation-setup.md) |

The models and what constrains the choice are in [reference/models.md](reference/models.md). An Argon install that is still on version 2.0 is upgraded with `./migrate.sh` ([argon/migration-2.0-to-2.1.md](argon/migration-2.0-to-2.1.md)).

## Handling of protected health information

| Requirement | How the program meets it |
| --- | --- |
| Local processing | All computation happens on the machine that runs `app.py`. |
| No exfiltration | The pipeline makes no network call except to the Ollama server on `127.0.0.1`. The only outbound traffic in the project is `setup.sh` on an Argon login node downloading code, Python wheels, the container image and the model weights. |
| Minimal exposure | The program never prints note text or model output. Log lines carry identifiers, counts, timings, token counts, the structured fields and rejection reasons with their values removed. |
| Auditability | Raw responses, rejected attempts and failure reasons are stored in `data.db` and exported to `results.csv`. |
| Data integrity | Ingest skips duplicates, each run checks and backs up the database before changing it, and exports are write-once. |

What the program cannot enforce for you:

- `notes.csv`, `data.db`, `data.db.backup` and everything in `output/` are PHI. Keep them only where the notes themselves may be kept, and never commit them to git (`.gitignore` covers them).
- On a workstation, enable disk encryption and restrict access to the account that runs the program.
- On Argon the working files live on scratch, which is purged on a schedule: copy results to durable, PHI-approved storage promptly ([argon/running-jobs.md](argon/running-jobs.md#collecting-results)).

This software assists with data extraction for research. It does not replace clinical judgment and must be validated per institutional policy.

## Glossary

| Term | Meaning |
| --- | --- |
| Model label | A model's name and the context window it was called with, `<name>@<tokens>`, for example `gpt-oss:20b@8192`. It names the columns that hold that model's answers. |
| Block | The set of columns one model, or the consensus, owns in the `results` table and in `results.csv`. |
| Context window | How many tokens a model reads at once. The study uses 8192 for every model, which holds a note of about 18,000 characters. |
| Study models | The three models every note is sent to (`--location server`, the default). |
| Stand-ins | Three small models that take the study models' places for a workstation test (`--location local`). |
| Consensus | The block built from the models' answers: a value only where at least two agree. |
| Review queue | The rows whose consensus review flag is TRUE (column G of both exports). |
| Preflight | The check `setup.sh` generates for Argon: tier 0 is static, tier 1 runs every model on a synthetic note. |
| Login node, compute node | Argon's two kinds of machine: build and download on the first, run models only on the second. |
