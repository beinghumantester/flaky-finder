"""Tests for check_labels.py. Run: python3 -I evaluation/holdout-2/test_check_labels.py"""
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("check_labels", os.path.join(HERE, "check_labels.py"))
cl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cl)

PYTEST = """\
============================= test session starts ==============================
=================================== FAILURES ===================================
____________________________ TestA.test_one[x - y] _____________________________
>       assert 1 == 2
E       assert 1 == 2
_ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _
_________________________________ test_two _____________________________________
E       ValueError
=========================== short test summary info ============================
FAILED tests/a.py::TestA::test_one[x - y] - assert 1 == 2
FAILED tests/b.py::test_two - ValueError
========================= 2 failed, 5 passed in 1.23s =========================="""

JEST = """\
PASS src/ok.test.ts
FAIL  web src/a.test.ts (5.1 s, 120 MB heap size)
  ● Console

    console.error
  ● Menu › opens
    expect(received).toBe(expected)
  ● Menu › closes
    boom
Summary of all failing tests
FAIL  web src/a.test.ts (5.1 s, 120 MB heap size)
  ● Menu › opens
    expect(received).toBe(expected)
  ● Menu › closes
    boom
Test Suites: 1 failed, 1 passed, 2 total
Tests:       2 failed, 3 passed, 5 total"""

JEST_TITLES = """\
FAIL tests/format.test.js
a.js > format[x]
    Error: first

b.js > format[x]
    Error: second
PASS tests/other.test.js
Summary of all failing tests
FAIL tests/format.test.js
a.js > format[x]
    Error: first

b.js > format[x]
    Error: second

Test Suites: 1 failed, 1 passed, 2 total
Tests:       2 failed, 9 passed, 11 total"""

PLAYWRIGHT = """\
  1) [maintenance] › src/a.spec.ts:71:3 › Backups › restore ─────────────
    Error: expect(locator).toBeVisible()
    Retry #1 ───────────────────────────────
    Error: expect(locator).toBeVisible()
  2) [maintenance] › src/b.spec.ts:16:3 › Backups › sometimes works
    Error: timeout
  1 failed
    [maintenance] › src/a.spec.ts:71:3 › Backups › restore ─────────────
  1 flaky
    [maintenance] › src/b.spec.ts:16:3 › Backups › sometimes works
  2 passed (2.2m)"""

A, B = "[maintenance] › src/a.spec.ts:71:3 › Backups › restore", "[maintenance] › src/b.spec.ts:16:3 › Backups › sometimes works"


def label(i, framework, line, test, header, repeat_of=None, status="certain"):
    return dict(id=str(i), logId="x.log", framework=framework, testName=test, headerName=header, startLine=line,
                endLine=line, evidenceLines=[line], repeatOf=repeat_of, labelStatus=status, notes="")


def pytest_labels():
    one, two = ("tests/a.py::TestA::test_one[x - y]", "TestA.test_one[x - y]"), ("tests/b.py::test_two", "test_two")
    return [label(1, "pytest", 3, *one), label(2, "pytest", 7, *two),
            label(3, "pytest", 10, *one, "1"), label(4, "pytest", 11, *two, "2")]


def jest_labels():
    opens, closes = ("src/a.test.ts › Menu › opens", "Menu › opens"), ("src/a.test.ts › Menu › closes", "Menu › closes")
    return [label(1, "jest", 6, *opens), label(2, "jest", 8, *closes),
            label(3, "jest", 12, *opens, "1"), label(4, "jest", 14, *closes, "2")]


def title_labels():
    a, b = (("tests/format.test.js › %s.js > format[x]" % k, "%s.js > format[x]" % k) for k in "ab")
    return [label(1, "jest", 1, *a), label(2, "jest", 5, *b), label(3, "jest", 9, *a, "1"), label(4, "jest", 13, *b, "2")]


def playwright_labels():
    a, b = (A, "Backups › restore"), (B, "Backups › sometimes works")
    return [label(1, "playwright", 1, *a), label(2, "playwright", 5, *b, None, "ambiguous"),
            label(3, "playwright", 8, *a, "1"), label(4, "playwright", 10, *b, "2", "ambiguous")]


