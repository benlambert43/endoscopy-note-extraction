import csv
import hashlib
import os
import re
import sqlite3
import sys
import time
from collections import Counter
from pathlib import Path
from typing import NamedTuple


NOTES_TABLE_SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mrn TEXT,
    encounter TEXT,
    note_csn_id TEXT,
    note_date TEXT,
    note_type TEXT,
    note TEXT
);
"""

RESULT_FIELDS = (
    ("ScopeType", "TEXT"),
    ("Colonoscopy", "INTEGER"),
    ("ColonoscopyInformation", "TEXT"),
    ("Endoscopy", "INTEGER"),
    ("EndoscopyInformation", "TEXT"),
    ("NumberOfDuodenalBiopsies", "INTEGER"),
    ("DuodenalBiopsiesTaken", "INTEGER"),
    ("DuodenalBiopsiesInformation", "TEXT"),
    ("FellowPresent", "INTEGER"),
    ("FellowInformation", "TEXT"),
)

REVIEW_FIELDS = (
    ("ManualReviewRequired", "TEXT"),
    ("ManualReviewReason", "TEXT"),
)

INPUT_FIELDS = (
    ("InputReduced", "TEXT"),
    ("InputReduction", "TEXT"),
)

DEBUG_FIELDS = (
    ("LLM_Failed", "INTEGER"),
    ("LLM_Attempts", "INTEGER"),
    ("LLM_Seconds", "REAL"),
    ("LLM_Error", "TEXT"),
    ("LLM_Rejections", "TEXT"),
    ("RawResponse", "TEXT"),
)

RESULTS_COLUMNS = RESULT_FIELDS + REVIEW_FIELDS + INPUT_FIELDS + DEBUG_FIELDS

CONSENSUS_LABEL = "consensus"
CONSENSUS_FIELDS = (
    ("Summary", "TEXT"),
    ("Outcome", "TEXT"),
    ("Answered", "INTEGER"),
    ("Models", "TEXT"),
    ("Disputed", "TEXT"),
    ("Agreement", "TEXT"),
)
CONSENSUS_COLUMNS = RESULT_FIELDS + REVIEW_FIELDS + CONSENSUS_FIELDS

COLUMN_NAME_RE = re.compile(r"^(?P<field>\w+) \((?P<label>.+)\)$")


def column_name(field: str, label: str) -> str:
    return f"{field} ({label})"


def column_label(column: str) -> str | None:
    match = COLUMN_NAME_RE.match(column)
    return match.group("label") if match else None


def quoted(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _col(field: str, label: str) -> str:
    return quoted(column_name(field, label))


RESULTS_TABLE_SCHEMA = """
CREATE TABLE IF NOT EXISTS results (
    id INTEGER PRIMARY KEY,
    FOREIGN KEY (id) REFERENCES notes(id)
);
"""

INSERT_NOTE_SQL = """
INSERT INTO notes (
    mrn,
    encounter,
    note_csn_id,
    note_date,
    note_type,
    note
) VALUES (?, ?, ?, ?, ?, ?);
"""

CHECK_DUPLICATE_NOTE_SQL = """
SELECT COUNT(*) FROM notes
WHERE mrn = ? AND encounter = ? AND note_csn_id = ?
  AND note_date = ? AND note_type = ? AND note = ?;
