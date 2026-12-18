"""Tests for report_holdout_2.py. Run: python3 -I evaluation/holdout-2/test_report_holdout_2.py"""
import contextlib
import copy
import hashlib
import importlib.util
import io
import json
import os
import shutil
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("report_holdout_2", os.path.join(HERE, "report_holdout_2.py"))
rp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rp)

# log: (repository, framework, label outcomes, observation outcomes, correct evidence)
LOGS = {
    "big.log": ("o/big", "jest", ["matched"] * 9 + ["missed"], ["matched"] * 9 + ["invented"], 9),
    "small.log": ("o/small", "jest", ["matched", "missed"], ["matched", "duplicate", "excluded-ambiguous-label"], 0),
    "py.log": ("o/py", "pytest", ["missed", "missed"], ["unknown-format"], 0),
    "empty.log": ("o/empty", "playwright", [], [], 0),
}


def numbers(num, den):
    return dict(num=num, den=den, value=num / den if den else None)


def totals(name, rows):
    labels = [x for r in rows for x in r[2]]
    claims = [x for r in rows for x in r[3] if x in rp.CLAIMS]
    matched = labels.count("matched")
    return dict(framework=name, labelled=len(labels), ambiguousLabels=1, precision=numbers(matched, len(claims)),
                recall=numbers(matched, len(labels)), evidence=numbers(sum(r[4] for r in rows), matched))


def make():
    """A consistent set of inputs, written the way the scorer, collector and check write them."""
    labels, observations, evidence, label_file = [], [], [], []
    for log, (_, framework, outcomes, seen, correct) in LOGS.items():
        for i, outcome in enumerate(outcomes):
            labels.append(dict(id=f"{log}#{i}", logId=log, framework=framework, testName="t", outcome=outcome))
            label_file.append(dict(id=f"{log}#{i}", logId=log, labelStatus="certain", repeatOf=None))
            if outcome == "matched":
                evidence.append(dict(labelId=f"{log}#{i}", logId=log, correct=i < correct))
        for outcome in seen:
            observations.append(dict(logId=log, framework="generic" if outcome == "unknown-format" else framework,
                                     outcome=outcome))
    label_file.append(dict(id="amb", logId="small.log", labelStatus="ambiguous", repeatOf=None))
    frameworks = [totals(f, [r for r in LOGS.values() if r[1] == f]) for f in ("pytest", "jest")]
    total = totals("all", LOGS.values())

    def threshold(name, value, status, r):
        return dict(name=name, threshold=value, status=status, rate=r)

    score = dict(
        frameworks=frameworks, total=total, labels=labels, observations=observations, evidence=evidence,
        duplicates=dict(rate=numbers(3, 4)), outOfScope=dict(logs=1, byReason={"job-level": 1}, observations=2),
        thresholds=[threshold("Extraction precision", 0.95, "below", total["precision"]),
                    threshold("Extraction recall", 0.9, "below", total["recall"]),
                    threshold("Evidence attribution", 0.95, "below", total["evidence"]),
                    threshold("Recall, pytest", 0.85, rp.TOO_SMALL, frameworks[0]["recall"]),
                    threshold("Recall, jest", 0.85, "below", frameworks[1]["recall"]),
                    threshold("Duplicate handling", 0.95, rp.TOO_SMALL, numbers(3, 4))])
    manifest = dict(
        status="complete", logs=[dict(file=f"logs/x/{log}", repository=r[0], sha256=log) for log, r in LOGS.items()],
        repositories=[dict(repository=r, framework=f, role="selected", order=i) for i, (r, f) in enumerate(
            [("o/py", "pytest"), ("o/none", "jest"), ("o/big", "jest"), ("o/small", "jest"), ("o/empty", "playwright")], 1)],
        reserve_activations=[dict(framework="jest", replaced="o/none", reserve="o/small", reserve_order=1, reason="no failed run")],
        shortfalls=[])
    finding = dict(id="py.log:0:MANUAL_REVIEW_REQUIRED:nothing read", logId="py.log", type="MANUAL_REVIEW_REQUIRED",
                   labelIds=[])
    counts = dict(logs=4, passed=3, manualReviewRequired=1,
                  findings={t: int(t == "MANUAL_REVIEW_REQUIRED") for t in rp.check_labels.TYPES})
    check = dict(checkSha256="c", labelsSha256=None, counts=counts,
                 logs=[dict(logId=log, logSha256=log, findings=[finding] if log == "py.log" else []) for log in LOGS])
    resolutions = dict(resolutions=[dict(findingId=finding["id"], logId="py.log", type=finding["type"], labelIds=[],
                                         resolution="accepted", reason="prefixed output")])
    return dict(score=score, labels=dict(labels=label_file, outOfScope=[dict(logId="empty.log", reason="job-level")]),
                manifest=manifest, original=check, final=copy.deepcopy(check), resolutions=resolutions)


