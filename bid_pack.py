"""Builds the bid pack: a tracker spreadsheet and a draft response document.

server.py checks every row first. This file only does the arithmetic and
writes the two files, so the same checked rows always give the same pack.
"""

STATUS_COLOURS = {"REUSE": "C6EFCE", "PARTIAL": "FFEB9C", "GAP": "FFC7CE"}
FACT_COLOURS = {"MEETS": "C6EFCE", "CHECK": "FFEB9C", "NO_RECORD": "FFEB9C",
                "EXPIRES": "F4B084", "FAILS": "F4B084"}
FACT_PROBLEMS = ("FAILS", "EXPIRES", "NO_RECORD", "CHECK")
RISK_COLOUR = "F4B084"
HEADER_COLOUR = "1F3864"

COLUMNS = [
    ("Ref", 8), ("Question", 60), ("Pass/Fail", 10), ("Weighting %", 12),
    ("Word limit", 11), ("Status", 10), ("Answer ID", 11), ("Answer title", 34),
    ("Team", 22), ("Answer words", 13), ("Fit", 16), ("Last used", 12),
    ("Still needed", 44), ("Fact check", 12), ("Fact detail", 48),
    ("Word matcher said", 17), ("Done?", 9),
]


def column(name):
    """The position of a tracker column, counting from 1."""
    return [title for title, _ in COLUMNS].index(name) + 1


def count_words(text):
    return len(text.split())


def word_fit(words, limit):
    """Compare an answer's length with the question's word limit."""
    if not words or not limit:
        return ""
    if words > limit:
        return f"OVER by {words - limit}"
    return f"{limit - words} to spare"


def percent(part, whole):
    return round(100 * part / whole) if whole else 0


def worst(outcomes):
    """The most serious of several fact check outcomes, or '' if there are none."""
    order = FACT_PROBLEMS + ("MEETS",)
    return min(outcomes, key=order.index) if outcomes else ""


def score(rows, other_requirements=()):
    """Add up how much of the tender the approved answers already cover."""
    scored = [row for row in rows if not row["pass_fail"]]
    weighted = [row for row in scored if row["weighting"] is not None]
    marks = sum(row["weighting"] for row in weighted)
    by_status = {
        status: sum(row["weighting"] for row in weighted if row["status"] == status)
        for status in STATUS_COLOURS
    }
    pass_fail = [row for row in rows if row["pass_fail"]]
    at_risk = [row for row in pass_fail
               if row["status"] != "REUSE" or row["fact_outcome"] in FACT_PROBLEMS]
    fact_problems = [
        {"ref": row["ref"], "outcome": row["fact_outcome"], "detail": row["fact_detail"], "pass_fail": row["pass_fail"]}
        for row in rows if row["fact_outcome"] in FACT_PROBLEMS
    ] + [
        {"ref": item["reference"], "outcome": item["outcome"],
         "detail": f'{item["quote"]} {item["detail"]}', "pass_fail": bool(item["pass_fail"])}
        for item in other_requirements if item["outcome"] in FACT_PROBLEMS
    ]
    fact_problems.sort(key=lambda item: FACT_PROBLEMS.index(item["outcome"]))

    warnings = []
    if weighted and round(marks, 1) != 100:
        warnings.append(f"The weightings given add up to {marks:g}%, not 100%.")
    missing = len(scored) - len(weighted)
    if missing:
        warnings.append(f"{missing} scored question(s) have no weighting, so they are left out of the marks.")
    over = [row["ref"] or row["question"][:40] for row in rows if row["fit"].startswith("OVER")]
    if over:
        warnings.append("Approved answer is over the word limit for: " + ", ".join(over))

    return {
        "questions": len(rows),
        "marks_with_a_weighting": marks,
        "marks_covered_by_approved_answers": by_status["REUSE"],
        "marks_partly_covered": by_status["PARTIAL"],
        "marks_with_nothing": by_status["GAP"],
        "percent_of_marks_covered": percent(by_status["REUSE"], marks),
        "pass_fail_questions": len(pass_fail),
        "pass_fail_covered": len(pass_fail) - len(at_risk),
        "pass_fail_at_risk": [
            {"ref": row["ref"], "question": row["question"], "status": row["status"],
             "fact_check": row["fact_outcome"], "team": row["team"]}
            for row in at_risk
        ],
        "company_fact_problems": fact_problems,
        "warnings": warnings,
    }


