import re
import time
from collections import Counter
from typing import NamedTuple, Sequence

from database import CONSENSUS_COLUMNS, COUNT_NOTES_SQL, RESULT_FIELDS, model_answers, store_consensus
from llm_analysis import (
    CALL_FAILED, EVIDENCE_FOR_FLAG, MODELS, NOT_SENT, REJECTED, ModelSpec, failure_kind, scope_as_stated, squash,
    summed_count_quote, supported_counts,
)


class ModelAnswer(NamedTuple):
    label: str
    llm_failed: int | None
    error: str | None
    fields: dict

    @property
    def answered(self) -> bool:
        return self.llm_failed == 0


VOTED_FIELDS = (
    "Endoscopy", "Colonoscopy", "ScopeType", "DuodenalBiopsiesTaken", "NumberOfDuodenalBiopsies", "FellowPresent",
)

OUTCOMES = {
    "unanimous": "every model answered and they agree on every field",
    "agreed": "every model that answered agrees on every field, but a model failed: the consensus rests on the others",
    "majority": "every field has a value, but a field was settled by a strict majority",
    "partial": "a field was left empty because the models could not agree on it",
    "none": "no consensus: fewer than two models answered, or a model has not run",
}

MIN_SCOPE_KEY_CHARS = 3

TEACHING_ATTESTATION_RE = re.compile(
    r"teaching (physician )?statement|was present and actively participated"
    r"|\bi\b[^\n]{0,60}?\bwas present for the entire procedure"
    r"|\bres\s*/\s*fel\b|fellow\b[^\n]{0,80}?\bwas present for the entire procedure",
    re.I,
)
NO_TRAINEE_LINE_RE = re.compile(r"staff only|(resident/)?fellows?\s*:?\s*none\b", re.I)

PROCEDURE_NOTE_TYPE_RE = re.compile(
    r"procedure|endoscop|colonoscop|peg placement|op note|operative|\bor (postop|nursing)\b", re.I
)
EGD_LANGUAGE_RE = re.compile(
    r"o?esophagus (was )?intubated|(endoscope|gastroscope) (was )?(advanced|passed)"
    r"|intubated with (an? )?(olympus|gif)|olympus|pentax|fuji|\bgif[- ]|\bh190|\bq180|\bxp190|esophagoscop",
    re.I,
)


class _Cluster(NamedTuple):
    value: object
    labels: list
    forms: list


class _Vote(NamedTuple):
    value: object
    decided: bool
    unanimous: bool
    text: str | None


def _show(value) -> str:
    return "null" if value is None else repr(value) if isinstance(value, str) else str(value)


def _names(answers: Sequence[ModelAnswer]) -> str:
    return ", ".join(a.label for a in answers)


def _same_scope(key: str, other: str) -> bool:
    return min(len(key), len(other)) >= MIN_SCOPE_KEY_CHARS and (key in other or other in key)


def _scope_clusters(votes) -> list[_Cluster]:
    forms = {}
    for label, value in votes:
        key = None if value is None else squash(value)
        forms.setdefault(key, [value, []])[1].append(label)

    groups = []
    for key in sorted((k for k in forms if k is not None), key=len, reverse=True):
        for group in groups:
            if any(_same_scope(key, other) for other in group):
                group.append(key)
                break
        else:
            groups.append([key])

    clusters = []
    for keys in groups:
        kept = max(keys, key=lambda k: (len(forms[k][1]), len(k)))
        labels = [label for k in keys for label in forms[k][1]]
        clusters.append(_Cluster(forms[kept][0], labels, [(forms[k][0], forms[k][1]) for k in keys]))
    if None in forms:
        clusters.append(_Cluster(None, forms[None][1], [(None, forms[None][1])]))
    return clusters


def _clusters(field: str, votes) -> list[_Cluster]:
    if field == "ScopeType":
        return _scope_clusters(votes)
    groups = {}
    for label, value in votes:
        groups.setdefault(value, []).append(label)
    return [_Cluster(value, labels, [(value, labels)]) for value, labels in groups.items()]