def check(text, labels=(), out_of_scope=None):
    return cl.check_log("x.log", cl.read_lines(text.encode()), list(labels), out_of_scope)


def found(result):
    return [(f["type"], f["line"]) for f in result["findings"]]


def codes(result):
    return [(f["type"], f["code"]) for f in result["findings"]]


class TestCorrectLabels(unittest.TestCase):
    def test_pytest_and_both_jest_forms_pass(self):
        for text, labels in ((PYTEST, pytest_labels()), (JEST, jest_labels()), (JEST_TITLES, title_labels())):
            result = check(text, labels)
            self.assertEqual((result["result"], result["findings"]), (cl.PASS, []))
            self.assertEqual((result["sectionsRead"], result["repeatsRead"]), (2, 2))

    def test_playwright_only_the_flaky_test_is_listed_for_review(self):
        result = check(PLAYWRIGHT, playwright_labels())
        self.assertEqual(found(result), [(cl.AMBIGUOUS, 5), (cl.AMBIGUOUS, 10)])
        self.assertFalse(result["manualReviewRequired"])

    def test_timestamps_colours_and_crlf_do_not_matter(self):
        dressed = "﻿" + "\r\n".join(f"2026-12-08T01:02:03.1234567Z \x1b[31m{x}\x1b[39m" for x in PYTEST.split("\n"))
        self.assertEqual(check(dressed, pytest_labels())["result"], cl.PASS)

    def test_line_numbers_count_newlines_only(self):
        self.assertEqual(len(cl.read_lines("a\x0cb c\rd\ne".encode())), 2)


class TestIdentity(unittest.TestCase):
    def test_immich_project_name_left_out(self):
        labels = playwright_labels()
        for x in labels:
            x["testName"] = x["testName"].replace("[maintenance] › ", "")
        result = check(PLAYWRIGHT, labels)
        self.assertEqual([f for f in found(result) if f[0] == cl.IDENTITY_MISMATCH],
                         [(cl.IDENTITY_MISMATCH, n) for n in (1, 5, 8, 10)])

    def test_title_and_file_are_checked_separately(self):
        cases = [(PYTEST, pytest_labels, "testName", "tests/a.py::TestA::test_other", "testName title"),
                 (PYTEST, pytest_labels, "headerName", "test_one", "headerName"),
                 (JEST, jest_labels, "testName", "src/b.test.ts › Menu › opens", "testName file"),
                 (JEST, jest_labels, "testName", "src/a.test.ts › Menu › shuts", "testName title"),
                 (JEST, jest_labels, "testName", "a.test.ts › Menu › opens", "testName file"),
                 (JEST, jest_labels, "headerName", "opens", "headerName"),
                 (JEST_TITLES, title_labels, "testName", "tests/x.test.js › a.js > format[x]", "testName file"),
                 (PLAYWRIGHT, playwright_labels, "headerName", "restore", "headerName")]
        for text, make, field, wrong, code in cases:
            with self.subTest(wrong=wrong):
                labels = make()
                labels[0][field] = wrong
                self.assertIn((cl.IDENTITY_MISMATCH, code), codes(check(text, labels)))

    def test_pytest_wrong_file_with_the_right_title_is_not_passed(self):
        labels = pytest_labels()
        labels[0]["testName"] = "tests/WRONG.py::TestA::test_one[x - y]"
        self.assertIn((cl.MANUAL, "testName file not printed"), codes(check(PYTEST, labels)))

    def test_pytest_without_a_summary_goes_to_manual_review(self):
        lines = PYTEST.split("\n")
        result = check("\n".join(lines[:8]), pytest_labels()[:2])
        self.assertEqual(codes(result), [(cl.MANUAL, "testName file not printed")] * 2)

    def test_pytest_summary_names(self):
        labels = pytest_labels()
        labels[2]["testName"], labels[3]["headerName"] = "tests/a.py::TestA::test_one", "test_three"
        self.assertEqual([c for c in codes(check(PYTEST, labels)) if c[0] == cl.IDENTITY_MISMATCH],
                         [(cl.IDENTITY_MISMATCH, "testName"), (cl.IDENTITY_MISMATCH, "headerName")])

    def test_pytest_node_id(self):
        for text, expected in (("a.py::t - x", "a.py::t"), ("a.py::t[a - b] - x", "a.py::t[a - b]"), ("a.py::t", "a.py::t"),
                               ("a.py::t[x::y]", "a.py::t[x::y]"), ("a.py - ImportError", "a.py"), ("a.py::t[broken", None),
                               ("something else", None)):
            self.assertEqual(cl.pytest_node_id(text), expected)
        self.assertEqual(cl.pytest_dotted("a.py::T::t[x::y]"), "T.t[x::y]")


