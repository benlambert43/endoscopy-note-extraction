# The Argon environment

The facts about the University of Iowa Argon cluster that shape how the program is installed and run there: the machines, their limits, the filesystems, the GPUs, and where every file lives. The procedures built on them are [quick-start.md](quick-start.md), [setup-and-preflight.md](setup-and-preflight.md) and [running-jobs.md](running-jobs.md).

The observations are from the Argon session of 2026-09-14. The cluster may have changed since; `./setup.sh` prints what it finds on every run.

## Hosts and tooling

| Item                | Value                                                                                                  |
| ------------------- | ------------------------------------------------------------------------------------------------------ |
| C library and shell | glibc 2.17, Bash 4.2                                                                                   |
| git                 | 1.8.3.1, which has no `git -C <path>`, so the scripts `cd` in a subshell instead                       |
| Apptainer           | 1.3.2: runs the Ollama container unprivileged; has no option for limiting the image conversion on pull |
| curl, sha256sum     | System versions: used for health checks, model downloads and checksum verification                     |
| Scheduler           | SGE (Sun Grid Engine): `qsub`, `qlogin`, `qstat`, `qdel`, `qacct`                                      |
| `HOME`              | `/Users/$USER`                                                                                         |

**Python.** Argon's environment modules offer only `python/3.8.8` variants. The program needs 3.10 or newer, so it uses a user-built Python 3.12 at `/Users/$USER/temp/build_python/python3.12/bin/python3.12`; the venv reports 3.12.16, which `.python-version` pins. `setup.sh` reads only the major and minor version from that file, so any 3.12.x satisfies it. If the user-built directory moves, the venv is detected as broken and rebuilt.

**Ollama runs in a container** because its upstream binary needs glibc 2.27 or newer. `setup.sh` pulls the Docker image into an Apptainer image file, `ollama.sif`, which carries its own userland, and runs `ollama serve` from it.

**Nothing is installed centrally**, so the cluster's licence review for central software does not apply: Python is a user build in `$HOME`, and the venv, the container image and the model weights are on scratch.

## The two kinds of node

|                   | Login node                                                                                                                 | Compute node                             |
| ----------------- | -------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------- |
| How you get there | `ssh`                                                                                                                      | `qlogin` (interactive) or `qsub` (batch) |
| Internet          | yes                                                                                                                        | usually not                              |
| Limit             | Each user is capped at 100% of one logical CPU and 16 GB of memory; the largest process is killed when the cap is exceeded | What the job requested                   |
| Use it for        | Cloning, pip, pulling the container image, downloading model weights, submitting jobs, static checks                       | Anything that runs a model               |

So the workflow has two halves:

- **Build on a login node.** These steps need internet and are light on CPU.
- **Run models only inside an SGE allocation.** `nlp_start_ollama` refuses to start on a host whose name contains `login`, and refuses outside an SGE job unless `NLP_ALLOW_INFERENCE=1` is set, which is meant for machines that are not the cluster.

