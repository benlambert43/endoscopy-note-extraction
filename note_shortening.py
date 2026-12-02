import re
from typing import NamedTuple

from llm_analysis import max_note_chars, note_fits_context

PROCEDURE_TERMS_RE = re.compile(
    r"biops|duoden|\bbulb\b|(?<!vitamin )\bd\s?[123]\b|endoscop|\begd\b|esophagogastro|gastroscop|"
    r"colonoscop|\bscope|\bgif\b|olympus|pentax|fujinon|forceps",
    re.I,
)
STAFF_TERMS_RE = re.compile(
    r"\bfellows?\b|attending|supervis|attest|teaching|\b(was|were|not) present\b|"
    r"\bpresent (for|during|throughout|at|and)\b|immediately available|\bstaff (involved|only)\b|specimen|patholog",
    re.I,
)
KEY_TERMS_RE = re.compile(f"{PROCEDURE_TERMS_RE.pattern}|{STAFF_TERMS_RE.pattern}", re.I)

_HEADER_COLON_RE = re.compile(r"^(?P<name>[A-Z][A-Za-z0-9 /&,()'\-]{0,48}?)\s*:(?P<rest>.*)$")
_HEADER_CAPS_RE = re.compile(r"^(?P<name>[A-Z][A-Z0-9 /&,()'\-]{2,48})$")
_MAX_HEADER_WORDS = 6

BOILERPLATE_HEADER_RE = re.compile(
    r"^((current|home|active|outpatient|inpatient|discharge|prior to admission|scheduled|prn|continuous)\s+)?"
    r"(medications?|meds|infusions)\b|"
    r"^allerg|"
    r"^(past\s+)?(medical|surgical|family|social|ob|obstetric|birth)\s+(history|hx)\b|^(pmh|psh|fhx?|shx?|pmhx)\b|"
    r"^history of present illness\b|^hpi\b|^interval history\b|"
    r"^review of systems\b|^ros\b|"
    r"^vitals?\b|^vital signs\b|^labs?\b|^laboratory\b|^(lab )?results reviewed\b|^lab results\b|"
    r"^no results\b|^collection time\b|^bmp\b|^cbc\b|^coagulation\b|^radiologic studies\b|^imaging\b|"
    r"^(physical\s+)?exam(ination)?\b|^objective\b|^general( appearance)?\b|^gen\b|^heent\b|^head\b|^eyes\b|"
    r"^ears\b|^nose\b|^mouth\b|^throat\b|^neck\b|^chest\b|^lungs\b|^resp(iratory)?\b|^heart\b|^cv\b|"
    r"^cardiovascular\b|^abd(omen)?\b|^ext(remities)?\b|^skin\b|^neuro(logic(al)?)?\b|^psych\b|^pulses\b|"
    r"^(current |admission |patient |birth )?weight\b|^weight (loss|review)\b|^diet\b|^energy intake\b|"
    r"^(lip documentation of |type of )?malnutrition\b|^dietitian\b|^nutrition-focused\b|^fluid\b|"
    r"^i/o\b|^in\b|^out\b|^net\b|^peep\b|^map\b|^bp\b|^bp/abp\b|^hr\b|^spo2\b|^vent\b|"
    r"^problem list\b|^immunizations?\b|^code status\b|^goals of care\b|^fax\b|"
    r"^(informed\s+)?consent\b|^sedation\b|^anesthesia\b|^anaesthesia\b",
    re.I,
)

BOILERPLATE_PARAGRAPH_RE = re.compile(
    r"^(after\s+)?(informed\s+)?consent\b|^the\s+risks,?\s+benefits|^risks,?\s+benefits|"
    r"^(moderate|conscious|deep)\s+sedation\b|^sedation\b|^the patient was (sedated|placed)|"
    r"^(monitored anesthesia care|mac)\b",
    re.I,
)

RELEVANT_HEADER_RE = re.compile(
    r"procedure|finding|impression|specimen|patholog|biops|attest|attending|fellow|staff|"
    r"physician|endoscopist|performed by|surgeon|provider|assistant|operator|participant|"
    r"personnel|instrument|scope|equipment|technique|description|intervention|teaching|"
    r"operat|endoscop|\begd\b|colonoscop|post-?op",
    re.I,
)

MAX_UNIT_CHARS = 400
STEP3_ORDER = (
    (PROCEDURE_TERMS_RE, 0), (PROCEDURE_TERMS_RE, 1), (STAFF_TERMS_RE, 0),
    (PROCEDURE_TERMS_RE, 2), (STAFF_TERMS_RE, 1), (STAFF_TERMS_RE, 2),
)
_SENTENCE_END_RE = re.compile(r"(?<=[.;!?])\s+")

GAP = "[...]"