def _vote(field: str, answered: Sequence[ModelAnswer]) -> _Vote:
    clusters = sorted(_clusters(field, [(a.label, a.fields[field]) for a in answered]), key=lambda c: -len(c.labels))
    total = len(answered)
    top = clusters[0]
    tally = ", ".join(f"{_show(value)} ({', '.join(labels)})" for c in clusters for value, labels in c.forms)

    if len(top.labels) == total:
        if len(top.forms) == 1:
            return _Vote(top.value, True, True, None)
        return _Vote(top.value, True, True, f"{field}: {tally}: the same scope, {_show(top.value)} kept")
    if 2 * len(top.labels) > total:
        forms = " (the same scope in different forms)" if len(top.forms) > 1 else ""
        return _Vote(top.value, True, False, f"{field}: {tally}: {_show(top.value)} by {len(top.labels)} of {total}{forms}")
    return _Vote(None, False, False, f"{field}: {tally}: no majority, left empty")


def _evidence(flag: str, info: str, answered: Sequence[ModelAnswer], values: dict) -> str | None:
    if values[flag] != 1:
        return None
    supporting = [a for a in answered if a.fields[flag] == 1 and a.fields[info]]
    if flag == "DuodenalBiopsiesTaken":
        same_count = [a for a in supporting if a.fields["NumberOfDuodenalBiopsies"] == values["NumberOfDuodenalBiopsies"]]
        supporting = same_count or supporting
    quotes = {}
    for a in supporting:
        quotes.setdefault(squash(a.fields[info]), [a.fields[info], 0])[1] += 1
    return max(quotes.values(), key=lambda q: q[1])[0] if quotes else None


def found_procedure(answer: ModelAnswer) -> bool:
    return answer.answered and (
        any(answer.fields[flag] == 1 for flag in EVIDENCE_FOR_FLAG) or answer.fields["ScopeType"] is not None
    )


def procedure_marks(note_type: str | None, note: str | None, answered: Sequence[ModelAnswer]) -> list[str]:
    marks = []
    if note_type is not None and PROCEDURE_NOTE_TYPE_RE.search(note_type):
        marks.append("a procedure note type")
    if note is not None and EGD_LANGUAGE_RE.search(note):
        marks.append("upper endoscopy wording in the note")
    found = [a.label for a in answered if found_procedure(a)]
    if found:
        marks.append(f"{', '.join(found)} found a procedure")
    return marks


FAILURE_WORDING = {
    NOT_SENT: "the note was too long for the context window",
    CALL_FAILED: "the model call failed",
    REJECTED: "no answer the note supports",
}


def _failures(failed: Sequence[ModelAnswer]) -> str:
    groups = []
    for kind in (NOT_SENT, CALL_FAILED, REJECTED):
        names = [a.label for a in failed if failure_kind(a.error) == kind]
        if names:
            groups.append((", ".join(names), FAILURE_WORDING[kind]))
    text = f"{groups[0][0]} failed on this note ({groups[0][1]})"
    return text + "".join(f" and {names} ({why})" for names, why in groups[1:])


def _unread(failed: Sequence[ModelAnswer]) -> list[ModelAnswer]:
    return [a for a in failed if failure_kind(a.error) != REJECTED]


def _no_answer(failed: Sequence[ModelAnswer], total: int) -> tuple[str, str]:
    if not failed:
        return "no model was consulted", "No consensus: no model was consulted"
    kinds = {failure_kind(a.error) for a in failed}
    if kinds == {NOT_SENT}:
        return (
            "note too long for the context window, so no model read it in full; see each model's Failure reason",
            "No consensus: the note was too long for the context window",
        )
    if kinds == {CALL_FAILED}:
        return (
            "the model call failed for every model, so none read the note; see each model's Failure reason",
            "No consensus: the model call failed for every model",
        )
    if kinds == {REJECTED}:
        return (
            "no model gave an answer the note supports; see each model's Failure reason",
            f"No consensus: 0 of {total} models answered",
        )
    return (
        f"no model answered: {_failures(failed)}; see each model's Failure reason",
        f"No consensus: 0 of {total} models answered",
    )


def attestation_conflicts(note: str, fellow) -> list[str]:
    shown = "empty" if fellow is None else str(fellow)
    reasons = []
    if fellow != 1 and TEACHING_ATTESTATION_RE.search(note):
        reasons.append(f"note carries a teaching attestation but FellowPresent is {shown}")
    if fellow != 0 and NO_TRAINEE_LINE_RE.search(note):
        reasons.append(f"note carries a Staff Only or no-trainee line but FellowPresent is {shown}")
    return reasons