class TestCoverage(unittest.TestCase):
    def test_each_label_left_out_is_found(self):
        for text, make in ((PYTEST, pytest_labels), (JEST, jest_labels), (JEST_TITLES, title_labels),
                           (PLAYWRIGHT, playwright_labels)):
            for i in range(4):
                with self.subTest(i=i, text=text[:20]):
                    labels = make()
                    gone = labels.pop(i)
                    kind = cl.UNLABELLED_REPEAT if gone["repeatOf"] else cl.UNLABELLED_SECTION
                    self.assertIn((kind, gone["startLine"]), found(check(text, labels)))

    def test_label_where_nothing_is_reported(self):
        result = check(PYTEST, pytest_labels() + [label(9, "pytest", 5, "tests/a.py::t", "t")])
        self.assertEqual(found(result), [(cl.LABEL_WITHOUT_SOURCE, 5)])
        self.assertTrue(result["manualReviewRequired"])

    def test_label_with_the_wrong_framework(self):
        labels = pytest_labels()
        labels[0]["framework"] = "jest"
        self.assertLessEqual({(cl.UNLABELLED_SECTION, 3), (cl.LABEL_WITHOUT_SOURCE, 3)}, set(found(check(PYTEST, labels))))

    def test_two_labels_on_one_line_and_wrong_kind(self):
        labels = pytest_labels()
        self.assertIn((cl.MANUAL, "several labels"), codes(check(PYTEST, labels + [dict(labels[0], id="9")])))
        labels[2]["repeatOf"] = None
        self.assertIn((cl.MANUAL, "kind"), codes(check(PYTEST, labels)))


class TestRepeats(unittest.TestCase):
    def test_repeat_of(self):
        for target in ("2", "4", "99"):  # another name, a repeat, nothing
            labels = pytest_labels()
            labels[2]["repeatOf"] = target
            self.assertIn((cl.REPEAT_UNPAIRED, "repeatOf"), codes(check(PYTEST, labels)))

    def test_same_test_failing_twice_is_for_a_person_to_decide(self):
        """Names alone would pair up: two sections and two summary entries."""
        second = [dict(x, id="b" + x["id"], startLine=x["startLine"] + 12, repeatOf=x["repeatOf"] and "b" + x["repeatOf"])
                  for x in pytest_labels()]
        result = check(PYTEST + "\n" + PYTEST, pytest_labels() + second)
        self.assertEqual(codes(result), [(cl.REPEAT_UNPAIRED, "several reports")] * 2)

    def test_reprinted_section_labelled_as_a_repeat_needs_manual_review(self):
        second = [dict(x, id="b" + x["id"], startLine=x["startLine"] + 12, repeatOf=x["repeatOf"] or x["id"])
                  for x in pytest_labels()]
        self.assertIn((cl.MANUAL, "kind"), codes(check(PYTEST + "\n" + PYTEST, pytest_labels() + second)))

    def test_playwright_retries_are_not_separate_failures(self):
        self.assertEqual(check(PLAYWRIGHT, playwright_labels())["sectionsRead"], 2)

    def test_same_title_in_two_files_is_two_tests(self):
        text = JEST.replace("  ● Menu › closes", "FAIL  web src/b.test.ts\n  ● Menu › opens")
        labels = jest_labels()
        for x, line in zip(labels, (6, 9, 13, 16)):
            x["startLine"] = line
        for x in (labels[1], labels[3]):
            x.update(testName="src/b.test.ts › Menu › opens", headerName="Menu › opens")
        self.assertEqual(check(text, labels)["findings"], [])


