"""Checks collect_holdout_2.py against SELECTION.md with a fake GitHub API (no network).

Run: python3 -I evaluation/holdout-2/test_collect_holdout_2.py
"""
import contextlib
import copy
import hashlib
import importlib.util
import io
import itertools
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("collect_holdout_2", os.path.join(HERE, "collect_holdout_2.py"))
ch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ch)

START, END = "2026-12-06T07:57:27Z", "2026-12-13T07:57:27Z"
DAY = "2026-12-08T00:00:00Z"
LOG = b"x" * 600
WHO = dict(commit="c0", collector_sha256="a", selection_sha256="b", rules_sha256="c", candidates_tree="d", environment=dict(python="3"))
TIMEOUT = object()


class Killed(BaseException):
    """Stands for the process ending at once: nothing in the collector may catch it."""


def run(rid, created=DAY, attempt=1, conclusion="failure"):
    return dict(id=rid, created_at=created, run_attempt=attempt, conclusion=conclusion, head_sha=f"sha{rid}",
                workflow_id=7)


def job(jid, name="test", conclusion="failure", **extra):
    return dict(dict(id=jid, name=name, conclusion=conclusion, html_url=f"https://example.invalid/{jid}",
                     workflow_name="CI", labels=["ubuntu-latest"], runner_name="Hosted 1"), **extra)


def err(status, message="error", **headers):
    """An HTTP error answer."""
    return ("error", status, message, {k.replace("_", "-"): v for k, v in headers.items()})


def transport(stderr):
    """No HTTP answer at all."""
    return ("transport", stderr)


E502 = err(502, "Server Error")


class FakeGitHub:
    """repos: {repository: [run]}; jobs: {run_id or (run_id, attempt): [job]}; logs: {job_id: bytes}.
    fail: {path substring: [answer, ...]}: each is given once, in order, before the real one."""

    def __init__(self, repos, jobs=None, logs=None, fail=None):
        self.repos, self.jobs, self.logs = repos, jobs or {}, logs or {}
        self.fail = {k: list(v) for k, v in (fail or {}).items()}
        self.calls, self.kill_at, self.timeouts = [], None, []

    def answer(self, args, status, body, headers=None, stderr=b""):
        lines = [f"{k}: {v}" for k, v in (headers or {}).items()]
        head = f"HTTP/2.0 {status} X\n" + "".join(line + "\r\n" for line in lines + ["Content-Type: text/plain"])
        return subprocess.CompletedProcess(args, 0 if status == 200 else 1, head.encode() + b"\r\n" + body, stderr)

    def __call__(self, args, **kw):
        assert args[:3] == ["gh", "api", "-i"], args
        path = args[3]
        self.calls.append(path)
        self.timeouts.append((path, kw["timeout"]))
        if self.kill_at == len(self.calls):
            raise Killed()
        for part, answers in self.fail.items():
            if part in path and answers:
                a = answers.pop(0)
                if a is TIMEOUT:
                    raise subprocess.TimeoutExpired(args, kw["timeout"])
                if isinstance(a, bytes):
                    return self.answer(args, 200, a)
                if a[0] == "transport":
                    return subprocess.CompletedProcess(args, 1, b"", a[1].encode())
                return self.answer(args, a[1], json.dumps({"message": a[2]}).encode(), a[3],
                                   f"gh: {a[2]} (HTTP {a[1]})".encode())
        repository = "/".join(path.split("/")[1:3])
        if path.endswith("/logs"):
            return self.answer(args, 200, self.logs.get(int(path.split("/")[-2]), LOG))
        size, page = (int(re.search(rf"[?&]{k}=(\d+)", path)[1]) for k in ("per_page", "page"))
        if "/attempts/" in path:
            rid, attempt = (int(x) for x in re.search(r"/runs/(\d+)/attempts/(\d+)/", path).groups())
            key, items = "jobs", self.jobs.get((rid, attempt), self.jobs.get(rid, []))
        else:
            key, items = "workflow_runs", self.repos[repository]
        return self.answer(args, 200, json.dumps({key: items[(page - 1) * size: page * size]}).encode())


