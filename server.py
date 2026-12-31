import difflib
import json
import re
from pathlib import Path
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import BaseModel, Field
import bid_pack
import facts
from datetime import date
import ingest
import tender_triage

mcp = FastMCP("tender-triage")
LIBRARY = json.loads(
    (Path(__file__).parent / "answer_library.json").read_text(encoding="utf-8")
)
TENDER_FOLDER = Path(__file__).parent / "tenders"
PART_SIZE = 20000
PASS_FAIL = re.compile(r"pass\s*(/|or)\s*fail", re.IGNORECASE)


def load_tender(file_name):
    """Open one file from the tenders folder, or explain why it cannot be opened."""
    files = []
    if TENDER_FOLDER.exists():
        files = sorted(item.name for item in TENDER_FOLDER.iterdir() if item.is_file())
    if file_name not in files:
        available = ", ".join(files) or "none yet"
        raise ToolError(f"No file called {file_name} in the tenders folder. Available files: {available}")
    try:
        return ingest.load(TENDER_FOLDER / file_name)
    except ValueError:
        raise ToolError(f"{file_name} is not a supported type. Use a .pdf, .docx, .md or .txt file.")
    except ImportError:
        raise ToolError("A library for reading this file type is missing. Run: pip install -r requirements.txt")


def simplify(text):
    """Lower case, letters and numbers only, single spaces. Used to compare wording."""
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


@mcp.tool
def get_answer(answer_id: str) -> dict:
    """Get one approved answer from the library by its ID, e.g. A-SEC-01."""
    for answer in LIBRARY["answers"]:
        if answer["id"] == answer_id:
            return answer
    valid_ids = ", ".join(answer["id"] for answer in LIBRARY["answers"])
    raise ToolError(f"No answer with ID {answer_id}. Valid IDs: {valid_ids}")


@mcp.tool
def match_questions(questions: list[str]) -> list[dict]:
    """Check tender questions against the approved answer library.

    Give it the questions exactly as they are written in the tender, one per
    item. For each question it returns a verdict:
    REUSE = an approved answer is on the same subject,
    PARTIAL = an approved answer is close, a person must check it,
    GAP = no approved answer uses similar words.
    This tool compares words, not meaning, so no verdict is final.
    For every REUSE and PARTIAL, read the answer with get_answer and check
    it covers every part of the question. Report anything that is missing,
    and say so plainly if the answer is on the wrong subject.
    For every GAP or PARTIAL, call list_answers before you report it.
    Never write an answer yourself, whatever the verdict.
    """
    if not questions:
        raise ToolError("No questions given. Send at least one question from the tender.")
    for position, question in enumerate(questions, start=1):
        if not question.strip():
            raise ToolError(f"Question {position} is empty. Send the full text of each question.")

    requirements = [
        {"ref": str(position), "question": question}
        for position, question in enumerate(questions, start=1)
    ]
    tender_triage.match_answers(requirements, LIBRARY)

    return [
        {
            "question": item["question"],
            "verdict": item["status"],
            "answer_id": item["best_match_id"],
            "answer_title": item["best_match_title"],
            "team": next((a["owner"] for a in LIBRARY["answers"] if a["id"] == item["best_match_id"]), item["owner"]),
        }
        for item in requirements
    ]


@mcp.tool
def list_answers() -> list[dict]:
    """List every approved answer: its ID, title, subject tags and owning team.

    Use this after match_questions returns GAP or PARTIAL. The matcher misses
    answers that cover the same subject in different words. Read the titles
    and tags. If one looks like it covers the question, read it with
    get_answer and report it as POSSIBLE, which means a person must confirm it.
    Never report a POSSIBLE answer as covered, and never write a new answer.
    """
    return [
        {
            "id": answer["id"],
            "title": answer["title"],
            "tags": answer["tags"],
            "team": answer["owner"],
        }
        for answer in LIBRARY["answers"]
    ]


