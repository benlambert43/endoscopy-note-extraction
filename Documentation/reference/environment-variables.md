# Environment variables

Every variable the program and its scripts read or set, in one place. Other pages name a variable where it matters and link here for its default.

On Argon, a variable exported in the shell that runs `qsub` reaches the job, because SGE imports the submitting environment by default (`-V`). For example: `NLP_PREFLIGHT_BUDGET=1200 qsub ~/endoscopy-note-extraction.job --analyze`.

## Read by the program (`app.py`), on any machine

| Variable | Default | Purpose |
| --- | --- | --- |
| `OLLAMA_HOST` | `http://127.0.0.1:11434` | Where the Ollama client connects. On a workstation the default is right. On Argon `nlp_start_ollama` sets it to a random loopback port. |
| `NLP_CONTEXT_LENGTH` | `8192` | The context window, in tokens, passed on every model call. It is part of every model's label, so changing it gives each model a new block of result columns. On Argon the same variable sets the window Ollama is started with ([models.md](models.md#the-context-window)). |
| `NLP_LLM_TIMEOUT` | `1800` | The longest silence, in seconds, from Ollama during one model call or model load before it counts as a failed call. The answer is streamed, so a slow model is never cut off while it is producing. |
| `NLP_HEARTBEAT_SECONDS` | `60` | Seconds between the `...` heartbeat lines a log gets during a long model call. |
| `NLP_PLAIN` | unset | `1` turns off the live panel in a terminal and gives the heartbeat lines instead. |
| `NLP_STOP_AFTER` | unset | The default for `--stop-after`. When it is exported, the Argon job script passes no limit of its own. |

## Read by `setup.sh` when it runs

| Variable | Default | Purpose |
| --- | --- | --- |
| `MODEL` | read from `llm_analysis.py` | `"name:tag [name:tag ...]"`: the models to fetch instead. Warns when it disagrees with the repository, since the program calls what the repository says. Names of the form `hf.co/<user>/<repo>:<quant>` are fetched from Hugging Face. |
| `NLP_REPO_URL` | `https://github.com/benlambert43/endoscopy-note-extraction.git` | Clone a fork or mirror instead. |
| `NLP_PYTHON` | detected | Path to a Python 3.10+ interpreter, tried first. Needed only for the first run: later runs find the interpreter through the venv. |
| `NLP_FAST_ROOT`, `NLP_BULK_ROOT` | `/scratch/Users/$USER`, then `/nfsscratch/Users/$USER` | The scratch directories for the repository and venv, and for the image and models. |
| `NLP_OLLAMA_IMAGE` | `docker://ollama/ollama:0.24.0` | The container image. 0.24.0 is the last release that uses a driver-535 GPU. A different image from the one recorded beside `ollama.sif` triggers a re-pull. |
| `NLP_REQUIRES_VERIFIED` | `gpt-oss:20b` | Space-separated models to fetch although their config requires a newer Ollama than the image, because they are known to load on it. Set it empty for none. |
| `PIP_INSTALL_ARGS` | `--only-binary=:all:` | Flags for `pip install`. An empty string permits source builds, which are slow and usually fail on Argon's compilers. |
| `NLP_JOB_QUEUE` | `UI-GPU` | The queue written into the job script. |
| `NLP_JOB_SLOTS` | `8` | The `-pe smp` slots written into the job script. |
| `NLP_JOB_HRT` | `24:00:00` | The walltime (`-l h_rt`) written into the job script. |
| `NLP_JOB_GPU` | `1` | Write `#$ -l ngpus=1` into the job script and `-l ngpus=1` into the `qlogin` command `setup.sh` prints. `0` or empty makes a CPU-only job; pair it with `NLP_JOB_QUEUE=UI`. |
| `NLP_JOB_GPU_TYPE` | unset | A card-type complex to pin as well (`#$ -l <complex>`; names from `qconf -sc`). Unset means any card on the queue. The study models need a 24 GB card. |
| `NLP_ALLOW_INFERENCE` | unset | `1` lets `setup.sh` and `nlp_start_ollama` run the live check outside an SGE job, for a machine that is not the cluster. It never overrides the login-node refusal. |
| `NLP_SETUP_LIB_ONLY` | unset | `1` makes `source setup.sh` load its functions and return before doing anything: for testing the shell functions. |
| `USER` | set by the shell or SGE | The HawkID in the scratch paths. Falls back to `id -un`. |
| `NSLOTS` | set by SGE | The number of threads the image conversion is capped to (1 outside a job). |