def write_tracker(rows, summary, tender_name, path):
    """Write the spreadsheet: a summary sheet and one row per question."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    book = Workbook()
    front = book.active
    front.title = "Summary"
    front.column_dimensions["A"].width = 44
    front.column_dimensions["B"].width = 70
    front.append([f"Bid pack: {tender_name}"])
    front["A1"].font = Font(bold=True, size=14)
    front.append([])
    marks = summary["marks_with_a_weighting"]
    for label, value in [
        ("Questions", str(summary["questions"])),
        ("Marks covered by approved answers",
         f'{summary["marks_covered_by_approved_answers"]:g} of {marks:g} ({summary["percent_of_marks_covered"]}%)'),
        ("Marks partly covered", f'{summary["marks_partly_covered"]:g}'),
        ("Marks with nothing to start from", f'{summary["marks_with_nothing"]:g}'),
        ("Pass/Fail questions covered", f'{summary["pass_fail_covered"]} of {summary["pass_fail_questions"]}'),
    ]:
        front.append([label, value])
    front.append([])
    front.append(["Pass/Fail questions at risk"])
    front.cell(row=front.max_row, column=1).font = Font(bold=True)
    if not summary["pass_fail_at_risk"]:
        front.append(["None"])
    for item in summary["pass_fail_at_risk"]:
        label = f'{item["ref"]} {item["status"]}'
        if item["fact_check"] in FACT_PROBLEMS:
            label += f', fact check {item["fact_check"]}'
        front.append([f'{label} ({item["team"]})'.strip(), item["question"]])
        for cell in front[front.max_row]:
            cell.fill = PatternFill("solid", start_color=RISK_COLOUR)
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    if summary["company_fact_problems"]:
        front.append([])
        front.append(["Company facts: problems"])
        front.cell(row=front.max_row, column=1).font = Font(bold=True)
        for item in summary["company_fact_problems"]:
            front.append([f'{item["ref"]} {item["outcome"]}'.strip(), item["detail"]])
            for cell in front[front.max_row]:
                cell.fill = PatternFill("solid", start_color=FACT_COLOURS[item["outcome"]])
                cell.alignment = Alignment(wrap_text=True, vertical="top")
    if summary["warnings"]:
        front.append([])
        front.append(["Check these"])
        front.cell(row=front.max_row, column=1).font = Font(bold=True)
        for warning in summary["warnings"]:
            front.append([warning])
    front.append([])
    front.append(["Answers are word for word from the approved library. Statuses are Claude's reading and need a person to confirm them."])

    sheet = book.create_sheet("Tracker")
    sheet.append([name for name, _ in COLUMNS])
    for number, (_, width) in enumerate(COLUMNS, start=1):
        cell = sheet.cell(row=1, column=number)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", start_color=HEADER_COLOUR)
        sheet.column_dimensions[cell.column_letter].width = width
    for row in rows:
        sheet.append([
            row["ref"], row["question"], "Yes" if row["pass_fail"] else "",
            row["weighting"], row["word_limit"], row["status"], row["answer_id"],
            row["answer_title"], row["team"], row["answer_words"] or None, row["fit"],
            row["last_used"], row["note"], row["fact_outcome"], row["fact_detail"],
            row["matcher_verdict"], "",
        ])
        line = sheet.max_row
        for cell in sheet[line]:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
        sheet.cell(row=line, column=column("Status")).fill = PatternFill("solid", start_color=STATUS_COLOURS[row["status"]])
        if row["pass_fail"] and (row["status"] != "REUSE" or row["fact_outcome"] in FACT_PROBLEMS):
            sheet.cell(row=line, column=column("Pass/Fail")).fill = PatternFill("solid", start_color=RISK_COLOUR)
        if row["fit"].startswith("OVER"):
            sheet.cell(row=line, column=column("Fit")).fill = PatternFill("solid", start_color=RISK_COLOUR)
        if row["fact_outcome"]:
            sheet.cell(row=line, column=column("Fact check")).fill = PatternFill("solid", start_color=FACT_COLOURS[row["fact_outcome"]])
    sheet.freeze_panes = "C2"
    sheet.auto_filter.ref = sheet.dimensions
    done = DataValidation(type="list", formula1='"Yes,No"', allow_blank=True)
    sheet.add_data_validation(done)
    letter = get_column_letter(column("Done?"))
    done.add(f"{letter}2:{letter}{sheet.max_row}")
    for page in (front, sheet):
        page.page_setup.orientation = "landscape"
        page.page_setup.fitToHeight = 0
        page.sheet_properties.pageSetUpPr.fitToPage = True
    book.save(path)


def write_draft(rows, tender_name, path):
    """Write the draft response: approved answers pasted in, gaps marked."""
    from docx import Document

    document = Document()
    document.add_heading(f"Draft response: {tender_name}", level=0)
    document.add_paragraph(
        "Approved answers below are pasted word for word from the answer library. "
        "Nothing in them was written by AI. The 'Still needed' notes are Claude's "
        "reading of the question and must be checked by a person. Company facts "
        "are copied from the facts file and compared by code."
    )
    for row in rows:
        document.add_heading(f'{row["ref"]} {row["question"]}'.strip(), level=2)
        facts = [f'Status: {row["status"]}']
        if row["pass_fail"]:
            facts.append("PASS/FAIL")
        if row["weighting"] is not None:
            facts.append(f'Weighting: {row["weighting"]:g}%')
        if row["word_limit"]:
            facts.append(f'Word limit: {row["word_limit"]}')
        facts.append(f'Team: {row["team"]}')
        document.add_paragraph(" | ".join(facts)).runs[0].bold = True
        if row["status"] == "GAP":
            document.add_paragraph(f'TO WRITE. Nothing approved to start from. Owner: {row["team"]}.')
        else:
            source = f'Approved answer {row["answer_id"]}: {row["answer_title"]} (last used {row["last_used"]}'
            if row["fit"]:
                source += f', {row["answer_words"]} words, {row["fit"]}'
            document.add_paragraph(source + ")").runs[0].italic = True
            document.add_paragraph(row["answer_text"])
        if row["note"]:
            document.add_paragraph(f'Still needed: {row["note"]}')
        if row["fact_outcome"]:
            document.add_paragraph(f'Company facts ({row["fact_outcome"]}): {row["fact_detail"]}')
    document.save(path)