class TestSummaryOnly(unittest.TestCase):
    """LABELLING.md: an entry with no failure section of the same test is the first report."""

    CASES = {
        "pytest": ("==== short test summary info ====\nFAILED tests/a.py::TestA::test_x - boom\n==== 1 failed in 0.1s ====",
                   2, "tests/a.py::TestA::test_x", "TestA.test_x"),
        "jest": ("Summary of all failing tests\nFAIL src/a.test.ts\n  ● Menu › opens\n    boom\n"
                 "Test Suites: 1 failed, 1 total\nTests:       1 failed, 1 total", 3, "src/a.test.ts › Menu › opens",
                 "Menu › opens"),
        "playwright": ("  1 failed\n    [p] › a.spec.ts:1:1 › Menu › opens\n  1 passed (1s)", 2,
                       "[p] › a.spec.ts:1:1 › Menu › opens", "Menu › opens"),
    }

    def test_only_report_is_the_first_report(self):
        for framework, (text, line, name, header) in self.CASES.items():
            with self.subTest(framework=framework):
                result = check(text, [label(1, framework, line, name, header)])
                self.assertEqual((result["findings"], result["sectionsRead"], result["repeatsRead"]), ([], 1, 0))

    def test_labelled_as_a_repeat_or_left_out(self):
        for framework, (text, line, name, header) in self.CASES.items():
            with self.subTest(framework=framework):
                self.assertIn((cl.MANUAL, "kind"), codes(check(text, [label(1, framework, line, name, header, "0")])))
                self.assertEqual(found(check(text, [], None))[-1], (cl.UNLABELLED_SECTION, line))

    def test_with_a_section_the_entry_stays_a_repeat(self):
        for text, make in ((PYTEST, pytest_labels), (JEST, jest_labels), (PLAYWRIGHT, playwright_labels)):
            labels = make()
            entry = labels[2]
            self.assertIn((cl.MANUAL, entry["startLine"]), found(check(text, [*labels[:2], dict(entry, repeatOf=None)])))
            self.assertIn((cl.UNLABELLED_REPEAT, entry["startLine"]), found(check(text, labels[:2] + labels[3:])))

    def test_same_test_with_two_entries_and_no_section_is_for_a_person(self):
        text = self.CASES["pytest"][0].replace("FAILED tests/a.py::TestA::test_x - boom",
                                                "FAILED tests/a.py::TestA::test_x - boom\nFAILED tests/a.py::TestA::test_x - again")
        labels = [label(1, "pytest", 2, "tests/a.py::TestA::test_x", "TestA.test_x"),
                  label(2, "pytest", 3, "tests/a.py::TestA::test_x", "TestA.test_x")]
        self.assertIn((cl.REPEAT_UNPAIRED, "several reports"), codes(check(text.replace("1 failed", "2 failed"), labels)))

    def test_jest_project_name_on_one_fail_line_only(self):
        summary = JEST.index("Summary of all failing tests")
        text = JEST[:summary] + JEST[summary:].replace("FAIL  web src/a.test.ts", "FAIL src/a.test.ts")
        self.assertEqual(check(text, jest_labels())["findings"], [])

    def test_same_title_in_another_jest_file_does_not_make_an_entry_a_repeat(self):
        summary = JEST.index("Summary of all failing tests")
        text = JEST[:summary] + JEST[summary:].replace("src/a.test.ts", "src/b.test.ts")
        labels = jest_labels()
        labels[2].update(testName="src/b.test.ts › Menu › opens", repeatOf=None)
        # Only "closes" in b.test.ts (line 14) is open: a first report too, and left without a label here.
        self.assertEqual(found(check(text, labels[:3])), [(cl.UNLABELLED_SECTION, 14)])

    def test_section_of_another_test_does_not_make_an_entry_a_repeat(self):
        text = PYTEST.replace("FAILED tests/b.py::test_two - ValueError", "FAILED tests/b.py::test_three - ValueError")
        labels = pytest_labels()
        labels[3].update(testName="tests/b.py::test_three", headerName="test_three", repeatOf=None)
        found_codes = codes(check(text, labels))
        self.assertNotIn((cl.MANUAL, "kind"), found_codes)
        self.assertIn((cl.MANUAL, "testName file not printed"), found_codes)  # test_two's section has no entry


