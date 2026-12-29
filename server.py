import json
from pathlib import Path
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
import tender_triage

mcp = FastMCP("tender-triage")
LIBRARY = json.loads(
    (Path(__file__).parent / "answer_library.json").read_text(encoding="utf-8")
)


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
    REUSE = an approved answer already covers this,
    PARTIAL = an approved answer is close, a person must check it,
    GAP = no approved answer uses similar words.
    Use get_answer with the answer_id to read the approved answer.
    This tool compares words, not meaning. So for every GAP or PARTIAL,
    call list_answers before you report it.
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
            "team": item["owner"],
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


if __name__ == "__main__":
    mcp.run()