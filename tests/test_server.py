"""
Checks on the five MCP tools in server.py. Run from the repository root:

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
    def test_server_offers_exactly_five_tools(self):
        async def names():
            async with Client(server.mcp) as client:
                return sorted(tool.name for tool in await client.list_tools())
        self.assertEqual(asyncio.run(names()), [
            "get_answer", "list_answers", "match_questions",
            "read_tender", "verify_questions",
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


if __name__ == "__main__":
    unittest.main()
