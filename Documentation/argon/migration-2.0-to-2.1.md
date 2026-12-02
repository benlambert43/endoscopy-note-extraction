# Migrating an Argon install from 2.0 to 2.1

The one-time procedure for moving `/nfsscratch/Users/$USER/endoscopy-note-extraction/` from endoscopy-note-extraction 2.0 to 2.1, and a reference for the two scripts that do it, `migrate.sh` and `migrate_db.py`. Everything runs on a **login node** unless it says `qlogin`. Nothing here starts Ollama.

## Which version is installed

Run these in the Argon checkout.

| Check | 2.1 | 2.0 | Before 2.0 |
| --- | --- | --- | --- |
| `ls note_shortening.py` | exists | missing | missing |
| `grep -c '^readonly ENV_VERSION=' setup.sh` | 1 | 1 | 0 |
| `./migrate.sh --dry-run` | "Nothing to do: this install is already migrated to 2.1" | prints a plan | refuses: "this install predates 2.0" |

A `data.db` written by 2.0 holds a `medgemma:27b@8192` block; `python app.py` lists it in its status report.

An install from before 2.0 must be brought to 2.0 first. `migrate.sh` refuses it and prints the command, which fetches the 2.0 migration script from commit `4e50269`; that script moves `notes.csv`, `data.db` and `output/` aside, because 2.0 does not read the older database. Then run the procedure below.

```bash
cd /nfsscratch/Users/$USER/endoscopy-note-extraction/repo && git fetch origin && git show 4e50269:migrate.sh > ~/migrate-2.0.sh && bash ~/migrate-2.0.sh
```

## What differs between the two versions

| Area | 2.0 | 2.1 |
| --- | --- | --- |
| Models | `medgemma:27b`, `gemma4:26b-a4b-it-q4_K_M`, `gpt-oss:20b` | `mistral-small3.2:24b-instruct-2506-q4_K_M` in place of `medgemma:27b`; the other two unchanged |
| Long notes | A note too long for the 8192-token window is recorded as failed for every model without a call | It is shortened and the shortened copy is sent; only a note with no study term left is still failed without a call |
| Database | One 18-column block per model, plus the consensus | Two more columns per model, `InputReduced` and `InputReduction`; the prompt and the checks for a note that fits are unchanged |
| Exports | 16 columns per model in `results.csv`: 80 columns with three models | 18 per model (`Input shortened`, `How the input was shortened`): 86 columns. `results-review.csv` is the same |
| Job script | Queue `UI`, no GPU unless `NLP_JOB_GPU` was set | Queue `UI-GPU` with one GPU by default |
| Container image, venv | `ollama/ollama:0.24.0`, the pinned `requirements.txt` | The same |

## What the migration does to the 2.0 data

The 2.0 run is not thrown away: every gemma4 and gpt-oss answer is kept, so the first 2.1 job has much less to do than a fresh start.

- **`data.db`** is copied whole to `preserved/migrate-2.1-<timestamp>/data.db` and the copy is checked before anything changes. Then, under the run lock and in one transaction:
  - the `medgemma:27b@8192` block is removed (it stays in the copy);
  - the gemma4 and gpt-oss results that 2.0 failed as too long without a call are cleared, so that 2.1 shortens and sends those notes;
  - the consensus block is cleared, for `--analyze` to rebuild from the three study models;
  - the `results` table is rebuilt in the layout a fresh 2.1 database has, the new model's empty block first, so that `results.csv` has the column letters [results-guide.md](../results-guide.md) uses.
- **`output/`**, the write-once 2.0 exports, is moved to the same `preserved/` directory, so the first 2.1 run writes new ones.
- **`notes.csv`** stays where it is.
- **The `medgemma:27b` manifest** is removed with the blobs nothing else references (about 17 GB); `setup.sh` then downloads `mistral-small3.2` (about 15 GB).
- **A 2.0 `~/endoscopy-note-extraction.job`** that requests no GPU is removed, so it cannot be submitted before `setup.sh` writes the 2.1 one.

The first 2.1 job then analyses every note with `mistral-small3.2` and only the requeued notes with gemma4 and gpt-oss, rebuilds the consensus, and writes both exports.

## The procedure

