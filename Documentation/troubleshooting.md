# Troubleshooting

Messages and symptoms, grouped by where they appear, each with its cause and what to do. Messages are quoted as the program prints them; `<...>` stands for a value.

- [Ingest](#ingest)
- [A run of `app.py`](#a-run-of-apppy)
- [`setup.sh`](#setupsh)
- [The preflight](#the-preflight)
- [A batch job on Argon](#a-batch-job-on-argon)
- [The GPU](#the-gpu)

Problems during the 2.0 to 2.1 migration are in [argon/migration-2.0-to-2.1.md](argon/migration-2.0-to-2.1.md#if-something-stops-it).

## Ingest

| Message | Cause and fix |
| --- | --- |
| `Error: CSV is missing the column(s) <names>. ... Header found: <header>` | A required column is really absent; other spellings, any letter case and a byte-order mark are all accepted ([command-line.md](command-line.md#the-input-csv)). Add the column to the file. `head -c 80 notes.csv \| xxd` shows the header bytes. |
| `Error: CSV file not found: <path>` | The path is resolved from the current directory (in an Argon job, the repository directory). Run from the project directory or give an absolute path. |
| `Read N row(s) from <file>: 0 new note(s) added, N duplicate(s) skipped.` | Not an error: identical rows are already in the database. |
| `Header of <file>: byte-order mark skipped; 'EncounterID' read as Encounter.` | Informational: which header name served which column. |
| `Warning: N byte(s) in <file> were not valid UTF-8 ...`, `... NUL byte(s) ... were dropped`, `... row(s) ... had fewer cells than the header` | The file was read anyway; the count says how much was affected. A quote that spans a replaced character cannot match its note, so that note's answers may be rejected. If the count is large, re-export the file as UTF-8. |

## A run of `app.py`

| Message or symptom | Cause and fix |
| --- | --- |
| `Error: another run is using this database (<owner>; lock file data.db.lock)` | Exit 3. Another run holds the lock and refreshed it within the last 3 minutes: an overlapping job (`qstat -u $USER`) or an interactive run. Let it finish. If the host and pid in the message are certainly gone, delete `data.db.lock` and run again. |
| `Taking over the run lock data.db.lock: ...` | Informational: the previous run was killed, or its host is gone, without releasing the lock. |
| `STOPPED ... this run lost the run lock` | The run was paused (SGE suspends a job with SIGSTOP) long enough for another run to take the database over, so it stopped writing. Check that only one job runs on the database. |
| `<file> failed its integrity check: ...` | Exit 1. The database was damaged by a node or filesystem failure in the middle of a write. The message gives the commands: move `data.db` aside, copy `data.db.backup` over it, run again. Only the notes analysed since the previous run started are analysed again. |
| `error Ollama is not reachable at <host> ...` | The run stops (exit 2). Start Ollama (`ollama serve` on a workstation; on Argon the job starts it) or set `OLLAMA_HOST`. Stored results are kept; `--analyze` resumes. |
| `SKIPPED <label>: not pulled on the server ...` | The model is not on the server: its notes stay pending and the run exits 2 without exporting. Pull it (`ollama pull <name>` on a workstation, `./setup.sh` on an Argon login node) and run `--analyze` again. |
| `STOPPED <label> after N of M notes: N model calls in a row failed ...` | Three consecutive model calls failed, so the pass stopped rather than record every remaining note as failed. The reason says what a fresh probe found: Ollama is unreachable, it no longer serves the model, or it is up and failing (read the server log). Notes not yet started stay pending; the notes already recorded as failed calls are listed and are **not** retried on resume ([below](#a-model-failed-on-many-notes-and-i-want-them-analysed-again)). |
| `LLM call failed: ... ReadTimeout` (or `timed out`) | Nothing came from the server for `NLP_LLM_TIMEOUT` seconds (default 1800) during one call; the note is recorded as a failed call. Read the Ollama log (`~/endoscopy-note-extraction-logs/ollama-<JOB_ID>.log` on Argon); raise the variable only for a model known to be that slow. |
| `Nothing to do: every note already has a result from <label>.` | Not an error. An empty database shows as `0 notes` in the run header: ingest first, or pass `--csv`. |
| `File(s) 'output/results.csv' already exist. Export skipped; ...` | The exports are write-once as a pair: if either exists, neither is written. Move both aside and run `--analyze` again; with nothing pending, that run only rebuilds the consensus and writes the files. |
| `warning export skipped: the run stopped early ...` (or `... did not run ...`) | The run was incomplete, and a partial file would block the complete one. Finish the analysis first. |
| A model's `Failure reason` says `the note is too long for the model: the server counted N prompt tokens ...` | The length estimate let the note through, but the model's own tokenizer needed more tokens than the window holds together with the answer, so the server had cut the prompt. The answer was discarded and the note is flagged for a human to read. Expected now and then for notes near the cut. |
| A model is much slower than the others | Read its `load` line. `100% GPU` is what you want; a CPU share means the model did not fit the card, or no GPU was used, and it will take minutes per note. On Argon see [The GPU](#the-gpu). |
| The run finished with exit 0 but most answers are failures | Exit 0 means every note has a result, not that the results are good. Failures on progress notes, consults and discharge documents are expected: they document no procedure, a model tries to answer anyway, and the checks refuse the answer. Failures on procedure notes are worth reading in each model's `Failure reason`. If every note failed with `LLM call failed`, the server broke after the run started. |

### A model failed on many notes and I want them analysed again

A note that has a result for a model is never redone on resume, a failed result included. Count the failures:

```bash
sqlite3 data.db 'select count(*) from results where "LLM_Failed (mistral-small3.2:24b-instruct-2506-q4_K_M@8192)"=1;'
```

Clear the model's `LLM_Failed` column for the notes to redo; the next run overwrites that model's whole block for them:

```bash
sqlite3 data.db 'update results set "LLM_Failed (mistral-small3.2:24b-instruct-2506-q4_K_M@8192)" = null where "LLM_Failed (mistral-small3.2:24b-instruct-2506-q4_K_M@8192)" = 1;'
```

Narrow the `where` clause to redo only some of them, for example only the failed calls: `... = 1 and "LLM_Error (...)" like 'LLM call failed%'`. Do this only while no run is using the database. Then run `--analyze` again and, to regenerate the exports, move both aside first.

## `setup.sh`

**Network, lock and tools**

| Message | Cause and fix |
| --- | --- |
| `No outbound HTTPS from this node: existing resources are used as they are; nothing can be downloaded.` | A warning: you are probably on a compute node. The run continues offline and fails only if something must be built. |
| `[<name>] has to be built or updated, but this node has no outbound internet. Run <setup.sh> on a login node first.` | Something is absent or broken and cannot be fetched here. Run `./setup.sh` on a login node, then come back. |
| `Another setup run is active on <host> (pid N, since <date>). Wait for it, or if it is dead:  rm -rf <.setup.lock>` | A second run was refused by the lock. If the first is really gone, remove the lock directory as the message says. A lock from a dead process on the same host, or older than six hours, is taken over without asking (`Taking over a stale setup lock ...`). |
| `'<tool>' not on PATH.` | `setup.sh` needs `git`, `curl`, `apptainer` and `sha256sum`. All are present on Argon. |
| `Interrupted. Re-run to resume; partial downloads continue where they stopped.` | Ctrl-C, or the shell was terminated. The lock is released; run it again. |
| `Non-interactive; pass --yes to confirm.` | `--clean` without a terminal needs `--yes`. |
| `Killing orphaned Ollama server(s) on this login node: ...` | Informational: an `ollama serve` process was found on the login node, where it uses up the memory budget, and was stopped. |
| A process is killed on a login node with no clear error | The login-node limiter killed the largest process (one CPU, 16 GB per user). Either a model was run where it should not have been (use `qlogin`), or the image conversion ran uncapped (the `[sif]` entries below). |

**Repository**

| Message | Cause and fix |
| --- | --- |
| `git clone failed. On an old TLS stack try: git config --global http.sslVersion tlsv1.2` | CentOS 7's git and TLS stack failed to negotiate with GitHub. Run the suggested command and run `setup.sh` again. |
| `git: unknown option -C` | Argon's git is 1.8.3.1, which has no `-C`; the scripts do not use it. By hand, use `(cd <dir> && git ...)`. |
| `[repo] local modifications present; not pulling` | Tracked files in the Argon checkout were edited. Run `git status` there, then stash or commit before running `setup.sh` again. |
| `[repo] pull failed (offline or diverged); keeping the current checkout` | The node is offline, or the branch was force-pushed. Resolve it in the checkout by hand (`git fetch && git status`). |
| `[repo] not restoring <name>: the fresh checkout has one; yours stays in <preserved dir>` | After a rebuild, a file that was moved aside has the same name as something in the new checkout (a committed `notes.csv`, say, which must never happen). Your copy is safe in `preserved/`; merge by hand. |
| `Earlier runs left user data under <preserved>/ (from --clean or an interrupted rebuild); review it.` | Earlier stashes of PHI exist on scratch. Copy them to durable storage or delete them; they are subject to the scratch purge. |
| `LOCAL_MODEL not found in llm_analysis.py; set MODEL=name:tag and re-run.` | The script reads a line of exactly the form `LOCAL_MODEL = "name:tag"`, with no indentation. Restore that form, or pass `MODEL=`. |

**Python environment**

| Message | Cause and fix |
| --- | --- |
| `No Python >= 3.10 found (Argon's modules stop at 3.8). ...` | If a venv exists, the interpreter it was built from is tried automatically. Otherwise point at the user build: `NLP_PYTHON=/Users/$USER/temp/build_python/python3.12/bin/python3.12 ./setup.sh` |
| `[venv] unusable: bin/python does not run ...; removing the existing copy and rebuilding` | The venv links to the user-built Python, which is gone or moved. Restore that directory, or let the script rebuild the venv (on a login node). |
| `[deps] were installed earlier but no longer import (scratch purge?); rebuilding the venv` | The stamp matched but the packages are gone or broken. The venv is recreated and pip runs again, which needs internet. |
| `[deps] installed, but some module name differs from its package name; later runs trust pip instead of importing` | Harmless, but the import check behind the previous entry is off until the names line up ([argon/setup-and-preflight.md](argon/setup-and-preflight.md#resources-and-their-health-checks)). |
| `pip failed. With --only-binary this means no wheel exists for this platform and Python; ...` | No `manylinux2014` wheel exists for some package. Find which with `pip download --only-binary=:all: --no-deps -d /tmp/wt <package>` in the activated venv. Then pin an older version that has a wheel, or allow a source build for one run with `PIP_INSTALL_ARGS='' ./setup.sh --force deps` (slow, and it usually fails on Argon's compilers). |

**Container image and models**

| Message | Cause and fix |
| --- | --- |
| `[sif] unusable: not a valid SIF image; removing the existing copy and rebuilding` | A truncated or corrupt image. The script deletes it, clears the Apptainer layer cache and pulls again. |
| `[sif] mksquashfs not found; ...`, `[sif] apptainer.conf pins mksquashfs; ...`, `[sif] <tool> accepts no cap options; ...` | The image conversion could not be capped, for the reason given, and proceeds with the tool's defaults. On a login node the limiter may kill it; pull from a `qlogin` session that has internet instead. |
| `<host> has no '<model>' (or it is gated). Check LOCAL_MODEL in llm_analysis.py (or MODEL=...).` | The `name:tag` does not exist on the registry, or, on `hf.co`, the repository needs a Hugging Face login, which `setup.sh` does not support. Check the spelling and the tag. |
| `<model> requires Ollama X, but the image has 0.24.0 ...` | The model's config declares a minimum Ollama version newer than the pinned image; nothing large was downloaded. Choose a build without that requirement, or, if the model is known to load on the image anyway, list it in `NLP_REQUIRES_VERIFIED` ([reference/models.md](reference/models.md#which-tags-load-on-0240)). Moving the image up with `NLP_OLLAMA_IMAGE` means CPU inference on driver-535 nodes. |
| `[model] <name>: its config says it requires Ollama X, but it is known to load on 0.24.0 (NLP_REQUIRES_VERIFIED)` | Informational: the model is on the verified list (by default `gpt-oss:20b`). |
| `[model] removing <manifest>: requires Ollama X, the image has 0.24.0` | Informational: a stored model that the pinned Ollama cannot run was deleted; its blobs are pruned next. |
| `[model] download interrupted (attempt N/5); resuming in 10 s` | Network trouble or a stall (curl gives up when the rate stays under 1 KB/s for 60 seconds). The download resumes where it stopped. A problem only if all five attempts fail. |
| `[model] checksum mismatch on <blob> (attempt N/5); downloading it again` | A corrupted blob was detected and deleted, and is downloaded again within the same five attempts. |
| `[model] blob <blob> could not be downloaded intact after 5 attempts. Re-run to try again.` | Run `./setup.sh` again; completed blobs are kept and the failing one resumes. |
| `[model] pruned N blob(s) that no manifest references` | Informational: weights that no stored model uses were deleted. |
| `the job requests a GPU ... but queue '<queue>' has no GPUs; it would never start.` | A warning when the job script is generated: `NLP_JOB_QUEUE` names a queue without GPUs while the GPU request is on. Use `NLP_JOB_QUEUE=UI-GPU`, or `NLP_JOB_GPU=0` for a CPU-only job. |

## The preflight

| Message | Cause and fix |
| --- | --- |
| `<env script> is missing or from an older setup.sh. Re-run <setup.sh> first ...` | `--preflight` needs an env script of the current version. Run a full `./setup.sh`, then retry. |
| `Login node: static checks only; inference waits for a compute node.` | Tier 0 ran. Repeat `./setup.sh` (or `--preflight`) inside `qlogin`. |
| `Not inside an SGE job: static checks only (NLP_ALLOW_INFERENCE=1 overrides this off-cluster).` | A host that is neither a login node nor inside a job. Use `qlogin`; set the variable only on a machine that is not the cluster. |
| `nlp_start_ollama: refusing on a login node (1 CPU / 16 GB cap). Use qlogin.` | Intended. Get an allocation. |
| `Ollama not answering after 180 s`, `Ollama died on startup; log follows`, `Ollama did not start; see the log above.` | Read the log it prints (`~/endoscopy-note-extraction-logs/ollama-*.log`). Common causes: a bad bind mount, a model directory that cannot be written, a container that cannot start under this Apptainer version. |
| `OLLAMA_HOST is not set`, `cannot reach http://127.0.0.1:<port>/api/tags`, `ollama default client -> ..., not ...` | No server, or the client is pointed elsewhere. The `ollama` client reads `OLLAMA_HOST` when it is created: run `nlp_start_ollama` first, which exports the variable and starts the server, then start Python. |
| `[...] not served (server has: ...)` | The server does not see a model: the model directory inside the container does not point at the fetched weights, or the weights are for a different tag. |
| `llm_analysis.LOCAL_MODEL is '<a>' but setup fetched '<b>'`, `llm_analysis.MODELS names [...] but setup fetched [...]` | The repository changed models after setup ran, or `MODEL=` was given. Run `./setup.sh` on a login node; it follows the repository. |
| `<model>: model blobs missing or truncated: [...]`, `<model>: no usable manifest at ...` | The model store is incomplete for a model the code wants. Run `./setup.sh` on a login node; it resumes the download. |
| `<model> call N: no response within 600s` | The model is on the CPU when a GPU was expected, is producing a very long output, or the node is contended. Read the placement line. Raise `NLP_PREFLIGHT_BUDGET` only if CPU inference is intended. |
| `<model>: Endoscopy == 0, expected 1` or `<model>: Colonoscopy == 1, expected 0` | The model misread the synthetic note on a field the note leaves no doubt about. Do not submit: a model that misses this will misclassify the corpus. |
| `<model>: output is not bare JSON, so the repair layer is doing work` | A warning. The call constrains the output to a JSON schema, so text around the JSON means the server is not enforcing the schema. Check the Ollama version in the image. Each unusable answer costs a full regeneration, up to five per note. |
| `... partly or fully on CPU, expect it to be slow` | Less than all of the model is in GPU memory on a node that has a GPU. Usually the driver is too old for the image, or the card is too small: see [The GPU](#the-gpu). |
| `loaded context N is smaller than the num_ctx M the repo asks for` | The server loaded the model with a smaller window than the program will request, so longer prompts would be truncated silently. Check the Ollama version and `NLP_CONTEXT_LENGTH`. |

## A batch job on Argon

| Message or symptom | Cause and fix |
| --- | --- |
| The job stays in `qw` indefinitely | Most likely a GPU request on a queue without GPU nodes (`NLP_JOB_QUEUE=UI` without `NLP_JOB_GPU=0`), or a card-type complex that no node offers. `qstat -j <JOB_ID>` shows the scheduler's messages. Regenerate the job script with the default queue, or submit with `-q UI-GPU`. |
| `Preflight failed; not starting app.py.` | The intended fail-fast. The lines above it name the problem; see [The preflight](#the-preflight). |
| `app.py stopped at ... with work left ...` | Normal for a job in a chain: the time limit was reached (`outcome   paused`). The next job, or `qsub ~/endoscopy-note-extraction.job --analyze`, resumes. |
| `app.py did not start: another run holds data.db` | See the first entry under [A run of `app.py`](#a-run-of-apppy). |
| `app.py exited 143 ...` | If the log shows `Stopped by SIGTERM.`, the job was evicted (on `all.q`) or deleted; resubmit, and the run resumes. Without that line, outside `all.q`, it is almost always the memory limit: check `qacct -j <JOB_ID>` for `maxvmem`, then request more slots (`NLP_JOB_SLOTS=16`, or `qsub -pe smp 16 ...`) or use `-q UI-HM`. |
| `app.py exited 137 ...` | SGE sent KILL: the walltime was reached before the stop margin took effect (a note ran very long; raise `NLP_STOP_MARGIN_MINUTES`), or TERM did not stop the job. At most the note in progress is lost; the next job resumes. |
| Several jobs in a row end within minutes | Something is persistently broken. Hold the chain (`qhold`), read the job logs, fix it, release (`qrls`). |
| How do I give the job more CPU? | `NLP_JOB_SLOTS=16 ./setup.sh` and resubmit, or `qsub -pe smp 16 ~/endoscopy-note-extraction.job ...`. Ollama uses the cores it sees for CPU inference, and nothing limits it to the requested slots. The returns diminish; measure with the preflight. |
| My results are gone after a few weeks | The scratch purge. Copy `output/` and `data.db` to durable storage after every run; `preserved/` is scratch too. If the venv vanished as well, `./setup.sh` rebuilds it. |

## The GPU

| Message or symptom | Cause and fix |
| --- | --- |
| `NVIDIA driver too old ... driver=535 required_driver="550 or newer"` in the Ollama log | The container's CUDA runtime is newer than the node's driver, so Ollama silently uses the CPU (0.30.11 and later) or crashes with `device kernel image is invalid` (0.30.0 to 0.30.10). The default image, 0.24.0, is the last release that works with driver 535, so the image was overridden or is stale. Pull the default again on a login node with `./setup.sh --force sif`, then run the preflight and read the placement line. |
| A model is on the CPU although the job has a GPU | Besides the driver, the card may be too small: the study models need 24 GB, and a 16 GB card does not hold them. Pin a card type with `NLP_JOB_GPU_TYPE` ([argon/running-jobs.md](argon/running-jobs.md#the-resource-request)). A context window larger than 8192 also pushes a model off the card. |
| `user overrode visible devices CUDA_VISIBLE_DEVICES=0` | Informational: the SGE GPU allocation sets `CUDA_VISIBLE_DEVICES`. It matters only if a GPU is expected and not found. |
