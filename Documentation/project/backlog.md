# Backlog

What is still to do: checks that are owed, known defects, and features worth building. `B` marks a defect, `F` a feature and `V` a verification; other pages refer to items by these identifiers.

Severity of a defect: **H** produces wrong study data or blocks a run, **M** is wrong in realistic cases, **L** is hygiene.

## Verification still owed

None of these has been confirmed on Argon; the repository cannot tell what has been done there. Remove an item when it is confirmed.

| # | What | How to confirm |
| --- | --- | --- |
| V1 | Which version the Argon install is on, and whether the 2.0 to 2.1 migration has been run there. | [argon/migration-2.0-to-2.1.md](../argon/migration-2.0-to-2.1.md#which-version-is-installed) |
| V2 | `mistral-small3.2:24b-instruct-2506-q4_K_M` loads on Ollama 0.24.0. | The tier 1 preflight on an Argon GPU node; its placement line should read 100% on GPU at about 17.7 GB. |
| V3 | A model actually lands on the A10 with the 0.24.0 image, on driver 535. | The preflight's placement line for each model. |
| V4 | Ollama 0.24.0 honours the schema's length cap on text fields. | The preflight: schema-valid, bare JSON from every model. |
| V5 | The capped image conversion survives on a login node. | `./setup.sh --force sif` on a login node; the transcript should show the capped pull completing. |
| V6 | The card-type complex for the A10 nodes, so that `NLP_JOB_GPU_TYPE` can be set. | `qconf -sc \| grep -i gpu` on a login node. |
| V7 | The walltime arithmetic for the first model's time per note. | The projection the tier 1 preflight prints. |
| V8 | The prompt's definitions behave on Argon as they did on the workstation's ten notes. | The ten notes, run on Argon. |
| V9 | The workstation stand-ins run and fit an 8 GB card. | `python app.py --analyze --location local` and the `load` lines. |
| V10 | The quality of the first model on real notes. | Run the 275-note sample and compare each model's rejected attempts and failures with [model-evaluation.md](model-evaluation.md#evidence-from-the-sample-run). |

## Open defects

| Item | Defect | What would close it |
| --- | --- | --- |
| B8 (H) | **The ten-note sample file has a note-boundary error.** In `samples/notes.csv` (not in git), note 10 starts with the CPT line that ends note 9, and notes 1 and 9 start with the source document's section labels, which are not note text. | Fix the file so that it can serve as a gold fixture (F1). Keep `samples/` out of git. |
| B16 (M) | **Ingest treats notes as duplicates only on whole-row equality.** A trailing space creates a second note, and the 5,000-note sample holds 69 identical note texts under different note ids that are each analysed three times. | A uniqueness rule on the note id, and a hash of the text to reuse results across identical notes. |
| B17 (M) | **Nothing is visible until the last job.** The exports are written only by a complete run, and a 100,000-note run spans some twenty jobs. | An interim export under its own name, overwritten by each incomplete run and never blocking `results.csv`. |
| B17 (M) | **An empty database writes blocking exports.** `--analyze` on a database with no notes completes at once and writes two header-only exports, which block every later export until they are moved aside. | Skip the export when there are no rows. |
| B18 (M) | **The database and output paths are fixed**: `data.db` and `output/` are resolved from the current directory. | `--db PATH` and `--output DIR` options. |
| B19 (M) | **No schema version.** Opening a database adds missing columns, and `migrate_db.py` recognises 2.0 data by its shape. | A schema-version table, before the next change that is more than an added column. |
| B20 (L) | **The `results` table carries no note identifier**, so selecting notes by CSN in SQL needs a join with `notes`. `results.csv` is that join. | Low priority: it matters only to someone working in SQL. |
| B21 (M) | **No way to reprocess failed notes from the command line.** | A `--reprocess-failed` option, to replace the manual `sqlite3` update in [troubleshooting.md](../troubleshooting.md#a-model-failed-on-many-notes-and-i-want-them-analysed-again). |
| B26 (L) | **The preflight budget and the thread count do not suit CPU inference.** The preflight allows 600 seconds per call, which a large dense model on a CPU can exceed, aborting the job. And Ollama is started with no thread limit, so it uses every core on the node rather than the slots the job requested. | Pass a thread count from `NSLOTS` on each call, and scale the budget up when no GPU is present. |

## Features

Ordered by value to robustness, reliability and accuracy.

| Item | Feature |
| --- | --- |
| F1 | **A gold-label fixture and an `--evaluate` command.** The ten annotated notes are already labelled ([study-requirements.md](study-requirements.md#the-expected-answers)). Write the expected answers into a fixture under `samples/`, which stays out of git, and add a command that runs the models and the consensus on it and prints, per field, how each model and the consensus did, including the count of answers that are agreed but wrong. Then extend the gold set with 50 to 100 hand-labelled notes from the sample corpus, stratified by note type. Every other change becomes measurable: **this is the single highest-leverage item.** |
| F3 | **A relevance gate before the models.** Only about 12% of the sample corpus is procedure notes, and about 7% upper endoscopies, yet every note is sent to every model. A gate (by note type, by upper endoscopy wording, or both) would cut the model calls roughly tenfold and remove most failures on non-procedure notes at the source. Record why a note was skipped, so that the skipped notes can be audited. The consensus already has both tests, for another purpose ([reference/consensus.md](../reference/consensus.md#rows-without-a-consensus)). |
| F4 | **Section-aware extraction for every note.** Long notes are already shortened to their relevant sections. Doing the same for every note would reduce tokens per note several-fold and remove history and plan sections as a source of wrong answers. It changes what every model sees, so it needs F1 first. |
| F6 | **Per-site duodenal biopsy accounting**: parsing each biopsy clause into (count, site) pairs, recognising count-less forms such as "x4" or "biopsies (4)", and storing the sites as evidence. |
| F7 | **Provenance for every result.** Log the model, the options, a hash of the prompt and the Ollama version into a `runs` table, so that every result can be traced to exact settings for a methods section. Cache results by note text, prompt and model, so that a rerun after a prompt change redoes only what changed and identical notes are processed once (B16). |
| F8 | **Operational options**: `--limit N` and `--ids 1,2,3` for smoke tests, `--reprocess-failed` (B21), `--force-export`, `--db` and `--output` (B18), the gate options of F3, and a non-zero exit when the share of failed notes passes a threshold. |
| F10 | **Stable keys and provenance in the exports**: a run id, the prompt hash and a timestamp per result, so that a reviewer can tie a value to a run without the database id, which changes if the database is rebuilt. |
| F12 | **Hardening of the Argon job**: an explicit memory request, a thread count from `NSLOTS` (B26), a summary printed at the end of the job (notes, failures, size of the review queue) so that the end-of-job mail is informative, and a second synthetic note in the preflight, with count-less biopsies, so that the null-count behaviour is checked on every submission. |

## Known limitation, by design

**A shared blind spot is not flagged.** When every model agrees on the same wrong value, the row is unanimous. The attestation check covers the one field where this was seen ([reference/consensus.md](../reference/consensus.md#what-a-shared-blind-spot-looks-like)); F1 is what would measure the rest.
