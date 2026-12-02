import csv
import os
import time
from pathlib import Path
from typing import NamedTuple

from database import (
    CONSENSUS_COLUMNS, CONSENSUS_LABEL, RESULTS_COLUMNS, column_name, quoted, results_column_names,
    results_labels,
)
from llm_analysis import BOOL_FIELDS

EXPORT_NAME = "results.csv"
REVIEW_EXPORT_NAME = "results-review.csv"
NOTE_LENGTH_TITLE = "Note length (characters)"
PARTIAL_SUFFIX = ".partial"

ID_COLUMNS = (
    ("Note id", "id"),
    ("MRN", "mrn"),
    ("Encounter", "encounter"),
    ("NoteCsnID", "note_csn_id"),
    ("NoteDate", "note_date"),
    ("NoteType", "note_type"),
)

FIELD_TITLES = {
    "Endoscopy": "Upper endoscopy performed",
    "ScopeType": "Scope type",
    "EndoscopyInformation": "Upper endoscopy evidence quote",
    "DuodenalBiopsiesTaken": "Duodenal biopsies taken",
    "NumberOfDuodenalBiopsies": "Number of duodenal biopsies",
    "DuodenalBiopsiesInformation": "Duodenal biopsies evidence quote",
    "Colonoscopy": "Colonoscopy performed",
    "ColonoscopyInformation": "Colonoscopy evidence quote",
    "FellowPresent": "Fellow present",
    "FellowInformation": "Fellow evidence quote",
}

CONSENSUS_LAYOUT = (
    ("ManualReviewRequired", "Needs human review"),
    ("ManualReviewReason", "Review reasons"),
    ("Outcome", "Outcome"),
    ("Answered", "Models answered"),
    ("Summary", "Summary"),
    *FIELD_TITLES.items(),
    ("Models", "Models consulted"),
    ("Disputed", "Disputed fields"),
    ("Agreement", "How the models voted"),
)

MODEL_LAYOUT = (
    ("LLM_Failed", "Failed"),
    *FIELD_TITLES.items(),
    ("ManualReviewRequired", "Needs review"),
    ("ManualReviewReason", "Review reasons"),
    ("InputReduced", "Input shortened"),
    ("InputReduction", "How the input was shortened"),
    ("LLM_Attempts", "Attempts"),
    ("LLM_Seconds", "Seconds"),
    ("LLM_Error", "Failure reason"),
)

AUDIT_LAYOUT = (
    ("LLM_Rejections", "Rejected attempts"),
    ("RawResponse", "Raw model response"),
)

assert sorted(field for field, _ in CONSENSUS_LAYOUT) == sorted(field for field, _ in CONSENSUS_COLUMNS)
assert sorted(field for field, _ in MODEL_LAYOUT + AUDIT_LAYOUT) == sorted(field for field, _ in RESULTS_COLUMNS)

FLAG_FIELDS = BOOL_FIELDS | {"LLM_Failed"}
TEXT_FLAG_FIELDS = {"ManualReviewRequired", "InputReduced"}

REVIEW_COLUMN = f"Needs human review ({CONSENSUS_LABEL})"


class Column(NamedTuple):
    title: str
    select: str
    field: str | None


FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


def cell(field: str | None, value):
    if value is None:
        return ""
    if field in FLAG_FIELDS:
        return "TRUE" if value == 1 else "FALSE"
    if field in TEXT_FLAG_FIELDS:
        return "TRUE" if value == "true" else "FALSE"
    if isinstance(value, str) and value.startswith(FORMULA_STARTS):
        return " " + value
    return value


def column_letter(index: int) -> str:
    letters = ""
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        letters = chr(ord("A") + remainder) + letters
    return letters