def selection(**frameworks):
    """selection(jest=(["o/a"], ["o/r1"])) -> selected and reserve repositories."""
    rows = []
    for framework, (selected, reserves) in frameworks.items():
        for role, names in (("selected", selected), ("reserve", reserves)):
            rows += [dict(framework=framework, role=role, order=i, repository=n, workflow="ci.yml")
                     for i, n in enumerate(names, 1)]
    return dict(rules="SELECTION.md", window_start=START, window_end=END, repositories=rows)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.out = os.path.join(self.tmp, "out")
        self.now, self.sleeps, self.who = 1_797_000_000.0, [], dict(WHO)
        self.stdout, self.stderr = io.StringIO(), io.StringIO()

        def sleep(seconds):
            self.sleeps.append(seconds)
            self.now += seconds

        for target, value in ((ch.time, dict(sleep=sleep, time=lambda: self.now)),
                              (ch, dict(identity=lambda: dict(self.who)))):
            patcher = mock.patch.multiple(target, **value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def start(self, api, sel=None, resume=False, out=None):
        """Runs main() and returns its exit code."""
        out = out or self.out
        path = os.path.join(self.tmp, "selection.json")
        with open(path, "w") as fh:
            json.dump(sel or selection(jest=(["o/a"], [])), fh)
        with mock.patch.object(ch, "SELECTION_FILE", path), mock.patch.object(ch.subprocess, "run", api), \
                contextlib.redirect_stdout(self.stdout), contextlib.redirect_stderr(self.stderr):
            return ch.main(["--resume", out] if resume else [out])

    def resume(self, api, sel=None):
        return self.start(api, sel, resume=True)

    def read(self, name="manifest.json"):
        with open(os.path.join(self.out, name)) as fh:
            return json.load(fh)

    def exists(self, name):
        return os.path.exists(os.path.join(self.out, name))

    def complete(self, api, sel=None):
        self.assertEqual(self.start(api, sel), 0, self.stderr.getvalue())
        self.assertFalse(self.exists(ch.IN_PROGRESS))
        return self.read()

    def stopped(self, api, sel=None):
        self.assertEqual(self.start(api, sel), 1)
        self.assertTrue(self.exists(ch.IN_PROGRESS))
        self.assertFalse(self.exists("manifest.json"))
        m = self.read("manifest.partial.json")
        self.assertEqual(m["status"], "stopped")
        self.assertEqual(m["reserve_activations"], [])
        return m


def outcomes(manifest):
    return [(c["job_id"], c["outcome"]) for c in manifest["candidates"]]


class TestSelectionFile(unittest.TestCase):
    """selection.json is what the collector reads; SELECTION.md is the frozen specification."""

    def setUp(self):
        with open(os.path.join(HERE, "selection.json")) as fh:
            self.sel = json.load(fh)
        with open(os.path.join(HERE, "SELECTION.md")) as fh:
            self.md = fh.read()

    def test_repositories_match_the_tables_in_order(self):
        rows, framework = [], None
        for line in self.md.split("\n## Selected repositories")[1].split("**Note for collection.**")[0].splitlines():
            if line.startswith("### "):
                framework = line[4:].lower()
            cells = [c.strip() for c in line.strip("|").split("|")]
            if cells[0].startswith(("Selected ", "Reserve ")):
                role, order = cells[0].lower().split()
                rows.append(dict(framework=framework, role=role, order=int(order), list_position=int(cells[1]),
                                 repository=cells[2], workflow=cells[3].split("`")[1]))
        self.assertEqual(self.sel["repositories"], rows)

    def test_six_selected_three_reserves_each_and_no_repository_twice(self):
        rows = self.sel["repositories"]
        for framework in ch.FRAMEWORKS:
            for role, n in (("selected", 6), ("reserve", 3)):
                self.assertEqual([r["order"] for r in rows if (r["framework"], r["role"]) == (framework, role)],
                                 list(range(1, n + 1)))
        self.assertEqual(len({r["repository"].lower() for r in rows}), 27)

    def test_positions_match_the_ordered_lists(self):
        for r in self.sel["repositories"]:
            name = "ordered-python.json" if r["framework"] == "pytest" else "ordered-js-ts.json"
            with open(os.path.join(HERE, "candidates", name)) as fh:
                data = json.load(fh)
            items = data if isinstance(data, list) else next(v for v in data.values() if isinstance(v, list))
            entry = next(i for i in items if i["position"] == r["list_position"])
            self.assertEqual(entry["full_name"], r["repository"])
            self.assertFalse(entry["excluded"])

    def test_window_and_limits_match_the_text(self):
        self.assertEqual((self.sel["window_start"], self.sel["window_end"]), (START, END))
        self.assertIn(f"from `{START}` up to, not including, `{END}`", self.md)
        self.assertIn(ch.JOB_FILTER.pattern, self.md)
        self.assertEqual((ch.PER_RUN, ch.PER_REPO, ch.MIN_BYTES, ch.MAX_BYTES), (1, 2, 500, 40_000_000))
        self.assertEqual((ch.LIST_TRIES, ch.LIST_WAIT, ch.DOWNLOAD_TRIES, ch.DOWNLOAD_WAIT), (8, 10, 3, 60))


class TestDiscovery(Base):
    def test_exact_queries(self):
        api = FakeGitHub({"o/a": [run(1, attempt=3)]}, {(1, 3): [job(10)]})
        self.complete(api)
        runs = f"repos/o/a/actions/workflows/ci.yml/runs?status=failure&created={START}..{END}&per_page=100&page="
        jobs = "repos/o/a/actions/runs/1/attempts/3/jobs?per_page=30&page="
        self.assertEqual(api.calls, [runs + "1", runs + "2", jobs + "1", jobs + "2", "repos/o/a/actions/jobs/10/logs"])

    def test_window_start_included_end_excluded(self):
        api = FakeGitHub({"o/a": [run(1, "2026-12-06T07:57:26Z"), run(2, START), run(3, "2026-12-13T07:57:26Z"),
                                  run(4, END)]}, {i: [job(i * 10)] for i in range(1, 5)})
        m = self.complete(api)
        self.assertEqual([c["run_id"] for c in m["candidates"]], [2, 3])
        self.assertEqual((m["repositories"][0]["runs_returned"], m["repositories"][0]["runs_in_window"]), (4, 2))

    def test_runs_by_created_then_id_jobs_by_id(self):
        api = FakeGitHub({"o/a": [run(9, "2026-12-09T00:00:00Z"), run(5), run(3)]},
                         {9: [job(90)], 5: [job(52), job(51)], 3: [job(30)]})
        self.assertEqual([c["job_id"] for c in self.complete(api)["candidates"]], [30, 51, 52, 90])

    def test_all_pages_read_and_jobs_sorted_across_pages(self):
        api = FakeGitHub({"o/a": [run(i) for i in range(250, 0, -1)]}, {1: [job(i) for i in range(291, 0, -1)]})
        m = self.complete(api)
        self.assertEqual(m["repositories"][0]["runs_in_window"], 250)
        self.assertEqual([c["job_id"] for c in m["candidates"]], list(range(1, 292)))

    def test_recorded_attempt_only(self):
        api = FakeGitHub({"o/a": [run(1, attempt=2)]}, {(1, 1): [job(10)], (1, 2): [job(20)]})
        m = self.complete(api)
        self.assertEqual([(c["job_id"], c["run_attempt"]) for c in m["candidates"]], [(20, 2)])

    def test_same_run_id_returned_twice_is_one_run(self):
        api = FakeGitHub({"o/a": [run(1), run(1, attempt=2)]}, {1: [job(10), job(11)]})
        self.assertEqual(outcomes(self.complete(api)), [(10, "downloaded"), (11, "not selected (per-run cap)")])

    def test_run_that_passed_on_rerun_is_not_collected(self):
        api = FakeGitHub({"o/a": [run(1, conclusion="success"), run(2)]}, {1: [job(10)], 2: [job(20)]})
        self.assertEqual([c["run_id"] for c in self.complete(api)["candidates"]], [2])

    def test_job_filter_and_failure_conclusion(self):
        api = FakeGitHub({"o/a": [run(1)]}, {1: [job(1, "Lint"), job(2, "E2E shard"), job(3, "test", "success"),
                                                 job(4, "Integration")]})
        self.assertEqual([c["job_id"] for c in self.complete(api)["candidates"]], [2, 4])

    def test_1000_results_marked_incomplete_999_complete(self):
        for n, complete in ((1000, False), (999, True)):
            self.out = os.path.join(self.tmp, str(n))
            m = self.complete(FakeGitHub({"o/a": [run(i) for i in range(1, n + 1)]}, {1: [job(10)]}))
            self.assertEqual(m["repositories"][0]["run_list_complete"], complete)
            with open(os.path.join(self.out, "collection-report.md")) as fh:
                self.assertEqual("INCOMPLETE" in fh.read(), not complete)


class TestListingErrors(Base):
    def api(self, *answers, part="workflows/"):
        return FakeGitHub({"o/a": [run(1)]}, {1: [job(10)]}, fail={part: answers})

    def test_transient_errors_are_retried_and_recorded(self):
        stream = transport("stream error: stream ID 1; CANCEL; received from peer")
        refused = transport('Get "https://api.github.com/x?sig=SECRET": connection refused')
        m = self.complete(self.api(E502, TIMEOUT, refused, stream))
        self.assertEqual(self.sleeps, [10] * 4)
        self.assertEqual([t["number"] for t in m["failed_tries"]], [1, 2, 3, 4])
        self.assertNotIn("SECRET", json.dumps(m))

    def test_seven_failures_then_success(self):
        self.assertEqual(len(self.complete(self.api(*[E502] * 7, part="/attempts/"))["failed_tries"]), 7)

    def test_eight_failures_stop(self):
        m = self.stopped(self.api(*[E502] * 8, part="/attempts/"), selection(jest=(["o/a"], ["o/r"])))
        self.assertIn("failed 8 times", m["cause"])
        self.assertEqual(self.sleeps, [10] * 7)

    def test_permanent_and_unexpected_answers_stop_at_once(self):
        # 404 on a listing is a failed call, not "no failed run"
        for answer in (err(404, "Not Found"), err(403, "Forbidden"), b"<html>", b'{"total_count": 1}',
                       transport("stream error: something else")):
            self.out = os.path.join(self.tmp, str(id(answer)))
            api = self.api(answer)
            self.stopped(api, selection(jest=(["o/a"], ["o/r"])))
            self.assertEqual(len(api.calls), 1)


class TestDownloadsAndCaps(Base):
    def test_one_log_per_run_two_per_repository_every_job_recorded(self):
        api = FakeGitHub({"o/a": [run(1), run(2), run(3)]},
                         {1: [job(10), job(11)], 2: [job(20), job(21)], 3: [job(30)]})
        m = self.complete(api)
        self.assertEqual(outcomes(m), [(10, "downloaded"), (11, "not selected (per-run cap)"), (20, "downloaded"),
                                       (21, "not selected (repository cap)"), (30, "not selected (repository cap)")])
        self.assertEqual([c["run_id"] for c in m["logs"]], [1, 2])

    def test_size_limits_and_not_available_replaced_by_next_job(self):
        with mock.patch.object(ch, "MAX_BYTES", 1000):
            api = FakeGitHub({"o/a": [run(1), run(2)]}, {1: [job(i) for i in (10, 11, 12, 13, 14)], 2: [job(20)]},
                             {10: b"x" * 499, 11: b"x" * 1001, 14: b"x" * 500, 20: b"x" * 1000},
                             {"jobs/12/": [err(404)], "jobs/13/": [err(410)]})
            m = self.complete(api)
        self.assertEqual(outcomes(m), [(10, "too small"), (11, "too large"), (12, "not available"),
                                       (13, "not available"), (14, "downloaded"), (20, "downloaded")])
        self.assertEqual(self.sleeps, [])

    def test_third_try_succeeds(self):
        api = FakeGitHub({"o/a": [run(1)]}, {1: [job(10)]}, fail={"/logs": [E502, TIMEOUT]})
        m = self.complete(api)
        self.assertEqual((self.sleeps, len(m["failed_tries"]), len(m["logs"])), ([60, 60], 2, 1))

    def test_download_try_may_take_900_seconds_listing_calls_60(self):
        """The first collection stopped on a 32 MB log after 3 tries of 120 s (dated note 2026-12-18)."""
        api = FakeGitHub({"o/a": [run(1)]}, {1: [job(10)]}, fail={"/logs": [TIMEOUT]})
        m = self.complete(api)
        self.assertEqual({t for p, t in api.timeouts if p.endswith("/logs")}, {900})
        self.assertEqual({t for p, t in api.timeouts if not p.endswith("/logs")}, {60})
        self.assertEqual([f["error"] for f in m["failed_tries"]], ["timed out after 900 s"])
        self.assertEqual(len(m["logs"]), 1)

    def test_three_failures_are_recorded_then_stop_without_next_job_or_reserve(self):
        api = FakeGitHub({"o/a": [run(1)], "o/r": [run(5)]}, {1: [job(10), job(11)]}, fail={"jobs/10/": [E502] * 9})
        m = self.stopped(api, selection(jest=(["o/a"], ["o/r"])))
        self.assertEqual(outcomes(m), [(10, "download failed")])
        self.assertEqual([t["number"] for t in m["failed_tries"]], [1, 2, 3])
        self.assertFalse([c for c in api.calls if "jobs/11/" in c or "o/r" in c])

    def test_zip_stops_whatever_its_size(self):
        for data in (b"PK\x03\x04" + LOG, b"PK\x03\x04"):
            self.out = os.path.join(self.tmp, str(len(data)))
            m = self.stopped(FakeGitHub({"o/a": [run(1)]}, {1: [job(10)]}, {10: data}))
            self.assertIn("ZIP", m["cause"])
            self.assertEqual(m["logs"], [])

    def test_bytes_kept_exactly_with_checksum(self):
        data = b"\xef\xbb\xbfline\r\n\r\nHTTP/2.0 200 OK\r\n\r\n" + bytes(range(256)) * 3
        m = self.complete(FakeGitHub({"o/a": [run(1)]}, {1: [job(10)]}, {10: data}))
        self.assertEqual(m["logs"][0]["file"], "logs/jest/o__a__10.log")
        with open(os.path.join(self.out, m["logs"][0]["file"]), "rb") as fh:
            self.assertEqual(fh.read(), data)
        digest = hashlib.sha256(data).hexdigest()
        self.assertEqual((m["logs"][0]["sha256"], m["logs"][0]["bytes"]), (digest, len(data)))
        with open(os.path.join(self.out, "checksums.sha256")) as fh:
            self.assertEqual(fh.read(), f"{digest}  logs/jest/o__a__10.log\n")

    def test_identical_logs_both_kept(self):
        m = self.complete(FakeGitHub({"o/a": [run(1), run(2)]}, {1: [job(10)], 2: [job(20)]}))
        self.assertEqual(len(m["logs"]), 2)

    def test_metadata_and_unknown_os(self):
        api = FakeGitHub({"o/a": [run(1)]}, {1: [job(10, labels=["windows-2025"], runner_name=None)]})
        c = self.complete(api)["candidates"][0]
        self.assertEqual((c["runner_labels"], c["runner_name"], c["runner_os"]), (["windows-2025"], None, "unknown"))
        self.assertEqual((c["workflow_id"], c["workflow_name"], c["head_sha"]), (7, "CI", "sha1"))


class TestReserves(Base):
    SEL = selection(jest=(["o/a", "o/b"], ["o/r1", "o/r2"]))
    OK = {"o/b": [run(2)], "o/r1": [run(3)], "o/r2": [run(4)]}
    JOBS = {2: [job(20)], 3: [job(30)], 4: [job(40)]}

    def check(self, runs, jobs, reason, logs=None, fail=None):
        m = self.complete(FakeGitHub({"o/a": runs, **self.OK}, {1: jobs, **self.JOBS}, logs, fail), self.SEL)
        events = m["reserve_activations"]
        self.assertEqual([(e["replaced"], e["reserve"], e["reserve_order"], e["framework"]) for e in events],
                         [("o/a", "o/r1", 1, "jest")])
        self.assertIn(reason, events[0]["reason"])
        self.assertEqual([r["repository"] for r in m["repositories"]], ["o/a", "o/r1", "o/b"])

    def test_no_failed_run(self):
        self.check([], [], "no failed run")

    def test_no_matching_job(self):
        self.check([run(1)], [job(10, "Lint")], "no failed job matching")

    def test_every_log_not_available(self):
        self.check([run(1)], [job(10), job(11)], "not available",
                   fail={"jobs/10/": [err(404)], "jobs/11/": [err(410)]})

    def test_every_log_outside_size_limits(self):
        self.check([run(1)], [job(10), job(11)], "outside the size limits", logs={10: b"x"},
                   fail={"jobs/11/": [err(404)]})

    def test_one_kept_log_never_activates_a_reserve(self):
        m = self.complete(FakeGitHub({"o/a": [run(1)], **self.OK}, {1: [job(10)], **self.JOBS}), self.SEL)
        self.assertEqual((m["reserve_activations"], [r["logs_kept"] for r in m["repositories"]]), ([], [1, 1]))

    def test_empty_reserve_is_followed_by_the_next_then_shortfall(self):
        api = FakeGitHub({"o/a": [], "o/b": [], "o/r1": [], "o/r2": [run(4)]}, self.JOBS)
        m = self.complete(api, self.SEL)
        self.assertEqual([(e["replaced"], e["reserve"]) for e in m["reserve_activations"]],
                         [("o/a", "o/r1"), ("o/r1", "o/r2")])
        self.assertEqual([e["replaced"] for e in m["shortfalls"]], ["o/b"])
        with open(os.path.join(self.out, "collection-report.md")) as fh:
            report = fh.read()
        self.assertIn("o/a replaced by reserve 1, o/r1: no failed run", report)
        self.assertIn("SHORTFALL", report)

    def test_reserve_of_another_framework_is_never_used(self):
        sel = selection(pytest=(["p/a"], ["p/r"]), jest=(["o/a"], []), playwright=(["w/a"], ["w/r"]))
        api = FakeGitHub({"p/a": [run(1)], "o/a": [], "w/a": [run(2)]}, {1: [job(10)], 2: [job(20)]})
        m = self.complete(api, sel)
        self.assertEqual(m["reserve_activations"], [])
        self.assertEqual([(e["framework"], e["replaced"]) for e in m["shortfalls"]], [("jest", "o/a")])


class TestRateLimit(Base):
    REPOS = {"o/a": [run(1), run(2)], "o/r": [run(9)]}
    JOBS = {1: [job(10), job(11)], 2: [job(20)]}
    SEL = selection(jest=(["o/a"], ["o/r"]))

    def api(self, part=None, *answers):
        return FakeGitHub(self.REPOS, self.JOBS, fail={part: answers} if part else None)

    def test_pause_follows_the_headers_and_changes_nothing_else(self):
        plain = self.complete(self.api(), self.SEL)
        reset = str(int(self.now) + 1800)
        cases = [(dict(x_ratelimit_remaining="0", x_ratelimit_reset=reset), 403, 1805),
                 (dict(retry_after="30", x_ratelimit_remaining="900"), 403, 35), (dict(retry_after="30"), 429, 35)]
        for part in ("workflows/", "/attempts/1/jobs", "jobs/20/logs"):
            for i, (headers, status, wait) in enumerate(cases):
                self.out, self.sleeps[:], before = os.path.join(self.tmp, f"{part[-4:]}{i}"), [], self.now
                m = self.complete(self.api(part, err(status, "API rate limit exceeded", **headers)), self.SEL)
                self.now = before
                self.assertEqual(self.sleeps, [wait])
                self.assertEqual((m["candidates"], m["repositories"]), (plain["candidates"], plain["repositories"]))
                self.assertEqual((m["failed_tries"], m["reserve_activations"]), ([], []))
                self.assertEqual((len(m["pauses"]), len(m["pause_ends"])), (1, 1))
                self.assertTrue(m["pauses"][0]["headers"])
                self.assertGreater(m["pause_ends"][0]["at"], m["pauses"][0]["at"])

    def test_unclear_timing_halts_and_can_be_resumed(self):
        plain = self.complete(self.api(), self.SEL)
        for i, headers in enumerate((dict(x_ratelimit_remaining="900"), dict(retry_after="999999"))):
            self.out = os.path.join(self.tmp, f"u{i}")
            api = self.api("jobs/20/", err(403, "You have exceeded a secondary rate limit", **headers))
            self.assertEqual(self.start(api, self.SEL), 3)
            self.assertTrue(self.exists(ch.IN_PROGRESS))
            self.assertEqual(self.read("manifest.partial.json")["candidates"][-1]["outcome"], "not finished")
            self.assertEqual(self.resume(api, self.SEL), 0)
            m = self.read()
            self.assertEqual((m["candidates"], m["failed_tries"]), (plain["candidates"], []))

    def test_endless_pauses_halt(self):
        api = self.api("workflows/", *[err(429, "rate limit", retry_after="1")] * 9)
        self.assertEqual((self.start(api, self.SEL), len(api.calls)), (3, 6))

    def test_killed_during_a_pause_waits_only_the_rest(self):
        api = self.api("workflows/", err(403, "rate limit", retry_after="1000"))
        with mock.patch.object(ch.time, "sleep", side_effect=Killed), self.assertRaises(Killed):
            self.start(api, self.SEL)
        self.now += 400
        self.assertEqual(self.resume(api, self.SEL), 0)
        self.assertEqual(self.sleeps, [605])

    def test_plain_403_on_a_download_is_a_failed_try_not_a_pause(self):
        m = self.complete(self.api("jobs/10/", err(403, "Signature expired")), self.SEL)
        self.assertEqual((len(m["failed_tries"]), m["pauses"]), (1, []))


class TestResume(Base):
    SEL = selection(pytest=(["p/a"], ["p/r"]), jest=(["o/a"], []))

    def api(self):
        return FakeGitHub({"p/a": [], "p/r": [run(1), run(2)], "o/a": [run(3)]},
                          {1: [job(10), job(11)], 2: [job(20)], 3: [job(30), job(31)]}, {30: b"x"},
                          {"jobs/10/": [E502], "runs/3/": [err(429, "rate limit", retry_after="5")]})

    @staticmethod
    def decisions(m):
        keep = ("repositories", "candidates", "logs", "shortfalls", "reserve_activations", "failed_tries")
        m = copy.deepcopy({k: m[k] for k in keep})
        for events in (m["reserve_activations"], m["shortfalls"], m["failed_tries"]):
            for e in events:
                del e["at"]
        return m

    def files(self):
        return sorted(os.path.relpath(os.path.join(d, f), self.out) for d, _, fs in os.walk(self.out) for f in fs)

    def test_killed_at_every_api_call(self):
        api = self.api()
        expected, files, total = self.decisions(self.complete(api, self.SEL)), self.files(), len(api.calls)
        self.assertGreater(total, 15)
        for n in range(1, total + 1):
            with self.subTest(call=n):
                self.out, api = os.path.join(self.tmp, f"k{n}"), self.api()
                api.kill_at = n
                with self.assertRaises(Killed):
                    self.start(api, self.SEL)
                self.assertTrue(self.exists(ch.IN_PROGRESS))
                self.assertFalse(self.exists("manifest.json"))
                self.assertEqual(self.resume(api, self.SEL), 0)
                self.assertEqual((self.decisions(self.read()), self.files()), (expected, files))
                self.assertEqual(len(api.calls), total + 1)  # only the cut-off call is asked again

    def test_killed_at_every_disk_write(self):
        """Before each save reaches the disk, including the final records and log files."""
        real, count = os.fsync, [0]

        def counting(limit):
            def fsync(fd):
                count[0] += 1
                if count[0] == limit:
                    raise Killed()
                real(fd)
            return fsync

        with mock.patch.object(ch.os, "fsync", counting(None)):
            expected, files = self.decisions(self.complete(self.api(), self.SEL)), self.files()
        total = count[0]
        for n in range(3, total + 1):  # 1 and 2 are the marker and the start event
            with self.subTest(write=n):
                self.out, api, count[0] = os.path.join(self.tmp, f"w{n}"), self.api(), 0
                with mock.patch.object(ch.os, "fsync", counting(n)), self.assertRaises(Killed):
                    self.start(api, self.SEL)
                self.assertTrue(self.exists(ch.IN_PROGRESS))
                if self.exists("manifest.json"):
                    self.read()
                self.assertEqual(self.resume(api, self.SEL), 0)
                self.assertEqual(self.decisions(self.read()), expected)
                self.assertEqual([f for f in self.files() if not f.endswith(".tmp")], files)

    def killed_before_saving(self, api, part, kind="result"):
        """The answer arrived (and a log file is written), but its event never reaches the journal."""
        real = ch.Journal.add

        def add(journal, event, **fields):
            if event == kind and part in fields.get("path", ""):
                raise Killed()
            return real(journal, event, **fields)

        with mock.patch.object(ch.Journal, "add", add), self.assertRaises(Killed):
            self.start(api, self.SEL)

    def test_every_answer_lost_before_it_is_saved_is_asked_again_and_recorded(self):
        """Run lists, job lists, logs, for each call in turn, when GitHub answers the same."""
        api = self.api()
        plain = self.complete(api, self.SEL)
        expected, files = self.decisions(plain), self.files()
        self.assertEqual(plain["unanswered_requests"], [])
        with open(os.path.join(self.out, "journal.jsonl")) as fh:
            paths = [e["path"] for e in map(json.loads, fh) if e["event"] == "result"]
        self.assertEqual(len(paths), 15)
        for i, path in enumerate(paths):
            with self.subTest(path=path):
                self.out, api = os.path.join(self.tmp, f"l{i}"), self.api()
                self.killed_before_saving(api, path)
                self.assertFalse(self.exists("manifest.json"))
                self.assertEqual(self.resume(api, self.SEL), 0)
                m = self.read()
                self.assertEqual((self.decisions(m), self.files()), (expected, files))
                self.assertEqual([e["path"] for e in m["unanswered_requests"]], [path])

    def test_log_file_written_but_not_recorded_is_replaced_not_duplicated(self):
        api = self.api()
        self.killed_before_saving(api, "jobs/20/logs")
        name = os.path.join(self.out, "logs/pytest/p__r__20.log")
        self.assertTrue(os.path.exists(name))
        api.logs[20] = b"z" * 700  # the second answer is the one kept and recorded
        self.assertEqual(self.resume(api, self.SEL), 0)
        m = self.read()
        with open(name, "rb") as fh:
            self.assertEqual(fh.read(), b"z" * 700)
        record = [c for c in m["logs"] if c["job_id"] == 20]
        self.assertEqual([(c["bytes"], c["sha256"]) for c in record], [(700, hashlib.sha256(b"z" * 700).hexdigest())])
        self.assertEqual(sum("__20.log" in f for f in self.files()), 1)

    def test_not_available_answer_lost_then_different(self):
        for i, (second, outcome) in enumerate((([err(404)], "not available"), ([err(410)], "not available"),
                                               ([], "downloaded"))):
            self.out, api = os.path.join(self.tmp, f"n{i}"), self.api()
            api.fail["jobs/20/"] = [err(404)] + second
            self.killed_before_saving(api, "jobs/20/logs")
            self.assertEqual(self.resume(api, self.SEL), 0)
            m = self.read()
            self.assertEqual([o for j, o in outcomes(m) if j == 20], [outcome])
            self.assertEqual((len(m["unanswered_requests"]), m["failed_tries"][1:]), (1, []))

    def test_run_list_lost_then_changed_by_a_rerun_is_visible_in_the_record(self):
        api = self.api()
        self.killed_before_saving(api, "repos/p/r/actions/workflows")
        api.repos["p/r"] = [run(1, attempt=2), run(2)]
        self.assertEqual(self.resume(api, self.SEL), 0)
        m = self.read()
        self.assertEqual([c["run_attempt"] for c in m["candidates"] if c["run_id"] == 1], [2, 2])
        self.assertEqual(len(m["unanswered_requests"]), 1)
        self.assertIn("repos/p/r/actions/workflows", m["unanswered_requests"][0]["path"])
        with open(os.path.join(self.out, "collection-report.md")) as fh:
            self.assertIn("1 requests made again", fh.read())

    def test_failed_try_lost_before_it_is_saved_is_recorded_as_unanswered(self):
        api = self.api()
        self.killed_before_saving(api, "jobs/10/logs", kind="failed_try")
        self.assertEqual(self.resume(api, self.SEL), 0)
        self.assertEqual((len(self.read()["unanswered_requests"]), self.read()["failed_tries"]), (1, []))

    def test_half_written_last_line_is_dropped(self):
        api = self.api()
        api.kill_at = 9
        with self.assertRaises(Killed):
            self.start(api, self.SEL)
        with open(os.path.join(self.out, "journal.jsonl"), "ab") as fh:
            fh.write(b'{"event": "result", "path": "repos/o/a')
        self.assertEqual(self.resume(api, self.SEL), 0)
        with open(os.path.join(self.out, "journal.jsonl")) as fh:
            for line in fh:
                json.loads(line)

    def test_ctrl_c_keeps_outcomes_and_resumes(self):
        api, real = self.api(), FakeGitHub.__call__
        with mock.patch.object(FakeGitHub, "__call__", lambda s, a, **k: (_ for _ in ()).throw(KeyboardInterrupt)
                               if "jobs/20/" in a[3] else real(s, a, **k)):
            self.assertEqual(self.start(api, self.SEL), 3)
        m = self.read("manifest.partial.json")
        self.assertEqual((m["status"], outcomes(m)[0], outcomes(m)[-1]),
                         ("interrupted", (10, "downloaded"), (20, "not finished")))
        self.assertEqual(self.resume(api, self.SEL), 0)
        self.assertFalse(self.exists("manifest.partial.json"))
        self.assertEqual((len(self.read()["interruptions"]), len(self.read()["resumes"])), (1, 1))

    def test_listing_changed_after_the_interruption_is_not_read_again(self):
        api = self.api()
        api.kill_at = 9
        with self.assertRaises(Killed):
            self.start(api, self.SEL)
        api.repos["p/a"] = [run(99)]  # would have avoided the reserve
        self.assertEqual(self.resume(api, self.SEL), 0)
        self.assertEqual(self.read()["reserve_activations"][0]["replaced"], "p/a")

    def test_failed_tries_are_not_reset(self):
        api = FakeGitHub({"o/a": [run(1)]}, {1: [job(10)]}, fail={"/logs": [E502] * 9})
        api.kill_at = 7  # runs 1-2, jobs 3-4, tries 5-6, killed during the third
        with self.assertRaises(Killed):
            self.start(api)
        self.assertEqual(self.resume(api), 1)
        self.assertEqual([t["number"] for t in self.read("manifest.partial.json")["failed_tries"]], [1, 2, 3])
        self.assertEqual(len(api.calls), 8)

    def test_permanent_failure_is_final_even_if_killed_before_the_stop_is_recorded(self):
        api, real = FakeGitHub({"o/a": [run(1)]}, fail={"/attempts/": [err(404)]}), ch.Journal.add

        def add(journal, kind, **fields):
            if kind == "stopped":
                raise Killed()
            return real(journal, kind, **fields)

        with mock.patch.object(ch.Journal, "add", add), self.assertRaises(Killed):
            self.start(api)
        calls = len(api.calls)
        self.assertEqual((self.resume(api), len(api.calls)), (1, calls))

    def test_stopped_collection_is_never_resumed(self):
        api = FakeGitHub({"o/a": [run(1)]}, {1: [job(10)]}, fail={"/logs": [E502] * 3})
        self.stopped(api)
        calls = len(api.calls)
        with open(os.path.join(self.out, "journal.jsonl")) as fh:
            self.assertEqual(json.loads(fh.readlines()[-1])["event"], "stopped")
        os.remove(os.path.join(self.out, "manifest.partial.json"))  # the refusal must not depend on it
        with self.assertRaisesRegex(SystemExit, "stopped on a failure"):
            self.resume(api)
        self.assertEqual(len(api.calls), calls)

    def test_refusals(self):
        self.complete(self.api(), self.SEL)
        with self.assertRaisesRegex(SystemExit, "already exists"):
            self.start(self.api(), self.SEL)
        with self.assertRaisesRegex(SystemExit, "no interrupted collection"):
            self.resume(self.api(), self.SEL)
        self.out, api = os.path.join(self.tmp, "changed"), self.api()
        api.kill_at = 5
        with self.assertRaises(Killed):
            self.start(api, self.SEL)
        for key in ("collector_sha256", "selection_sha256", "rules_sha256", "candidates_tree"):
            self.who = dict(WHO, **{key: "other"})
            with self.assertRaisesRegex(SystemExit, "changed since"):
                self.resume(api, self.SEL)

    def test_second_collector_on_the_same_folder_is_refused(self):
        os.makedirs(self.out)
        first = ch.Journal(os.path.join(self.out, "journal.jsonl"))
        self.addCleanup(first.fh.close)
        with self.assertRaisesRegex(SystemExit, "another collector"):
            ch.Journal(os.path.join(self.out, "journal.jsonl"))

    def test_changed_log_file_is_noticed(self):
        api = self.api()
        api.kill_at = 15
        with self.assertRaises(Killed):
            self.start(api, self.SEL)
        with open(os.path.join(self.out, "logs/pytest/p__r__10.log"), "ab") as fh:
            fh.write(b"y")
        self.assertEqual(self.resume(api, self.SEL), 1)
        self.assertIn("checksum", self.read("manifest.partial.json")["cause"])


class TestCommandLine(unittest.TestCase):
    @staticmethod
    def tools(**answers):
        """Stands for git and gh; answers by git subcommand."""
        known = dict({"rev-parse": "abc\n", "ls-remote": "abc\trefs/heads/master\n", "--version": "gh version 9\nurl\n"}, **answers)
        return lambda args, **kw: subprocess.CompletedProcess(args, 0, known.get(args[1], ""), "")

    def refused(self, message, **answers):
        with mock.patch.object(ch.subprocess, "run", self.tools(**answers)), \
                self.assertRaisesRegex(SystemExit, message):
            ch.identity()

    def test_usage(self):
        for argv in ([], ["a", "b"], ["--resume"], ["--help"]):
            with self.assertRaisesRegex(SystemExit, "usage"):
                ch.main(argv)

    def test_uncommitted_collector_is_refused(self):
        self.refused("uncommitted", status=" M collect_holdout_2.py\n")

    def test_version_that_is_not_merged_is_refused(self):
        self.refused("not the version on origin/master", diff="evaluation/holdout-2/selection.json\n")

    def test_change_in_any_guarded_path_is_refused(self):
        """Each one alone: git is asked about all of them."""
        paths = ("collect_holdout_2.py", "selection.json", "SELECTION.md", "candidates")
        for path, (command, message) in itertools.product(
                paths, (("status", "uncommitted"), ("diff", "not the version"))):
            tools = self.tools()

            def asked(args, **kw):
                if args[1] == command and any(os.path.basename(a) == path for a in args):
                    return subprocess.CompletedProcess(args, 0, f" M {path}\n", "")
                return tools(args, **kw)

            with mock.patch.object(ch.subprocess, "run", asked), self.assertRaisesRegex(SystemExit, message):
                ch.identity()

    def test_old_local_copy_of_master_is_refused(self):
        self.refused("git fetch", **{"ls-remote": "def\trefs/heads/master\n"})
        self.refused("git fetch", **{"ls-remote": ""})

    def test_selection_with_another_checksum_is_refused_even_if_merged(self):
        with mock.patch.object(ch, "SELECTION_SHA256", "0" * 64):
            self.refused("checksum differs")

    def test_identity_records_commit_checksums_and_environment(self):
        with mock.patch.object(ch.subprocess, "run", self.tools()):
            who = ch.identity()
        self.assertEqual((who["commit"], who["candidates_tree"], who["selection_sha256"]),
                         ("abc", "abc", ch.SELECTION_SHA256))
        with open(os.path.join(HERE, "SELECTION.md"), "rb") as fh:
            self.assertEqual(who["rules_sha256"], hashlib.sha256(fh.read()).hexdigest())
        self.assertEqual(who["environment"]["gh"], "gh version 9")
        self.assertEqual(set(who["environment"]), {"python", "gh", "system", "release", "machine"})


if __name__ == "__main__":
    unittest.main()
