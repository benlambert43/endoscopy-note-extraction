import time
from typing import Callable, NamedTuple, Sequence

from database import COUNT_NOTES_SQL, insert_result, note_text, pending_notes
from llm_analysis import (
    CALL_FAILED_PREFIX, MODELS, ModelSpec, llm_analysis, LLMAnalysisError, RetryableLLMError, estimated_prompt_tokens,
    load_model, model_served, note_fits_context, ollama_status, too_long_error,
)
from note_shortening import shorten_note
from reporter import CallProgress, Reporter
from review import manual_review

MAX_ATTEMPTS = 5

SUMMARY_EVERY = 10

CALL_FAILURES_BEFORE_STOP = 3


class Analysis(NamedTuple):
    result: dict | None
    raw_response: str | None
    llm_failed: int
    attempts: int
    error: str | None
    rejections: list[str]
    brief_error: str | None = None
    brief_rejections: tuple = ()
    note_id: int | None = None
    sent_note: str | None = None
    input_reduction: str | None = None


class WorkerOutcome(NamedTuple):
    processed: int
    skipped: list
    stopped: str | None

    @property
    def complete(self) -> bool:
        return not self.skipped and self.stopped is None


def analyze_note(
    note_id: int, note: str, model: ModelSpec, call: CallProgress | None = None, reporter: Reporter | None = None,
) -> Analysis:
    sent, source, reduction = note, None, None
    if not note_fits_context(note, model.num_ctx):
        shortened = shorten_note(note, model.num_ctx)
        if shortened is None:
            error = too_long_error(note, model.num_ctx) + " Shortening found no passage about the study to send."
            return Analysis(None, None, 1, 0, error, [], error, (), note_id)
        sent, source, reduction = shortened.text, note, shortened.describe()

    def analysis(*fields) -> Analysis:
        return Analysis(*fields, note_id, sent if reduction else None, reduction)

    rejected = None
    rejections = []
    briefs = []
    observer = call.chunk if call is not None else None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        if call is not None:
            call.start_attempt(attempt)
        try:
            extra = {"source": source} if source is not None else {}
            result, raw_response = llm_analysis(note_id, sent, model, attempt, rejected, observer=observer, **extra)
            return analysis(result, raw_response, 0, attempt, None, rejections, None, tuple(briefs))
        except RetryableLLMError as e:
            if call is not None:
                call.end_attempt()
            rejected = str(e)
            rejections.append(f"attempt {attempt}: {e}")
            briefs.append(e.brief)
            if attempt < MAX_ATTEMPTS:
                if reporter is not None and call is not None:
                    reporter.note_retry(call, attempt, e.brief)
                continue
            return analysis(None, e.raw, 1, attempt, str(e), rejections, e.brief, tuple(briefs))
        except LLMAnalysisError as e:
            if call is not None:
                call.end_attempt()
            return analysis(None, None, 1, attempt, str(e), rejections, str(e), tuple(briefs))
        except KeyboardInterrupt:
            raise
        except Exception as e:
            if call is not None:
                call.end_attempt()
            error = f"{CALL_FAILED_PREFIX}: {type(e).__name__}: {e}"
            return analysis(None, None, 1, attempt, error, rejections, error, tuple(briefs))


def data_worker(
    conn, models: Sequence[ModelSpec] = MODELS, reporter: Reporter | None = None,
    stop_check: Callable[[], str | None] | None = None,
) -> WorkerOutcome:
    reporter = reporter or Reporter.create()
    stop_check = stop_check or (lambda: None)
    total_notes = conn.execute(COUNT_NOTES_SQL).fetchone()[0]
    processed = 0
    skipped = []

    for index, model in enumerate(models, start=1):
        reason = stop_check()
        if reason:
            reporter.warn(f"not starting {model.label}: {reason}; its pending notes are picked up by the next --analyze")
            return WorkerOutcome(processed, skipped, reason)
        status = ollama_status(model.name)
        if not status.reachable:
            reason = f"Ollama is not reachable at {status.host} ({status.detail}); start it (ollama serve) or set OLLAMA_HOST"
            reporter.error(reason)
            return WorkerOutcome(processed, skipped, reason)
        if not model_served(model.name, status.served):
            reporter.model_skipped(model, f"not pulled on the server (it has: {status.detail}). Run: ollama pull {model.name}")
            skipped.append(model.label)
            continue
        info = status.info(model.name)
        run_processed, stopped = _run_model(conn, model, index, len(models), total_notes, reporter, info, stop_check)
        processed += run_processed
        if stopped:
            return WorkerOutcome(processed, skipped, stopped)

    return WorkerOutcome(processed, skipped, None)