An install whose folders are still named `nlp-study` is moved first, as [setup-and-preflight.md](setup-and-preflight.md#moving-an-install-made-under-the-name-nlp-study) describes; `migrate.sh` does not find it otherwise.

**1. Make sure no job is running.** The migration refuses while an `endoscopy-note-extraction` job is queued or running, because it changes the database the job writes. Wait for it to finish, or `qdel` it.

```bash
qstat -u $USER
```

**2. Get the migration script.** The pull brings the checkout to 2.1. It cannot collide with `notes.csv`, `data.db` or `output/`, which git ignores. Pull first: the 2.0 `migrate.sh` would move `data.db` aside without migrating it.

```bash
cd /nfsscratch/Users/$USER/endoscopy-note-extraction/repo && git pull --ff-only
```

**3. Preview, then migrate.** The database section of the plan should list the three study models, the requeued notes for each of gemma4 and gpt-oss, `retire medgemma:27b@8192`, `clear` for the consensus, and `layout`.

```bash
./migrate.sh --dry-run
```

```bash
./migrate.sh
```

Type `yes`. The transcript is in `~/endoscopy-note-extraction-logs/migrate-<timestamp>.log`; its end says where the 2.0 database and exports went. Keep them until a 2.1 run has produced what you need, then copy them to durable storage or delete them.

**4. Fetch the new model and rewrite the job script.** `setup.sh` re-checks the venv, keeps the pinned image, downloads `mistral-small3.2`, writes the 2.1 `~/endoscopy-note-extraction.job` and `~/endoscopy-note-extraction-env.sh`, and runs the static checks. It does not touch `data.db`.

```bash
./setup.sh
```

**5. Prove the models work, then submit.**

```bash
qlogin -q UI-GPU -pe smp 8 -l ngpus=1
```

```bash
/nfsscratch/Users/$USER/endoscopy-note-extraction/repo/setup.sh && exit
```

Wait for `PREFLIGHT PASSED`, and read the placement line and the seconds per note of `mistral-small3.2`: it should be 100% on the GPU. Then, from a login node:

```bash
qsub ~/endoscopy-note-extraction.job --analyze --csv ./notes.csv
```

The notes are already in the database, so the ingest only reports duplicates. The run header should show every note pending for `mistral-small3.2` and only the requeued long notes for the other two models.

**6. Check the result.** `results.csv` should have 86 columns with the `mistral-small3.2` block first (columns Y to AP), and each model's `Input shortened` column should be TRUE on the long notes. Answers carried over from 2.0 have it empty.

## If something stops it

| Message | Do |
| --- | --- |
| `this install predates 2.0` | Bring it to 2.0 first with the command the message prints, then run this procedure. |
| `origin/main ... is still 2.0` | The checkout's view of `origin` is stale or points at a branch without 2.1: fetch, or pass `--branch <branch carrying 2.1>`. |
| `tracked files are modified in the Argon checkout` | `git stash`, or run `./migrate.sh --reset` to discard them. |
| `An endoscopy-note-extraction job is queued or running` | Wait for it, or `qdel` it. |
| `a pipeline run holds data.db.lock` | An interactive run is using the database: let it finish. |
| `A setup run is active` | Wait, or `rm -rf /nfsscratch/Users/$USER/endoscopy-note-extraction/.setup.lock` if you know it is dead. |
| `the database step needs the venv` | Run `./setup.sh` (it does not touch `data.db`), then `./migrate.sh` again. |

Running `./migrate.sh` again is always safe: it plans afresh from what is there, and once the install is migrated it reports nothing to do. The database is changed in one transaction after its backup, so it is never half 2.0 and half 2.1.

To go back, check out 2.0 again and put the copy back:

```bash
cp /nfsscratch/Users/$USER/endoscopy-note-extraction/preserved/migrate-2.1-<timestamp>/data.db /nfsscratch/Users/$USER/endoscopy-note-extraction/repo/data.db
```

## `migrate.sh` reference

It runs no Ollama process, no `apptainer exec` and no inference, so it is safe on a login node. It records a plan, prints it, asks for `yes`, and only then applies it. Nothing that could be PHI is deleted: `data.db` is backed up before it is changed, and `output/` is moved aside, never removed.

| Option | Effect |
| --- | --- |
| *(none)* | Plan, confirm with `yes`, migrate. |
| `--dry-run` | Plan only; change nothing. It still fetches from `origin`. |
| `-y`, `--yes` | Skip the confirmation. Required without a terminal. |
| `--branch NAME` | Deploy `origin/NAME` instead of the current branch. |
| `--reset` | Discard local changes and local commits in the checkout. |
| `--keep-retired` | Leave the medgemma block in `data.db`; `results.csv` then shows it as a fourth block, after the three study models. |
| `--keep-exports` | Leave `output/` in place; 2.1 then writes no new `results.csv` until it is moved aside. |
| `--keep-data` | Touch neither `data.db` nor `output/`: the too-long notes stay failed, and the new model's block lands after the others. |
| `--keep-models` | Leave the medgemma weights on scratch. |

What it does, by area:

| Area | Action |
| --- | --- |
| Checkout | Build junk is deleted (`__pycache__`, `*.pyc`, old `ollama-*.log` files, editor leftovers, empty directories). Untracked files stay in place, except `output/` and any path that 2.1 now tracks, which git would refuse to overwrite; those move to `preserved/`. Then the checkout is fast-forwarded to `origin/<branch>`, which must contain `note_shortening.py`. |
| Database | `migrate_db.py`, run with the venv's Python. The plan is made with the code of the commit being deployed, before the checkout moves to it. |
| Model store | Manifests for models the code does not ask for are removed, with the blobs no remaining manifest references. Partial downloads of the wanted models are kept for `setup.sh` to resume. |
| Image, venv | Left alone: both versions pin the same image and the same requirements. A leftover `ollama.partial.sif` is deleted. |
| `$HOME` | A job script without `#$ -l ngpus=` is removed. The env script is left for `setup.sh` to rewrite. |
| Processes | An orphaned `ollama serve` on the login node is killed. |

It refuses to run while an `endoscopy-note-extraction` job is queued or running, takes the same lock as `setup.sh`, and honours `NLP_FAST_ROOT`, `NLP_BULK_ROOT`, `NLP_CONTEXT_LENGTH` and `MODEL` the way `setup.sh` does. It is compatible with Bash 4.2 and git 1.8.3.

## `migrate_db.py` reference

The database step. `migrate.sh` runs it; it can also be run by hand from the repository with the venv's Python:

```bash
python migrate_db.py data.db --plan
python migrate_db.py data.db --apply --backup-to DIR
```

| Step | What it does | Why |
| --- | --- | --- |
| requeue | Clears the study models' results that 2.0 recorded as failed without a model call because the note was too long: the reason begins `the note is too long for the model`, with 0 attempts and no `InputReduced` value. | So that 2.1 shortens and sends those notes. Only rows 2.0 wrote are cleared: a note 2.1 itself could not shorten has `InputReduced` set, and stays failed. |
| retire | Removes the block of every label that is not a study model. `--keep-retired` leaves such blocks in place. | So that `results.csv` has the three study models' blocks only. |
| consensus | Clears the consensus block, but only together with one of the other changes. | It was built from the retired model's votes and without the shortened notes. On a database 2.1 has already run on, it is current and is left alone. |
| layout | Rebuilds the `results` table in the order a fresh 2.1 database has: the study models in run order, each with the columns 2.1 adds, then anything else kept, then the consensus. | The export lays the blocks out in table order. SQLite cannot reorder columns, and before 3.35 cannot drop one, so the table is rebuilt by copying. |

Other behaviour:

- **Nothing is changed before a full copy** of the database has been written to `--backup-to` and checked (an integrity check and matching row counts).
- **The run lock is held** while the database is changed, so a pipeline run cannot write at the same time.
- **Every change lands in one transaction**, or none does. Afterwards the database is checked again and a fresh plan must find nothing left.
- **A study model stored under another window** (a different `NLP_CONTEXT_LENGTH` from the run that wrote it) is not a retired model; it is left alone.
- **A 2.0 `data.db.backup`** is moved into the backup directory, so that a later damaged-database message cannot point at a 2.0 copy.
- **No note text is printed**, only counts and note ids.

Exit status: 0 nothing to do (`--plan`) or done (`--apply`); 10 changes planned (`--plan`); 1 an error; 3 a run holds the lock.
