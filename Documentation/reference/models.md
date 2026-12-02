# Models

Which models the program calls, how the list is defined, and the constraints any model must meet. Why these were chosen, and which candidates were rejected, is in [project/model-evaluation.md](../project/model-evaluation.md).

`MODELS` and `LOCAL_MODELS` in `llm_analysis.py` are the authority. If this page and that file disagree, the file is right.

## The study models

Every note is sent to all three, in this order, each with the same 8192-token context window so that every model sees the same notes. They run one after another: each fits a 24 GB GPU on its own with its cache, and no two fit together.

| Order | Ollama name | What it is | Weights | Loaded at 8K | Licence | `think` |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | `mistral-small3.2:24b-instruct-2506-q4_K_M` | Mistral Small 3.2 24B instruct, dense, Q4_K_M | 15.2 GB | about 17.7 GB | Apache 2.0 | `False` |
| 2 | `gemma4:26b-a4b-it-q4_K_M` | Gemma 4 26B mixture of experts (3.8B active), Q4_K_M | 18.0 GB | about 20 GB | Apache 2.0 | `False` |
| 3 | `gpt-oss:20b` | OpenAI gpt-oss 20B mixture of experts (3.6B active), MXFP4 | 13.8 GB | about 15 GB | Apache 2.0 | `"low"` |

About 47 GB of disk in all. The exact tags are pinned because the library has re-pointed default tags before.

- **`mistral-small3.2:24b-instruct-2506-q4_K_M`** is the value of `LOCAL_MODEL`. Its registry build declares no minimum Ollama version and has vision merged into the weights file, and the tag was published for Ollama 0.9 and never re-published, so it meets the conditions for loading on Ollama 0.24.0. Model blob digest as of 2026-10-16: `sha256:41a5b0c36a28...`.
- **`gemma4:26b-a4b-it-q4_K_M`**: this exact tag has vision merged into its weights file and requires only Ollama 0.20, so it loads on 0.24.0, which the default `gemma4:26b` tag does not. Model blob digest as of 2026-10-13: `sha256:7121486771cb...`.
- **`gpt-oss:20b`** is a reasoning model. Its registry config says it requires Ollama 0.30.0, which 0.24.0 ignores; it was load-tested on a 0.24.0 build on 2026-10-13 and runs. Config blob: `sha256:e103573196b6...`.

**Not yet confirmed.** The first model's load on Ollama 0.24.0 and the GPU path on driver 535 have not been seen working on Argon, and the loaded sizes above are computed from the weights files' headers, not measured. The tier 1 preflight shows all three: read each model's placement line. [project/backlog.md](../project/backlog.md#verification-still-owed) tracks these checks.

### The `think` setting

`think` goes to Ollama as it is.

| Value | For | Why |
| --- | --- | --- |
| `False` | A model that would otherwise reason before answering (Gemma 4, Nemotron 3), and a model that cannot reason at all (Mistral Small) | It keeps the answer to the JSON; without it Gemma 4 reasons first and is about six times slower. For a model that cannot think it changes nothing. |
| A level: `"low"`, `"medium"`, `"high"` | A reasoning model that returns empty content when given a boolean `False`: gpt-oss on 0.24.0 | A boolean `False` makes it return nothing. |
| `None` | Nothing today | Leaves the model's own default. |

### The context window

8192 tokens is the study's window, set by `NLP_CONTEXT_LENGTH`. Every model is called with it, and each fits an A10 with the cache that window needs. A larger window raises the length of note that fits but needs more VRAM for every model, and what does not fit the GPU spills to the CPU.

A 16K window would also fit the A10 with these three models (about 19.1, 20.1 and 15.3 GB loaded) and would send whole the 2% of notes that are now shortened. The window stays at 8192 by the study's decision; changing it gives every model a new label and therefore a new block of columns.

## The stand-ins for a workstation test

`--location local` runs the same pipeline, prompt, window and checks with three small models, each stored under its own label so that a test never mixes with study results. There is one per study-model family, in the same order, so a workstation run exercises the same tokenizers, chat templates and `think` handling.

| Stands in for | Ollama name | What it is | Weights | Loaded at 8K |
| --- | --- | --- | --- | --- |
| Mistral Small 3.2 | `ministral-3:3b-instruct-2512-q4_K_M` | Ministral 3 3B, the small sibling | 3.0 GB | about 5.0 GB |
| Gemma 4 26B A4B | `gemma4:e4b-it-qat` | Gemma 4 E4B, Google's quantization-aware Q4_0 build | 6.2 GB | about 6.7 GB |
| gpt-oss 20B | `nemotron-3-nano:4b` | Nemotron 3 Nano 4B, a reasoning model run with reasoning off (gpt-oss has no size under 20B) | 2.8 GB | about 4.2 GB |

