# Tender triage

**Give it a tender and your old answers. It tells you which questions you can
already answer, and which ones you have nothing for.**

![How it works: you give it a tender and your past answers. It checks the document, pulls out every question and looks for a past answer to each. Every question comes back as reuse, partial or gap.](images/how-it-works.svg)

## The problem

Bidding for public sector work means answering a lot of questions. An IT
reseller bidding for a four-year council framework answers 30 to 80 scored
questions per submission.

Most of those answers already exist somewhere in an old bid. Writing isn't the
slow part. The slow part is:

- working out which old answer fits which new question
- spotting the questions nobody has ever answered
- finding out on the final weekend that the question worth 10% of the score is
  still blank

This tool does that sorting for you.

It runs two ways: as a command you type, or inside Claude as an MCP server
(a set of tools Claude can call). The second way reads far more real tenders,
checks them against the company's own facts, and writes a tracker and a draft
response to work from. See [Use it inside Claude](#use-it-inside-claude).

## What you get

Every question in the tender comes back with one of three labels:

| Label | What it means | What to do |
|---|---|---|
| 🟢 **REUSE** | You've answered this before | Lift the old answer and edit it |
| 🟡 **PARTIAL** | You have something close | Get a person to look |
| 🔴 **GAP** | Nothing to start from | Someone has to write it |

Anything that isn't a REUSE goes into a to-do list for the team that owns it.
Questions that would get the bid thrown out if left blank go at the very top.

<p>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/report-dark.png">
  <img src="images/report-light.png" alt="The report for the sample tender. 19 questions answerable from existing material, 3 partial, 13 with nothing to start from, and 5 pass/fail questions with no source. Below that, the five pass/fail questions listed, then a to-do list grouped by team.">
</picture>
</p>

That's the report for the sample tender in this repo. It's made up, but built
like a real one: a council buying laptops, tablets and IT support. Out of 35
questions:

- **19** already have an answer
- **3** have something close
- **13** have nothing, and five of those are pass/fail, so a blank answer sinks
  the whole bid

The full version is in [triage_report.md](triage_report.md).

## Try it

You need Python 3. There is nothing else to install for the sample.

```bash
git clone https://github.com/tomaitkenwoods/tender-triage.git
cd tender-triage
python3 tender_triage.py sample_itt.md answer_library.json
python3 report_html.py triage_output.json
```

Then open `triage_report.html` in your browser. On Windows, type `python`
instead of `python3` if that doesn't work.

## Use it on your own tender

```bash
pip install -r requirements.txt     # only needed for PDF and Word files
python3 tender_triage.py your_tender.pdf your_answers.json
```

- **Tender:** `.pdf`, `.docx`, `.md` or `.txt`.
- **Answers:** a JSON file shaped like [answer_library.json](answer_library.json).
  That's a list of answers, each with an `id`, `title`, `text` and `tags`.
- **Results** land in the folder you run it from and replace the last run's.
- **Teams:** questions are sent to teams by keyword. The keyword lists are
  written for IT bids, so edit `CATEGORIES` in `tender_triage.py` for another
  sector.

No API key. No AI model. The same input always gives the same output.

It works when the questions carry a reference number or a "Question 1" label.
On tenders that ask their questions as plain sentences it will often find
nothing, and it says so instead of guessing.

Give it a contract by mistake and it says so, instead of inventing questions:

```
lincs_journey.pdf: CONTRACT — not a question set, nothing to triage.
  Numbered items in this document are contract clauses, not questions.
```

Give it the document that only lists the questions by title, and it tells you
to go and find the one that actually asks them.

## Use it inside Claude

`server.py` is an MCP server. MCP (Model Context Protocol) is the standard way
to give Claude tools it can call. Once connected, you type "Triage the tender
sample_itt.md" and Claude does the reading while the server does the checking.

The split is deliberate. **Claude reads, the server judges.**

- Claude is good at reading a messy document and saying what the questions
  are. It is also able to invent a question that was never asked.
- Code can't read a messy document, but it never invents anything. So every
  question Claude lists is checked against the document by code, and every
  answer comes word for word from the library.

| Tool | What it does |
|---|---|
| `read_tender` | Opens a file from the `tenders` folder and hands Claude the text, in parts if it is long |
| `verify_questions` | Checks each question Claude listed really is in the document, and whether its line says Pass/Fail |
| `match_questions` | Compares the questions with the answer library: REUSE, PARTIAL or GAP |
| `list_answers` | Lists every answer by title, so Claude can spot one that covers a question in different words |
| `get_answer` | Returns one approved answer in full, so Claude can check it covers every part of the question |
| `list_facts` | Lists the facts on record about the company: certificates, insurance levels, turnover, policies |
| `check_requirements` | Compares each hard requirement in the tender with the fact on record: amounts, dates, held or not held |
| `build_bid_pack` | Checks every row, then writes the tracker spreadsheet and the draft response |

The tools never write an answer, and their instructions tell Claude not to
write one either.

### What it adds to a chat on its own

You can upload a tender to any AI chat and ask what the questions are. Three
things here are what a chat on its own doesn't give you.

**A file to work from.** `build_bid_pack` writes two files into
`packs/<tender name>/`:

- `tracker.xlsx` has a summary sheet (marks covered, every Pass/Fail question
  at risk, every company fact problem) and one row per question: Pass/Fail,
  weighting, word limit, status, the matched answer, the team that owns it,
  what is still missing, the fact check, and a column to tick when done.
- `draft_response.docx` has each question with its approved answer pasted
  word for word, the company facts that belong to it, and every gap marked
  "TO WRITE" with its owner.

Nothing is written unless every question and requirement is found in the
document and every answer ID is real. One bad row stops the whole pack, and
Claude is told which row to fix.

**The counting is done by code.** Words against word limits, weightings added
up, money amounts and dates compared. These are the things a language model
gets wrong without noticing.

**The company's own facts.** `company_facts.json` holds what is true about the
company, each with a source, an owner and an expiry date where it has one.
`check_requirements` compares each hard requirement with the matching fact:

| Outcome | Meaning |
|---|---|
| MEETS | The fact on record satisfies it |
| FAILS | Not held, or the amount on record is too low |
| EXPIRES | Held now, but it runs out before the date needed |
| NO_RECORD | Nothing on record, so a person must supply it |
| CHECK | The tool could not compare, for example the amount sent is not in the quoted wording |
| NOT_IN_DOCUMENT | The wording is not in the tender |

On the sample tender, with the sample facts:

```
1.1  EXPIRES  Cyber Essentials Plus: On record until 31 October 2026.
              The tender needs it on 14 November 2026.
4.1  FAILS    All personal data processed in the United Kingdom: On record
              as not held. The service desk platform is hosted in Ireland.
```

The sample facts are made up, like the sample company, and were written so
that each outcome appears. Replace the file with your own.

### Set it up

You need Python 3 and the Claude desktop app.

1. Install the four packages:

   ```bash
   pip install -r requirements.txt
   ```

2. Check the server starts and lists eight tools:

   ```bash
   python -m fastmcp.cli list --command "python server.py"
   ```

   On a Mac, type `python3` in place of `python` both times.

3. In Claude, open Settings, then Developer, then Edit Config. That opens
   `claude_desktop_config.json`. Add this block, with the two paths changed to
   where Python and this folder are on your computer:

   ```json
   {
     "mcpServers": {
       "tender-triage": {
         "command": "C:\\path\\to\\python.exe",
         "args": ["C:\\path\\to\\tender-triage\\server.py"]
       }
     }
   }
   ```

   On Windows every backslash in a path is typed twice. On a Mac the paths
   look like `/usr/bin/python3` and `/Users/you/tender-triage/server.py`. If
   the file already has settings in it, add the `mcpServers` part inside the
   outer brackets and leave the rest alone.

4. Quit Claude completely and open it again. On Windows, closing the window is
   not enough: right-click the Claude icon in the system tray and choose Quit.

5. Start a new chat and type one of these:

   ```
   Triage the tender sample_itt.md
   Check the tender sample_itt.md against our company facts.
   Triage the tender sample_itt.md, check it against our company facts, and build the bid pack.
   ```

To use your own tender, put the file in the `tenders` folder. The server only
opens files in that folder. Anything you put there stays on your computer:
git is set to ignore every file in it except the sample.

## How it decides

There's no AI here, just careful word matching. Four rules stop it being
fooled:

1. **Common words barely count.** A word like "customer" turns up in most
   answers, so sharing it proves very little.
2. **Specific words must match.** To be called a REUSE, the question and the old
   answer have to share at least two words that belong to a particular topic.
3. **Topics should agree.** A security answer matched to a sustainability
   question loses more than half its score, however similar the wording.
4. **Missing words count against a match.** If the question uses words that
   appear in none of your old answers, that is the best sign you have never
   answered it.

Two mistakes are expensive. A wrong REUSE means a question that was never
really answered goes out in a bid nobody re-checked. A gap reported as PARTIAL
means the team thinks it has a head start when it has nothing. The settings are
chosen to avoid both. A wrong GAP only costs someone a read of a question they
didn't need to look at.

## How good is it?

> **Correction, December 2026.** This page used to say the tool found 99% of
> the questions in real tender files. That figure was wrong. The answer key it
> was marked against had been written with the tool's output in view, and it
> left out questions the tool had missed. Marked against an answer key made by
> reading the documents, the same code found 34%. The tool has been fixed since
> and the figures below are the corrected ones, including a test on files it
> had never seen, where it found 44%. [CALIBRATION.md](CALIBRATION.md) parts 4
> and 5 have the detail.

![Three results. Reuse calls it gets right: 73% in the first version, 95% now. Real gaps it reports: 38% before, 92% now. Real questions it finds in tender files it had never seen: 44%, 55 of 125, with none found in 7 of the 10 files.](images/before-after.svg)

There are four separate tests. The third and fourth matter most: they use
real tender files the tool had never seen.

**Test 1: does it match questions to the right answers?**
Checked against 35 labelled questions in the sample tender.

| Measure | Fitted | Held out |
|---|---|---|
| When it says REUSE, it's right | 100% (19/19) | 95% (19/20) |
| Reusable answers it found | 95% (19/20) | 95% (19/20) |
| When it says GAP, it's right | 100% (13/13) | 100% (12/12) |
| Real gaps it reported as gaps | 100% (13/13) | 92% (12/13) |
| Real gaps wrongly called reusable | 0 | 0 |

"Fitted" means the settings were chosen using these same 35 labels, so that
column flatters the tool. "Held out" scores each question with settings chosen
from the other 34. That is the column to trust.

**Test 2: can it read real tender documents?**
Checked against nine files from six Contracts Finder notices (the UK
government's register of public contracts). Each question is checked by its
reference number, not by counting.

| Measure | Result |
|---|---|
| Real questions found | 100% (29/29) |
| Things it called questions that weren't | 0 |
| Questions found in the one layout it can't read | 0 of 6 |
| Worked out what kind of document it was | 78% (7/9) |
| Contracts correctly turned away | 2/2 |

**Test 3: can it read tender documents it has never seen?**
Twelve more files, chosen by a fixed rule from December 2026 notices before any
was opened. Each was read and labelled before the tool was run on it, the
labels were committed, and the tool was then run once with no changes.

| Measure | Result |
|---|---|
| Real questions found | 44% (55/125) |
| Average per document | 22% |
| Documents where it found every question | 1 of 10 |
| Documents where it found none | 7 of 10 |
| When it says something is a question, it's right | 96% (55/57) |
| Questions invented from files that have none | 0 |
| Worked out what kind of document it was | 82% (9/11) |

What this shows: it reads questions that carry a reference number in a table,
or a "Question 1" label. It found 11 of 11 in an NHS tender laid out that way.
It finds almost nothing when the questions are plain sentences, headings or
rows with no number, which is how most of the small-council tenders in this
batch were written. When it does report a question it is nearly always a real
one, and it does not make questions up.

**Test 4: the same twelve unseen files, read by Claude through the server.**
The same files and the same answer key as test 3. Each file was given to
Claude Sonnet 5.6 in a fresh chat with only the server's tools: the file itself
was not attached. Claude was asked to list every question or item a bidder has
to answer or supply and to check the list with the tools. Four pass marks were
written down before the first run.

| Measure | Test 3 (the command) | Pass mark | Test 4 (Claude and the server) |
|---|---|---|---|
| Real questions found | 44% (55/125) | 80% | 97% (121/125) |
| Average per document | 22% | | 99% |
| Documents where it found every question | 1 of 10 | | 9 of 10 |
| Documents where it found none | 7 of 10 | 2 or fewer | 0 of 10 |
| Invented questions that got past the check | | None | None found |
| Lines listed from the two files with no questions | 0 | None | 24 from one file. Failed |

Three of the four pass marks were met. The fourth failed: from a request for
quotation whose questions are in a separate form, Claude listed 24 things the
document asks a bidder to send, and said the real questions were in the other
file. The four questions marked as missed were listed without the reference
numbers the scoring rule looks for.

What this shows: reading is the part Claude is good at. Plain sentences,
headings and unnumbered rows, which the command mostly misses, were found.

**The bid pack and the company facts check.**
These are newer and less tested. Each was run once in a fresh chat on the
sample tender, with Claude Sonnet 5.6 and only the server's tools, against
pass marks written down first.

| Run | Pass marks met |
|---|---|
| Bid pack | 5 of 6. The sixth, "written within two attempts", could not be seen from the chat |
| Company facts check | 5 of 5 |
| Bid pack with company facts | 5 of 5 |

In both bid pack runs, all 35 rows of the tracker matched the document word
for word, with the right 10 Pass/Fail questions and weightings adding up to
100.

Claude was stricter than the word matching. The matching calls 64 of the 100
marks covered. Claude, after reading each answer, called 38 covered in one run
and 35 in the other. For example, two Pass/Fail questions ask for certificate
numbers, and the matching counts them as answered by an answer that gives no
numbers.

The facts check has read amounts written as "£5,000,000.00", "£5 million" and
"£36M" in three of the real tenders, in a code test. It has not been run in a
chat on a real tender from start to finish.

[CALIBRATION.md](CALIBRATION.md) covers the four times a figure on this page
turned out to be wrong, what caused each, and what fixed it, and part 5 gives
the unseen-file test in full.

### The fine print

- **Test 2 is marked on the files it was fixed against.** The reading code was
  changed while looking at these nine files, then scored on the same nine.
  Before those changes it found 10 of the 29. Read its 100% as "works on the
  layouts it was built for". Test 3 is the honest measure.
- **Test 3 is one batch of twelve files.** Half of its 125 questions are in one
  document. That is why the per-document average (22%) is given beside the
  overall figure (44%).
- **Some test 3 labels are judgement calls.** Three documents could fairly be
  labelled differently. Leaving them out moves the overall figure from 44% to
  50%. The labels were fixed before the tool ran and were not changed after.
- **Questions with no number are mostly missed.** Plain-sentence prompts,
  headings with no reference, and two-column forms are not read. The code has
  not been changed since test 3, so this is how it stands.
- **Two files are sorted wrongly.** Both are information documents it calls
  question sets. It then finds no questions in them, so the cost is a wasted
  look.
- **Test 4 was run after one round of fixes.** A first run on these files
  showed three faults in the server: it told Claude to skip three files that
  did contain questions, it reported real questions as not found when a table
  had split them, and it reported whole Pass/Fail sections as not Pass/Fail. Those were fixed and the test was run again. So test 4 is not an
  unseen result in the way test 3 is.
- **Test 4 is one run per file, on one model.** Claude does not give the same
  answer twice. One file scored 0 of 5 on one run and 5 of 5 on another,
  because Claude had cut the questions into fragments the first time.
- **Test 4 lists far more than the answer key.** Claude gave 412 lines for the
  125 questions. The rest are form fields such as name and address, the
  sub-points of a question, declarations and documents to enclose. Nobody has
  checked those lines one by one.
- **Test 4's chats are not in this repo.** They quote the tender files, which
  belong to other organisations. The scoring is the same rule as test 3,
  applied to the text of each chat by a script, then read by hand.
- **The split-question rule was tightened after test 4.** The eight split
  questions it found are still found, checked by code. The chats were not run
  again.
- **"None found" is a spot check.** The listed lines were compared with the
  documents by a script and by reading. The exact wording Claude sent to the
  check was not recorded.
- **The check proves wording, not completeness.** `verify_questions` confirms
  that a question Claude listed is in the document. It cannot tell whether
  Claude missed one.
- **A question with a short stretch left out can pass the check.** To cope
  with tables, the check accepts a question found in up to three pieces no
  more than 80 characters apart, and marks it `in_pieces`. Two short
  neighbouring questions run together can get through that way.
- **Pass/Fail is only read from the question's own line.** Real tenders often
  put it in a section heading. The tool then answers "can't tell" and leaves
  it to Claude to check.
- **The matching still compares words, not meaning.** On the sample tender it
  calls two Pass/Fail questions matched when the answer is on the wrong
  subject or lacks the key fact (4.1 and 5.3). Claude is told to read every
  matched answer and say what is missing. In the three test runs since that
  instruction was added, it caught both.
- **The bid pack and the facts check have only been run on the sample.** One
  run each, on a made-up tender, made-up answers and made-up facts written to
  produce each outcome. No real company's facts have been through it.
- **Statuses change between runs.** They are Claude's judgement. The same
  tender gave 38 marks covered in one run and 35 in the next. The tracker
  keeps the word matching's verdict in its own column so the two can be
  compared, and every status needs a person to confirm it.
- **"Covered" only means an approved answer exists.** The sample answers are
  about 45 words each against limits of up to 1,000, so a covered question
  would still need most of its answer written.
- **Claude decides which requirements need a fact.** In one run it asked for a
  fact on staff vetting, which the facts file does not hold. The tool reported
  nothing on record, so a Pass/Fail question with an approved answer showed as
  at risk. That is cautious, and a bid manager may find it flags too much.
- **Amounts are only cross-checked when the wording has a figure with a pound
  sign.** "Five million pounds" written in words is not read. Dates are
  compared with the date Claude sends, which is not checked against the
  document. Pounds only.
- **Test 1 is small and made up.** One invented tender, with the sample answers
  written by the same person. It has not been scored against a real answer
  bank, because those are private.
- **The real files aren't in this repo.** They belong to other organisations.
  [real/SOURCES.md](real/SOURCES.md) lists where to download each one.
- **The sample tender's weightings used to add up to 123%.** They now add up to
  100%. No question or label changed.

<details>
<summary>Run the tests yourself</summary>

```bash
python3 tender_triage.py sample_itt.md answer_library.json
python3 evaluate.py triage_output.json gold_labels.json     # test 1, fitted
python3 calibrate.py                                        # test 1, held out
python3 -m unittest discover tests                          # checks the figures on this page and the eight server tools
```

Tests 2 and 3 need the real files. Download them by hand from the links in
[real/SOURCES.md](real/SOURCES.md), then:

```bash
python3 evaluate_ingest.py real/docs real/ground_truth.json                  # test 2
python3 evaluate_ingest.py real/unseen/docs real/unseen/ground_truth.json    # test 3
```

</details>

## How this was built

I built this with Claude Code. I set the problem and the direction and chose
what to test it against. The model wrote the code. I checked the 35 sample labels myself. The answer keys for the
real files in tests 2 and 3 were made with Claude by reading each document in
full, and for test 3 before the tool was run.

The MCP server was built in December 2026, one step at a time, in conversation
with Claude. Claude wrote each piece and explained it. I added it to the
project, ran it, and tested it in fresh chats before the next step. Claude
wrote the automated tests for the server, scored test 4, and checked each bid
pack against the sample tender.

## What's in the box

| File | What it is |
|---|---|
| `tender_triage.py` | The main tool. Sends questions to teams, matches them to answers, writes the report |
| `ingest.py` | Opens the document, checks it's a question set, pulls out the questions |
| `server.py` | The MCP server: the eight tools Claude calls |
| `bid_pack.py` | Adds up the marks and writes the tracker and the draft response |
| `facts.py` | Compares a requirement with a company fact: amounts, dates, held or not |
| `company_facts.json` | 12 made-up facts about the sample company |
| `packs/` | Where bid packs are written. Not kept in git |
| `tenders/` | Where the server looks for tender files. Only the sample is kept in git |
| `report_html.py` | Turns the results into a web page |
| `evaluate.py` | Test 1: scores the matching (fitted) |
| `calibrate.py` | Test 1: chooses the settings and scores them held out |
| `evaluate_ingest.py` | Test 2: scores the document reading (needs the real files) |
| `tests/` | Checks that fail if a figure on this page stops being true, or if a server tool changes what it returns |
| `sample_itt.md` | The made-up sample tender. ITT stands for Invitation to Tender |
| `answer_library.json` | 18 sample past answers |
| `gold_labels.json` | The 35 labels for test 1 |
| `real/ground_truth.json` | Test 2: what each of the nine real files is, and which questions it has |
| `real/unseen/` | Test 3: how the twelve unseen files were chosen, and their answer key |
| `real/SOURCES.md` | Where to download the real files |
| `triage_report.md`, `triage_report.html` | The sample report |
| `CALIBRATION.md` | How each figure was measured, and the four times one was wrong |
| `images/` | The pictures on this page |
| `requirements.txt` | The packages needed for PDF and Word files, the spreadsheet and the server |
