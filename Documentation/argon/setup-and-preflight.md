# `setup.sh` and the preflight gate

Reference for the script that builds and repairs the Argon install, the scripts it generates, and the check that proves the models work before a job is submitted. The short path through all of this is [quick-start.md](quick-start.md); the facts about the cluster that explain the design are in [cluster-environment.md](cluster-environment.md).

## What it is

`setup.sh` is a re-runnable installer. Run it from any node; it does what that node allows.

| Node | What `./setup.sh` does |
| --- | --- |
| Login node | Clone, venv, pip, container image, model download, then static checks only. It never runs an Ollama process, or `apptainer exec` at all, on a login node. |
| Inside `qlogin` or `qsub` | The same build steps for anything missing, if the node has internet (most compute nodes do not), then a live check of every model. |

It is safe to run again at any time: every resource is health-checked first (healthy ones are skipped, broken ones rebuilt, absent ones created), downloads resume where they stopped, and a second concurrent run is refused by a lock.

## Modes

| Command | Run on | Effect |
| --- | --- | --- |
| `./setup.sh` | any node | Build or repair whatever is missing or broken, rewrite the generated scripts, then run the preflight at the highest tier the node allows. |
| `./setup.sh --preflight` | any node | Check an existing install and run the preflight; build nothing. Refuses if a resource is not healthy, or if `~/endoscopy-note-extraction-env.sh` is missing or of another version. |
| `./setup.sh --status` | any node | Report the repository, venv, image and models as `healthy`, `broken` (with the reason) or `absent`; whether the three generated scripts exist; whether a setup run holds the lock; whether `preserved/` holds data. Changes nothing, runs no model. |
| `./setup.sh --force NAME` | login node | Rebuild one resource unconditionally: `repo`, `venv`, `deps`, `sif`, `model` or `all`. Repeatable; `--force=NAME` also works. |
| `./setup.sh --clean [-y]` | login node | Move user data aside to `preserved/`, then delete the repository, venv, preflight script, image, model store and Apptainer caches. Asks for a typed `yes`; `-y` or `--yes` skips the question and is required without a terminal. Leaves the job script, the env script, the logs and `preserved/` alone. |
| `./setup.sh --help` | any node | Print the usage text, including the environment overrides. |

