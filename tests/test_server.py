"""
Checks on the eight MCP tools in server.py. Run from the repository root:

    python -m unittest discover tests

Each test starts the real server in memory and calls a tool the way Claude
does, so a change that breaks what a tool returns fails here first.

The checks that need a real-looking tender build a small one in a temporary
folder. Three of them copy faults found on public tenders in December 2026:
a question split by a table cell, a Pass/Fail rule that sits in a section
heading, and an ordinary sentence that happens to use the word "points".
"""

import asyncio
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastmcp import Client                    # noqa: E402
from fastmcp.exceptions import ToolError      # noqa: E402

import server                                 # noqa: E402


def call(tool, **arguments):
    """Call one tool on the in-memory server and return what it sent back."""
    async def run():
        async with Client(server.mcp) as client:
            result = await client.call_tool(tool, arguments)
            return json.loads(result.content[0].text)
    return asyncio.run(run())


def sample_rows():
    """One bid pack row per sample question, judged the way the word matcher does."""
    rows = []
    for line in (ROOT / "sample_itt.md").read_text(encoding="utf-8").splitlines():
        reference, _, rest = line.partition(" ")
        if not (reference.count(".") == 1 and reference.replace(".", "").isdigit()):
            continue
        question, _, bracket = rest.strip().rpartition(" (")
        row = {"reference": reference, "question": question}
        for part in bracket.rstrip(")").split(","):
            words = part.split()
            if part.strip().startswith("Weighted"):
                row["weighting"] = int(words[1].rstrip("%"))
            if part.strip().startswith("max"):
                row["word_limit"] = int(words[1])
        rows.append(row)
    verdicts = call("match_questions", questions=[row["question"] for row in rows])
    for row, verdict in zip(rows, verdicts):
        row["status"] = verdict["verdict"]
        if verdict["answer_id"]:
            row["answer_id"] = verdict["answer_id"]
    return rows


def sample_questions():
    """The 35 questions in the sample tender, without their reference numbers."""
    questions = []
    for line in (ROOT / "sample_itt.md").read_text(encoding="utf-8").splitlines():
        reference, _, rest = line.partition(" ")
        if reference.count(".") == 1 and reference.replace(".", "").isdigit():
            questions.append(rest.strip())
    return questions


SPLIT_TENDER = """Annex 2 - Questions

Section 1 - Mandatory questions
All questions in this section are mandatory and are to be considered as Pass or Fail questions.

1.1 Has your organisation been convicted of an offence covered by the previous two points in the last five years?
1.2 Please confirm that you hold public liability insurance.

Section 2 - Company information
2.2 Is your organisation an intermediary company, as
Yes No
defined by IR35?
2.3 Describe your approach to delivering the event. (Weighted 40%)
"""


class ToolList(unittest.TestCase):
    def test_server_offers_exactly_eight_tools(self):
        async def names():
            async with Client(server.mcp) as client:
                return sorted(tool.name for tool in await client.list_tools())
        self.assertEqual(asyncio.run(names()), [
            "build_bid_pack", "check_requirements", "get_answer", "list_answers",
            "list_facts", "match_questions", "read_tender", "verify_questions",
        ])


class AnswerLibrary(unittest.TestCase):
    def test_get_answer_returns_the_answer(self):
        answer = call("get_answer", answer_id="A-SEC-01")
        self.assertEqual(answer["id"], "A-SEC-01")
        self.assertTrue(answer["text"])

    def test_get_answer_rejects_an_unknown_id_and_lists_real_ones(self):
        with self.assertRaises(ToolError) as error:
            call("get_answer", answer_id="A-SEC-99")
        self.assertIn("A-SEC-01", str(error.exception))

    def test_list_answers_gives_every_answer_without_its_text(self):
        answers = call("list_answers")
        self.assertEqual(len(answers), len(server.LIBRARY["answers"]))
        self.assertEqual(set(answers[0]), {"id", "title", "tags", "team"})


