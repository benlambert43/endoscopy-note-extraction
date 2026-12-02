# Extraction: from a note to one model's answer

What one model is asked, how it is called, how its answer is checked against the note, what happens to a note too long to send, and how the model's own review flag is set. The code is `llm_analysis.py`, `note_shortening.py`, `data_worker.py` and `review.py`. What happens after every model has answered is in [consensus.md](consensus.md).

## The ten fields

Every model returns the same ten fields for a note. `SYSTEM_PROMPT` in `llm_analysis.py` is the authority for what each means; [results-guide.md](../results-guide.md#33-what-the-ten-fields-mean) gives the full definitions in plain words, and [project/study-requirements.md](../project/study-requirements.md) records where they come from.

| Field | Type | In one line |
| --- | --- | --- |
| `Endoscopy` | 0 or 1 | An upper endoscopy (EGD) was performed as this note's procedure. |
| `EndoscopyInformation` | string or null | The sentence from the note that documents it. |
| `ScopeType` | string or null | The upper endoscope as the note names it. Colonoscopes are ignored. |
| `DuodenalBiopsiesTaken` | 0 or 1 | At least one biopsy was taken from the duodenum (the bulb and D1 to D3 included). |
| `NumberOfDuodenalBiopsies` | integer or null | The stated count, the duodenum counted once. Null when biopsies were taken but no number is stated; 0 when none were taken. |
| `DuodenalBiopsiesInformation` | string or null | The sentence stating the duodenal biopsies. |
| `Colonoscopy` | 0 or 1 | A colonoscopy was performed as part of this note's procedure. |
| `ColonoscopyInformation` | string or null | The sentence documenting it. |
| `FellowPresent` | 0 or 1 | A fellow or other trainee took part, read from the attending's attestation. |
| `FellowInformation` | string or null | The attestation sentence or the line naming the trainee. |

Three principles run through the definitions:

- **Only a procedure performed and documented in this note counts.** History, plans, recommendations, scheduling and patient instructions never do. The notes come from a mixed pool (procedure notes, progress notes, admissions, discharge instructions), and many mention endoscopy without documenting one.
- **Every `...Information` value is copied verbatim** from the note, and is null when the answer it supports is 0 or null.
- **"Taken, count not stated" stays distinct from "none taken".** The first is `DuodenalBiopsiesTaken` 1 with a null count; the second is 0 and 0.

## How a model is called

Each call sends the system prompt and the note, and constrains the reply.

| Setting | Value | Why |
| --- | --- | --- |
| `format` | The JSON schema of the ten fields: 0/1 enums for the flags, nullable strings capped at 1000 characters, a non-negative nullable integer for the count, no other keys | The server enforces it, so the reply is a bare JSON object with exactly these fields. |
| `temperature` | 0 on the first attempt | Greedy decoding: the same note gives the same answer on every run. |
| `seed` | 0 on the first attempt | Reproducibility. |
| `num_ctx` | `NLP_CONTEXT_LENGTH`, default 8192 | The same window for every model, on a workstation and in an Argon job alike. Without it Ollama picks its own default. |
| `num_predict` | 2048 | A valid answer is about 120 tokens. The cap stops a model stuck repeating a phrase from running to the end of the window. |
| `think` | Per model: `False`, or a level such as `"low"` | [models.md](models.md#the-think-setting) |
| HTTP timeout | `NLP_LLM_TIMEOUT`, default 1800 s | The longest silence from the server before the call counts as failed. The answer is streamed, so the clock restarts with every token: a slow model is never cut off while it is producing, and a wedged server cannot hold the run until the job's walltime. |

The answer is streamed token by token, which is what lets the run show what the model is doing; the joined text is the same as an unstreamed call's. Each call opens its own client, so no HTTP connection is held open between notes.

### Retries

A rejected answer is retried, up to **5 attempts in total** per note.

- The retry prompt adds the reason the previous answer was rejected. The rejected answer itself is not sent back: when it is a repetition loop, showing it to the model invites the same loop.
- Attempts 2 to 5 sample instead of decoding greedily: temperature 0.8, a repeat penalty of 1.1, and the attempt number as the seed. A greedy retry would reproduce the rejected answer exactly; the seed keeps a rerun reproducible, and the penalty clears loops that sampling alone leaves behind.

| What happened | Retried? | Recorded as |
| --- | --- | --- |
| The output is not valid JSON, or not a JSON object | Yes | A rejection |
| A text field reached the 1000-character cap, or Ollama stopped the model at its token repeat limit (a repetition loop) | Yes | A rejection, not counted against the answer |
| A field is missing, unexpected, of the wrong type, a flag is not 0 or 1, or the count is negative | Yes | A rejection |
| The note does not support the answer ([below](#checks-of-the-answer-against-the-note)) | Yes | A rejection |
| The call itself failed: the server is down, the model is gone, or nothing came from the server for the timeout | No | A failed call, `LLM call failed: ...` |
| The server counted more tokens than the window holds ([below](#notes-too-long-for-the-context-window)) | No | Too long |
| Any unexpected error in the program while handling the answer | No | A failed call |

A note that never gets an accepted answer is stored as failed, with the last rejection as its reason and every field empty. Every rejection is kept, for accepted and failed notes alike, so the export shows why an accepted answer needed retries.

### From the model's text to the stored fields

1. **Parse.** Markdown fences are stripped if present. If the text does not parse as JSON, common slips are repaired once (trailing commas, single-quoted keys and values, text around the outermost object) before it is rejected.
2. **Reject runaway text.** A string that reached the 1000-character cap is a repetition loop the schema cut off; a real justification is one sentence or line.
3. **Normalise near misses.** `true`/`false` and numeric strings become integers; an empty string becomes null; a null flag becomes 0; a non-numeric count ("several") means not stated. The biopsy fields are kept consistent: a positive count implies taken 1; taken 0 with no count means a count of 0; a count of 0 beside taken 1 means the count was not stated (null).
4. **Validate** the types and values.
5. **Check the answer against the note.**

## Checks of the answer against the note

The schema and type checks only say an answer is well formed; these checks say whether the note supports it. An answer that fails any of them is rejected with a message that says what was wrong, which goes into the retry prompt and, if the note fails, into the stored reason.

The term lists behind the checks are deliberately broad. They are there to catch evidence about the wrong thing (a limb examination quoted for an endoscopy, an eosinophil count given as a biopsy count, a brand the note never mentions), not to extract the fields a second time.

**Every quote must come from the note.** Each `...Information` value must occur in the note when both are compared ignoring case, spacing, punctuation, quotation marks and line breaks. So a model cannot paraphrase, stitch sentences together, or copy an example sentence from the prompt.

**Every 1 needs a quote, and the quote must be about the right thing.**

| Flag | Its quote must | And must not |
| --- | --- | --- |
| `Endoscopy`, `Colonoscopy` | Mention the procedure (the organs and words that go with it), and say it was carried out: a scope passed, advanced or withdrawn, something examined, a findings line. A bare name ("EGD", "Procedure: EGD") is how history lists, pre-procedure assessments and instructions mention a procedure. | Read as history, a plan, a recommendation or instructions ("history of", "scheduled", "recommend", "prior", "tomorrow", "follow-up", "after your", and the like). |
| `DuodenalBiopsiesTaken` | Mention biopsies and name a duodenal site: the duodenum, the bulb, D1 to D3, the first to third portion. Biopsies "to rule out celiac disease" are duodenal by definition, so that phrase names the site too. | Say none were taken ("BIOPSY: None", "no biopsies"). |
| `FellowPresent` | Mention a trainee or a teaching attestation: a Teaching Statement, "was present and actively participated", or the "RES/FEL Staff Procedure Presence Statement" form, with or without its heading. | Be a Staff Only attestation or say there was no trainee. |

**The flags must agree with each other.** `FellowPresent` 1 needs a procedure (an upper endoscopy or a colonoscopy); `DuodenalBiopsiesTaken` 1 needs `Endoscopy` 1; a `ScopeType` needs `Endoscopy` 1.

**The scope name must be the note's, and an upper endoscope.** It must

- be a name the note states. When the note gives the brand and the model apart ("Olympus endoscope (GIF-H180)"), the model may join them, and the name is accepted when each part occurs in the note;
- be short (80 characters at most) and look like a brand or model: it contains a digit, a maker's name, or a word such as "scope";
- not be a colonoscope or sigmoidoscope, by name or by model prefix (PCF and CF are Olympus colonoscope prefixes, EC the Pentax and Fujifilm one);
- not be an instrument of another kind (a laryngoscope, bronchoscope, microscope and the like, which appear in airway and ENT notes that also passed through the esophagus).

No list of upper endoscopes is kept, so a model the corpus has never shown is accepted as the note writes it.

**The count must be a number the quoted sentence states.**

| The sentence | Supports |
| --- | --- |
| "4 biopsies were taken of the duodenum" | 4 |
| "Six biopsies ..." (a number word, up to twenty) | 6 |
| "6 biopsies ... including 2 from the bulb", "4 biopsies (2 from the bulb)", "5 with 2 from the bulb": one number is part of another | each number it states (6 or 2, never 8) |
| "4-6 biopsies": a range | either end, never the sum |
| "4 biopsies of the duodenum and 3 additional from the bulb": two or more duodenal sites that add up | only the sum, 7, since the bulb is the duodenum |
| A sentence that also counts another organ (stomach, antrum, colon ...) | each number it states; never added up |

The number in a duodenal site (D2, "the 2nd portion") is not a count. A count above 20 is rejected as some other number from the note: an eosinophil count, a CPT code, a date.

## Notes too long for the context window

Ollama does not refuse a prompt that exceeds the window. It keeps a few leading tokens and the tail that fits, silently dropping the instructions and the start of the note, logs "truncating input prompt" only on the server, and returns a normal, schema-valid answer. An answer from a prompt without its instructions cannot be trusted, so the program never lets that happen.

**The estimate.** A note fits when `1700 + characters / 3 + 512` is at most the window. 1,700 tokens is the overhead of the system prompt and the user template; 3 characters per token is conservative for this clinical text, which runs 3.2 to 3.8 with every tokenizer in use; 512 tokens are kept for the answer. At the default 8192-token window the cut is 17,940 characters of note. In the 5,000-note sample corpus, 111 notes (about 2%) are longer.

**A note over the cut is shortened** before it is sent ([next section](#shortening-a-long-note)). A note that fits is sent exactly as stored. Only a note the shortening cannot make fit is recorded as failed without a model call, with 0 attempts and a reason that begins `the note is too long for the model`.

**The server's own count is checked after every call.** The estimate uses one ratio, and the three models use three tokenizers, so a model with a denser tokenizer, or a note full of numbers, can need more. When the last chunk of a call reports more prompt and answer tokens together than the window holds, the server shifted or cut the context and the model answered without the start of the prompt. That answer is discarded and the note is recorded as too long, with the same beginning to its reason. It is not retried, since the same prompt would be cut the same way. A count below the window proves nothing, because a cached prefix may be left out of it, so this check never fails a note the server did not count as over.

A larger `NLP_CONTEXT_LENGTH` raises the cut but needs more VRAM for every model ([models.md](models.md#the-context-window)).

### Shortening a long note

`note_shortening.shorten_note` tries three steps in order, each on the output of the one before, and stops at the first that makes the note fit.

| Step | Recorded as | What is kept and dropped |
| --- | --- | --- |
| 1 | `boilerplate removed` | Whitespace is tidied, and a header repeated with nothing after it (a template printed twice) is dropped. Sections that cannot hold a study answer are dropped by their header: medications, allergies, histories, the history of present illness, review of systems, vitals, labs, imaging, the exam and its body systems, weights, nutrition, ventilator and fluid tallies, problem list, consent, sedation, anaesthesia. Consent and sedation paragraphs without a header are dropped line by line. **A section or line whose text mentions a study term is always kept**, so this step cannot lose an answer; the header itself does not protect its section. |
| 2 | `relevant sections kept` | The text before the first header is kept, with every section whose header names the procedure, findings, impression, specimens, pathology, attestation or staff, or whose text mentions a study term. The rest is dropped. Skipped when the note has fewer than two headers, or no relevant section. |
| 3 | `keyword passages kept` | The note is split into lines, and lines over 400 characters into sentences. Lines are taken in this order until the limit is reached: lines with a procedure term, their direct neighbours, lines with a staff or specimen term, the neighbours two away from a procedure line, then the neighbours of staff lines. They are sent in the note's own order. |

- **Study terms** come in two groups. Procedure terms: biopsies, the duodenum and its sites, endoscopy and EGD, colonoscopy, a scope and the makers' names, forceps. Staff and specimen terms: fellow, attending, supervision, attestation, teaching, being present for or during something, staff involved, specimens, pathology. Staff terms are frequent in long notes for other reasons (lab specimens, the attestation of a ward round), which is why step 3 takes them after the procedure terms. A bare "present" does not count ("present on admission", "represent"), and a duodenal site "D3" is not vitamin D3.
- **A header** is a line that starts with a capital and a short name followed by a colon ("Findings:"), or a short line in capitals ("IMPRESSION"), of six words at most.
- **The stored notes have no line breaks**: the export that produced them turned every break into a run of spaces. A run of four or more spaces, or of two or more before something shaped like a header, is therefore read as a line break, and every other run as one space. A break restored in the wrong place costs nothing, because the quote check ignores line breaks.
- **Gaps are marked.** Where steps 2 and 3 drop text between two kept passages, the text sent has a line `[...]` in its place, so the model is not led to read two passages as one.
- **Every model is sent the same text.** The shortening depends only on the note and the window, and all study models use the same window, so the consensus compares answers to the same input.
- **The answer is checked against both texts**: the shortened one and the full note. A quote that runs across a gap is not in the full note, and is rejected like any other quote the note does not hold.

Measured on the sample's 111 long notes (2026-10-16): 63 fit after step 1, 44 after step 2, 3 needed step 3, and 1, which has no study term at all, is not sent.

Each model's block records `InputReduced` (`true` or `false`) and `InputReduction` (the steps and the lengths, for example `boilerplate removed, relevant sections kept; 31,204 to 16,880 characters`). Being shortened does not on its own flag a note for review.

## Why a model gave no answer

A failed note's stored reason falls into one of three kinds, and the wording of every later reason depends on which, since an empty result means something different in each case.

| Kind | The reason begins | It means |
| --- | --- | --- |
| Not sent | `the note is too long for the model` | Nobody read the note in full: it could not be shortened enough, or the server cut it. |
| Call failed | `LLM call failed` | The program could not ask: the server, the model, or the program while handling the answer. Nothing about the note. |
| Rejected | anything else | The model was asked and refuted: every answer it gave was unsupported or unusable. |

## The model's own review flag

`review.manual_review` sets `ManualReviewRequired` to `true` for one model's result, with every trigger listed in `ManualReviewReason`, when:

- **the note failed**, in any of the three ways above;
- **the answer was accepted only after an attempt was rejected for its content**: a quote not in the note, a scope name the note does not state, an unsupported count. A retry after a repetition loop is not counted, because the model repeating itself says nothing about the answer it then gave;
- **an upper endoscopy is documented but no scope name was found**;
- **duodenal biopsies were taken but the note states no count**.

Everything else is `false`. The flag never changes an answer; it only says where to look, and it describes how that one model reached its answer. It does not feed the consensus flag, which is judged on whether the models agree. The exact wording of each reason is in [results-guide.md](../results-guide.md#52-model-level-reasons-review-reasons-in-a-models-block).

## What is stored for each note and model

The ten fields, the two review columns, the two input columns, and six debugging columns: whether the model failed, how many calls were made, the wall-clock seconds over all attempts, the failure reason, every rejection, and the raw response (of the accepted attempt, or of the last rejected one when the note failed). The column names and types are in [data-model.md](data-model.md#the-results-table).
