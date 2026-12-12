# Developer onboarding

The minimum setup to change the code and run the tests on Windows, macOS or Linux. The tests need no model, server or network. For a full install, see [workstation-setup.md](../workstation-setup.md).

## 1. Install Python and git

Use Python 3.10 or newer. The study uses 3.12.16 ([guidelines.md](guidelines.md#platform)).

| OS      | Install                                                                                                                  |
| ------- | ------------------------------------------------------------------------------------------------------------------------ |
| Windows | Python 3.12 from https://www.python.org/downloads/windows/ (tick "Add Python to PATH"), and Git from https://git-scm.com |
| macOS   | `brew install pyenv git`, then `pyenv install 3.12.16`                                                                   |
| Linux   | `pyenv install 3.12.16`; git from the distribution's package manager                                                     |

## 2. Clone and create the virtual environment

Clone the repository, then run the following from its root.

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

If PowerShell refuses to run `Activate.ps1`, see [workstation-setup.md](../workstation-setup.md#3-create-the-virtual-environment).

## 3. Run the tests

From the repository root, inside the venv, on any OS:

```bash
python -m unittest discover -s tests -v
```

All 44 cases should pass.

## 4. Optional: run the pipeline end to end

Install Ollama 0.30.5 or newer from https://ollama.com and pull the stand-in models ([workstation-setup.md](../workstation-setup.md#5-pull-the-models)). Then check the install:

```bash
python app.py --location local
```

Never put real notes under the repository unless their path is in `.gitignore` ([guidelines.md](guidelines.md#operations-and-phi)).

## Before your first change

Read [code-map.md](code-map.md) and [guidelines.md](guidelines.md). The source carries no comments, so update the page that owns a fact in the same change ([the index](../README.md#pages)).