class Matching(unittest.TestCase):
    def test_sample_verdicts_match_the_published_figures(self):
        results = call("match_questions", questions=sample_questions())
        counts = {}
        for item in results:
            counts[item["verdict"]] = counts.get(item["verdict"], 0) + 1
        self.assertEqual(counts, {"REUSE": 19, "PARTIAL": 3, "GAP": 13})

    def test_team_is_the_owner_of_the_matched_answer(self):
        owners = {answer["id"]: answer["owner"] for answer in server.LIBRARY["answers"]}
        for item in call("match_questions", questions=sample_questions()):
            if item["verdict"] != "GAP":
                self.assertEqual(item["team"], owners[item["answer_id"]])

    def test_rejects_no_questions_and_empty_questions(self):
        with self.assertRaises(ToolError):
            call("match_questions", questions=[])
        with self.assertRaises(ToolError):
            call("match_questions", questions=["A real question?", "   "])


class ReadingTenders(unittest.TestCase):
    def test_reads_the_sample_tender(self):
        result = call("read_tender", file_name="sample_itt.md")
        self.assertEqual(result["document_type"], "QUESTION_SET")
        self.assertEqual(result["parts"], 1)
        self.assertIn("Cyber Essentials Plus", result["text"])

    def test_only_opens_files_inside_the_tenders_folder(self):
        for name in ("../server.py", str(ROOT / "answer_library.json"), "missing.pdf"):
            with self.assertRaises(ToolError) as error:
                call("read_tender", file_name=name)
            self.assertIn("sample_itt.md", str(error.exception))

    def test_rejects_a_part_that_does_not_exist(self):
        with self.assertRaises(ToolError):
            call("read_tender", file_name="sample_itt.md", part=5)


