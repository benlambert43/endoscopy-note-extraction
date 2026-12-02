# endoscopy-note-extraction

A local, offline pipeline that extracts structured study data from endoscopy procedure notes with language models running on the same machine. For each note it records whether an upper endoscopy and a colonoscopy were performed, which upper endoscope was used, whether duodenal biopsies were taken and how many, and whether a fellow took part, each with the sentence from the note that supports it.

It runs on a workstation or on the University of Iowa Argon cluster. The current version is 2.1.

## How it works

1. **Ingest.** Notes are loaded from a CSV into a local SQLite database.
2. **Extract.** Every note is sent to three models, one model at a time, through a local [Ollama](https://ollama.com) server.
3. **Check.** Each answer is checked against the note's own text: every quoted sentence must be in the note, and every value must be supported by it. An unsupported answer is rejected and the model is asked again, up to five times. A model that never gives a supportable answer is recorded as failed for that note; nothing is guessed.
4. **Consolidate.** The three answers are combined into a cautious consensus: a field has a value only where at least two models agree, and a row is flagged for human review wherever the models disagree or an answer is left open.
5. **Export.** Two CSV files are written: one with everything, and a small one with the consensus and the review flag that opens in a spreadsheet.

A run can be stopped and resumed at any point without losing finished work, which is how the full corpus is processed over many batch jobs.

## How it protects patient privacy

- **Nothing leaves the machine.** The models are local files, and the program talks only to an Ollama server on the loopback address (`127.0.0.1`). It makes no other network call.
- **Installing is the only step that uses the network.** It downloads code, Python packages, a container image and model weights; no patient data is involved. On Argon it runs on a login node, and the compute nodes that read the notes usually have no internet at all.
- **Note text is never printed.** Log lines carry note ids, counts, timings and the structured fields. The evidence sentences and the models' raw responses are written only to the database and the exports.
- **Patient data stays out of git.** The notes file, the database and the exports are created in the working directory and are listed in `.gitignore`.
- **Every result can be audited.** The raw model response, each rejected attempt and the reason for every failure are stored beside the answer.

The notes file, the database and both exports contain protected health information. Keeping them on encrypted, access-controlled storage, and copying results off cluster scratch to approved storage, remains the operator's responsibility.

## Documentation

Everything else is in [`Documentation/`](Documentation/README.md). The source files carry no comments; what the code does and why is explained there.

| To | Read |
| --- | --- |
| Understand the program in more depth | [Documentation/overview.md](Documentation/overview.md) |
| Install and run it on a workstation | [Documentation/workstation-setup.md](Documentation/workstation-setup.md), then [Documentation/command-line.md](Documentation/command-line.md) |
| Run it on Argon | [Documentation/argon/quick-start.md](Documentation/argon/quick-start.md) |
| Read the results | [Documentation/results-guide.md](Documentation/results-guide.md) |
| Fix a problem | [Documentation/troubleshooting.md](Documentation/troubleshooting.md) |
| Change the code | [Documentation/development/code-map.md](Documentation/development/code-map.md) |

This software assists with data extraction for research. It does not replace clinical judgment and must be validated per institutional policy.