`setup.sh` itself exports `GIT_TERMINAL_PROMPT=0`, so a clone or pull can never hang on a credential prompt.

`migrate.sh` honours `NLP_FAST_ROOT`, `NLP_BULK_ROOT`, `NLP_CONTEXT_LENGTH` and `MODEL` the same way.

## Read when a job runs

| Variable | Default | Read by | Purpose |
| --- | --- | --- | --- |
| `NLP_STOP_MARGIN_MINUTES` | `45` | the job script | How long before the walltime the job stops starting notes. |
| `NLP_STOP_AFTER` | unset | `app.py` | See above. An exported value takes precedence over the job's own limit. |
| `NLP_ALWAYS_RUN` | unset | the job script | Skip the `--work-left` check and start Ollama even with nothing pending. |
| `NLP_SKIP_PREFLIGHT` | unset | the job script | Skip the preflight gate before `app.py`. Not recommended. |
| `NLP_PREFLIGHT_REPS` | `3`; the job uses `1` unless it is set | the preflight | Live calls per model. |
| `NLP_PREFLIGHT_BUDGET` | `600` | the preflight | Seconds allowed for each live call. |
| `NLP_CONTEXT_LENGTH` | `8192` | the env script and `app.py` | See above. |
| `NLP_QUIET` | unset; the job and `setup.sh` set `1` | the env script | Suppress the banner the env script prints when sourced. |
| `NLP_COLOR` | unset | the preflight | `1` forces colour when stdout is not a terminal. |

## Set by `~/endoscopy-note-extraction-env.sh`

Exported when it is sourced: `NLP_ENV_VERSION=2`, `NLP_REPO_DIR`, `NLP_VENV_DIR`, `NLP_SIF`, `NLP_MODELS_DIR`, `NLP_MODEL` (the first model), `NLP_MODELS` (all of them, space-separated), `NLP_PREFLIGHT`, `NLP_LOG_DIR`, `APPTAINER_CACHEDIR`, `APPTAINER_TMPDIR` and `PYTHONUNBUFFERED=1`. The last is there because stdout in a job is a pipe or a file, where Python would otherwise buffer it whole and the log would go silent while a model loads.

Set by `nlp_start_ollama`: `OLLAMA_HOST` (exported), `NLP_OLLAMA_PID` and `NLP_OLLAMA_LOG`. A job therefore always uses its own server, whatever `OLLAMA_HOST` the submitting shell had.

It also defines the functions `nlp_has_gpu`, `nlp_start_ollama`, `nlp_stop_ollama` and `nlp_preflight [tier]`, described in [argon/setup-and-preflight.md](../argon/setup-and-preflight.md#the-env-script).

## Set inside the Ollama container

| Variable | Value | Why |
| --- | --- | --- |
| `OLLAMA_MODELS` | `/models` | The image's default, `/root/.ollama/models`, is not writable for an unprivileged Apptainer user. The scratch model store is bind-mounted at `/models`. |
| `OLLAMA_HOST` | `127.0.0.1:<port>` | Loopback only, on a port chosen at random per job to avoid collisions with other users on the node. |
| `OLLAMA_KEEP_ALIVE` | `-1` | Keeps the model loaded for the whole pass. Reloading a 17 GB model for every note would dominate the runtime. |
| `OLLAMA_MAX_LOADED_MODELS` | `1` | One model resident at a time: the models run one after another, and no two fit the A10 together. |
| `OLLAMA_CONTEXT_LENGTH` | `NLP_CONTEXT_LENGTH`, default 8192 | With no VRAM detected Ollama would pick 4096. |

Ollama's own default of one request at a time matches the program, which sends one note at a time. Nothing limits the server's threads to the slots the job requested ([project/backlog.md](../project/backlog.md), B26).

## Set by SGE inside a job

`JOB_ID`, `JOB_NAME`, `NSLOTS`, `PE_HOSTFILE`, `SGE_TASK_ID` (array jobs) and `TMPDIR`. `setup.sh` and the env script use `JOB_ID` or `PE_HOSTFILE` to recognise that they are inside an allocation; the run lock records `JOB_ID`.