The environment variables that tune it are in [reference/environment-variables.md](../reference/environment-variables.md#read-by-setupsh-when-it-runs).

**Deploying a code change.** The Argon checkout is a clone of `github.com/benlambert43/endoscopy-note-extraction` (`NLP_REPO_URL` points it at a fork or mirror). Develop locally, push to `main`, then run `./setup.sh` on a login node, which fast-forwards the checkout and fetches whatever the new code needs. Do not edit files in the Argon checkout: a modified working tree blocks the pull.

## Moving an install made under the name `nlp-study`

Installs made before the project was renamed keep their files under `nlp-study`: `SCRATCH/nlp-study`, `SCRATCH/nlp-study-assets`, `~/nlp-study-logs`, `~/nlp-study.job` and `~/nlp-study-env.sh`. `setup.sh` and `migrate.sh` look only for the names in [cluster-environment.md](cluster-environment.md#where-everything-lives), so they would build a fresh install beside the old one and download the models again. Move the old one once, on a login node, with no job queued or running (`qstat -u $USER`):

```bash
for r in /scratch/Users/$USER /nfsscratch/Users/$USER; do
  for d in nlp-study nlp-study-assets; do
    if [ -d "$r/$d" ] && [ ! -e "$r/${d/nlp-study/endoscopy-note-extraction}" ]; then mv "$r/$d" "$r/${d/nlp-study/endoscopy-note-extraction}"; fi
  done
done
if [ -d ~/nlp-study-logs ] && [ ! -e ~/endoscopy-note-extraction-logs ]; then mv ~/nlp-study-logs ~/endoscopy-note-extraction-logs; fi
rm -f ~/nlp-study.job ~/nlp-study-env.sh
cd /nfsscratch/Users/$USER/endoscopy-note-extraction/repo
git remote set-url origin https://github.com/benlambert43/endoscopy-note-extraction.git
git fetch origin && git reset --hard origin/main
```

The checkout has to be pointed at the current repository and reset to it, because the repository it was cloned from is gone and its history is not shared with this one, so `setup.sh` cannot fast-forward it. The reset changes tracked files only; `notes.csv`, `data.db` and `output/` are untracked and stay. An install still on 2.0 now goes through [migration-2.0-to-2.1.md](migration-2.0-to-2.1.md#the-procedure) from step 1. Then rebuild the venv, which records its own absolute path and stops working once moved, and let `setup.sh` write the new job and env scripts:

```bash
./setup.sh --force venv
```

The image and the model store do not depend on their path and are kept.

## Resources and their health checks

| Resource | Healthy when |
| --- | --- |
| `repo` | It is a git checkout with a valid `HEAD` and no tracked file missing from the working tree (a missing tracked file means an interrupted checkout). |
| `venv` | `bin/python` runs, reports the same major and minor version as the selected interpreter, and `bin/activate` exists. |
| `deps` | The stamp matches the SHA-256 of `requirements.txt`, and every requirement imports by name. If the stamp matches but the packages no longer import (a scratch purge), the venv is rebuilt. |
| `sif` | The image file exists, is at least 100 MB, `apptainer sif list` can parse it (which executes nothing, so it is safe on a login node), and it was pulled from the image now selected. |
| `model` | For each model the code asks for: the manifest for the exact `name:tag` exists, every blob it lists exists at the listed size, and its config does not require a newer Ollama than the image. |

Building or updating `repo`, `sif`, `model` or `deps` needs outbound HTTPS. Without it the script stops with `[<name>] has to be built or updated, but this node has no outbound internet` **before destroying anything**. A node on which everything is healthy needs no network, so every mode runs on a compute node without internet.

pip runs again only when `requirements.txt` changes, when the requirements stop importing, or with `--force deps`. A package installed by hand in the venv is not noticed and is lost when the venv is rebuilt: put every dependency in `requirements.txt`.

**The dependency stamp** holds the hash and the word `check` or `nocheck`. `check` means that importing each requirement by its package name is a valid health test, which is true for this repository. A package whose module name differs from its package name (`PyYAML` and `yaml`, say) flips the stamp to `nocheck`, and later runs trust pip instead of importing, which turns off the rebuild-after-purge safety net until the names line up.

## What a full run does, in order

1. **Environment.** Requires `git`, `curl`, `apptainer` and `sha256sum`. Says what kind of node this is. Probes outbound HTTPS to GitHub; failure is a warning that switches the run to offline. Deletes setup transcripts older than 30 days.
2. **Scratch layout.** Probes `/scratch/Users/$USER` then `/nfsscratch/Users/$USER` for a writable directory, separately for the repository and venv and for the image and models. Takes the setup lock. Removes entries older than an hour from the Apptainer temporary directory (leftovers of an interrupted pull can be several gigabytes). On a login node, kills any `ollama serve` the user has running from this install's image. Reads the model names from `llm_analysis.py` if the repository exists.
3. **Repository.** Clones it, or, when it is healthy and the node is online, fast-forwards it (`git pull --ff-only`). A working tree with local modifications is left alone with a warning. Warns if `preserved/` holds data from earlier runs. Stops if no model name can be read and `MODEL` is not set.
4. **Python.** Tries `module load` for the wanted version (harmless when none exists), then probes, in order: `$NLP_PYTHON`, the interpreter an existing venv was built from, the version in `.python-version`, then `python3.13`, `python3.12`, `python3.11`, `python3.10`, `python3`. Needs 3.10 or newer; warns when the version found is not the pinned one.
5. **Virtual environment and dependencies.** As in the table above. pip runs with `--only-binary=:all:` by default, so a missing wheel fails fast with the package name instead of a long failed compile.
6. **Container image.** [Below](#the-container-image). Warns if the image's Ollama version is unknown or newer than 0.24.0.
7. **Models.** [Below](#the-models).
8. **Generated scripts.** Writes the preflight script, `~/endoscopy-note-extraction-env.sh` and `~/endoscopy-note-extraction.job`.
9. **Preflight** at the highest tier the node allows. A failure stops the run but leaves the build intact.
10. **Summary**, with the next step: after a live check it is `qsub`; after static checks it is `qlogin` and `./setup.sh` again.

Every run is transcribed to `~/endoscopy-note-extraction-logs/setup-<timestamp>.log`. Ctrl-C or TERM exits 130. However the script ends, it kills a download in progress, stops any Ollama it started, and releases the lock.

**The setup lock.** One builder at a time per scratch tree, because two concurrent runs would append to the same partial downloads. The lock is the directory `.setup.lock/` under the project root (creating a directory is atomic, on NFS too); its `owner` file holds the host, pid and start time. A lock whose owner is a dead process on the same host, or that is older than six hours, is stale and taken over. `migrate.sh` uses the same lock.

**User data during a rebuild.** `notes.csv`, `data.db` and `output/` live inside the repository directory and are PHI, so that directory is never simply deleted. Before it is destroyed, every `*.csv`, `*.db`, `*.db.backup`, `*.db-journal`, `*.sqlite` and `*.sqlite3` file and the `output/` directory are moved to `preserved/<timestamp>/`. After a successful re-clone they are moved back, except a file that the fresh checkout already has under the same name, which stays in `preserved/` with a warning. `--clean` only moves them aside; it never restores.

## The container image

The image is pulled to `ollama.partial.sif` and renamed to `ollama.sif` on success, so an existing `ollama.sif` is always a complete one. The reference it was pulled from is recorded beside it in `ollama.sif.image`: selecting a different image (`NLP_OLLAMA_IMAGE`) means a re-pull, except offline, where the existing image is kept with a warning. The image's Ollama version is read from the tag it was pulled under; it is unknown for `latest` or a digest.

**Capping the conversion.** `apptainer pull` converts the image with `mksquashfs`, whose defaults (every CPU, a quarter of the RAM) break the login-node limit, and Apptainer 1.3 has no option for this on pull. Apptainer resolves `mksquashfs` through `PATH` unless `apptainer.conf` pins a path, so `setup.sh` writes a wrapper, `endoscopy-note-extraction-assets/bin/mksquashfs`, that runs the real tool with caps and puts it first on `PATH` for the pull:

- `-processors` set to the job's slots (1 outside a job), when the tool supports it;
- `-mem 2G` when the tool supports it; otherwise bounded queue sizes (`-read-queue 64 -write-queue 256 -fragment-queue 64`), because older squashfs-tools, such as 4.3 on CentOS 7, reject `-mem`, and an unknown option fails the whole pull.

The pull proceeds uncapped, with a warning, when the real `mksquashfs` cannot be found, when it accepts none of these options, or when `apptainer.conf` pins `mksquashfs path`. On a login node an uncapped pull may be killed by the limiter; pulling from a `qlogin` session that has internet avoids that.

## The models

`setup.sh` does not hard-code the models. It reads `LOCAL_MODEL` and the `MODELS` block from `llm_analysis.py` and fetches every model in the list ([reference/models.md](../reference/models.md#how-the-list-is-defined-and-how-to-change-it) has the rules that keep that block readable).

**Names** parse as Ollama parses them: `gpt-oss:20b` is `registry.ollama.ai/library/gpt-oss:20b`, and `hf.co/<user>/<repo>:<quant>` is served by Hugging Face over the same protocol. A gated Hugging Face repository needs a login, which `setup.sh` does not support.

**Download.** The models are fetched with curl straight from the registry into Ollama's own on-disk layout, so no Ollama process ever runs on the login node, and the server sees the models on its first start.

1. The manifest is downloaded to a `.partial` name.
2. The config blob, a few hundred bytes, is fetched first and checked against the image's Ollama version. If the model requires a newer Ollama and is not listed in `NLP_REQUIRES_VERIFIED`, the script stops before downloading any weights.
3. Each blob is downloaded single-threaded with resume. A transfer under 1 KB/s for 60 seconds fails and is retried instead of hanging. Progress is printed every 30 seconds. The size is checked and the SHA-256 verified; a mismatch deletes the blob and downloads it again. Five attempts per blob.
4. The manifest is moved into place last, so **its presence means every blob is complete**.

Blobs that are already complete are reused. `--force model` wipes the blob directory once, before the models are fetched, since they share the store.

**Tidying the store.** Before fetching, any stored model, the repository's or not, whose config requires a newer Ollama than the image loses its manifest (only when the image's version is known). Before and after fetching, blobs that no manifest references are deleted. A model the code no longer lists keeps its manifest and weights as long as it loads on the image.

## The generated scripts

All three are written atomically (to a temporary file, then renamed), so a job that sources one never sees it half written. They are **regenerated on every setup run: do not edit them by hand**. Tune the job through the `NLP_JOB_*` variables and run `./setup.sh` again, or pass options to `qsub`.

- **The job script**, `~/endoscopy-note-extraction.job`, is what `qsub` runs: [running-jobs.md](running-jobs.md#what-a-job-does).
- **The preflight script**, `nlp-preflight.py` next to the repository on scratch, is [the gate below](#the-preflight-gate).
- **The env script**, `~/endoscopy-note-extraction-env.sh`, is described next.

### The env script

`~/endoscopy-note-extraction-env.sh` is the single definition of how Ollama is started and stopped. The job script, `setup.sh --preflight` and interactive sessions all source it. Sourcing it exports the paths ([reference/environment-variables.md](../reference/environment-variables.md#set-by-endoscopy-note-extraction-envsh)), changes to the repository directory, activates the venv, and defines:

| Function | What it does |
| --- | --- |
| `nlp_start_ollama` | Starts a private Ollama server for this shell or job. Refuses on a login node, and outside an SGE job unless `NLP_ALLOW_INFERENCE=1`. Picks a free loopback port and exports `OLLAMA_HOST`; runs `ollama serve` in the container, with `--nv` only if `nvidia-smi -L` succeeds; logs to `~/endoscopy-note-extraction-logs/ollama-<JOB_ID>.log`; waits up to 180 seconds for the server to answer. If a server it started is still alive, it reports that and returns. |
| `nlp_stop_ollama` | Stops that server: TERM, then KILL after 10 seconds. |
| `nlp_preflight [tier]` | Runs the preflight for every model in `NLP_MODELS`. Tier 1, the default, needs `nlp_start_ollama` first; `nlp_preflight 0` runs the static checks. |
| `nlp_has_gpu` | Whether `nvidia-smi` sees a GPU. |

The script carries `NLP_ENV_VERSION=2`. `setup.sh --preflight` refuses an env script with a different version, so a full `./setup.sh` run is required after an upgrade that changes it.

## The preflight gate

The program records a failed model call for a note and continues, and stops a pass only after three failures in a row. That catches a wrong endpoint or a missing model, but not a model that loads and then never gives a usable answer: such a job runs for its whole walltime and hands back a complete-looking table in which every answer failed, with exit status 0. The preflight turns that into a loud failure before the job starts.

### Tiers

| Tier | Where it runs | What it checks |
| --- | --- | --- |
| 0 | Anywhere, login nodes included. Seconds. No Ollama process. | The repository's modules and the `ollama` and `rich` packages import. The model names in `llm_analysis.py` are the ones setup fetched. Every model's manifest exists and every blob is present at the right size. The repository directory and `output/` are writable. It also reports the context window in use, the note length it cuts at, and, when `notes.csv` is staged, how many of its notes exceed that and will be shortened. |
| 1 | Inside an SGE job, after `nlp_start_ollama` | Tier 0, then: `OLLAMA_HOST` is set, the server answers, it serves every model, and the `ollama` client points at it. Then, for each model in turn: real calls through the program's own model call on a synthetic, PHI-free note, each under a time budget; where the server placed the model; and spot checks of the extracted fields. Last, the time per note for each model and a projection for the run. |

### What tier 1 expects of each model

The synthetic note documents an upper endoscopy with an Olympus H190 gastroscope, four biopsies from the duodenal bulb and second portion, no colonoscopy, and a gastroenterology fellow assisting.

| Check | A miss is |
| --- | --- |
| `Endoscopy` is 1 and `Colonoscopy` is 0 | A **failure**: unambiguous in the note, and a model that misses it will misclassify the corpus |
| `DuodenalBiopsiesTaken` is 1, `NumberOfDuodenalBiopsies` is 4, `FellowPresent` is 1 | A warning: sensitive to phrasing; review before trusting the run |
| `ScopeType` contains `H190` | A warning |
| The raw output is bare JSON | A warning: the server is not enforcing the schema, so the repair step is doing work and retries will cost time |
| The model is 100% on the GPU | A warning that it is partly or fully on the CPU and will be slow (no warning on a node with no `nvidia-smi`) |
| The server loaded the model with at least the context window the program asks for | A **failure**: longer prompts would be truncated silently |
| A response within the budget | A **failure** |

It then prints the seconds per note for each model and for all of them together, and the projected hours for 100 notes, 1,000 notes and the real number of rows in `notes.csv`. It warns when the models together take more than a minute per note, which means they are not on a GPU.

The result is `PREFLIGHT PASSED`, with the number of warnings, or `PREFLIGHT FAILED` with each problem listed. Do not submit until it passes at tier 1.

### Defaults

| Where it runs | Calls per model | Budget per call |
| --- | --- | --- |
| `./setup.sh` inside `qlogin`, `./setup.sh --preflight`, `nlp_preflight` | 3 (`NLP_PREFLIGHT_REPS`) | 600 s (`NLP_PREFLIGHT_BUDGET`) |
| Inside `~/endoscopy-note-extraction.job` | 1 | 600 s |

On a CPU node a large model can exceed 600 seconds for one call. Raise `NLP_PREFLIGHT_BUDGET` only when CPU inference is intended.

### Running it directly

```bash
python /nfsscratch/Users/$USER/endoscopy-note-extraction/nlp-preflight.py --repo /nfsscratch/Users/$USER/endoscopy-note-extraction/repo --model mistral-small3.2:24b-instruct-2506-q4_K_M --model gemma4:26b-a4b-it-q4_K_M --model gpt-oss:20b --models-dir /nfsscratch/Users/$USER/endoscopy-note-extraction-assets/ollama-models --tier 1 --reps 3 --budget 600 --notes 5000
```

`--model` is given once per model, in run order. For tier 1, `OLLAMA_HOST` must already be exported and a server listening; `nlp_start_ollama` does both. `--notes` overrides the row count used for the projection.