The one heavy step on a login node is converting the container image during `apptainer pull`; `setup.sh` caps it ([setup-and-preflight.md](setup-and-preflight.md#the-container-image)).

## Scratch filesystems

| Mount           | State                                                                    | Used for                                                                   |
| --------------- | ------------------------------------------------------------------------ | -------------------------------------------------------------------------- |
| `/scratch`      | Not mounted on the nodes seen                                            | Nothing; it is the first candidate `setup.sh` tries, and is skipped        |
| `/nfsscratch`   | NFSv3, 229 TB free of 284 TB; visible from login and compute nodes alike | The repository, the venv, the container image, the model weights, the lock |
| `/localscratch` | Node-local XFS, not shared between nodes                                 | Not used by this project                                                   |

**Scratch is purged on a schedule.** Results in `repo/output/` and the database must be copied to durable storage after each run; `preserved/` is scratch too. If the venv disappears in a purge, `./setup.sh` notices that the dependencies no longer import and rebuilds it.

Because `/nfsscratch` is NFS, the database uses SQLite's rollback journal rather than WAL, and one run at a time is enforced by a lock file rather than by SQLite's own locking ([command-line.md](../command-line.md#stopping-resuming-and-long-runs)).

## GPUs

The GPU nodes seen on the `UI-GPU` queue carry an NVIDIA A10 (24 GB) with **NVIDIA driver 535**. Current Ollama releases need driver 550 or newer and fall back to the CPU on these nodes, so `setup.sh` pins the container to Ollama 0.24.0, the last release whose CUDA build uses a driver-535 GPU ([reference/models.md](../reference/models.md#the-ollama-version-is-fixed-by-argons-gpu-driver)).

GPU use needs three things to line up: a GPU queue, a GPU request (`-l ngpus=1`, and a card-type complex if you need a particular card), and a node driver the container accepts. The generated job supplies the first two by default. Whether a model actually landed on the GPU is what the preflight's placement line says; always read it.

## Where everything lives

`setup.sh` derives every path from the user name and the scratch root it finds. `SCRATCH` below is `/nfsscratch/Users/$USER` and `HOME` is `/Users/$USER`, where `$USER` is the account's HawkID.

| What                                                                       | Path                                                                                                                                   |
| -------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| Repository checkout: the working directory of every run                    | `SCRATCH/endoscopy-note-extraction/repo`                                                                                               |
| Notes input (PHI)                                                          | `SCRATCH/endoscopy-note-extraction/repo/notes.csv`                                                                                     |
| Database, its backup and its lock (PHI)                                    | `SCRATCH/endoscopy-note-extraction/repo/data.db`, `data.db.backup`, `data.db.lock`                                                     |
| Exports (PHI)                                                              | `SCRATCH/endoscopy-note-extraction/repo/output/`                                                                                       |
| Virtual environment                                                        | `SCRATCH/endoscopy-note-extraction/venv`                                                                                               |
| Dependency stamp: the hash of `requirements.txt` plus `check` or `nocheck` | `SCRATCH/endoscopy-note-extraction/venv/.requirements.sha256`                                                                          |
| Generated preflight script                                                 | `SCRATCH/endoscopy-note-extraction/nlp-preflight.py`                                                                                   |
| Setup lock: its `owner` file holds host, pid and start time                | `SCRATCH/endoscopy-note-extraction/.setup.lock/`                                                                                       |
| User data moved aside by `--clean`, a rebuild or a migration (PHI)         | `SCRATCH/endoscopy-note-extraction/preserved/<timestamp>/`                                                                             |
| Container image, and the image reference it was pulled from                | `SCRATCH/endoscopy-note-extraction-assets/ollama.sif`, `ollama.sif.image` (a pull in progress: `ollama.partial.sif`)                   |
| Model store, bound to `/models` inside the container                       | `SCRATCH/endoscopy-note-extraction-assets/ollama-models`, holding `manifests/<host>/<namespace>/<name>/<tag>` and `blobs/sha256-<hex>` |
| Apptainer cache and temporary directory                                    | `SCRATCH/endoscopy-note-extraction-assets/apptainer-cache`, `apptainer-tmp`                                                            |
| Generated `mksquashfs` wrapper                                             | `SCRATCH/endoscopy-note-extraction-assets/bin/mksquashfs`                                                                              |
| Generated job script                                                       | `HOME/endoscopy-note-extraction.job`                                                                                                   |
| Generated environment script                                               | `HOME/endoscopy-note-extraction-env.sh`                                                                                                |
| Job log, stdout and stderr together                                        | `HOME/endoscopy-note-extraction-logs/endoscopy-note-extraction.o<JOB_ID>`                                                              |
| Ollama server log                                                          | `HOME/endoscopy-note-extraction-logs/ollama-<JOB_ID>.log` (`ollama-<pid>.log` outside a job)                                           |
| Setup transcripts, deleted after 30 days                                   | `HOME/endoscopy-note-extraction-logs/setup-<YYYYMMDD-HHMMSS>.log`                                                                      |
| Migration transcripts                                                      | `HOME/endoscopy-note-extraction-logs/migrate-<YYYYMMDD-HHMMSS>.log`                                                                    |
