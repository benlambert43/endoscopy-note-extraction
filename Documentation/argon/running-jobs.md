# Running jobs on Argon

How to run the analysis on Argon: one batch job, an interactive session, and the chain of jobs that carries the full corpus over several weeks, with how to check on it, stop it, resume it and collect the results. The install must already pass its preflight ([quick-start.md](quick-start.md)).

Commands assume the standard layout, with the repository at `/nfsscratch/Users/$USER/endoscopy-note-extraction/repo` and job logs in `/Users/$USER/endoscopy-note-extraction-logs/` ([cluster-environment.md](cluster-environment.md#where-everything-lives)). Run them on a **login node** unless a step says otherwise. What the program itself does in a run is in [command-line.md](../command-line.md).

## One batch job

```bash
qsub ~/endoscopy-note-extraction.job --analyze --csv ./notes.csv
```

Everything after the script name is passed to `app.py` unchanged. `./notes.csv` means `repo/notes.csv`: the job changes to the repository directory before it runs anything, so it does not matter where `qsub` was run.

### What a job does

1. **Sources `~/endoscopy-note-extraction-env.sh`**: the paths, the helper functions, the repository as working directory, the venv.
2. **Ends at once if there is nothing to do.** Unless the arguments include `--csv` or `--clean` (or `NLP_ALWAYS_RUN=1` is set), it runs `python app.py --work-left`. A job with no work left, such as a surplus job in a chain, prints `Nothing left to do; the job ends without starting Ollama.` and exits 0 within seconds.
3. **Starts Ollama** in the container on a random loopback port, with the GPU if one is visible, and stops it again when the job exits.
4. **Runs the tier 1 preflight**, one call per model (skipped with `NLP_SKIP_PREFLIGHT=1`). A failure ends the job with `Preflight failed; not starting app.py.`
5. **Runs `python app.py --stop-after <time left> ...`**. The time left is the job's walltime, minus a margin of 45 minutes (`NLP_STOP_MARGIN_MINUTES`), minus the time already spent starting Ollama and on the preflight. The walltime is read from the job's own request (`qstat -j`), so a `qsub -l h_rt=` override counts. An exported `NLP_STOP_AFTER`, or a `--stop-after` among the job's arguments, takes precedence.
6. **Passes a stop signal on.** `app.py` runs in the background, so a TERM, HUP, USR1 or USR2 that reaches the script (eviction, `qdel`) is forwarded, and the script waits for `app.py` to stop cleanly.
7. **Exits with `app.py`'s status**, after a line that says what it means:

| The job log ends with | Status | Meaning |
| --- | --- | --- |
| `app.py finished at ...: every note analysed, consensus built, exports written unless they existed` | 0 | Complete. |
| `app.py stopped at ... with work left ...` | 2 | The time limit was reached, or the run stopped early. Normal in a chain; the next job resumes. |
| `app.py did not start: another run holds data.db` | 3 | Another run is using the database. |
| `app.py exited 143 at ...` | 143 | TERM. With `Stopped by SIGTERM.` in the log: eviction from `all.q`, or `qdel`. Without it, outside `all.q`, almost always the memory limit: confirm with `qacct -j <JOB_ID>`. |
| `app.py exited 137 at ...` | 137 | KILL: the walltime was reached, or a follow-up kill after TERM. At most the note in progress is lost. |

The program's other exit codes are in [command-line.md](../command-line.md#exit-codes). Stored results are kept in every case.

### The resource request

Written into the job script by `setup.sh`:

| Directive | Value | Changed with |
| --- | --- | --- |
| `-N endoscopy-note-extraction` | The job name, which names the log `endoscopy-note-extraction.o<JOB_ID>`. `qstat -u $USER` shows only its first 10 characters, `endoscopy-`; `qstat -u $USER -r` shows it whole | |
| `-q UI-GPU` | The queue | `NLP_JOB_QUEUE` |
| `-pe smp 8` | 8 slots | `NLP_JOB_SLOTS` |
| `-l h_rt=24:00:00` | 24 hours of walltime | `NLP_JOB_HRT` |
| `-l ngpus=1` | One GPU | `NLP_JOB_GPU` (`0` drops it) |
| `-l <complex>` | A card type, only when asked | `NLP_JOB_GPU_TYPE` |
| `-j y`, `-o /Users/$USER/endoscopy-note-extraction-logs/` | One log file, stdout and stderr together | |
| `-m ea` | Mail at the job's end and on abort, to the account default for the HawkID | |

To change the defaults, set the variables and run `./setup.sh` again. To change them for one submission, give the options to `qsub`, which override the directives in the script:

```bash
qsub -pe smp 16 -l h_rt=48:00:00 ~/endoscopy-note-extraction.job --analyze --csv ./notes.csv
```

**Queues.** `UI-GPU` has the GPU nodes and is the default. `UI` is the general queue and `UI-HM` the high-memory one. `all.q` has no limit but is subordinate to the others: its jobs are evicted with TERM when a higher-priority queue needs the node.

**The GPU.** The job asks for any card on the queue. The study models need a 24 GB card: an A10 holds each of them, a 16 GB P100 does not, and a model that does not fit runs on the CPU at minutes per note. To pin a card type, read the complex names from `qconf -sc | grep -i gpu` on a login node and regenerate with `NLP_JOB_GPU_TYPE=<complex>`. A GPU request on a queue without GPUs leaves the job pending forever; `setup.sh` warns when the queue it is given is neither `all.q` nor has `GPU` in its name. `NLP_JOB_GPU=0 NLP_JOB_QUEUE=UI` makes a deliberate CPU-only job.

**Do not put identifiers in the job name** or in anything that reaches the end-of-job mail.

## An interactive session

```bash
qlogin -q UI-GPU -pe smp 8 -l ngpus=1
```

```bash
source ~/endoscopy-note-extraction-env.sh
nlp_start_ollama
nlp_preflight
python app.py --analyze --csv ./notes.csv
nlp_stop_ollama
```

An interactive session ends when the SSH connection drops and has its own time limit, so use it for checks and short runs, and the `qsub` chain for the corpus.

## Monitoring

All of these are safe while a job is running.

| To see | Command |
| --- | --- |
| Your jobs and their states | `qstat -u $USER` |
| One job's request and the scheduler's messages | `qstat -j <JOB_ID>` |
| The run as it happens: a line per note, a `progress` line every 10 notes with the time remaining, a heartbeat every 60 seconds during a model call; the `load` line says whether each model landed on the GPU ([command-line.md](../command-line.md#the-log)) | `tail -f /Users/$USER/endoscopy-note-extraction-logs/endoscopy-note-extraction.o<JOB_ID>` |
| The notes each model still has to do | `source ~/endoscopy-note-extraction-env.sh && python app.py --work-left` |
| The status report: notes done per model, whether a run holds the database, when the last backup was taken | `source ~/endoscopy-note-extraction-env.sh && python app.py` |
| The Ollama server's own log | `~/endoscopy-note-extraction-logs/ollama-<JOB_ID>.log` |
| A finished job's exit status, wallclock and `maxvmem` | `qacct -j <JOB_ID>` |

A read-only count in the database also works; the query is in [command-line.md](../command-line.md#inspecting-the-data).

## The full corpus: a chain of jobs

The full corpus is about 100,000 notes, each sent to three models: 300,000 model calls, weeks of model time and far longer than one job may run. It therefore runs as a **chain of jobs**: each job picks up where the previous one stopped, works until shortly before its time limit, and stops cleanly. The chain can be stopped at any time and resumed days later without losing finished work.

### How many jobs

One 24-hour job gives about 23 hours of model time: starting Ollama and the preflight take some minutes, the stop margin 45. The tier 1 preflight prints the time per note for each model and a projection for the real number of rows in `notes.csv`. Divide the projected hours by 23 for the number of jobs, and add a quarter for safety.

| Time per note, three models together | Model time for 100,000 notes | 24-hour jobs | Submit |
| --- | --- | --- | --- |
| 12 s (3 to 5 s per call) | about 14 days | about 15 | about 19 |
| 17 s | about 20 days | about 21 | about 27 |
| 60 s (the preflight's warning threshold) | about 70 days | about 73 | too slow: fix the cause first |

At 60 seconds per note the models are not on a GPU: read the preflight's placement line for each model, and pin a 24 GB card with `NLP_JOB_GPU_TYPE` if a smaller one was given. Submitting too many jobs costs almost nothing, since a job that finds no work left ends within seconds.

### Starting the chain

Stage the notes and pass the preflight first. Then submit the whole chain at once. The first job loads `notes.csv` into the database; every later job only analyses. Each job waits for the one before it to end (`-hold_jid`), whatever its exit status.

```bash
cd /nfsscratch/Users/$USER/endoscopy-note-extraction/repo
prev=$(qsub -terse ~/endoscopy-note-extraction.job --analyze --csv ./notes.csv)
for i in $(seq 2 27); do prev=$(qsub -terse -hold_jid "$prev" ~/endoscopy-note-extraction.job --analyze); done
qstat -u $USER
```

Replace `27` with your job count. `qstat` should show one job running (`r`) or waiting for a node (`qw`), and the rest held (`hqw`).

- **Mail.** Each job sends mail when it ends. For mail only when a job aborts, add `-m a` after `qsub` on both lines.
- **Order.** The models run one after another over the whole corpus, so the logs show `mistral-small3.2` for the first third or so of the jobs, then `gemma4`, then `gpt-oss`. The consensus is complete, and the exports are written, only after the last job.
- **Job length.** For 48-hour jobs add `-l h_rt=48:00:00` to the `qsub` lines and halve the job count; the job reads its own time limit.
- **You can log out.** Once `qsub` has accepted the jobs, the scheduler runs them independently of your login session; no `screen` or `tmux` is needed. Those help only for an interactive `qlogin` session or a long `setup.sh` download, and a session can be reattached only on the login node where it was started (`hostname`).
- **Never run `python app.py --analyze` on a login node.** The login node's limit would kill it, and `nlp_start_ollama` refuses to start Ollama there.

### What a normal job end looks like

About 45 minutes before its time limit a job stops starting new notes, finishes the one in progress, and ends with lines like these:

```
STOPPED mistral-small3.2:24b-instruct-2506-q4_K_M@8192 after 4210 of 61,300 notes: the time limit (--stop-after 22:58:12) is reached
outcome   paused: the time limit (--stop-after 22:58:12) is reached
app.py stopped at ... with work left (time limit, or stopped early: see above); every stored result is kept.
```

The exit status is 2 and the next job in the chain starts.

### Stopping

Every finished note is saved the moment it is done, so stopping never loses more than the one note in progress, which is done again on resume.

**Pause after the current job** (gentlest). Hold the jobs still waiting (`qw` or `hqw` in `qstat`), but not the running one (`r`), which stops by itself before its time limit:

```bash
qhold <JOB_ID> <JOB_ID> ...
```

**Stop now.** Delete the running job and the waiting ones (`qdel -u $USER` deletes all of your jobs, unrelated ones included):

```bash
qdel <JOB_ID>
```

The program stops cleanly when it gets the signal: the log says `Stopped by SIGTERM.` and the exit status is 143. Even if it is killed outright, the database is safe.

**Before a long break**, and every few days during a long run, copy the database to durable, PHI-approved storage, because scratch is purged on a schedule. While a job is running, copy the **backup**, a complete, checked copy taken at the start of that job (`data.db` itself may be in the middle of a write). When no job is running, copy `data.db`, which is more recent.

```bash
cp /nfsscratch/Users/$USER/endoscopy-note-extraction/repo/data.db.backup /path/to/durable/storage/data.db
```

### Resuming

**If you held the waiting jobs**, release them:

```bash
qrls <JOB_ID> <JOB_ID> ...
```

**If you deleted the jobs**, submit a new chain, without `--csv` since the notes are already in the database:

```bash
cd /nfsscratch/Users/$USER/endoscopy-note-extraction/repo
prev=$(qsub -terse ~/endoscopy-note-extraction.job --analyze)
for i in $(seq 2 20); do prev=$(qsub -terse -hold_jid "$prev" ~/endoscopy-note-extraction.job --analyze); done
```

Replace `20` with the jobs still needed: the hours left at the pace the job logs show, divided by 23, plus a quarter. `python app.py --work-left` gives the notes left per model.

Nothing has to be cleaned up first: a lock file left by a killed job is taken over once it is 3 minutes old, and the database is checked and backed up at the start of every job. If scratch was purged and you restored the database from durable storage, put it back as `repo/data.db` and run `./setup.sh` on a login node first, which rebuilds anything else the purge removed.

**Do not** run two chains at once, or an interactive `python app.py --analyze` while a job is running. The second run waits for the first and is then refused (exit 3) rather than corrupting anything, but it wastes the job.

### When it is finished

The job that analyses the last note builds the final consensus and writes the exports. Its log ends with:

```
outcome   complete: ... notes analysed in this run
app.py finished at ...: every note analysed, consensus built, exports written unless they existed
```

Then delete the jobs still waiting (they would end on their own within seconds anyway) and collect the results.

### What keeps a weeks-long run safe

The program's own safeguards are in [command-line.md](../command-line.md#stopping-resuming-and-long-runs): a commit per note, clean stops on signals, one run per database, the integrity check and backup at every start, and exports that are renamed into place only when whole. What the cluster adds:

- **The stop margin** ends a job cleanly before SGE's walltime kill. If a job is killed at the limit anyway (exit 137), a note ran very long; raise the margin with `NLP_STOP_MARGIN_MINUTES=90 qsub ...`.
- **A job that fails its preflight** or hits trouble ends, and the next one in the chain tries again. If several in a row end within minutes, something is persistently broken: hold the chain, read the job logs, fix it, release.
- **Failed model calls are not retried on resume.** After a job that stopped with `STOPPED ... model calls in a row failed`, the notes it had not started are picked up by the next job, but those recorded as failed calls stay failed until their result is cleared ([troubleshooting.md](../troubleshooting.md#a-model-failed-on-many-notes-and-i-want-them-analysed-again)).
- **Expect the integrity check and backup to take a minute or two per job** on `/nfsscratch` at the full corpus.

## Collecting results

```bash
ls -l /nfsscratch/Users/$USER/endoscopy-note-extraction/repo/output/ /nfsscratch/Users/$USER/endoscopy-note-extraction/repo/data.db
```

| File | Size at 100,000 notes | Use |
| --- | --- | --- |
| `output/results-review.csv` | about 30 MB | The one to open in Google Sheets: the review queue and the study values. |
| `output/results.csv` | about 670 MB | Everything, including each model's answers and the note text. |
| `data.db` | about 0.8 GB | The same data, for audit and for resuming. |

All of them contain PHI. Copy them to durable, PHI-approved storage promptly: scratch is purged on a schedule, and `preserved/` is scratch too. [results-guide.md](../results-guide.md) explains the columns.

The exports are written once and never overwritten. To regenerate them from the database, move both files out of `output/` and submit one job: `qsub ~/endoscopy-note-extraction.job --analyze`.
