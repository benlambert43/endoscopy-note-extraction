# Argon quick start

The shortest path from nothing to a running job on the University of Iowa Argon cluster. Each step runs on a particular kind of node, and the order matters:

```
[login node] ./setup.sh   →   [compute node, qlogin] ./setup.sh   →   [login node] qsub
```

Paths write `$USER`, which is your HawkID on Argon, so the commands can be copied as they are. An install that is still on version 2.0 is migrated first: [migration-2.0-to-2.1.md](migration-2.0-to-2.1.md).

## Step 1. Build or repair, on a login node

Needs internet. Never runs a model.

```bash
cd /nfsscratch/Users/$USER/endoscopy-note-extraction/repo
./setup.sh
```

Running it again is always safe: healthy parts are skipped, broken ones rebuilt, interrupted downloads resumed. It ends with static checks and rewrites `~/endoscopy-note-extraction.job` and `~/endoscopy-note-extraction-env.sh`.

On a first install there is no checkout yet: `setup.sh` clones the repository into place itself, so a copy of the script can be run from anywhere on the login node. If it stops with `No Python >= 3.10 found` (Argon's modules stop at 3.8), point it at the user-built interpreter once; later runs find it through the venv:

```bash
NLP_PYTHON=/Users/$USER/temp/build_python/python3.12/bin/python3.12 ./setup.sh
```

## Step 2. Stage the notes file

The notes are PHI: scratch only, never git.

```bash
cp /path/to/notes.csv /nfsscratch/Users/$USER/endoscopy-note-extraction/repo/notes.csv
```

The header row must carry `MRN`, `Encounter`, `NoteCsnID`, `NoteDate`, `NoteType` and `Note`, in any case and with the usual other spellings accepted ([command-line.md](../command-line.md#the-input-csv)). Ingesting alone (`source ~/endoscopy-note-extraction-env.sh`, then `python app.py --csv ./notes.csv`) involves no model, so it is safe on a login node and shows whether a file's header is accepted before a job is spent on it.

## Step 3. Prove the models work, on a compute node

```bash
qlogin -q UI-GPU -pe smp 8 -l ngpus=1
```

```bash
/nfsscratch/Users/$USER/endoscopy-note-extraction/repo/setup.sh
```

Inside the allocation the same script runs every model on a synthetic, PHI-free note and prints, for each: whether it landed on the GPU, its seconds per note, and a projection for the real `notes.csv`.

**Do not go on until it prints `PREFLIGHT PASSED`**, and read the placement line of each model: it should say 100% on GPU. Then leave the session:

```bash
exit
```

## Step 4. Submit, from a login node

```bash
qsub ~/endoscopy-note-extraction.job --analyze --csv ./notes.csv
```

That is one job. The full corpus needs a chain of jobs: [running-jobs.md](running-jobs.md#the-full-corpus-a-chain-of-jobs).

## Watch it, and collect the results

```bash
qstat -u $USER
```

```bash
tail -f /Users/$USER/endoscopy-note-extraction-logs/endoscopy-note-extraction.o<JOB_ID>
```

```bash
ls -l /nfsscratch/Users/$USER/endoscopy-note-extraction/repo/output/
```

Scratch is purged on a schedule, so copy `output/` and `data.db` to durable, PHI-approved storage promptly. [results-guide.md](../results-guide.md) explains the files.

## Where to go next

| For | Read |
| --- | --- |
| Stopping, resuming, the chain of jobs, interactive runs | [running-jobs.md](running-jobs.md) |
| What `setup.sh` does and how to tune it | [setup-and-preflight.md](setup-and-preflight.md) |
| Why it works this way on Argon | [cluster-environment.md](cluster-environment.md) |
| A message you do not understand | [troubleshooting.md](../troubleshooting.md) |
