import difflib
import json
import re
from pathlib import Path
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
import ingest
import tender_triage

mcp = FastMCP("tender-triage")
LIBRARY = json.loads(
    (Path(__file__).parent / "answer_library.json").read_text(encoding="utf-8")
)
TENDER_FOLDER = Path(__file__).parent / "tenders"
PART_SIZE = 20000
PASS_FAIL = re.compile(r"pass\s*/\s*fail", re.IGNORECASE)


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
    you have read them all. document_type says what the file is:
    QUESTION_SET = it contains questions to answer,
    CONTRACT = terms and conditions, do not take questions from it,
    INFORMATION = background reading, do not take questions from it.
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


@mcp.tool
def verify_questions(file_name: str, questions: list[str]) -> list[dict]:
    """Check that each question really appears in the tender document.

    Call this after read_tender and before match_questions. Give the questions
    as you found them. found = true means the wording is in the document.
    found = false means it is not: closest_text shows the nearest real line,
    so correct the question to match the document or drop it.
    Never triage a question that is not found.
    pass_fail = true means the document marks the question Pass/Fail. One
    failed Pass/Fail question disqualifies the whole bid, so always report
    those first. pass_fail = null means the tool could not tell: check it.
    """
    if not questions:
        raise ToolError("No questions given. Send at least one question to check.")
    document = load_tender(file_name)
    document_text = simplify(document.text)
    lines = [line for line in document.text.splitlines() if line.strip()]
    simple_lines = [(simplify(line), line) for line in lines]

    results = []
    for position, question in enumerate(questions, start=1):
        wording = simplify(question)
        if not wording:
            raise ToolError(f"Question {position} is empty. Send the full text of each question.")
        found = wording in document_text
        closest = None
        pass_fail = None
        if found:
            for simple_line, original_line in simple_lines:
                if wording in simple_line:
                    pass_fail = bool(PASS_FAIL.search(original_line))
                    break
        else:
            nearest = difflib.get_close_matches(question, lines, n=1, cutoff=0.5)
            closest = nearest[0] if nearest else None
        results.append({
            "question": question,
            "found": found,
            "pass_fail": pass_fail,
            "closest_text": closest,
        })
    return results


if __name__ == "__main__":
    mcp.run()