class TestAmbiguity(unittest.TestCase):
    def test_flaky_test_labelled_certain_is_still_listed(self):
        labels = playwright_labels()
        labels[1]["labelStatus"] = "certain"
        finding = next(f for f in check(PLAYWRIGHT, labels)["findings"] if f["line"] == 5)
        self.assertEqual(finding["type"], cl.AMBIGUOUS)
        self.assertIn("labelled certain; the runner reports it as flaky", finding["message"])

    def test_every_ambiguous_label_is_listed(self):
        labels = pytest_labels()
        labels[0]["labelStatus"] = "ambiguous"
        self.assertEqual(found(check(PYTEST, labels)), [(cl.AMBIGUOUS, 3)])

    def test_collection_error_and_suite_that_did_not_run(self):
        text = ("==== ERRORS ====\n____ ERROR collecting tests/a.py ____\nE  ImportError\n==== short test summary info ====\n"
                "ERROR tests/a.py - ImportError\n==== 1 error in 0.70s ====")
        name = ("tests/a.py", "ERROR collecting tests/a.py")
        labels = [label(1, "pytest", 2, *name), label(2, "pytest", 5, *name, "1")]
        self.assertEqual(found(check(text, labels)), [(cl.AMBIGUOUS, 2), (cl.AMBIGUOUS, 5)])
        text = "FAIL src/a.test.ts\n  ● Test suite failed to run\n    boom\nTest Suites: 1 failed, 1 total\nTests:       0 total"
        labels = [label(1, "jest", 2, "src/a.test.ts › Test suite failed to run", "Test suite failed to run")]
        self.assertEqual(found(check(text, labels)), [(cl.AMBIGUOUS, 2)])

    def test_pytest_setup_error(self):
        text = ("==== ERRORS ====\n____ ERROR at setup of TestA.test_one ____\nE  boom\n==== short test summary info ====\n"
                "ERROR tests/a.py::TestA::test_one - boom\n==== 4 passed, 1 error in 0.70s ====")
        name = ("tests/a.py::TestA::test_one", "ERROR at setup of TestA.test_one")
        self.assertEqual(check(text, [label(1, "pytest", 2, *name), label(2, "pytest", 5, *name, "1")])["findings"], [])


