# Model evaluation

Why the program runs the models it does, and which candidates were rejected, so that the next change of model starts from what is already known. What the program runs, and the constraints a model must meet, are in [reference/models.md](../reference/models.md).

## What the choice rests on

The task is ten fields of JSON per note, each a reading-comprehension question about one note. With the server enforcing the JSON schema, what separates models is **rule-following**: quoting only sentences the note holds, naming only a scope the note names, not looping. Medical fine-tuning and reasoning depth matter less. Each model must also fit an A10 (24 GB) alone with its 8K cache, load on Ollama 0.24.0, come from a US lab by the study's policy, and preferably stay usable on a CPU.

| Slot | Model | Why it was chosen |
| --- | --- | --- |
| 1 | `mistral-small3.2:24b-instruct-2506-q4_K_M` | Mistral documents the 3.2 update as better at exactly the rule-following this pipeline counts: instruction-following accuracy 82.75 to 84.78, repetition loops on long prompts 2.11% to 1.29%, WildBench v2 55.6 to 65.3, Arena Hard v2 19.6 to 43.1. Apache 2.0, 17.7 GB loaded, no `requires` field and no separate projector, so it meets the conditions for loading on 0.24.0. |
| 2 | `gemma4:26b-a4b-it-q4_K_M` | The only Gemma 4 build that loads on 0.24.0. It passed the load test with the schema enforced, honours `think=False`, fits the A10 with about 3 GB to spare, and stays usable on a CPU because only 3.8B of its 25.2B parameters are active per token. On the sample run it had the fewest failures and was the fastest. Its model card reports MMLU-Pro 82.6 and GPQA Diamond 82.3. Apache 2.0. |
| 3 | `gpt-oss:20b` | The smallest fit, with the most direct published evidence on clinical extraction: 89.4% F1 on 30 variables from 1,360 head-and-neck reports (npj Precision Oncology 2026), and gpt-oss-120B at F1 0.88 against Llama 3.3 70B's 0.73 on symptom extraction (JMIR Cardio 2026). Apache 2.0. |

A January 2026 medRxiv benchmark reports Mistral 3.1 24B returning unparseable JSON 73.7% of the time under plain prompting. The schema enforced by the server removes that risk here; what remains measurable is rule-following, which the retry loop counts per model.

## Evidence from the sample run

The 275-note sample, three models, on a workstation (2026-10-15), before long notes were shortened: 7 notes were too long and read by no model.

| Model | Failed | Flagged | Rejected attempts | Notes failed at the 5-attempt cap | Mean s/note | Median |
| --- | --- | --- | --- | --- | --- | --- |
| `gemma4:26b-a4b-it-q4_K_M` | 9 | 26 | 27 (on 18 notes) | 2 | 2.7 | 2.4 |
| `gpt-oss:20b` | 11 | 20 | 33 (on 17 notes) | 4 | 3.2 | 2.3 |
| `medgemma:27b` (then in slot 1) | 28 | 75 | 157 (on 69 notes) | 21 | 14.4 | 8.2 |