def export_columns(conn) -> list[Column]:
    existing = results_column_names(conn)
    columns = [Column(title, f"notes.{name}", None) for title, name in ID_COLUMNS]

    def block(label: str, layout):
        for field, title in layout:
            name = column_name(field, label)
            if name in existing:
                columns.append(Column(f"{title} ({label})", f"results.{quoted(name)}", field))

    block(CONSENSUS_LABEL, CONSENSUS_LAYOUT)
    labels = results_labels(conn)
    for label in labels:
        block(label, MODEL_LAYOUT)
    for label in labels:
        block(label, AUDIT_LAYOUT)
    columns.append(Column(NOTE_LENGTH_TITLE, "LENGTH(notes.note)", None))
    columns.append(Column("Note", "notes.note", None))

    titles = [column.title for column in columns]
    assert len(set(titles)) == len(titles), "export column titles must be unique"
    return columns


def review_columns(columns: list[Column]) -> list[Column]:
    keep = {title for title, _ in ID_COLUMNS} | {NOTE_LENGTH_TITLE}
    return [column for column in columns if column.title in keep or column.title.endswith(f" ({CONSENSUS_LABEL})")]


def export_results(conn, output_folder="output", report=print) -> Path | None:
    started = time.perf_counter()
    output_path = Path(output_folder)
    output_path.mkdir(parents=True, exist_ok=True)

    output_file = output_path / EXPORT_NAME
    review_file = output_path / REVIEW_EXPORT_NAME
    existing = [path for path in (output_file, review_file) if path.exists()]
    if existing:
        report(
            f"File(s) {', '.join(repr(str(path)) for path in existing)} already exist. Export skipped; "
            f"move {EXPORT_NAME} and {REVIEW_EXPORT_NAME} aside and run --analyze again to regenerate "
            f"both from the database."
        )
        return None

    columns = export_columns(conn)
    cursor = conn.execute(
        f"SELECT {', '.join(column.select for column in columns)} "
        "FROM notes LEFT JOIN results ON notes.id = results.id ORDER BY notes.id;"
    )
    titles = [column.title for column in columns]
    review = titles.index(REVIEW_COLUMN) if REVIEW_COLUMN in titles else None
    lean = review_columns(columns)
    lean_indexes = [titles.index(column.title) for column in lean]

    partial_file, partial_review = (path.with_name(path.name + PARTIAL_SUFFIX) for path in (output_file, review_file))
    row_count = flagged = unbuilt = 0
    with (
        partial_file.open(mode="w", newline="", encoding="utf-8") as full,
        partial_review.open(mode="w", newline="", encoding="utf-8") as small,
    ):
        writer = csv.writer(full)
        lean_writer = csv.writer(small)
        writer.writerow(titles)
        lean_writer.writerow([column.title for column in lean])
        for row in cursor:
            values = [cell(column.field, value) for column, value in zip(columns, row)]
            writer.writerow(values)
            lean_writer.writerow([values[index] for index in lean_indexes])
            row_count += 1
            if review is not None:
                if values[review] == "TRUE":
                    flagged += 1
                elif values[review] == "":
                    unbuilt += 1

        for f in (full, small):
            f.flush()
            os.fsync(f.fileno())
    os.replace(partial_review, review_file)
    os.replace(partial_file, output_file)

    size = output_file.stat().st_size
    lean_size = review_file.stat().st_size
    report(
        f"Wrote {row_count} row(s) and {len(titles)} columns to {output_file} "
        f"({size / 1e6:.1f} MB) in {time.perf_counter() - started:.1f}s."
    )
    report(
        f"Wrote the review-sized copy, {row_count} row(s) and {len(lean)} columns, to {review_file} "
        f"({lean_size / 1e6:.1f} MB): the identifiers, the consensus block and the note length, "
        f"columns A to {column_letter(len(lean) - 2)} as in {EXPORT_NAME}."
    )
    if review is not None:
        report(
            f'The review queue is the {flagged} row(s) with "{REVIEW_COLUMN}" TRUE '
            f"(column {column_letter(review)} of both files); Documentation/results-guide.md explains the columns."
        )
        if unbuilt:
            report(
                f'{unbuilt} row(s) have an empty "{REVIEW_COLUMN}": no consensus has been built for them, '
                f"so they are in neither half of the queue; run --analyze to build it."
            )
    else:
        report("No consensus block in the database yet; Documentation/results-guide.md explains the columns.")
    return output_file