def consensus(
    answers: Sequence[ModelAnswer], votes: dict | None = None, note_type: str | None = None, note: str | None = None,
) -> dict:
    values = {field: None for field, _ in RESULT_FIELDS}
    answered = [a for a in answers if a.answered]
    failed = [a for a in answers if a.llm_failed == 1]
    pending = [a for a in answers if a.llm_failed is None]
    reasons = []
    outcome = "none"
    disputed = []
    undecided = set()

    models = "; ".join(
        a.label + ("" if a.answered else " (failed)" if a.llm_failed == 1 else " (not analysed)") for a in answers
    )
    header = f"{len(answered)} of {len(answers)} models answered"
    gone = [f"{_names(failed)} failed"] if failed else []
    if pending:
        gone.append(f"{_names(pending)} not analysed")
    if gone:
        header += f" ({'; '.join(gone)})"

    if pending:
        reasons.append(f"{_names(pending)} has not analysed this note; run --analyze again")
        agreement = f"{header}; no consensus until every model has run"
        summary = "No consensus yet: a model has not analysed this note"
    elif len(answered) < 2:
        if not answered:
            reason, summary = _no_answer(failed, len(answers))
            reasons.append(reason)
            agreement = f"{header}; no consensus"
        else:
            summary = f"No consensus: 1 of {len(answers)} models answered"
            if failed:
                reasons.append(f"{_failures(failed)}; see Failure reason")
            reasons.append(
                f"only {answered[0].label} gave an answer the note supports, which is not a consensus; "
                f"its own columns hold that answer"
            )
            agreement = f"{header}; no consensus from one model"
        marks = procedure_marks(note_type, note, answered)
        unread = _unread(failed)
        if marks:
            agreement += f"; the note may document a procedure: {', '.join(marks)}"
        elif unread:
            agreement += (
                f"; nothing suggests the note documents a procedure, but {_names(unread)} did not read it, "
                f"so it is flagged"
            )
        elif note_type is not None or note is not None:
            agreement += (
                "; not flagged: every model read the note, and nothing suggests it documents a procedure: "
                "not a procedure note type, no upper endoscopy wording in the note and no model found a procedure"
            )
            reasons = []
    else:
        lines, empty, by_majority = [], [], []
        for field in VOTED_FIELDS:
            vote = _vote(field, answered)
            if votes is not None:
                votes[field] = (vote.decided, vote.unanimous, [a.label for a in answered], _agreeing(field, vote, answered))
            values[field] = vote.value
            if vote.text:
                lines.append(vote.text)
            if not vote.decided:
                empty.append(field)
            elif not vote.unanimous:
                by_majority.append(field)

        conflicts = []
        undecided.update(empty)
        if values["FellowPresent"] == 1 and values["Endoscopy"] != 1 and values["Colonoscopy"] != 1:
            values["FellowPresent"] = None
            undecided.add("FellowPresent")
            conflicts.append("FellowPresent left empty: a fellow takes part in a procedure, and the consensus has none")
        if values["DuodenalBiopsiesTaken"] == 1 and values["Endoscopy"] != 1:
            values["DuodenalBiopsiesTaken"] = values["NumberOfDuodenalBiopsies"] = None
            undecided.update(("DuodenalBiopsiesTaken", "NumberOfDuodenalBiopsies"))
            conflicts.append("DuodenalBiopsiesTaken and NumberOfDuodenalBiopsies left empty: duodenal biopsies need an upper endoscopy, and the consensus has none")
        if values["ScopeType"] is not None and values["Endoscopy"] != 1:
            values["ScopeType"] = None
            undecided.add("ScopeType")
            conflicts.append("ScopeType left empty: the consensus has no upper endoscopy")

        joined = None
        if values["ScopeType"] is not None and note is not None:
            stated = scope_as_stated(values["ScopeType"], note)
            if stated is None:
                joined = f"ScopeType: {_show(values['ScopeType'])} is the models' form, joined from parts the note states apart"
            else:
                values["ScopeType"] = stated

        disputed = [
            f"{field} ({'no majority, left empty' if field in empty else 'majority answer given'})"
            for field in VOTED_FIELDS if field in empty or field in by_majority
        ]
        if disputed:
            reasons.append(f"models disagree on {', '.join(disputed)}; see How the models voted")
        reasons.extend(conflicts)
        if values["Endoscopy"] == 1 and values["ScopeType"] is None and "ScopeType" not in empty:
            reasons.append("upper endoscopy documented but no scope name found")
        if note is not None and (values["Endoscopy"] == 1 or values["Colonoscopy"] == 1):
            reasons.extend(attestation_conflicts(note, values["FellowPresent"]))

        for flag, info in EVIDENCE_FOR_FLAG.items():
            values[info] = _evidence(flag, info, answered, values)
            if values[flag] == 1 and values[info] is None:
                reasons.append(f"{flag} is 1 but no model that gave it quoted the note, so {info} is empty")

        count = values["NumberOfDuodenalBiopsies"]
        quote = values["DuodenalBiopsiesInformation"]
        if count and quote and summed_count_quote(quote):
            total = sum(supported_counts(quote))
            if count == total:
                reasons.append(
                    f"NumberOfDuodenalBiopsies {count} is the sum of the counts the quoted sentence gives for "
                    f"different parts of the duodenum; confirm the study counts them together"
                )
            else:
                reasons.append(
                    f"NumberOfDuodenalBiopsies {count} is one of the counts the quoted sentence gives for "
                    f"different parts of the duodenum, which add up to {total}; the verifier now accepts "
                    f"only the sum on a new run"
                )
        if failed and reasons:
            reasons.insert(
                0,
                f"{_failures(failed)}; the consensus rests on the other {len(answered)} models; see Failure reason",
            )

        agreement = f"{header}; " + ("; ".join(lines) if lines else "they agree on every field")
        if joined:
            agreement += f"; {joined}"
        if empty or conflicts:
            outcome = "partial"
        elif by_majority:
            outcome = "majority"
        elif failed:
            outcome = "agreed"
        else:
            outcome = "unanimous"
        summary = _summary(values, undecided)

    values["ManualReviewRequired"] = "true" if reasons else "false"
    values["ManualReviewReason"] = "; ".join(reasons) or None
    values["Summary"] = summary
    values["Outcome"] = outcome
    values["Answered"] = len(answered)
    values["Models"] = models
    values["Disputed"] = "; ".join(disputed) or None
    values["Agreement"] = agreement
    assert set(values) == {field for field, _ in CONSENSUS_COLUMNS}
    return values


