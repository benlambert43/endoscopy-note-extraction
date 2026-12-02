from llm_analysis import (
    CALL_FAILED, CONTEXT_LENGTH, NOT_SENT, estimated_prompt_tokens, failure_kind, is_loop_rejection,
    note_fits_context,
)


def manual_review(
    note: str,
    result: dict | None,
    llm_failed: int,
    attempts: int,
    error: str | None,
    rejections: str | None = None,
    context_length: int = CONTEXT_LENGTH,
) -> tuple[bool, str | None]:
    reasons = []
    kind = failure_kind(error) if llm_failed else None
    too_long = kind == NOT_SENT

    if llm_failed:
        if kind == NOT_SENT:
            reasons.append("note too long for the context window, so the model did not read it in full; see Failure reason")
        elif kind == CALL_FAILED:
            reasons.append("the model call failed; see Failure reason")
        else:
            reasons.append("no answer the note supports; see Failure reason")
    elif attempts > 1:
        if rejections is None:
            reasons.append(
                f"accepted on attempt {attempts} after {attempts - 1} rejected answer(s) "
                f"(reasons not recorded)"
            )
        else:
            content = [line for line in rejections.split("\n") if line and not is_loop_rejection(line)]
            if content:
                reasons.append(
                    f"accepted on attempt {attempts} after {len(content)} rejected answer(s), "
                    f"repetition loops not counted; see Rejected attempts"
                )

    if result:
        if result.get("Endoscopy") == 1 and result.get("ScopeType") is None:
            reasons.append("upper endoscopy documented but no scope name found")
        if result.get("DuodenalBiopsiesTaken") == 1 and result.get("NumberOfDuodenalBiopsies") is None:
            reasons.append("duodenal biopsies taken but no count stated")

    if not too_long and not note_fits_context(note, context_length):
        reasons.append(
            f"note is about {estimated_prompt_tokens(note)} prompt tokens, more than the "
            f"{context_length}-token context window allows; the model may not have seen all of it"
        )

    return (bool(reasons), "; ".join(reasons) or None)