@mcp.tool
def read_tender(file_name: str, part: int = 1) -> dict:
    """Read a tender document from the tenders folder so you can find its questions.

    Give the file name only, e.g. sample_itt.md. Long documents come back in
    parts: if parts is more than 1, call again with part=2, then part=3, until
    you have read them all. document_type is a guess made from word patterns:
    QUESTION_SET = it looks like questions to answer,
    CONTRACT = it looks like terms and conditions,
    INFORMATION = it looks like background reading.
    The guess is often wrong on real tenders, so never skip a document because
    of it. Read every part and judge for yourself whether a bidder has to
    answer anything. If nothing needs an answer, say so.
    After you list the questions, check them with verify_questions.
    """
    document = load_tender(file_name)
    text = document.text
    parts = max(1, -(-len(text) // PART_SIZE))
    if part < 1 or part > parts:
        raise ToolError(f"{file_name} has {parts} part(s). Ask for a part from 1 to {parts}.")
    document_type, _ = ingest.classify_document(document)
    start = (part - 1) * PART_SIZE
    return {
        "file_name": file_name,
        "document_type": document_type,
        "part": part,
        "parts": parts,
        "text": text[start:start + PART_SIZE],
    }


SCORED = re.compile(r"\bscored\b|\d\s*%|\d\s*(marks|points)\b", re.IGNORECASE)
MAX_PIECES = 3
MAX_GAP = 80


def found_in_pieces(words, document_text):
    """True if the words are all in the document, in order, in up to 3 pieces.

    Tables and page breaks in PDFs push other text into the middle of a
    question. This looks for the question as a few pieces close together.
    """
    position = None
    start_word = 0
    for piece_number in range(MAX_PIECES):
        smallest = 3
        match = None
        for end_word in range(len(words), start_word + smallest - 1, -1):
            piece = " " + " ".join(words[start_word:end_word]) + " "
            if position is None:
                place = document_text.find(piece)
            else:
                place = document_text.find(piece, position, position + MAX_GAP + len(piece))
            if place != -1:
                match = (end_word, place + len(piece) - 1)
                break
        if match is None:
            return False
        start_word, position = match
        if start_word == len(words):
            return True
    return False


def check_question(question, document_text, simple_lines, lines):
    """Check one question against the document. Used by two tools."""
    wording = simplify(question)
    found = f" {wording} " in document_text
    in_pieces = False
    if not found:
        in_pieces = found_in_pieces(wording.split(), document_text)
        found = in_pieces
    closest = None
    pass_fail = None
    if found:
        for simple_line, original_line in simple_lines:
            if wording in simple_line:
                if PASS_FAIL.search(original_line):
                    pass_fail = True
                elif SCORED.search(original_line):
                    pass_fail = False
                break
    else:
        nearest = difflib.get_close_matches(question, lines, n=1, cutoff=0.5)
        closest = nearest[0] if nearest else None
    return {
        "question": question,
        "found": found,
        "in_pieces": in_pieces,
        "pass_fail": pass_fail,
        "closest_text": closest,
    }


def prepare_document(file_name):
    """Load a tender and get its text ready for checking questions against."""
    document = load_tender(file_name)
    document_text = " " + simplify(document.text) + " "
    lines = [line for line in document.text.splitlines() if line.strip()]
    simple_lines = [(simplify(line), line) for line in lines]
    return document_text, simple_lines, lines


@mcp.tool
def verify_questions(file_name: str, questions: list[str]) -> list[dict]:
    """Check that each question really appears in the tender document.

    Call this after read_tender and before match_questions. Give the questions
    as you found them. found = true means the wording is in the document.
    in_pieces = true means it was found broken up by a table or a page break,
    so read that part of the document again to be sure it is one question.
    found = false means it is not there: closest_text shows the nearest real
    line, so correct the question to match the document or drop it.
    Never triage a question that is not found.
    pass_fail = true means the question's own line says Pass/Fail. One failed
    Pass/Fail question disqualifies the whole bid, so always report those
    first. pass_fail = false means its line shows a score or weighting
    instead. pass_fail = null means the line says neither: real tenders often
    mark a whole section Pass/Fail in a heading or a nearby sentence, so check
    the document before you report it.
    """
    if not questions:
        raise ToolError("No questions given. Send at least one question to check.")
    document_text, simple_lines, lines = prepare_document(file_name)
    results = []
    for position, question in enumerate(questions, start=1):
        if not simplify(question):
            raise ToolError(f"Question {position} is empty. Send the full text of each question.")
        results.append(check_question(question, document_text, simple_lines, lines))
    return results


FACTS = json.loads(
    (Path(__file__).parent / "company_facts.json").read_text(encoding="utf-8")
)
OUTCOME_ORDER = ("FAILS", "EXPIRES", "NO_RECORD", "CHECK", "NOT_IN_DOCUMENT", "MEETS")


@mcp.tool
def list_facts() -> list[dict]:
    """List the facts on record about the company: certificates, insurance, policies.

    Call this before check_requirements, so you know which fact_id goes with
    which requirement. These are the only company facts you may state. Never
    give a certificate number, an insurance level, a date or a policy from
    anywhere else, and never assume one exists.
    """
    return FACTS["facts"]


class Requirement(BaseModel):
    """One thing the tender demands of the bidder, matched to a fact on record."""
    quote: str = Field(description="The requirement, in the document's own wording.")
    reference: str = Field(default="", description="Its number in the document, e.g. 1.2.")
    fact_id: str = Field(default="", description="The fact that answers it, e.g. F-INS-01. Empty if no fact on record fits.")
    amount: float | None = Field(default=None, description="The minimum amount of money demanded, in pounds, as a plain number. Leave out if none.")
    needed_until: str | None = Field(default=None, description="A date the fact must still be valid on, as YYYY-MM-DD: the submission deadline, or the contract start if the document gives one.")


def judge_requirements(requirements, document_text, simple_lines, lines):
    """Check each requirement against the document and the facts. Used by two tools."""
    known = {fact["id"]: fact for fact in FACTS["facts"]}
    results = []
    for position, item in enumerate(requirements, start=1):
        label = item.reference or f"item {position}"
        if not simplify(item.quote):
            raise ToolError(f"The quote in {label} is empty. Send the requirement's wording.")
        if item.fact_id and item.fact_id not in known:
            raise ToolError(f"No fact with ID {item.fact_id}. Valid IDs: {', '.join(known)}")
        needed_until = None
        if item.needed_until:
            try:
                needed_until = date.fromisoformat(item.needed_until)
            except ValueError:
                raise ToolError(f"The date in {label} must look like 2027-03-31, not {item.needed_until}.")

        check = check_question(item.quote, document_text, simple_lines, lines)
        fact = known.get(item.fact_id)
        if check["found"]:
            outcome, detail = facts.judge(fact, item.quote, item.amount, needed_until)
        else:
            outcome, detail = "NOT_IN_DOCUMENT", f"Nearest real line: {check['closest_text']}"
        results.append({
            "reference": item.reference,
            "quote": item.quote,
            "outcome": outcome,
            "detail": detail,
            "pass_fail": check["pass_fail"],
            "fact": fact,
        })
    return results


@mcp.tool
def check_requirements(file_name: str, requirements: list[Requirement]) -> list[dict]:
    """Check what the tender demands of the company against the facts on record.

    Use this for hard requirements: certifications, insurance levels, turnover,
    registrations, policies and anything marked MUST, minimum, mandatory or
    Pass/Fail. Call list_facts first. Send one item per requirement. Copy any
    amount and date from the document. Never guess them.
    The tool confirms the wording is in the document, then compares:
    MEETS = the fact on record satisfies it,
    FAILS = the fact is not held, or the amount on record is too low,
    EXPIRES = held now, but it runs out before the date needed,
    NO_RECORD = nothing on record: a person must supply it,
    CHECK = the tool could not compare: read the detail,
    NOT_IN_DOCUMENT = the wording is not in the document: correct it or drop it.
    Results come back worst first. Report every FAILS, EXPIRES and NO_RECORD
    before anything else, with the detail as given. Never soften a FAILS.
    """
    if not requirements:
        raise ToolError("No requirements given. Send at least one requirement from the tender.")
    document_text, simple_lines, lines = prepare_document(file_name)
    results = judge_requirements(requirements, document_text, simple_lines, lines)
    results.sort(key=lambda result: OUTCOME_ORDER.index(result["outcome"]))
    return results


PACK_FOLDER = Path(__file__).parent / "packs"
STATUSES = ("REUSE", "PARTIAL", "GAP")


class PackRow(BaseModel):
    """One question for the bid pack, with your judgement of it."""
    question: str = Field(description="The question, in the document's own wording.")
    status: str = Field(description="REUSE, PARTIAL or GAP: your judgement after reading the answer.")
    reference: str = Field(default="", description="The question's number in the document, e.g. 2.3.")
    answer_id: str = Field(default="", description="The approved answer you judged, e.g. A-SEC-01. Empty for a GAP.")
    note: str = Field(default="", description="What the approved answer does not cover, in a few words.")
    pass_fail: bool = Field(default=False, description="True if the document makes this question Pass/Fail.")
    weighting: float | None = Field(default=None, description="Percent of the marks, as a number. Leave out if the document gives none.")
    word_limit: int | None = Field(default=None, description="Maximum words allowed. Leave out if the document gives none.")


@mcp.tool
def build_bid_pack(file_name: str, rows: list[PackRow], requirements: list[Requirement] | None = None) -> dict:
    """Write the bid pack for a tender: a tracker spreadsheet and a draft response.

    Call this last, after you have verified the questions, matched them and
    read every answer you are relying on. Send one row per question, in the
    document's order. status is your final judgement:
    REUSE = the approved answer covers every part of the question,
    PARTIAL = an approved answer covers part of it; say what is missing in note,
    GAP = no approved answer; leave answer_id empty.
    Copy weighting and word_limit from the document. Never guess them.
    If you ran check_requirements, send the same requirements here too, each
    with the reference of the question it belongs to. The tool checks them
    again and puts the result beside that question.
    The tool checks every question and requirement is in the document and
    every answer_id is real. If any are not, nothing is written and it tells
    you which to fix. It then counts words against limits, adds up the marks
    and writes two files. Report the folder, the marks covered, every
    Pass/Fail question at risk, every company fact problem and every warning.
    Never describe the pack as final: a person must confirm each status.
    """
    if not rows:
        raise ToolError("No rows given. Send one row for each question in the tender.")
    document_text, simple_lines, lines = prepare_document(file_name)
    answers = {answer["id"]: answer for answer in LIBRARY["answers"]}

    problems = []
    checks = []
    for position, row in enumerate(rows, start=1):
        label = row.reference or f"row {position}"
        if not simplify(row.question):
            raise ToolError(f"The question in {label} is empty. Send the full text of each question.")
        check = check_question(row.question, document_text, simple_lines, lines)
        checks.append(check)
        if not check["found"]:
            problems.append(f"{label}: question not found in the document. Nearest real line: {check['closest_text']}")
        status = row.status.strip().upper()
        if status not in STATUSES:
            problems.append(f"{label}: status must be REUSE, PARTIAL or GAP, not {row.status}.")
        elif status == "GAP" and row.answer_id:
            problems.append(f"{label}: a GAP has no answer, so leave answer_id empty.")
        elif status != "GAP" and row.answer_id not in answers:
            problems.append(f"{label}: {status} needs a real answer_id. {row.answer_id or 'None'} is not in the library.")

    fact_checks = judge_requirements(requirements or [], document_text, simple_lines, lines)
    for item in fact_checks:
        if item["outcome"] == "NOT_IN_DOCUMENT":
            problems.append(f"Requirement {item['reference'] or item['quote'][:40]}: wording not found in the document. {item['detail']}")
    if problems:
        raise ToolError("Nothing was written. Fix these and send everything again:\n" + "\n".join(problems))

    references = {row.reference for row in rows if row.reference}
    by_reference = {}
    for item in fact_checks:
        if item["reference"] in references:
            by_reference.setdefault(item["reference"], []).append(item)
    other_requirements = [item for item in fact_checks if item["reference"] not in references]

    requirements_for_matcher = [{"ref": str(position), "question": row.question} for position, row in enumerate(rows, start=1)]
    tender_triage.match_answers(requirements_for_matcher, LIBRARY)

    pack_rows = []
    for row, check, matched in zip(rows, checks, requirements_for_matcher):
        status = row.status.strip().upper()
        answer = answers.get(row.answer_id) if status != "GAP" else None
        words = bid_pack.count_words(answer["text"]) if answer else 0
        row_facts = by_reference.get(row.reference, [])
        pack_rows.append({
            "ref": row.reference,
            "question": row.question,
            "pass_fail": bool(row.pass_fail or check["pass_fail"]),
            "weighting": row.weighting,
            "word_limit": row.word_limit,
            "status": status,
            "answer_id": answer["id"] if answer else "",
            "answer_title": answer["title"] if answer else "",
            "answer_text": answer["text"] if answer else "",
            "answer_words": words,
            "fit": bid_pack.word_fit(words, row.word_limit),
            "last_used": answer["last_used"] if answer else "",
            "team": answer["owner"] if answer else matched["owner"],
            "note": row.note,
            "matcher_verdict": matched["status"],
            "fact_outcome": bid_pack.worst([item["outcome"] for item in row_facts]),
            "fact_detail": " ".join(
                f'{item["fact"]["name"] + ": " if item["fact"] else ""}{item["detail"]}'
                + (f' {item["fact"]["detail"]}' if item["fact"] and item["outcome"] == "MEETS" and item["fact"].get("detail") else "")
                for item in row_facts
            ),
        })

    summary = bid_pack.score(pack_rows, other_requirements)
    folder = PACK_FOLDER / Path(file_name).stem
    folder.mkdir(parents=True, exist_ok=True)
    try:
        bid_pack.write_tracker(pack_rows, summary, file_name, folder / "tracker.xlsx")
        bid_pack.write_draft(pack_rows, file_name, folder / "draft_response.docx")
    except ImportError:
        raise ToolError("A library for writing the pack is missing. Run: pip install -r requirements.txt")
    except PermissionError:
        raise ToolError("The pack could not be saved. Close tracker.xlsx and draft_response.docx if they are open, then try again.")
    return {"folder": str(folder), "files": ["tracker.xlsx", "draft_response.docx"], **summary}


if __name__ == "__main__":
    mcp.run()