`medgemma:27b`, a dense Gemma 3 model with a medical fine-tune, was rejected on this evidence. Its rejections were failures of rule-following, not of judgment: quotes that name an upper endoscopy without saying it was carried out, a fellow with no procedure in the note, scope names the note does not state, text that is not a sentence of the note, and repetition loops. Where it did answer, it disagreed with the consensus on 1 of 1,250 field votes. `mistral-small3.2` has not yet been run on this sample ([backlog.md](backlog.md#verification-still-owed), V10); these figures are the baseline to compare it with.

## How the candidates were assessed

- **Load tests** (2026-10-13 and 2026-10-14): `gemma4:26b-a4b-it-q4_K_M` and `gpt-oss:20b` were run on a real Ollama 0.24.0 Linux build, CPU only, through the repository's own model call on the preflight's synthetic note. Both returned schema-valid JSON with every scored field right, at 19.8 and 14.2 GB loaded with the 8K cache. Without `think=False`, Gemma 4 took 98 s for the call; with it, 16 s. gpt-oss returns empty content with a boolean `think=False` and works with `"low"`.
- **Registry reads** (2026-10-16): every other figure comes from `registry.ollama.ai`, read the way `setup.sh` fetches models: the manifest, the config blob (its `requires` field), whether a separate projector layer is shipped, and the weights file's header, from which the cache at 8192 tokens follows. "Loaded" is weights plus cache plus 1.2 GB of compute buffers; the A10 budget is taken as 23.5 GB and an 8 GB workstation card as 7.5 GB.
- **Not verified**: no model has been seen on the GPU on driver 535, `mistral-small3.2` and the stand-ins have not been run, and the loaded sizes from registry reads are computed, not measured. Quality on real notes has no measure beyond the ten annotated notes in [study-requirements.md](study-requirements.md#the-expected-answers).

## Candidates rejected

### For the study (A10, 24 GB, Ollama 0.24.0)

| Tag | Loaded at 8K | Why not |
| --- | --- | --- |
| `ministral-3:14b-instruct-2512-q4_K_M` | 11.6 GB | Not rejected: the fallback for slot 1. Fits a 16 GB card, about 1.6 times faster, slightly less capacity. |
| `gemma4:26b` (default tag), `gemma4:12b`, `gemma4:31b` (every tag) | | Re-published with a separate projector for the 0.30 runner: do not load on 0.24.0. The 31B is over budget as well. |
| `granite4.1:30b`, `granite4.2:30b` | 20.8, 21.1 GB | Dense 30B (about 3 tokens per second on a CPU), little headroom, weak independent benchmarks, no extraction literature. |
| `phi4:14b` | 11.9 GB | Weaker instruction following than the 2025 to 2026 models. |
| `magistral:24b` | 16.9 GB | A reasoning model: slower, and its `think` handling on 0.24.0 is unverified. |
| `olmo-3.1:32b` | 22.0 GB | Dense 32B with 1.5 GB of headroom. |
| `nemotron-3-nano:30b`, `nemotron-cascade-2:30b` | 25.5 GB | Do not fit: the smallest library build is 24.3 GB. A mixture of experts with 3.5B active, so the one to want if a smaller quantization is published. |
| `nemotron-3.5-lightning:30b`, `lfm2.5:24b`, `muse-glimmer:30b` | | Require a newer Ollama than 0.24.0. `muse-glimmer:30b` (18.1 GB) is the one to revisit if Argon's driver is upgraded. |
| `qwen3.6:27b-q4_K_M` | about 19 GB | The schema was not enforced on 0.24.0 (the model chose its own keys), and it is excluded by the study's policy. |
| `llama3.3:70b`, `llama4`, `gpt-oss:120b`, `mistral-medium-3.5`, `mistral-large-4` | 40 GB and up | Too big for one A10. |
| `qwen3.5`, `qwen3.6`, `deepseek-*`, `glm-*`, `kimi-*`, `minimax-*`, `pplx-decider` | | Excluded by the study: non-US labs, or post-trained from their models. |

### For the workstation stand-ins (8 GB GPU, current Ollama)

The three chosen are in [reference/models.md](../reference/models.md#the-stand-ins-for-a-workstation-test). `gemma4:e4b-it-qat` was preferred to E2B because E4B scores MMLU-Pro 69.4 and GPQA Diamond 58.6 against 60.0 and 43.4, and the quantization-aware build keeps that at Q4. `nemotron-3-nano:4b` is a reasoning model run with reasoning off (IFEval 82.8 and 88.0 in that mode).

| Tag | Loaded at 8K | Why not |
| --- | --- | --- |
| `gemma4:e4b-it-q4_K_M` | 7.0 GB | Half a gigabyte from the edge of the card. |
| `gemma4:e2b-it-qat` | 4.3 GB of weights | Not rejected: the fallback if E4B spills. |
| `ministral-3:8b` | 8.4 GB | Does not fit. |
| `granite4.1:3b`, `granite4.1:8b` | 4.0, 7.9 GB | The 8B is at the edge; the 3B is weaker than the choices. |
| `phi4-mini:3.8b`, `llama3.1:8b` | 4.8, 7.2 GB | Older and weaker. |
| `olmo-3:7b` | 8.4 GB | Does not fit. |
| `lfm2.5:8b` | 6.5 GB | An edge model with a non-standard licence. |
| `medgemma1.5:4b` | 4.8 GB | The family rejected for the study. |
| `qwen3.5:4b` | | Excluded by the study. |

## Sources

Ollama and its GPU support:

- Ollama issue 16449, 0.30 CUDA builds fail on driver 535, 0.24.0 the last working: https://github.com/ollama/ollama/issues/16449
- Ollama PR 16895, require driver 550 for the CUDA v12 runner: https://github.com/ollama/ollama/pull/16895
- Ollama 0.24.0 engine selection, `llm/server.go`: https://github.com/ollama/ollama/blob/v0.24.0/llm/server.go
- Ollama 0.24.0 GPU docs (driver 531 or newer): https://raw.githubusercontent.com/ollama/ollama/v0.24.0/docs/gpu.mdx
- Ollama current hardware docs (driver 550 or newer): https://docs.ollama.com/gpu
- NVIDIA CUDA minor version compatibility: https://docs.nvidia.com/deploy/cuda-compatibility/minor-version-compatibility.html
- UIowa HPC queues page (UI-GPU hardware): https://wiki.uiowa.edu/display/hpcdocs/Queues+and+Policies

The Ollama library and registry:

- Tags: https://ollama.com/library/mistral-small3.2/tags , https://ollama.com/library/ministral-3/tags , https://ollama.com/library/gemma4/tags , https://ollama.com/library/gpt-oss , https://ollama.com/library/nemotron-3-nano/tags
- Registry manifests, config blobs and weight-file headers: `https://registry.ollama.ai/v2/library/<name>/manifests/<tag>` and `/blobs/<digest>`, the protocol `setup.sh` uses.

Model cards and release material:

- Gemma 4 26B A4B: https://huggingface.co/google/gemma-4-26b-a4b-it ; Gemma 4 E4B: https://huggingface.co/google/gemma-4-E4B-it
- Mistral Small 3.2: https://huggingface.co/mistralai/Mistral-Small-3.2-24B-Instruct-2506
- Ministral 3: https://arxiv.org/abs/2601.08584 and https://mistral.ai/news/mistral-3
- Nemotron 3 Nano 4B: https://huggingface.co/nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16

Published evidence on clinical extraction:

- Prognostic data extraction with a privacy-preserving LLM, npj Precision Oncology 2026: https://doi.org/10.1038/s41698-026-01521-y
- Benchmarking LLM-based information extraction tools for medical documents, medRxiv 2026.01.19: https://www.medrxiv.org/content/10.64898/2026.01.19.26344287v1.full
- Extracting cardiorespiratory symptoms with open-weight LLMs, JMIR Cardio 2026: https://cardio.jmir.org/2026/1/e89480
