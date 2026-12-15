```mermaid

---
title: Endoscopy note extraction pipeline
config:
  theme: neutral
  flowchart:
    rankSpacing: 32
    nodeSpacing: 36
    wrappingWidth: 300
---
flowchart TD
    IN["Notes CSV file<br/>one row per note"]

    subgraph S1[" "]
        DB[("<b>1. Ingest</b><br/>Load the notes into a<br/>local SQLite database<br/>duplicate rows skipped")]
    end

    subgraph S2[" "]
        MODELS["<b>2. Extraction</b><br/>Three local models, run one<br/>after another over every note:<br/>Mistral Small 3.2, Gemma 4, gpt-oss<br/>Context window: 8,192 tokens"]
        FIT{"Note fits<br/>the window?"}
        SHORT["Shorten by fixed rules<br/>1. drop boilerplate sections<br/>2. keep relevant sections<br/>3. keep keyword lines"]
        FIT2{"Fits<br/>now?"}
        CALL["Call the model through<br/>the local Ollama server:<br/>fixed prompt + one note,<br/>JSON schema, seeded decoding"]
        NOTSENT["Note not sent<br/>recorded as failed"]
    end

    subgraph S3[" "]
        CHECK["<b>3. Checking against the note</b><br/>valid JSON, ten fields<br/>quotes found in the note<br/>scope name stated in note<br/>biopsy count matches quote<br/>fields consistent"]
        PASS{"Passes<br/>all checks?"}
        TRIES{"Attempts<br/>left?"}
        FAILED["Model recorded as failed<br/>fields left blank"]
        RETRY["Ask again, giving the<br/>reason for rejection<br/>(five attempts at most)"]
        ACCEPT["Answer accepted"]
        STORE[("Saved per note and model:<br/>answer or failure reason,<br/>rejection reasons,<br/>raw response")]
    end

    subgraph S4[" "]
        CONS["<b>4. Consensus</b><br/>Compare the models' answers<br/>field by field (six fields)"]
        VOTE{"How many<br/>agree?"}
        ALL["Value written"]
        MAJ["Majority value written<br/>note flagged"]
        SPLIT["Field left blank<br/>note flagged"]
        NONE["No consensus<br/>all fields blank"]
        LABEL["For every note:<br/>outcome label and<br/>review flag with reasons"]
    end

    subgraph S5[" "]
        EXPORT["<b>5. Export</b><br/>Written once, when every note<br/>has a result from every model"]
        FULL["results.csv<br/>consensus, every model's<br/>answers, audit text, notes"]
        REVIEW["results-review.csv<br/>consensus and review flag"]
    end

    HUMAN["Human review of<br/>flagged notes<br/>(outside the program)"]

    IN --> DB --> MODELS --> FIT
    FIT -- "yes" --> CALL
    FIT -- "no" --> SHORT --> FIT2
    FIT2 -- "yes" --> CALL
    FIT2 -- "no" --> NOTSENT
    CALL --> CHECK --> PASS
    PASS -- "yes" --> ACCEPT
    PASS -- "no" --> TRIES
    TRIES -- "no" --> FAILED
    TRIES -- "yes" --> RETRY
    RETRY --> CALL
    ACCEPT --> STORE
    FAILED --> STORE
    NOTSENT --> STORE
    STORE -- "when the models<br/>have run" --> CONS
    CONS --> VOTE
    VOTE -- "all agree" --> ALL
    VOTE -- "two of three" --> MAJ
    VOTE -- "no majority" --> SPLIT
    VOTE -- "fewer than<br/>two answers" --> NONE
    ALL --> LABEL
    MAJ --> LABEL
    SPLIT --> LABEL
    NONE --> LABEL
    LABEL --> EXPORT
    EXPORT --> FULL
    EXPORT --> REVIEW
    REVIEW --> HUMAN

    classDef stage fill:#dde3ea,stroke:#37474f,color:#1a1a1a
    classDef good fill:#e6f4ea,stroke:#2e7d32,color:#1a1a1a
    classDef bad fill:#fdecea,stroke:#c62828,color:#1a1a1a
    classDef store fill:#e8f0fe,stroke:#1a56b0,color:#1a1a1a
    classDef outside fill:#ffffff,stroke:#555555,stroke-dasharray:5 5,color:#1a1a1a

    class DB,MODELS,CHECK,CONS,EXPORT stage
    class ACCEPT,ALL good
    class NOTSENT,FAILED,NONE bad
    class STORE,FULL,REVIEW store
    class HUMAN outside


```