class TestManualReview(unittest.TestCase):
    def manual(self, text, labels, code):
        result = check(text, labels)
        self.assertIn(code, [c for t, c in codes(result) if t == cl.MANUAL])
        self.assertTrue(result["manualReviewRequired"])
        self.assertNotEqual(result["result"], cl.PASS)

    def test_nothing_read_even_when_out_of_scope(self):
        self.manual("npm ERR! install failed", [], "nothing read")
        result = check("npm ERR! install failed", [], dict(reason="job-level"))
        self.assertEqual(codes(result), [(cl.MANUAL, "nothing read")])

    def test_log_neither_labelled_nor_out_of_scope(self):
        self.manual(PYTEST, [], "log not labelled")

    def test_out_of_scope_log_with_a_failure_in_it(self):
        self.assertIn((cl.UNLABELLED_SECTION, 3), found(check(PYTEST, [], dict(reason="job-level"))))

    def test_five_sections_read_and_a_sixth_malformed(self):
        sections = "".join(f"  {i}) [p] › a.spec.ts:{i}:1 › t{i}\n    Error\n" for i in range(1, 6))
        entries = "".join(f"    [p] › a.spec.ts:{i}:1 › t{i}\n" for i in range(1, 6))
        labels = [label(i, "playwright", 2 * i - 1, f"[p] › a.spec.ts:{i}:1 › t{i}", f"t{i}") for i in range(1, 6)]
        labels += [label(f"r{i}", "playwright", 13 + i, f"[p] › a.spec.ts:{i}:1 › t{i}", f"t{i}", str(i)) for i in range(1, 6)]
        text = sections + "  6) [p] › no line number › t6\n    Error\n  6 failed\n" + entries + "    unreadable entry\n  1 passed (1s)"
        self.assertEqual(check(text.replace("6 failed", "5 failed").replace("  6) [p] › no line number › t6", "-"),
                               labels)["result"], cl.PASS)
        for code in ("numbered header that cannot be read", "count, Playwright failed list", "count, Playwright sections"):
            self.manual(text, labels, code)

    def test_lines_that_look_like_a_failure_but_cannot_be_read(self):
        cannot = " that cannot be read"
        cases = [(" FAIL  src/a.test.tsx > Suite > works", "FAIL line" + cannot), ("FAIL\tgithub.com/x/y\t1.5s", "FAIL line" + cannot),
                 ("web:  FAIL  src/a.test.ts (5 s)", "FAIL line" + cannot), ("web:   ● Menu › opens", "● line" + cannot),
                 ("  ● Menu › opens", "● line" + cannot), ("FAIL src/z.test.ts", "Jest FAIL line with no failure that can be read"),
                 ("##[error]  1) [p] › a.spec.ts:1:1 › t", "numbered header" + cannot),
                 ("    1 failed", "Playwright count line" + cannot), ("  2 interrupted", "Playwright count line" + cannot),
                 ("____ test_again ____", "pytest section line outside FAILURES and ERRORS"),
                 ("FAILED tests/a.py::t", "pytest FAILED or ERROR line" + cannot),
                 ("SUBFAILED[m] tests/a.py::t", "pytest FAILED or ERROR line" + cannot)]
        for line, code in cases:
            for text, labels in ((JEST + "\n" + line, jest_labels()), (PYTEST + "\n" + line, pytest_labels())):
                with self.subTest(line=line):
                    self.manual(text, labels, code)

    def test_known_lines_that_are_not_failures(self):
        extra = ("\n● Validation Warning:\n  ● Console\n____ coverage: platform linux, python 3.14 ____\n_ _ _ _ _ _\n"
                 "    124) echo timed out ;;\ntests/a.py::t FAILED [ 5%]")
        self.assertEqual(check(PYTEST + extra, pytest_labels())["findings"], [])

    def test_counts_that_differ(self):
        for text, labels, old, new in ((PYTEST, pytest_labels(), "2 failed", "3 failed"),
                                       (PYTEST, pytest_labels(), "2 failed, 5", "2 failed, 1 error, 5"),
                                       (JEST, jest_labels(), "2 failed, 3", "3 failed, 3"),
                                       (PLAYWRIGHT, playwright_labels(), "1 failed", "2 failed"),
                                       (PLAYWRIGHT, playwright_labels(), "1 flaky", "2 flaky")):
            with self.subTest(new=new):
                result = check(text.replace(old, new), labels)
                self.assertTrue([c for t, c in codes(result) if t == cl.MANUAL and c.startswith("count, ")])

    def test_counts_are_kept_per_run(self):
        """Two runs in one log: 2 + 0 found against 0 + 2 said must not cancel out."""
        first = PYTEST.replace("2 failed, 5 passed", "7 passed")
        second = "==== test session starts ====\n==== 2 failed, 5 passed in 1.00s ===="
        result = check(first + "\n" + second, pytest_labels())
        self.assertEqual({f["line"] for f in result["findings"]}, {12, 14})

    def test_title_with_line_breaks_in_the_playwright_list(self):
        text = PLAYWRIGHT.replace("  1 flaky", "        - send message\n     \n  1 flaky")
        labels = playwright_labels()
        labels[3]["startLine"] += 2
        self.assertFalse(check(text, labels)["manualReviewRequired"])


class TestFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        os.makedirs(os.path.join(self.tmp, "logs", "pytest"))
        self.write("logs/pytest/x.log", PYTEST)

    def path(self, name):
        return os.path.join(self.tmp, name)

    def write(self, name, value):
        with open(self.path(name), "w", encoding="utf-8") as fh:
            fh.write(value if isinstance(value, str) else json.dumps(value))

    def read_json(self, name):
        with open(self.path(name), encoding="utf-8") as fh:
            return json.load(fh)

    def main(self, *argv):
        self.output = io.StringIO()
        with contextlib.redirect_stdout(self.output), contextlib.redirect_stderr(self.output):
            return cl.main(list(argv))

    def check(self, labels, out, out_of_scope=()):
        self.write("labels.json", dict(labels=labels, outOfScope=list(out_of_scope)))
        return self.main("--labels", self.path("labels.json"), "--logs", self.path("logs"), "--out", self.path(out))

    def resolve(self, *resolutions):
        self.write("r.json", dict(resolutions=list(resolutions)))
        return self.main("--labels", self.path("labels.json"), "--original", self.path("a.json"),
                         "--final", self.path("b.json"), "--resolutions", self.path("r.json"))

    def test_labels_are_never_changed_and_output_never_overwritten(self):
        self.assertEqual(self.check(pytest_labels(), "a.json"), 0)
        with open(self.path("labels.json")) as fh:
            self.assertEqual(json.load(fh)["labels"], pytest_labels())
        with open(self.path("a.json")) as fh:
            before = fh.read()
        self.assertEqual(self.check(pytest_labels()[:1], "a.json"), 2)
        with open(self.path("a.json")) as fh:
            self.assertEqual(fh.read(), before)

    def test_every_log_in_the_folder_is_checked(self):
        self.write("logs/y.log", "nothing")
        self.assertEqual(self.check(pytest_labels(), "a.json"), 1)
        with open(self.path("a.json")) as fh:
            self.assertIn("log not labelled", fh.read())

    def test_invalid_input(self):
        self.assertEqual(self.check([dict(pytest_labels()[0], logId="gone.log")], "a.json"), 2)
        self.assertEqual(self.check(pytest_labels(), "b.json", [dict(logId="x.log", reason="job-level")]), 2)

    def test_resolutions(self):
        """Original: one label missing, one name wrong. Final: the missing label is added."""
        wrong = pytest_labels()
        wrong[0]["headerName"] = "kept as it is"
        self.assertEqual(self.check([wrong[0], *wrong[2:]], "a.json"), 1)
        self.assertEqual(self.check(wrong, "b.json"), 1)
        with open(self.path("a.json")) as fh:
            findings = [f for log in json.load(fh)["logs"] for f in log["findings"]]
        done = [dict(findingId=f["id"], logId=f["logId"], type=f["type"], labelIds=f["labelIds"], reason="why",
                     resolution="accepted" if f["code"] == "headerName" else "corrected") for f in findings]
        self.assertEqual(self.resolve(*done), 0, self.output.getvalue())
        i = next(i for i, r in enumerate(done) if r["resolution"] == "accepted")
        j = next(i for i, r in enumerate(done) if r["resolution"] == "corrected")

        def changed(k, **new):
            return [dict(r, **new) if n == k else r for n, r in enumerate(done)]

        for resolutions, message in ((done[1:], "no resolution"), (changed(i, resolution="corrected"), "still in the final"),
                                     (changed(j, resolution="accepted"), "no longer has it"), (changed(i, reason=" "), "no reason"),
                                     (changed(i, type="PASS"), "differs"), (changed(i, resolution="ignored"), "must be one of"),
                                     (done + [done[0]], "resolved twice"), (done + [dict(done[0], findingId="?")], "no such finding")):
            with self.subTest(message=message):
                self.assertEqual(self.resolve(*resolutions), 1)
                self.assertIn(message, self.output.getvalue())

    def test_exclusion_needs_every_label_of_the_finding_to_be_ambiguous(self):
        """Original: a wrong name. Final: the same, the label now ambiguous (and so listed for review)."""
        wrong = pytest_labels()
        wrong[0]["headerName"] = "kept as it is"
        self.check(wrong, "a.json")
        finding = next(f for log in self.read_json("a.json")["logs"] for f in log["findings"])
        excluded = dict(findingId=finding["id"], logId="x.log", type=finding["type"], labelIds=["1"],
                        resolution="excluded", reason="the log cannot settle it")
        wrong[0]["labelStatus"] = "ambiguous"
        self.check(wrong, "b.json")
        listed = [f for log in self.read_json("b.json")["logs"] for f in log["findings"] if f["type"] == cl.AMBIGUOUS]
        review = [dict(findingId=f["id"], logId="x.log", type=f["type"], labelIds=f["labelIds"], resolution="accepted",
                       reason="now ambiguous") for f in listed]
        self.assertEqual(self.resolve(excluded, *review), 0, self.output.getvalue())
        for change, message in ((dict(labelIds=[]), "labelIds differ"), (dict(labelIds=["1", "2"]), "labelIds differ")):
            self.assertEqual(self.resolve(dict(excluded, **change), *review), 1)
            self.assertIn(message, self.output.getvalue())
        wrong[0]["labelStatus"] = "certain"  # the exclusion was written, but the label was not changed
        self.write("labels.json", dict(labels=wrong, outOfScope=[]))
        self.assertEqual(self.resolve(excluded, *review), 1)
        self.assertIn("excluded, but label 1 is still certain", self.output.getvalue())
        self.write("labels.json", dict(labels=wrong[1:], outOfScope=[]))
        self.assertEqual(self.resolve(excluded, *review), 1)
        self.assertIn("label 1 is not in the labels", self.output.getvalue())

    def test_whole_log_finding_can_be_excluded_with_a_reason(self):
        self.write("logs/pytest/x.log", "npm ERR! install failed")
        self.assertEqual(self.check([], "a.json", [dict(logId="x.log", reason="job-level")]), 1)
        self.assertEqual(self.check([], "b.json", [dict(logId="x.log", reason="job-level")]), 1)
        finding = next(f for log in self.read_json("a.json")["logs"] for f in log["findings"])
        self.assertEqual(self.resolve(dict(findingId=finding["id"], logId="x.log", type=finding["type"], labelIds=[],
                                           resolution="excluded", reason="install failed before any test")), 0)

    def test_final_output_from_other_labels_is_refused(self):
        self.check(pytest_labels(), "a.json")
        self.check(pytest_labels(), "b.json")
        self.write("labels.json", dict(labels=pytest_labels()[:3], outOfScope=[]))
        self.assertEqual(self.resolve(), 1)
        self.assertIn("another version of the labels", self.output.getvalue())

    def test_new_finding_in_the_final_output_needs_a_resolution_too(self):
        self.assertEqual(self.check(pytest_labels(), "a.json"), 0)
        self.assertEqual(self.check(pytest_labels()[:3], "b.json"), 1)
        self.assertEqual(self.resolve(), 1)

    def test_outputs_about_other_logs_or_another_check_are_refused(self):
        self.check(pytest_labels(), "a.json")
        self.write("logs/pytest/x.log", PYTEST + "\n")
        self.check(pytest_labels(), "b.json")
        self.assertEqual(self.resolve(), 1)
        self.assertIn("not about the same logs", self.output.getvalue())


class TestContract(unittest.TestCase):
    def test_outcomes_are_the_ones_in_selection_md(self):
        with open(os.path.join(HERE, "SELECTION.md"), encoding="utf-8") as fh:
            text = fh.read().split("Each finding has its own outcome")[1].split("A log needing")[0]
        self.assertEqual(set(re.findall(r"`([A-Z_]+)`", text)), {cl.PASS, *cl.TYPES})

    def test_nothing_from_src_is_used(self):
        with open(os.path.join(HERE, "check_labels.py"), encoding="utf-8") as fh:
            imports = set(re.findall(r"^(?:import|from) (\w+)", fh.read(), re.M))
        self.assertEqual(imports, {"argparse", "collections", "dataclasses", "hashlib", "json", "os", "re", "sys"})


if __name__ == "__main__":
    unittest.main()