def _summary(values: dict, undecided: set) -> str:
    egd, colonoscopy = values["Endoscopy"], values["Colonoscopy"]
    parts = []
    if egd == 1:
        scope = values["ScopeType"]
        if scope is not None:
            parts.append(f"upper endoscopy with {scope}")
        elif "ScopeType" in undecided:
            parts.append("upper endoscopy, scope undecided")
        else:
            parts.append("upper endoscopy, scope not named")
    elif egd is None:
        parts.append("upper endoscopy undecided")

    taken, count = values["DuodenalBiopsiesTaken"], values["NumberOfDuodenalBiopsies"]
    if taken == 1:
        if count is None:
            how = "undecided" if "NumberOfDuodenalBiopsies" in undecided else "not stated"
            parts.append(f"duodenal biopsies taken, count {how}")
        else:
            parts.append(f"{count} duodenal {'biopsy' if count == 1 else 'biopsies'}")
    elif taken is None:
        parts.append("duodenal biopsies undecided")
    elif egd == 1:
        parts.append("no duodenal biopsies")

    if colonoscopy == 1:
        parts.append("colonoscopy")
    elif colonoscopy is None:
        parts.append("colonoscopy undecided")

    fellow = values["FellowPresent"]
    if fellow == 1:
        parts.append("fellow present")
    elif fellow is None:
        parts.append("fellow presence undecided")
    elif egd == 1 or colonoscopy == 1:
        parts.append("no fellow")

    if not parts:
        return "No procedure documented"
    text = "; ".join(parts)
    return text[0].upper() + text[1:]


def _agreeing(field: str, vote: _Vote, answered: Sequence[ModelAnswer]) -> list:
    if not vote.decided:
        return []
    if field == "ScopeType":
        for cluster in _scope_clusters([(a.label, a.fields[field]) for a in answered]):
            if cluster.value == vote.value:
                return list(cluster.labels)
        return []
    return [a.label for a in answered if a.fields[field] == vote.value]


CONSENSUS_PROGRESS_EVERY = 100
CONSENSUS_BATCH = 1000