class TestReport(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def report(self, data, labels_sha=None):
        data = copy.deepcopy(data)
        data["final"]["labelsSha256"] = labels_sha or hashlib.sha256(json.dumps(data["labels"]).encode()).hexdigest()
        argv = []
        for name, value in data.items():
            path = os.path.join(self.tmp, name + ".json")
            with open(path, "w") as fh:
                json.dump(value, fh)
            argv += ["--" + name, path]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = rp.main(argv)
        return code, out.getvalue(), err.getvalue()

    def text(self, data=None):
        code, out, err = self.report(data or make())
        self.assertEqual(code, 0, err)
        return out

    def refused(self, data, message, **kw):
        code, out, err = self.report(data, **kw)
        self.assertEqual((code, out), (2, ""))
        self.assertIn(message, err)

    def test_pooled_and_per_framework(self):
        text = self.text()
        for row in ("| Precision | 10/12 (83.3%) | below (needs >= 95%) |", "| Recall | 10/14 (71.4%) | below (needs >= 90%) |",
                    "| Evidence attribution | 9/10 (90.0%) |", "| Duplicate handling | 3/4 (75.0%) | sample too small to decide",
                    "Over 3 repositories, 3 logs with",
                    "| pytest | 0/0 (n/a) | 0/2 (0.0%) | 0/0 (n/a) | 1 repository, 1 log | sample too small to decide",
                    "| jest | 10/12 (83.3%) | 10/12 (83.3%) | 9/10 (90.0%) | 2 repositories, 2 logs | below (needs >= 85%) |",
                    "| playwright | 0/0 (n/a) | 0/0 (n/a) | 0/0 (n/a) | 0 repositories, 0 logs | no data |"):
            self.assertIn(row, text)

    def test_per_repository_and_log(self):
        text = self.text()
        for row in ("| o/big | jest, selected 3 | 1 | 10 | 9 | 1 | 1 | 0 | 9/10 (90.0%) | 9/10 (90.0%) |",
                    "| o/small | jest, selected 4 | 1 | 2 | 1 | 1 | 0 | 1 | 1/2 (50.0%) | 1/2 (50.0%) |",
                    "| o/none | jest, selected 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0/0 (n/a) | 0/0 (n/a) |",
                    "- o/none was replaced by o/small (jest reserve 1): no failed run.",
                    "| big.log | 10 | 71.4% | 9 | 10 |  |", "| empty.log | 0 | 0.0% | 0 | 0 | job-level |"):
            self.assertIn(row, text)

    def test_macro_averages_count_repositories_with_a_denominator_only(self):
        text = self.text()
        for row in ("| all | 70.0% over 2 repositories | 46.7% over 3 repositories |",  # (.9+.5)/2, (.9+.5+0)/3
                    "| pytest | n/a over 0 repositories | 0.0% over 1 repository |",
                    "Framework-balanced precision: 70.0%, the mean of 1 framework; no data: pytest, playwright.",
                    "Framework-balanced recall: 35.0%, the mean of 2 frameworks; no data: playwright."):
            self.assertIn(row, text)

    def test_counts(self):
        text = self.text()
        for line in ("no eligible failure: 1 of 4", "Out-of-scope logs: 1; job-level 1.", "not scored: 2.",
                     "did not recognise: 1.", "by outcome: missed 4.", "by outcome: duplicate 1, invented 1.",
                     "Ambiguous labels left out: 1; extracted failures that match only an ambiguous label: 1."):
            self.assertIn(line, text)

    def test_label_check_is_shown_and_changes_no_rate(self):
        data = make()
        text = self.text(data)
        self.assertIn("| MANUAL_REVIEW_REQUIRED | 1 | 1 |", text)
        self.assertIn("| MANUAL_REVIEW_REQUIRED | accepted | 1 |", text)
        data["resolutions"]["resolutions"][0].update(resolution="excluded", reason="cannot be decided")
        other = self.text(data)
        self.assertIn("- Excluded: py.log:0:MANUAL_REVIEW_REQUIRED:nothing read: cannot be decided", other)
        self.assertEqual(text.split("## 7")[0], other.split("## 7")[0])

    def test_sums_that_differ_from_the_scorer_are_refused(self):
        for part, what in (("total", "recall"), ("total", "precision"), ("total", "evidence"), (1, "recall")):
            for field in ("num", "den"):
                data = make()
                target = data["score"]["total"] if part == "total" else data["score"]["frameworks"][part]
                target[what][field] += 1
                self.refused(data, f"{what}: the scorer has")
        data = make()
        del data["score"]["frameworks"][0]
        self.refused(data, "no totals for: pytest")

    def test_inputs_that_do_not_belong_together_are_refused(self):
        cases = [("collection is stopped", lambda d: d["manifest"].update(status="stopped")),
                 ("collected logs differ", lambda d: d["labels"]["outOfScope"].clear()),
                 ("exactly the collected logs", lambda d: d["manifest"]["logs"][0].update(sha256="other")),
                 ("not about these labels", lambda d: d["labels"]["labels"].append(
                     dict(id="new", logId="py.log", labelStatus="certain", repeatOf=None))),
                 ("still open", lambda d: d["resolutions"]["resolutions"].clear())]
        for message, change in cases:
            with self.subTest(message=message):
                data = make()
                change(data)
                self.refused(data, message)
        self.refused(make(), "another version of the labels", labels_sha="other")

    def test_resolution_that_does_not_fit_its_finding_is_refused(self):
        def about_a_label(d, resolution):
            for check in (d["original"], d["final"]):
                log = next(x for x in check["logs"] if x["findings"])
                log["findings"][0]["labelIds"] = ["py.log#0"]  # a certain label
            d["resolutions"]["resolutions"][0].update(labelIds=["py.log#0"], resolution=resolution)
        cases = [("labelIds differ", lambda d: d["resolutions"]["resolutions"][0].update(labelIds=["py.log#0"])),
                 ("label py.log#0 is still certain", lambda d: about_a_label(d, "excluded"))]
        for message, change in cases:
            with self.subTest(message=message):
                data = make()
                change(data)
                self.refused(data, message)
        data = make()
        about_a_label(data, "accepted")  # the same finding, accepted rather than excluded, is fine
        self.text(data)


if __name__ == "__main__":
    unittest.main()