class VerifyingTheSample(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = call("verify_questions", file_name="sample_itt.md",
                           questions=sample_questions())

    def test_finds_all_35_questions_in_one_piece(self):
        self.assertEqual(len(self.results), 35)
        self.assertTrue(all(item["found"] for item in self.results))
        self.assertFalse(any(item["in_pieces"] for item in self.results))

    def test_flags_the_ten_pass_fail_questions(self):
        flags = [item["pass_fail"] for item in self.results]
        self.assertEqual(flags.count(True), 10)
        self.assertEqual(flags.count(False), 25)

    def test_ignores_capitals_and_punctuation(self):
        result = call("verify_questions", file_name="sample_itt.md", questions=[
            "bidders must be certified to iso 27001 2022 -- state certificate number",
        ])[0]
        self.assertTrue(result["found"])

    def test_rejects_an_invented_question(self):
        result = call("verify_questions", file_name="sample_itt.md", questions=[
            "Describe your plan for delivering social value in the local area",
        ])[0]
        self.assertFalse(result["found"])
        self.assertIsNone(result["pass_fail"])

    def test_rejects_a_question_with_one_word_changed(self):
        result = call("verify_questions", file_name="sample_itt.md", questions=[
            "Describe your proposed approach to device zebra refresh scheduling across a four-year term.",
        ])[0]
        self.assertFalse(result["found"])
        self.assertIn("lifecycle refresh", result["closest_text"])


class VerifyingAwkwardDocuments(unittest.TestCase):
    """Faults seen on real tenders, rebuilt in a small document."""

    @classmethod
    def setUpClass(cls):
        cls.folder = Path(tempfile.mkdtemp())
        (cls.folder / "split.md").write_text(SPLIT_TENDER, encoding="utf-8")
        (cls.folder / "prices.xlsx").write_bytes(b"not a tender")
        cls.real_folder = server.TENDER_FOLDER
        server.TENDER_FOLDER = cls.folder

    @classmethod
    def tearDownClass(cls):
        server.TENDER_FOLDER = cls.real_folder
        shutil.rmtree(cls.folder)

    def check(self, question):
        return call("verify_questions", file_name="split.md", questions=[question])[0]

    def test_finds_a_question_split_by_a_table_cell(self):
        result = self.check("Is your organisation an intermediary company, as defined by IR35?")
        self.assertTrue(result["found"])
        self.assertTrue(result["in_pieces"])

    def test_does_not_join_pieces_into_an_invented_question(self):
        result = self.check("Is your organisation an intermediary company, as defined by the event?")
        self.assertFalse(result["found"])

    def test_does_not_join_pieces_that_are_far_apart(self):
        result = self.check("Has your organisation been convicted of an offence "
                            "Describe your approach to delivering the event.")
        self.assertFalse(result["found"])

    def test_pass_fail_in_a_heading_is_unknown_not_no(self):
        result = self.check("Please confirm that you hold public liability insurance.")
        self.assertTrue(result["found"])
        self.assertIsNone(result["pass_fail"])

    def test_the_word_points_alone_is_not_a_score(self):
        result = self.check("Has your organisation been convicted of an offence covered by "
                            "the previous two points in the last five years?")
        self.assertIsNone(result["pass_fail"])

    def test_a_weighting_on_the_line_means_not_pass_fail(self):
        result = self.check("Describe your approach to delivering the event.")
        self.assertIs(result["pass_fail"], False)

    def test_rejects_a_file_type_it_cannot_read(self):
        with self.assertRaises(ToolError) as error:
            call("read_tender", file_name="prices.xlsx")
        self.assertIn("not a supported type", str(error.exception))


class BuildingTheBidPack(unittest.TestCase):
    """The pack is written to a temporary folder, never into the project."""

    @classmethod
    def setUpClass(cls):
        cls.folder = Path(tempfile.mkdtemp())
        cls.real_folder = server.PACK_FOLDER
        server.PACK_FOLDER = cls.folder
        cls.rows = sample_rows()
        cls.result = call("build_bid_pack", file_name="sample_itt.md", rows=cls.rows)

    @classmethod
    def tearDownClass(cls):
        server.PACK_FOLDER = cls.real_folder
        shutil.rmtree(cls.folder)

    def build(self, rows):
        return call("build_bid_pack", file_name="sample_itt.md", rows=rows)

    def changed(self, position, **changes):
        rows = [dict(row) for row in self.rows]
        rows[position].update(changes)
        return rows

    def test_writes_both_files(self):
        pack = self.folder / "sample_itt"
        self.assertTrue((pack / "tracker.xlsx").is_file())
        self.assertTrue((pack / "draft_response.docx").is_file())

    def test_adds_up_the_marks(self):
        self.assertEqual(self.result["questions"], 35)
        self.assertEqual(self.result["marks_with_a_weighting"], 100)
        covered = sum(row["weighting"] for row in self.rows
                      if row["status"] == "REUSE" and "weighting" in row)
        self.assertEqual(self.result["marks_covered_by_approved_answers"], covered)
        self.assertEqual(self.result["warnings"], [])

    def test_reads_pass_fail_from_the_document_even_if_the_row_omits_it(self):
        self.assertEqual(self.result["pass_fail_questions"], 10)

    def test_lists_pass_fail_questions_that_are_not_covered(self):
        at_risk = {item["ref"] for item in self.result["pass_fail_at_risk"]}
        expected = {row["reference"] for row in self.rows
                    if "weighting" not in row and row["status"] != "REUSE"}
        self.assertEqual(at_risk, expected)

    def test_tracker_has_one_row_per_question_in_document_order(self):
        from openpyxl import load_workbook
        sheet = load_workbook(self.folder / "sample_itt" / "tracker.xlsx")["Tracker"]
        references = [row[0] for row in sheet.iter_rows(min_row=2, values_only=True)]
        self.assertEqual(references, [row["reference"] for row in self.rows])

    def test_draft_pastes_approved_answers_word_for_word(self):
        from docx import Document
        paragraphs = {p.text for p in Document(self.folder / "sample_itt" / "draft_response.docx").paragraphs}
        used = {row["answer_id"] for row in self.rows if row.get("answer_id")}
        for answer in server.LIBRARY["answers"]:
            if answer["id"] in used:
                self.assertIn(answer["text"], paragraphs)

    def test_same_rows_give_the_same_result(self):
        self.assertEqual(self.build(self.rows), self.result)

    def test_flags_an_answer_longer_than_the_word_limit(self):
        position = next(i for i, row in enumerate(self.rows) if row.get("answer_id"))
        result = self.build(self.changed(position, word_limit=5))
        self.assertTrue(any("over the word limit" in warning for warning in result["warnings"]))

    def test_warns_when_weightings_do_not_add_up_to_100(self):
        position = next(i for i, row in enumerate(self.rows) if "weighting" in row)
        result = self.build(self.changed(position, weighting=50))
        self.assertTrue(any("not 100%" in warning for warning in result["warnings"]))

    def test_refuses_rows_it_cannot_stand_behind_and_names_each_one(self):
        rows = [dict(row) for row in self.rows[:4]]
        rows[0]["question"] = "Describe your plan for delivering social value in the local area"
        rows[1].update(status="REUSE", answer_id="A-SEC-99")
        rows[2].update(status="GAP", answer_id="A-SEC-01")
        rows[3]["status"] = "COVERED"
        with self.assertRaises(ToolError) as error:
            self.build(rows)
        message = str(error.exception)
        self.assertIn("Nothing was written", message)
        for reference in ("1.1", "1.2", "1.3", "1.4"):
            self.assertIn(reference + ":", message)

    def test_refuses_no_rows_and_files_outside_the_tenders_folder(self):
        with self.assertRaises(ToolError):
            self.build([])
        with self.assertRaises(ToolError):
            call("build_bid_pack", file_name="../server.py", rows=self.rows[:1])


FACTS_TENDER = """Invitation to tender

Submission deadline: 14 November 2026.

1.1 Bidders MUST hold current Cyber Essentials Plus certification. (Pass/Fail)
1.2 Bidders MUST be certified to ISO 27001:2022. (Pass/Fail)
1.3 Bidders MUST hold public liability insurance of at least £10 million. (Pass/Fail)
1.4 Bidders MUST hold professional indemnity insurance with a minimum indemnity level of £1,000,000.00 (one million pounds). (Pass/Fail)
1.5 All personal data MUST be processed within the United Kingdom. (Pass/Fail)
1.6 State your target net zero date. (Pass/Fail)
"""


class CheckingCompanyFacts(unittest.TestCase):
    """The sample facts file is made up so that each outcome can be tested."""

    @classmethod
    def setUpClass(cls):
        cls.folder = Path(tempfile.mkdtemp())
        (cls.folder / "facts.md").write_text(FACTS_TENDER, encoding="utf-8")
        cls.real_folder = server.TENDER_FOLDER
        server.TENDER_FOLDER = cls.folder

    @classmethod
    def tearDownClass(cls):
        server.TENDER_FOLDER = cls.real_folder
        shutil.rmtree(cls.folder)

    def check(self, **requirement):
        return call("check_requirements", file_name="facts.md", requirements=[requirement])[0]

    def test_list_facts_gives_every_fact_on_record(self):
        facts_on_record = call("list_facts")
        self.assertEqual(len(facts_on_record), len(server.FACTS["facts"]))
        self.assertIn("F-INS-01", [fact["id"] for fact in facts_on_record])

    def test_meets_when_the_fact_is_held_and_in_date(self):
        result = self.check(quote="Bidders MUST be certified to ISO 27001:2022.",
                            fact_id="F-CERT-02", needed_until="2026-11-14")
        self.assertEqual(result["outcome"], "MEETS")
        self.assertIn("SAMPLE-27001-0001", result["fact"]["detail"])
        self.assertIs(result["pass_fail"], True)

    def test_expires_when_the_certificate_runs_out_before_the_date_needed(self):
        result = self.check(quote="Bidders MUST hold current Cyber Essentials Plus certification.",
                            fact_id="F-CERT-01", needed_until="2026-11-14")
        self.assertEqual(result["outcome"], "EXPIRES")
        self.assertIn("31 October 2026", result["detail"])

    def test_fails_when_the_amount_on_record_is_too_low(self):
        result = self.check(quote="Bidders MUST hold public liability insurance of at least £10 million.",
                            fact_id="F-INS-01", amount=10000000)
        self.assertEqual(result["outcome"], "FAILS")
        self.assertIn("Short by £5,000,000", result["detail"])

    def test_meets_when_the_amount_on_record_is_enough(self):
        result = self.check(quote="minimum indemnity level of £1,000,000.00 (one million pounds)",
                            fact_id="F-INS-03", amount=1000000)
        self.assertEqual(result["outcome"], "MEETS")

    def test_fails_when_the_fact_is_on_record_as_not_held(self):
        result = self.check(quote="All personal data MUST be processed within the United Kingdom.",
                            fact_id="F-DATA-01")
        self.assertEqual(result["outcome"], "FAILS")
        self.assertIn("Ireland", result["detail"])

    def test_no_record_when_no_fact_fits(self):
        result = self.check(quote="State your target net zero date.")
        self.assertEqual(result["outcome"], "NO_RECORD")

    def test_will_not_compare_an_amount_that_is_not_in_the_wording(self):
        result = self.check(quote="minimum indemnity level of £1,000,000.00 (one million pounds)",
                            fact_id="F-INS-03", amount=2000000)
        self.assertEqual(result["outcome"], "CHECK")
        self.assertIn("£1,000,000", result["detail"])

    def test_rejects_a_requirement_that_is_not_in_the_document(self):
        result = self.check(quote="Bidders MUST hold employers liability insurance of £20 million.",
                            fact_id="F-INS-02", amount=20000000)
        self.assertEqual(result["outcome"], "NOT_IN_DOCUMENT")

    def test_worst_outcomes_come_first(self):
        results = call("check_requirements", file_name="facts.md", requirements=[
            {"quote": "Bidders MUST be certified to ISO 27001:2022.", "fact_id": "F-CERT-02"},
            {"quote": "State your target net zero date."},
            {"quote": "All personal data MUST be processed within the United Kingdom.", "fact_id": "F-DATA-01"},
        ])
        self.assertEqual([item["outcome"] for item in results], ["FAILS", "NO_RECORD", "MEETS"])

    def test_refuses_an_unknown_fact_a_bad_date_and_an_empty_list(self):
        quote = "Bidders MUST be certified to ISO 27001:2022."
        with self.assertRaises(ToolError) as error:
            self.check(quote=quote, fact_id="F-NOPE")
        self.assertIn("F-CERT-01", str(error.exception))
        with self.assertRaises(ToolError):
            self.check(quote=quote, fact_id="F-CERT-02", needed_until="14 Nov 2026")
        with self.assertRaises(ToolError):
            call("check_requirements", file_name="facts.md", requirements=[])

    def test_reads_amounts_however_they_are_written(self):
        import facts
        self.assertEqual(facts.amounts_in("£5,000,000.00 (five million pounds)"), [5000000])
        self.assertEqual(facts.amounts_in("at least £5 million, turnover of £36M, fee of £2,000 plus VAT"),
                         [5000000, 36000000, 2000])
        self.assertEqual(facts.amounts_in("no money here"), [])


SAMPLE_REQUIREMENTS = [
    {"reference": "1.1", "fact_id": "F-CERT-01", "needed_until": "2026-11-14",
     "quote": "Bidders MUST hold current Cyber Essentials Plus certification."},
    {"reference": "1.2", "fact_id": "F-CERT-02", "needed_until": "2026-11-14",
     "quote": "Bidders MUST be certified to ISO 27001:2022."},
    {"reference": "4.1", "fact_id": "F-DATA-01",
     "quote": "All personal data MUST be processed within the United Kingdom."},
    {"reference": "5.3",
     "quote": "State your organisation's current carbon reduction commitments and target net zero date."},
    {"reference": "", "fact_id": "F-CERT-03",
     "quote": "Bidders SHOULD hold ISO 14001 certification for environmental management."},
]


class BidPackWithCompanyFacts(unittest.TestCase):
    """The pack checks the requirements itself and puts each result by its question."""

    @classmethod
    def setUpClass(cls):
        cls.folder = Path(tempfile.mkdtemp())
        cls.real_folder = server.PACK_FOLDER
        server.PACK_FOLDER = cls.folder
        cls.rows = sample_rows()
        cls.result = call("build_bid_pack", file_name="sample_itt.md",
                          rows=cls.rows, requirements=SAMPLE_REQUIREMENTS)

    @classmethod
    def tearDownClass(cls):
        server.PACK_FOLDER = cls.real_folder
        shutil.rmtree(cls.folder)

    def tracker(self):
        from openpyxl import load_workbook
        sheet = load_workbook(self.folder / "sample_itt" / "tracker.xlsx")["Tracker"]
        rows = list(sheet.iter_rows(values_only=True))
        return [dict(zip(rows[0], row)) for row in rows[1:]]

    def test_lists_fact_problems_worst_first(self):
        problems = [(item["ref"], item["outcome"]) for item in self.result["company_fact_problems"]]
        self.assertEqual(problems, [("4.1", "FAILS"), ("", "FAILS"), ("1.1", "EXPIRES"), ("5.3", "NO_RECORD")])

    def test_a_failed_fact_puts_a_pass_fail_question_at_risk_even_with_an_answer(self):
        row = next(row for row in self.rows if row["reference"] == "1.1")
        self.assertEqual(row["status"], "REUSE")
        at_risk = {item["ref"]: item["fact_check"] for item in self.result["pass_fail_at_risk"]}
        self.assertEqual(at_risk["1.1"], "EXPIRES")

    def test_tracker_shows_each_fact_check_beside_its_question(self):
        by_reference = {row["Ref"]: row for row in self.tracker()}
        self.assertEqual(by_reference["1.1"]["Fact check"], "EXPIRES")
        self.assertEqual(by_reference["1.2"]["Fact check"], "MEETS")
        self.assertEqual(by_reference["4.1"]["Fact check"], "FAILS")
        self.assertIn("Ireland", by_reference["4.1"]["Fact detail"])
        self.assertIsNone(by_reference["2.1"]["Fact check"])

    def test_draft_copies_the_fact_on_record_under_the_question(self):
        from docx import Document
        text = "\n".join(p.text for p in Document(self.folder / "sample_itt" / "draft_response.docx").paragraphs)
        self.assertIn("Company facts (MEETS): ISO 27001:2022", text)
        self.assertIn("SAMPLE-27001-0001", text)

    def test_refuses_the_whole_pack_if_a_requirement_is_not_in_the_document(self):
        invented = SAMPLE_REQUIREMENTS + [{
            "reference": "9.9", "fact_id": "F-INS-01", "amount": 10000000,
            "quote": "Bidders MUST hold public liability insurance of at least £10 million.",
        }]
        with self.assertRaises(ToolError) as error:
            call("build_bid_pack", file_name="sample_itt.md", rows=self.rows, requirements=invented)
        self.assertIn("Nothing was written", str(error.exception))
        self.assertIn("9.9", str(error.exception))

    def test_without_requirements_the_pack_has_no_fact_problems(self):
        result = call("build_bid_pack", file_name="sample_itt.md", rows=self.rows)
        self.assertEqual(result["company_fact_problems"], [])


if __name__ == "__main__":
    unittest.main()