About 12 GB of disk in all, and each fits an 8 GB GPU with its 8K cache. All three are called with `think=False`. They need a current Ollama (`gemma4:e4b-it-qat` requires 0.30.5), not Argon's 0.24.0. `setup.sh` does not fetch them; pull them with `ollama pull`. `gemma4:e4b-it-qat` is the tightest fit on an 8 GB card: if the `load` line shows it spilling, `gemma4:e2b-it-qat` (4.3 GB) is the fallback.

## How the list is defined, and how to change it

```python
LOCAL_MODEL = "mistral-small3.2:24b-instruct-2506-q4_K_M"

MODELS = (
    ModelSpec(LOCAL_MODEL, CONTEXT_LENGTH),
    ModelSpec("gemma4:26b-a4b-it-q4_K_M", CONTEXT_LENGTH),
    ModelSpec("gpt-oss:20b", CONTEXT_LENGTH, think="low"),
)
```

A `ModelSpec` is a name, a context window and a `think` setting. Its label, `<name>@<window>`, names the columns that hold its answers.

**The shape of this block is read by shell scripts.** `setup.sh` and `migrate.sh` take the model names from it with `sed`, so:

- `LOCAL_MODEL = "name:tag"` must stay a single line at column 0;
- the `MODELS = (` block must keep one `ModelSpec` per line, the first with `LOCAL_MODEL` and every other with its name as a double-quoted literal first argument.

To change a model:

1. Check the candidate against the constraints below.
2. Edit the block. A new name gets a new block of columns and analyses every note; existing results are untouched.
3. On Argon, run `./setup.sh` on a login node. It downloads the new weights and prunes blobs that no stored manifest references. A model the code no longer lists keeps its manifest as long as it loads on the image.
4. Run the tier 1 preflight on a GPU node and read the placement line of every model.
5. Update this page and [project/model-evaluation.md](../project/model-evaluation.md) in the same change.

`MODEL="name:tag [name:tag ...]" ./setup.sh` overrides the list that `setup.sh` fetches, but warns when it disagrees with the repository, because the program calls whatever the repository says.

## Constraints on any model

| Constraint | Value | Consequence |
| --- | --- | --- |
| GPU on Argon's `UI-GPU` queue | NVIDIA A10, 24 GB | Weights plus cache plus compute buffers must stay under roughly 23.5 GB. A 16 GB P100 does not hold gemma4 and is within a gigabyte for gpt-oss. |
| NVIDIA driver on that node | 535 | Fixes the newest usable Ollama release (below). |
| Ollama on Argon | 0.24.0 | Every study model must load on that release itself. |
| CPU fallback | 8 slots, 251 GB of RAM | A model that lands on the CPU should still be usable, which favours mixture-of-experts models: a dense 27B model decoded at about 3 tokens per second on 16 cores, against 17.6 for `gemma4:26b-a4b`. |
| Task | Ten fields of JSON per note | Structured output and following the quoting rules matter more than reasoning depth or medical fine-tuning: every field is a reading-comprehension question about one note. |
| Study policy | No models from non-US labs | Excludes Qwen, DeepSeek, GLM, Kimi, MiniMax and models post-trained from them. |
| One library tag per model | `ollama pull <name:tag>` | Nothing to convert or merge. |

### The Ollama version is fixed by Argon's GPU driver

Ollama 0.30.0 switched its CUDA 12 build to compressed kernels that require NVIDIA driver 550 or newer. On driver 535:

- releases 0.30.0 to 0.30.10 crash with `CUDA error: device kernel image is invalid`;
- from 0.30.11 on, Ollama drops the GPU and runs on the CPU while logging `NVIDIA driver too old ... required_driver="550 or newer"` (seen on Argon on 2026-09-14 with 0.32.14).

**0.24.0 is the last release that uses a driver-535 GPU.** `setup.sh` therefore defaults to the image `docker://ollama/ollama:0.24.0`. Do not move the default past 0.24.x until Argon's GPU nodes run driver 550 or newer.

### Which tags load on 0.24.0

Two things can stop a tag from loading on the pinned release:

- **A separate projector layer.** The library has re-published tags (gemma4, qwen3.6) for the runner that arrived in 0.30, with the vision projector as a separate layer. 0.24.0 refuses such a manifest ("split vision models aren't supported"), falls back to a bundled runner that predates the architecture, and the load fails with `unknown model architecture`. Only builds with vision merged into the single weights file load.
- **A tag published for a newer Ollama.** A tag published before 0.24.0 and not re-published since loads on it.

A model's config may also declare the oldest Ollama that runs it, in a `requires` field. The registry enforces that on `ollama pull`, but `setup.sh` downloads with curl and Ollama 0.24.0 does not repeat the check on load, so `setup.sh` reads the field itself and refuses a model that requires a newer Ollama than the image. The field is advisory: a model known to load despite it is listed in `NLP_REQUIRES_VERIFIED` (by default `gpt-oss:20b`), which turns the refusal into a log line.

### If the first model proves too slow

`ministral-3:14b-instruct-2512-q4_K_M` (9.1 GB of weights, about 11.6 GB loaded) is the lighter alternative: it also fits a 16 GB card and is about 1.6 times faster, with slightly less capacity.
