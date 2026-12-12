# Workstation setup

How to install the program on a Windows, macOS or Linux machine. For the Argon cluster use [argon/quick-start.md](argon/quick-start.md) instead: Argon needs a container and a different install path.

## 1. Prerequisites

| Need           | Detail                                                                                     |
| -------------- | ------------------------------------------------------------------------------------------ |
| Python         | 3.12.16 is what the study uses (`.python-version`); 3.10 or newer runs                     |
| Ollama         | Serves the models locally; the version depends on the models ([step 4](#4-install-ollama)) |
| Disk           | About 47 GB for the study models, about 12 GB for the stand-ins                            |
| GPU (optional) | 24 GB of VRAM holds each study model; 8 GB holds each stand-in                             |

## 2. Install Python and get the project

With pyenv (macOS, Linux), `pyenv install 3.12.16`; the repository's `.python-version` selects it inside the project directory. On Windows, install Python 3.12 from https://www.python.org/downloads/windows/ and tick "Add Python to PATH".

Clone or copy the repository to a local directory. Run every command below from that directory: the program creates `data.db` and `output/` in the current directory.

## 3. Create the virtual environment

macOS or Linux:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Windows (PowerShell):

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

If PowerShell answers `.venv\Scripts\Activate.ps1 cannot be loaded`, allow local scripts once and activate again:

```powershell
Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
```

`requirements.txt` pins `ollama` (the client) and `rich` (the log and live panel), with `ollama`'s dependencies `httpx` and `pydantic`, to the versions of the Argon environment, so a workstation matches the cluster ([development/guidelines.md](development/guidelines.md#dependencies)). `.vscode/settings.json` points VS Code at `.venv`.

## 4. Install Ollama

Download it from https://ollama.com, or on macOS or Linux:

```bash
curl -fsSL https://ollama.com/install.sh | sh
```

Ollama needs internet only to download models. It serves on `127.0.0.1:11434`, the client's default, so `OLLAMA_HOST` need not be set.

One machine holds one Ollama version at a time, and the version depends on the models you will run:

| You want to run                              | Install                                                                               |
| -------------------------------------------- | ------------------------------------------------------------------------------------- |
| The study models, exactly as Argon runs them | Ollama 0.24.0: `curl -fsSL https://ollama.com/install.sh \| OLLAMA_VERSION=0.24.0 sh` |
| The study models, without matching Argon     | Any current release                                                                   |
| The stand-ins (`--location local`)           | A current release, 0.30.5 or newer (`gemma4:e4b-it-qat` requires it), not 0.24.0      |

Why Argon is pinned to 0.24.0 is explained in [reference/models.md](reference/models.md#the-ollama-version-is-fixed-by-argons-gpu-driver).

## 5. Pull the models

The study models. The exact tags matter: the default `gemma4:26b` tag, for one, does not load on Ollama 0.24.0.

```bash
ollama pull mistral-small3.2:24b-instruct-2506-q4_K_M
ollama pull gemma4:26b-a4b-it-q4_K_M
ollama pull gpt-oss:20b
```

Or the stand-ins, for a quick test of the pipeline:

```bash
ollama pull ministral-3:3b-instruct-2512-q4_K_M
ollama pull gemma4:e4b-it-qat
ollama pull nemotron-3-nano:4b
```

`MODELS` and `LOCAL_MODELS` in `llm_analysis.py` are the authority for both lists; [reference/models.md](reference/models.md) describes each model.

## 6. Check the install, then run

```bash
python app.py
```

With no options the program prints its help text and a status report: whether Ollama is reachable, whether each model is pulled, what `data.db` holds, and whether the exports exist. Add `--location local` to check the stand-ins instead. Then:

```bash
python app.py --analyze --csv ./notes.csv
```

The options and everything a run prints are in [command-line.md](command-line.md).

## Differences from Argon

- **There is no preflight gate.** On Argon, `setup.sh` proves every model works before a job starts. On a workstation a model that is not pulled is skipped, and a server that stops answering stops the run after three failed calls, but nothing tests the models' answers up front. Read the `load` line and the first few note lines of a run before trusting it.
- **A model that does not fit the GPU is slow, not broken.** The `load` line says where the server put each model (`100% GPU`, or a CPU share). On a card smaller than 24 GB the study models spill to the CPU and take minutes per note.
- **The context window is the same**: the program passes it (`NLP_CONTEXT_LENGTH`, default 8192 tokens) on every call, so Ollama's own default never applies.