STEP_BOILERPLATE = "boilerplate removed"
STEP_SECTIONS = "relevant sections kept"
STEP_KEYWORDS = "keyword passages kept"


class Shortened(NamedTuple):
    text: str
    steps: tuple[str, ...]
    original_chars: int

    def describe(self) -> str:
        return f"{', '.join(self.steps)}; {self.original_chars:,} to {len(self.text):,} characters"


def shorten_note(note: str, context_length: int) -> Shortened | None:
    text = note
    steps = []
    for name, step in (
        (STEP_BOILERPLATE, remove_boilerplate),
        (STEP_SECTIONS, keep_relevant_sections),
        (STEP_KEYWORDS, keep_keyword_passages),
    ):
        shorter = step(text, context_length)
        if shorter is None or shorter == text:
            continue
        text = shorter
        steps.append(name)
        if note_fits_context(text, context_length):
            return Shortened(text, tuple(steps), len(note))
    return None


def _header(line: str) -> tuple[str, str] | None:
    match = _HEADER_COLON_RE.match(line) or _HEADER_CAPS_RE.match(line)
    if not match:
        return None
    name = match.group("name").strip()
    if not name or len(name.split()) > _MAX_HEADER_WORDS:
        return None
    rest = match.groupdict().get("rest") or ""
    return name, rest.strip()


def _sections(text: str) -> list[tuple[str | None, list[str]]]:
    sections = [(None, [])]
    for line in text.split("\n"):
        header = _header(line)
        if header:
            sections.append((header[0], [line]))
        else:
            sections[-1][1].append(line)
    if not sections[0][1]:
        sections.pop(0)
    return sections


_BREAK_RUN_RE = re.compile(r"[ \t\xa0]{4,}|[ \t\xa0]{2,}(?=[A-Z][A-Za-z0-9 /&,()'\-]{0,48}?:)")


def _tidy(text: str) -> str:
    text = _BREAK_RUN_RE.sub("\n", text.replace("\r\n", "\n").replace("\r", "\n"))
    lines = [re.sub(r"[ \t\f\v\xa0]+", " ", line).strip() for line in text.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _join(blocks: list[tuple[int, str]]) -> str:
    parts = []
    previous = None
    for position, block in blocks:
        if previous is not None and position != previous + 1:
            parts.append(GAP)
        elif previous is None and position != 0:
            parts.append(GAP)
        parts.append(block)
        previous = position
    return "\n".join(parts)


def remove_boilerplate(text: str, context_length: int | None = None) -> str:
    kept = []
    seen_headers = set()
    for name, lines in _sections(_tidy(text)):
        body = "\n".join([_header(lines[0])[1], *lines[1:]]) if name else "\n".join(lines)
        if name and BOILERPLATE_HEADER_RE.search(name) and not KEY_TERMS_RE.search(body):
            continue
        if name:
            key = name.lower()
            if key in seen_headers and not _header(lines[0])[1]:
                lines = lines[1:]
            seen_headers.add(key)
        lines = [
            line for line in lines
            if not (BOILERPLATE_PARAGRAPH_RE.search(line) and not KEY_TERMS_RE.search(line))
        ]
        block = "\n".join(lines).strip()
        if block:
            kept.append(block)
    return "\n".join(kept)


def keep_relevant_sections(text: str, context_length: int | None = None) -> str | None:
    sections = _sections(text)
    if sum(name is not None for name, _ in sections) < 2:
        return None
    kept = []
    relevant = 0
    for position, (name, lines) in enumerate(sections):
        block = "\n".join(lines).strip()
        if name is None:
            if block:
                kept.append((position, block))
        elif RELEVANT_HEADER_RE.search(name) or KEY_TERMS_RE.search(block):
            kept.append((position, block))
            relevant += 1
    if not relevant:
        return None
    return _join(kept)


def _units(text: str) -> list[str]:
    units = []
    for line in text.split("\n"):
        line = line.strip()
        if not line or line == GAP:
            continue
        if len(line) > MAX_UNIT_CHARS:
            units.extend(s for s in _SENTENCE_END_RE.split(line) if s)
        else:
            units.append(line)
    return units


def keep_keyword_passages(text: str, context_length: int) -> str | None:
    units = _units(text)
    if not any(KEY_TERMS_RE.search(unit) for unit in units):
        return None
    limit = max_note_chars(context_length)
    chosen: set[int] = set()

    def render(indices) -> str:
        return _join([(i, units[i]) for i in sorted(indices)])

    for terms, distance in STEP3_ORDER:
        for i in (i for i, unit in enumerate(units) if terms.search(unit)):
            for j in sorted({i - distance, i + distance}):
                if 0 <= j < len(units) and j not in chosen:
                    if len(render(chosen | {j})) <= limit:
                        chosen.add(j)
    if not chosen:
        return None
    return render(chosen)