def _run_model(
    conn, model: ModelSpec, index: int, count: int, total_notes: int, reporter: Reporter, info,
    stop_check: Callable[[], str | None],
) -> tuple[int, str | None]:
    rows = pending_notes(conn, model.label)
    pending = len(rows)
    too_long = sum(not note_fits_context(length, model.num_ctx) for _, length in rows)
    run = reporter.begin_model(model, index, count, total_notes, total_notes - pending, pending, 0)

    details = f"{model.name}: {info.describe()}" if info else model.name
    reporter.log(f"[bold]model[/bold]     {details}; context {model.num_ctx:,} tokens; think={model.think!r}")
    plan = f"{total_notes:,} note(s) in the database, {total_notes - pending:,} already analysed with {model.label}, {pending:,} to process"
    if too_long:
        plan += (
            f" ({too_long:,} too long for the {model.num_ctx:,}-token window, to be shortened before "
            f"sending; see InputReduced)"
        )
    reporter.log(f"[bold]notes[/bold]     {plan}.")
    if pending == 0:
        reporter.model_nothing_to_do()
        return 0, None

    if pending:
        reporter.model_loading()
        try:
            loaded = load_model(model)
        except KeyboardInterrupt:
            raise
        except Exception as e:
            reporter.model_load_failed(f"{type(e).__name__}: {e}")
        else:
            reporter.model_loaded(loaded.seconds, loaded.placement, loaded.context_length)

    for position, (note_id, length) in enumerate(rows, start=1):
        reason = stop_check()
        if reason:
            reporter.model_stopped(reason)
            return position - 1, reason
        note = note_text(conn, note_id)
        call = run.begin_note(note_id, position, estimated_prompt_tokens(length), MAX_ATTEMPTS)
        note_started = time.perf_counter()
        analysis = analyze_note(note_id, note, model, call, reporter)
        seconds = round(time.perf_counter() - note_started, 2)
        call.phase = "storing"
        rejections = "\n".join(analysis.rejections) or None
        review_required, review_reason = manual_review(
            analysis.sent_note or note, analysis.result, analysis.llm_failed, analysis.attempts, analysis.error,
            rejections, model.num_ctx,
        )

        insert_result(
            conn,
            note_id,
            model.label,
            analysis.result,
            analysis.raw_response,
            analysis.llm_failed,
            analysis.attempts,
            seconds,
            analysis.error,
            rejections,
            review_required,
            review_reason,
            analysis.input_reduction,
        )

        run.finish_note(analysis, seconds, review_required, review_reason)
        reporter.note_done(call, analysis, seconds, review_required, review_reason)

        if run.call_failures >= CALL_FAILURES_BEFORE_STOP:
            reason = _call_failure_reason(model, run.call_failures, analysis.brief_error)
            reporter.model_stopped(reason)
            return position, reason

        if position % SUMMARY_EVERY == 0 and position < pending:
            reporter.progress_summary()

    reporter.model_finished()
    return pending, None


def _call_failure_reason(model: ModelSpec, failures: int, last_error: str | None) -> str:
    status = ollama_status(model.name)
    if not status.reachable:
        return f"{failures} model calls in a row failed, and Ollama is no longer reachable at {status.host} ({status.detail})"
    if not model_served(model.name, status.served):
        return f"{failures} model calls in a row failed, and the server no longer serves {model.name} (it has: {status.detail})"
    return (
        f"{failures} model calls in a row failed although the server is reachable and serves {model.name}; "
        f"the last error was: {last_error}. Check the server log"
    )
