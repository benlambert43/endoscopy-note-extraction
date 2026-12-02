# endoscopy-note-extraction documentation

`endoscopy-note-extraction` extracts structured study data from endoscopy procedure notes with language models that run on the same machine as the notes. The current version is **2.1**.

The source files carry no comments: what the code does and why is explained in this folder. The `README.md` at the repository root is a short summary that points here.

## Pages

Each fact is stated on one page, and other pages link to it. When two pages disagree, the page listed here for the topic is right; when a page and the code disagree, the code is.

| Page | Covers | Code it describes |
| --- | --- | --- |
| **Using the program** | | |
| [overview.md](overview.md) | What the program does, its design goals, PHI handling, glossary | |
| [workstation-setup.md](workstation-setup.md) | Installing on Windows, macOS or Linux | `requirements.txt` |
| [command-line.md](command-line.md) | Options, the input CSV, what a run does and prints, stopping and resuming, exit codes | `cli.py`, `reporter.py`, `run_lock.py`, the ingest in `database.py` |
| [results-guide.md](results-guide.md) | For the researcher: every column, outcome and review reason in the two exports | `SYSTEM_PROMPT` in `llm_analysis.py` |
| [troubleshooting.md](troubleshooting.md) | Messages and symptoms, with causes and fixes | |
| **Argon** | | |
| [argon/quick-start.md](argon/quick-start.md) | The shortest path to a running job | |
| [argon/cluster-environment.md](argon/cluster-environment.md) | The cluster's machines, limits, filesystems and GPUs; where every file lives | `setup.sh` |
| [argon/setup-and-preflight.md](argon/setup-and-preflight.md) | `setup.sh`, the scripts it generates, the preflight gate | `setup.sh` |
| [argon/running-jobs.md](argon/running-jobs.md) | One job, the chain of jobs for the full corpus, monitoring, stopping, resuming, results | the job script in `setup.sh` |
| [argon/migration-2.0-to-2.1.md](argon/migration-2.0-to-2.1.md) | Upgrading an install that is still on 2.0 | `migrate.sh`, `migrate_db.py` |
| **Reference** | | |
| [reference/extraction.md](reference/extraction.md) | The ten fields, the model call, the checks against the note, long notes, a model's own review flag | `llm_analysis.py`, `note_shortening.py`, `data_worker.py`, `review.py` |
| [reference/consensus.md](reference/consensus.md) | How three answers become one, and when a row is flagged | `consensus.py` |
| [reference/data-model.md](reference/data-model.md) | The database tables, the files beside it, the layout of the exports | `database.py`, `export.py` |
| [reference/models.md](reference/models.md) | The models in use, how the list is defined, the constraints on any model | `MODELS` and `LOCAL_MODELS` in `llm_analysis.py` |
| [reference/environment-variables.md](reference/environment-variables.md) | Every variable read or set, with its default | |
| **Development** | | |
| [development/onboarding.md](development/onboarding.md) | The minimum developer setup on Windows, macOS or Linux | |
| [development/code-map.md](development/code-map.md) | What each source file is for, and the decisions behind it | every source file |
| [development/guidelines.md](development/guidelines.md) | Platform and pipeline constraints, PHI rules, checklists, the tests | `tests/test_robustness.py` |
| **Project** | | |
| [project/study-requirements.md](project/study-requirements.md) | What the researcher needs, and how the program implements it | |
| [project/model-evaluation.md](project/model-evaluation.md) | Why these models were chosen, and which candidates were rejected | |
| [project/backlog.md](project/backlog.md) | Checks still owed, open defects, features | |

## Keeping this folder true

- **Change the page with the code.** The code has no comments to fall back on, so a change in behaviour that is not written here is undocumented.
- **State what is, not what changed.** A page describes the program as it is now; the git history is the record of what it used to do.
- **Say when something is unverified.** A claim that rests on a measurement carries its date. Anything not yet confirmed on Argon is listed in [project/backlog.md](project/backlog.md#verification-still-owed), not presented as fact.
- **Keep the root `README.md` a summary**: what the program is, how it works, how it protects patient privacy, where the documentation is.
- **Use absolute dates, and no PHI**: no note text, record numbers, or names taken from notes.
- **Name no real person or account.** Argon paths write `$USER`, which is the HawkID there, so the commands can be copied as they are.