"""

_field_limit = sys.maxsize
while True:
    try:
        csv.field_size_limit(_field_limit)
        break
    except OverflowError:
        _field_limit //= 10

REQUIRED_CSV_COLUMNS = ("MRN", "Encounter", "NoteCsnID", "NoteDate", "NoteType", "Note")
CSV_COLUMN_ALIASES = {
    "MRN": ("patientmrn", "medicalrecordnumber"),
    "Encounter": ("encounterid", "encountercsn", "encountercsnid", "encid"),
    "NoteCsnID": ("notecsn", "csnid", "csn"),
    "NoteDate": ("dateofservice", "servicedate", "date"),
    "NoteType": ("type",),
    "Note": ("notetext", "text"),
}


def _normalize_header(name: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def match_csv_columns(header) -> tuple[dict, list]:
    normalized = {}
    for name in header or []:
        normalized.setdefault(_normalize_header(name), name)
    mapping, missing, taken = {}, [], set()
    for required in REQUIRED_CSV_COLUMNS:
        for candidate in (_normalize_header(required), *CSV_COLUMN_ALIASES[required]):
            found = normalized.get(candidate)
            if found is not None and found not in taken:
                mapping[required] = found
                taken.add(found)
                break
        else:
            missing.append(required)
    return mapping, missing

COUNT_NOTES_SQL = "SELECT COUNT(*) FROM notes;"


def _table_columns(conn: sqlite3.Connection, table: str) -> list[tuple[str, str]]:
    return [(row[1], row[2]) for row in conn.execute(f"PRAGMA table_info({table});")]


def results_column_names(conn: sqlite3.Connection) -> set[str]:
    return {name for name, _ in _table_columns(conn, "results")}


def results_labels(conn: sqlite3.Connection) -> list[str]:
    labels = []
    for name, _ in _table_columns(conn, "results"):
        label = column_label(name)
        if label is not None and label != CONSENSUS_LABEL and label not in labels:
            labels.append(label)
    return labels


BUSY_TIMEOUT_SECONDS = 300


def create_db(db_path: Path, labels=(), legacy_label: str | None = None):
    legacy_label = legacy_label or (labels[0] if labels else None)
    conn = sqlite3.connect(db_path, timeout=BUSY_TIMEOUT_SECONDS)
    conn.execute("PRAGMA journal_mode=DELETE;")
    with conn:
        conn.execute(NOTES_TABLE_SCHEMA)
        conn.execute("CREATE INDEX IF NOT EXISTS notes_identity ON notes (mrn, encounter, note_csn_id);")
        conn.execute(RESULTS_TABLE_SCHEMA)
        if legacy_label and _label_legacy_columns(conn, legacy_label) and legacy_label not in labels:
            _backfill_manual_review(conn, legacy_label)
        for label in labels:
            _add_missing_result_columns(conn, label)
            _backfill_manual_review(conn, label)
        _add_missing_result_columns(conn, CONSENSUS_LABEL, CONSENSUS_COLUMNS)
    return conn


def _label_legacy_columns(conn: sqlite3.Connection, label: str) -> bool:
    existing = _table_columns(conn, "results")
    names = [name for name, _ in existing]
    legacy = [field for field, _ in RESULTS_COLUMNS if field in names]
    if not legacy:
        return False

    kept = [(name, sqltype) for name, sqltype in existing if name != "id" and name not in legacy]
    new_columns = [(column_name(field, label), sqltype) for field, sqltype in RESULTS_COLUMNS] + kept
    select = (
        ["id"]
        + [quoted(field) if field in legacy else "NULL" for field, _ in RESULTS_COLUMNS]
        + [quoted(name) for name, _ in kept]
    )

    conn.execute("DROP TABLE IF EXISTS results_relabel;")
    conn.execute(
        "CREATE TABLE results_relabel (id INTEGER PRIMARY KEY, "
        + ", ".join(f"{quoted(name)} {sqltype}" for name, sqltype in new_columns)
        + ", FOREIGN KEY (id) REFERENCES notes(id));"
    )
    conn.execute(
        f"INSERT INTO results_relabel (id, {', '.join(quoted(name) for name, _ in new_columns)}) "
        f"SELECT {', '.join(select)} FROM results;"
    )
    conn.execute("DROP TABLE results;")
    conn.execute("ALTER TABLE results_relabel RENAME TO results;")

    count = conn.execute("SELECT COUNT(*) FROM results;").fetchone()[0]
    print(
        f"Labelled the {len(legacy)} unlabelled result column(s) of {count} existing result(s) "
        f"as {label!r} (they came from that model)."
    )
    return True


def _add_missing_result_columns(conn: sqlite3.Connection, label: str, columns=RESULTS_COLUMNS):
    existing = {name for name, _ in _table_columns(conn, "results")}
    added = []
    for field, sqltype in columns:
        name = column_name(field, label)
        if name not in existing:
            conn.execute(f"ALTER TABLE results ADD COLUMN {quoted(name)} {sqltype};")
            added.append(name)
    if len(added) == len(columns):
        print(f"Added the result columns for {label!r} to the results table.")
    elif added:
        print(f"Added missing column(s) {', '.join(added)} to the results table.")


def _backfill_manual_review(conn: sqlite3.Connection, label: str):
    from review import manual_review

    existing = {name for name, _ in _table_columns(conn, "results")}
    if any(column_name(field, label) not in existing for field, _ in RESULTS_COLUMNS):
        return
    rows = conn.execute(
        f"""
        SELECT results.id, notes.note, {", ".join(f"results.{_col(f, label)}" for f, _ in RESULT_FIELDS)},
               results.{_col("LLM_Failed", label)}, results.{_col("LLM_Attempts", label)},
               results.{_col("LLM_Error", label)}, results.{_col("LLM_Rejections", label)}
        FROM results JOIN notes ON notes.id = results.id
        WHERE results.{_col("LLM_Failed", label)} IS NOT NULL
          AND results.{_col("ManualReviewRequired", label)} IS NULL;
        """
    ).fetchall()
    context_length = label_context_length(label)
    for row in rows:
        note_id, note = row[0], row[1]
        extracted = dict(zip((name for name, _ in RESULT_FIELDS), row[2:2 + len(RESULT_FIELDS)]))
        llm_failed, attempts, error, rejections = row[2 + len(RESULT_FIELDS):]
        kwargs = {"context_length": context_length} if context_length else {}
        required, reason = manual_review(
            note, None if llm_failed else extracted, llm_failed or 0, attempts or 1, error, rejections, **kwargs
        )
        conn.execute(
            f"UPDATE results SET {_col('ManualReviewRequired', label)} = ?, "
            f"{_col('ManualReviewReason', label)} = ? WHERE id = ?;",
            ("true" if required else "false", reason, note_id),
        )
    if rows:
        print(f"Filled ManualReviewRequired for {len(rows)} existing result(s) of {label!r}.")


class DatabaseDamaged(Exception):
    pass


def backup_path(db_path: Path) -> Path:
    return db_path.with_name(db_path.name + ".backup")


def check_and_back_up(db_path: Path, report=print) -> bool:
    if not db_path.exists() or db_path.stat().st_size == 0:
        return False
    backup = backup_path(db_path)
    started = time.perf_counter()
    conn = sqlite3.connect(db_path, timeout=BUSY_TIMEOUT_SECONDS)
    try:
        problems = [row[0] for row in conn.execute("PRAGMA quick_check;").fetchmany(5)]
        if problems != ["ok"]:
            restore = (
                f"Restore the copy taken at the start of the previous run: mv {db_path} {db_path}.damaged && cp {backup} {db_path}"
                if backup.exists() else "There is no backup to restore."
            )
            raise DatabaseDamaged(f"{db_path} failed its integrity check: {'; '.join(problems)}. {restore}")
        checked = time.perf_counter() - started
        partial = backup.with_name(backup.name + ".partial")
        for leftover in (partial, partial.with_name(partial.name + "-journal")):
            leftover.unlink(missing_ok=True)
        target = sqlite3.connect(partial)
        try:
            conn.backup(target)
        finally:
            target.close()
        os.replace(partial, backup)
    finally:
        conn.close()
    report(
        f"Checked {db_path} ({db_path.stat().st_size / 1e6:.1f} MB, integrity ok in {checked:.1f}s) and backed it up to "
        f"{backup} in {time.perf_counter() - started - checked:.1f}s."
    )
    return True


def label_context_length(label: str) -> int | None:
    _, _, ctx = label.rpartition("@")
    return int(ctx) if ctx.isdigit() else None


INGEST_PROGRESS_EVERY = 100


class IngestSummary(NamedTuple):
    rows: int
    new: int
    duplicates: int
    note_types: Counter
    new_note_lengths: list
    seconds: float


INGEST_BATCH = 1000


def _csv_lines(csv_path: Path, counts: dict):
    with csv_path.open(newline="", encoding="utf-8-sig", errors="replace") as f:
        for line in f:
            if "\ufffd" in line:
                counts["undecodable"] += line.count("\ufffd")
            if "\x00" in line:
                counts["nuls"] += line.count("\x00")
                line = line.replace("\x00", "")
            yield line


def _count_csv_rows(csv_path: Path) -> int:
    reader = csv.reader(_csv_lines(csv_path, {"undecodable": 0, "nuls": 0}))
    next(reader, None)
    return sum(1 for _ in reader)


def ingest_csv(csv_path: Path, conn: sqlite3.Connection, report=print, progress=None) -> IngestSummary:
    started = time.perf_counter()
    total = _count_csv_rows(csv_path)
    counts = {"undecodable": 0, "nuls": 0}
    reader = csv.DictReader(_csv_lines(csv_path, counts))
    found = reader.fieldnames or []
    mapping, missing = match_csv_columns(found)
    if missing:
        raise ValueError(
            f"CSV is missing the column(s) {', '.join(missing)}. "
            f"Required: {', '.join(REQUIRED_CSV_COLUMNS)} (any case; spaces, underscores and dashes are "
            f"ignored; EncounterID, note_csn_id and the like are accepted). "
            f"Header found: {', '.join(found) or '(empty)'}"
        )
    columns = [mapping[name] for name in REQUIRED_CSV_COLUMNS]

    checked = new = duplicates = short = empty = 0
    note_types = Counter()
    new_lengths = []
    seen = set()
    batch = []
    if progress is not None:
        progress(0, total, 0, 0)
    for row in reader:
        checked += 1
        values = [row.get(column) for column in columns]
        if any(value is None for value in values):
            short += 1
        values = tuple("" if value is None else value for value in values)
        note_types[values[4]] += 1
        digest = hashlib.sha256("\x1f".join(values).encode("utf-8")).digest()
        if digest in seen or conn.execute(CHECK_DUPLICATE_NOTE_SQL, values).fetchone()[0]:
            duplicates += 1
        else:
            seen.add(digest)
            batch.append(values)
            new += 1
            new_lengths.append(len(values[5]))
            empty += not values[5].strip()
            if len(batch) >= INGEST_BATCH:
                with conn:
                    conn.executemany(INSERT_NOTE_SQL, batch)
                batch.clear()
        if progress is not None and (checked % INGEST_PROGRESS_EVERY == 0 or checked == total):
            progress(checked, total, new, duplicates)
    if batch:
        with conn:
            conn.executemany(INSERT_NOTE_SQL, batch)

    aliased = [f"{name!r} read as {required}" for required, name in mapping.items() if name != required]
    bom = csv_path.open("rb").read(3) == b"\xef\xbb\xbf"
    if bom or aliased:
        parts = (["byte-order mark skipped"] if bom else []) + aliased
        report(f"Header of {csv_path}: {'; '.join(parts)}.")
    if counts["undecodable"]:
        report(
            f"Warning: {counts['undecodable']} byte(s) in {csv_path} were not valid UTF-8 and were replaced with U+FFFD; "
            f"a quote that spans such a character will not match its note."
        )
    if counts["nuls"]:
        report(f"Warning: {counts['nuls']} NUL byte(s) in {csv_path} were dropped.")
    if short:
        report(f"Warning: {short} row(s) in {csv_path} had fewer cells than the header; the missing cells are stored empty.")
    if empty:
        report(f"Note: {empty} new note(s) are empty; each will be analysed and come out as no procedure documented.")

    seconds = time.perf_counter() - started
    report(
        f"Read {checked} row(s) from {csv_path} in {seconds:.1f}s: "
        f"{new} new note(s) added, {duplicates} duplicate(s) skipped."
    )
    return IngestSummary(checked, new, duplicates, note_types, new_lengths, seconds)


def pending_notes(conn: sqlite3.Connection, label: str) -> list[tuple[int, int]]:
    return conn.execute(
        f"""
        SELECT notes.id, LENGTH(notes.note)
        FROM notes
        LEFT JOIN results ON notes.id = results.id
        WHERE results.id IS NULL OR results.{_col("LLM_Failed", label)} IS NULL
        ORDER BY notes.id;
        """
    ).fetchall()


def note_text(conn: sqlite3.Connection, note_id: int) -> str:
    row = conn.execute("SELECT note FROM notes WHERE id = ?;", (note_id,)).fetchone()
    return row[0] if row and row[0] is not None else ""


class ModelStatistics(NamedTuple):
    analysed: int
    failed: int
    flagged: int
    sent: int
    retries: int
    seconds: list
    fields: Counter

    @property
    def ok(self) -> int:
        return self.analysed - self.failed

    @property
    def mean_seconds(self) -> float | None:
        return sum(self.seconds) / len(self.seconds) if self.seconds else None

    @property
    def median_seconds(self) -> float | None:
        return sorted(self.seconds)[len(self.seconds) // 2] if self.seconds else None


def model_statistics(conn: sqlite3.Connection, label: str) -> ModelStatistics | None:
    existing = {name for name, _ in _table_columns(conn, "results")}
    if column_name("LLM_Failed", label) not in existing:
        return None
    columns = (
        "LLM_Failed", "LLM_Attempts", "LLM_Seconds", "LLM_Rejections", "ManualReviewRequired", "Endoscopy",
        "Colonoscopy", "DuodenalBiopsiesTaken", "NumberOfDuodenalBiopsies", "FellowPresent", "ScopeType",
    )
    select = ", ".join(_col(field, label) if column_name(field, label) in existing else "NULL" for field in columns)
    rows = conn.execute(f"SELECT {select} FROM results WHERE {_col('LLM_Failed', label)} IS NOT NULL ORDER BY id;").fetchall()
    stats = ModelStatistics(len(rows), 0, 0, 0, 0, [], Counter())
    failed = flagged = sent = retries = 0
    for llm_failed, attempts, seconds, rejections, review, egd, colonoscopy, taken, count, fellow, scope in rows:
        failed += llm_failed == 1
        flagged += review == "true"
        if attempts:
            sent += 1
            retries += len(rejections.split("\n")) if rejections else 0
            if seconds is not None:
                stats.seconds.append(seconds)
        if not llm_failed:
            stats.fields["egd"] += egd == 1
            stats.fields["colonoscopy"] += colonoscopy == 1
            stats.fields["biopsies"] += taken == 1
            stats.fields["counted"] += taken == 1 and count is not None
            stats.fields["fellow"] += fellow == 1
            stats.fields["scope"] += scope is not None
    return stats._replace(failed=failed, flagged=flagged, sent=sent, retries=retries)


def database_status(db_path: Path, labels=(), legacy_label: str | None = None) -> list[str]:
    legacy_label = legacy_label or (labels[0] if labels else None)
    if not db_path.exists():
        return ["not found here; it is created on the first run"]
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            notes = conn.execute(COUNT_NOTES_SQL).fetchone()[0]
            lines = [f"{notes} note(s)"]
            tables = {name for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table';")}
            names = {name for name, _ in _table_columns(conn, "results")} if "results" in tables else set()
            found = results_labels(conn) if "results" in tables else []
            for label in list(labels) + [label for label in found if label not in labels]:
                if column_name("LLM_Failed", label) not in names:
                    lines.append(f"{label}: 0 analysed, {notes} pending")
                    continue
                done, failed = conn.execute(
                    f"SELECT COUNT(*), COALESCE(SUM({_col('LLM_Failed', label)}), 0) FROM results "
                    f"WHERE {_col('LLM_Failed', label)} IS NOT NULL;"
                ).fetchone()
                if column_name("ManualReviewRequired", label) in names:
                    review = conn.execute(
                        f"SELECT COUNT(*) FROM results WHERE {_col('ManualReviewRequired', label)} = 'true';"
                    ).fetchone()[0]
                else:
                    review = "not yet computed"
                lines.append(
                    f"{label}: {done} analysed ({failed} failed, {review} flagged for manual review), "
                    f"{notes - done} pending"
                )
            if "LLM_Failed" in names:
                done = conn.execute("SELECT COUNT(*) FROM results WHERE LLM_Failed IS NOT NULL;").fetchone()[0]
                where = f"; the next run labels them {legacy_label!r}" if legacy_label else ""
                lines.append(f"{done} result(s) in unlabelled columns from an earlier version{where}")
            if column_name("ManualReviewRequired", CONSENSUS_LABEL) in names:
                built, review = conn.execute(
                    f"SELECT COUNT(*), COALESCE(SUM({_col('ManualReviewRequired', CONSENSUS_LABEL)} = 'true'), 0) "
                    f"FROM results WHERE {_col('ManualReviewRequired', CONSENSUS_LABEL)} IS NOT NULL;"
                ).fetchone()
                lines.append(
                    f"{CONSENSUS_LABEL}: {built} consolidated ({review} flagged for manual review), "
                    f"{notes - built} not consolidated yet (--analyze rebuilds the consensus)"
                )
            else:
                lines.append(f"{CONSENSUS_LABEL}: not built yet (--analyze builds it after the models run)")
        finally:
            conn.close()
    except sqlite3.Error as e:
        return [f"exists but could not be read ({e})"]
    return lines


def insert_result(
    conn: sqlite3.Connection,
    id: int,
    label: str,
    result: dict | None,
    raw_response: str | None,
    llm_failed: int,
    attempts: int,
    seconds: float,
    error: str | None,
    rejections: str | None = None,
    review_required: bool = False,
    review_reason: str | None = None,
    input_reduction: str | None = None,
):
    extracted = tuple(result.get(name) if result else None for name, _ in RESULT_FIELDS)
    review = ("true" if review_required else "false", review_reason)
    reduced = ("true" if input_reduction else "false", input_reduction)
    debug = {
        "LLM_Failed": llm_failed,
        "LLM_Attempts": attempts,
        "LLM_Seconds": seconds,
        "LLM_Error": error,
        "LLM_Rejections": rejections,
        "RawResponse": raw_response,
    }
    values = (*extracted, *review, *reduced, *(debug[name] for name, _ in DEBUG_FIELDS))

    with conn:
        _write_block(conn, id, label, RESULTS_COLUMNS, values)


def _write_block(conn: sqlite3.Connection, id: int, label: str, columns, values):
    assignments = ", ".join(f"{_col(field, label)} = ?" for field, _ in columns)
    conn.execute("INSERT OR IGNORE INTO results (id) VALUES (?);", (id,))
    conn.execute(f"UPDATE results SET {assignments} WHERE id = ?;", (*values, id))


ANSWERS_PAGE = 500


def model_answers(conn: sqlite3.Connection, labels):
    existing = {name for name, _ in _table_columns(conn, "results")}
    wanted = [(label, field) for label in labels for field in ("LLM_Failed", "LLM_Error", *(f for f, _ in RESULT_FIELDS))]
    select = ", ".join(
        f"results.{_col(field, label)}" if column_name(field, label) in existing else "NULL"
        for label, field in wanted
    )
    width = 2 + len(RESULT_FIELDS)
    last_id = 0
    while True:
        page = conn.execute(
            f"SELECT notes.id, notes.note_type, notes.note, {select} "
            f"FROM notes LEFT JOIN results ON notes.id = results.id "
            f"WHERE notes.id > ? ORDER BY notes.id LIMIT ?;",
            (last_id, ANSWERS_PAGE),
        ).fetchall()
        if not page:
            return
        for row in page:
            per_model = []
            for index, label in enumerate(labels):
                llm_failed, error, *values = row[3 + index * width : 3 + (index + 1) * width]
                fields = dict(zip((f for f, _ in RESULT_FIELDS), values))
                per_model.append((label, llm_failed, error, fields))
            yield (row[0], row[1], row[2], per_model)
        last_id = page[-1][0]


def store_consensus(conn: sqlite3.Connection, rows: dict[int, dict]):
    with conn:
        for id, values in rows.items():
            _write_block(conn, id, CONSENSUS_LABEL, CONSENSUS_COLUMNS, tuple(values[f] for f, _ in CONSENSUS_COLUMNS))