REASON_KEYS = (
    ("has not analysed this note", "a model has not analysed the note"),
    ("so no model read it in full", "note too long for the window, no model read it in full"),
    ("call failed for every model", "the model call failed for every model"),
    ("no model gave an answer", "no model gave an answer the note supports"),
    ("no model answered:", "no model answered, each failing differently"),
    ("which is not a consensus", "only one model answered"),
    ("failed on this note", "a model failed on the note"),
    ("models disagree", "the models disagree on a field"),
    ("left empty:", "fields in conflict, left empty"),
    ("no scope name found", "upper endoscopy but no scope name"),
    ("quoted the note", "an answer of 1 without its quote"),
    ("teaching attestation", "teaching attestation but FellowPresent not 1"),
    ("no-trainee line", "Staff Only or no-trainee line but FellowPresent not 0"),
    ("different parts of the duodenum", "duodenal count from a sentence that counts parts of the duodenum"),
)


class ConsensusSummary(NamedTuple):
    notes: int
    outcomes: Counter
    flagged: int
    unflagged_none: int
    disputed: Counter
    agreement: dict
    reasons: Counter
    seconds: float


def consolidate(conn, models: Sequence[ModelSpec] = MODELS, report=print, progress=None) -> ConsensusSummary:
    started = time.perf_counter()
    labels = [model.label for model in models]
    total = conn.execute(COUNT_NOTES_SQL).fetchone()[0]
    rows = {}
    notes = 0
    outcomes = Counter()
    disputed = Counter()
    reasons = Counter()
    agreement = {label: [0, 0] for label in labels}
    flagged = 0
    unflagged_none = 0
    for done, (note_id, note_type, note, per_model) in enumerate(model_answers(conn, labels), start=1):
        votes = {}
        row = consensus([ModelAnswer(*answer) for answer in per_model], votes, note_type, note)
        rows[note_id] = row
        notes += 1
        if len(rows) >= CONSENSUS_BATCH:
            store_consensus(conn, rows)
            rows = {}
        outcomes[row["Outcome"]] += 1
        flagged += row["ManualReviewRequired"] == "true"
        unflagged_none += row["Outcome"] == "none" and row["ManualReviewRequired"] == "false"
        for field, (decided, unanimous, voters, agreeing) in votes.items():
            if not unanimous:
                disputed[field] += 1
            if decided:
                for label in voters:
                    agreement[label][1] += 1
                    agreement[label][0] += label in agreeing
        for reason in (row["ManualReviewReason"] or "").split("; "):
            for marker, key in REASON_KEYS:
                if marker in reason:
                    reasons[key] += 1
                    break
        if progress is not None and (done % CONSENSUS_PROGRESS_EVERY == 0 or done == total):
            progress(done, total)
    if rows:
        store_consensus(conn, rows)
    seconds = time.perf_counter() - started

    report(
        f"Consensus of {len(labels)} model(s) built for {notes} note(s) in {seconds:.1f}s: "
        f"{outcomes['unanimous']} unanimous, {outcomes['agreed']} agreed with a model failed, "
        f"{outcomes['majority']} by majority, {outcomes['partial']} partial, {outcomes['none']} without consensus; "
        f"{flagged} flagged for manual review."
    )
    if unflagged_none:
        report(
            f"Not flagged although without consensus: {unflagged_none} note(s) every model read, of other types with "
            f"no upper endoscopy wording, where no model found a procedure: the empty row is the answer there "
            f"(see How the models voted). Every note a model did not read is flagged."
        )
    if disputed:
        report("Fields the models did not all agree on: " + ", ".join(f"{field} {n}" for field, n in disputed.most_common()) + " note(s).")
    if any(total for _, total in agreement.values()):
        report("Agreement with the consensus, over the field votes where a consensus value exists: " + "; ".join(
            f"{label} {100 * agree / total:.1f}% ({agree:,} of {total:,})" if total else f"{label} no votes"
            for label, (agree, total) in agreement.items()
        ) + ".")
    if reasons:
        report("Review reasons: " + ", ".join(f"{key} {n}" for key, n in reasons.most_common()) + ".")
    return ConsensusSummary(
        notes, outcomes, flagged, unflagged_none, disputed,
        {label: tuple(pair) for label, pair in agreement.items()}, reasons, seconds,
    )
