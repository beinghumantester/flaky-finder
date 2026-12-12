"""Checks collect_holdout.py against SELECTION.md with a fake GitHub API (no network)."""
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("collect_holdout", os.path.join(HERE, "collect_holdout.py"))
ch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ch)

START, END = ch.WINDOW_START, ch.WINDOW_END
LOG = b"x" * 600
TIMEOUT, BAD_JSON, NO_FIELD = object(), object(), object()
E502 = "gh: Server Error (HTTP 502)"


def run(rid, created, attempt=1, conclusion="failure"):
    return dict(id=rid, created_at=created, run_attempt=attempt, conclusion=conclusion, head_sha="sha%d" % rid)


def job(jid, name="test", conclusion="failure"):
    return dict(id=jid, name=name, conclusion=conclusion, html_url="https://example.invalid/%d" % jid)


class FakeApi:
    """runs: list of run dicts; jobs: {(run_id, attempt): [job]}; logs: {job_id: [result, ...]}.
    A log result is bytes (success) or a str (stderr of a failed call).
    fail: [(path substring, result)] for listing calls, each used once, in order; result is a
    stderr str, TIMEOUT, BAD_JSON or NO_FIELD."""

    def __init__(self, runs, jobs, logs=None, fail=None):
        self.runs, self.jobs, self.logs, self.calls = runs, jobs, logs or {}, []
        self.fail = list(fail or [])

    def __call__(self, args, **kw):
        path = args[2]
        self.calls.append(path)
        if self.fail and self.fail[0][0] in path and "/logs" not in path:
            result = self.fail.pop(0)[1]
            if result is TIMEOUT:
                raise subprocess.TimeoutExpired(args, kw.get("timeout"))
            if result is BAD_JSON:
                return subprocess.CompletedProcess(args, 0, "<html>not json", "")
            if result is NO_FIELD:
                return subprocess.CompletedProcess(args, 0, json.dumps({"total_count": 1}), "")
            return subprocess.CompletedProcess(args, 1, "", result)
        m = re.search(r"[?&]page=(\d+)", path)
        page = int(m.group(1)) if m else 1
        m = re.search(r"[?&]per_page=(\d+)", path)
        size = int(m.group(1)) if m else 30  # GitHub's default
        if "/logs" in path:
            jid = int(path.split("/jobs/")[1].split("/")[0])
            res = self.logs.get(jid, [LOG])
            out = res.pop(0) if len(res) > 1 else res[0]
            if isinstance(out, bytes):
                return subprocess.CompletedProcess(args, 0, out, b"")
            return subprocess.CompletedProcess(args, 1, b"", out.encode())
        if "/attempts/" in path:
            rid = int(path.split("/runs/")[1].split("/")[0])
            att = int(path.split("/attempts/")[1].split("/")[0])
            items = self.jobs.get((rid, att), [])
            return subprocess.CompletedProcess(args, 0, json.dumps({"jobs": items[(page - 1) * size : page * size]}), "")
        items = self.runs[(page - 1) * size : page * size]
        return subprocess.CompletedProcess(args, 0, json.dumps({"workflow_runs": items}), "")


class Base(unittest.TestCase):
    def setUp(self):
        ch.queries.clear()
        ch.summaries.clear()
        self.sleeps = []
        self._sleep, self._run = ch.time.sleep, ch.subprocess.run
        ch.time.sleep = self.sleeps.append
        self.tmp = tempfile.mkdtemp()
        self.out = os.path.join(self.tmp, "out")
        os.makedirs(os.path.join(self.out, "logs", "jest"))

    def tearDown(self):
        ch.time.sleep, ch.subprocess.run = self._sleep, self._run

    def collect(self, api):
        ch.subprocess.run = api
        manifest, candidates = [], []
        ch.collect("jest", "o/r", "ci.yml", self.out, manifest, candidates)
        return manifest, candidates


class TestRuns(Base):
    def test_every_page_read_until_empty(self):
        runs = [run(i, "2026-12-01T00:00:00Z") for i in range(1, 106)]
        api = FakeApi(runs, {})
        self.collect(api)
        run_pages = [c for c in api.calls if "/workflows/" in c]
        self.assertEqual(len(run_pages), 3)  # 100, 5, then empty
        self.assertTrue(run_pages[0].endswith("per_page=100&page=1"))
        self.assertIn("status=failure&created=" + ch.WINDOW, run_pages[0])
        self.assertEqual(ch.summaries[0]["returned"], 105)

    def test_window_start_included_end_excluded(self):
        runs = [
            run(1, "2026-11-29T10:49:46Z"),
            run(2, START),
            run(3, "2026-12-06T10:49:46Z"),
            run(4, END),
        ]
        jobs = {(r, 1): [job(r * 10)] for r in (1, 2, 3, 4)}
        _, cands = self.collect(FakeApi(runs, jobs))
        self.assertEqual([c["run_id"] for c in cands], [2, 3])

    def test_run_whose_latest_attempt_passed_is_not_collected(self):
        runs = [run(1, "2026-12-01T00:00:00Z", conclusion="success")]
        _, cands = self.collect(FakeApi(runs, {(1, 1): [job(10)]}))
        self.assertEqual(cands, [])

    def test_runs_sorted_by_created_then_id_jobs_by_id(self):
        runs = [run(9, "2026-12-02T00:00:00Z"), run(7, "2026-12-01T00:00:00Z"), run(5, "2026-12-02T00:00:00Z")]
        jobs = {(9, 1): [job(91)], (7, 1): [job(72), job(71)], (5, 1): [job(51)]}
        api = FakeApi(runs, jobs)
        _, cands = self.collect(api)
        self.assertEqual([c["job_id"] for c in cands], [71, 72, 51, 91])

    def test_jobs_of_the_recorded_attempt_only(self):
        runs = [run(1, "2026-12-01T00:00:00Z", attempt=3)]
        api = FakeApi(runs, {(1, 1): [job(10)], (1, 3): [job(30)]})
        manifest, cands = self.collect(api)
        self.assertTrue(any("/runs/1/attempts/3/jobs" in c for c in api.calls))
        self.assertFalse(any("/attempts/1/" in c for c in api.calls))
        self.assertEqual([(c["job_id"], c["attempt"]) for c in cands], [(30, 3)])

    def test_job_filter_and_failure_conclusion(self):
        runs = [run(1, "2026-12-01T00:00:00Z")]
        jobs = {(1, 1): [job(1, "Lint"), job(2, "Build"), job(3, "Unit tests", "success"), job(4, "E2E shard 1")]}
        _, cands = self.collect(FakeApi(runs, jobs))
        self.assertEqual([c["job_id"] for c in cands], [4])

    def test_limit_of_1000_results_is_reported(self):
        runs = [run(i, "2026-12-01T00:00:00Z") for i in range(1, 1001)]
        self.collect(FakeApi(runs, {}))
        self.assertTrue(ch.summaries[0]["at_limit"])

    def test_999_results_is_not_at_limit(self):
        runs = [run(i, "2026-12-01T00:00:00Z") for i in range(1, 1000)]
        self.collect(FakeApi(runs, {}))
        self.assertFalse(ch.summaries[0]["at_limit"])


class TestListingRetry(Base):
    RUNS = [run(1, "2026-12-01T00:00:00Z")]
    JOBS = {(1, 1): [job(11)]}

    def test_run_listing_502_once_then_succeeds_with_same_path(self):
        api = FakeApi(self.RUNS, self.JOBS, fail=[("/workflows/", E502)])
        manifest, _ = self.collect(api)
        self.assertEqual(self.sleeps, [10])
        self.assertEqual(api.calls[0], api.calls[1])  # same path and page on the retry
        self.assertEqual(len(manifest), 1)

    def test_job_listing_502_once_then_succeeds(self):
        api = FakeApi(self.RUNS, self.JOBS, fail=[("/attempts/", E502)])
        manifest, _ = self.collect(api)
        job_calls = [c for c in api.calls if "/attempts/" in c]
        self.assertEqual(job_calls[0], job_calls[1])
        self.assertEqual(self.sleeps, [10])
        self.assertEqual(len(manifest), 1)

    def test_second_page_retried_without_restarting_pagination(self):
        runs = [run(i, "2026-12-01T00:00:00Z") for i in range(1, 106)]
        api = FakeApi(runs, {}, fail=[("&page=2", E502)])
        self.collect(api)
        pages = [c.rsplit("page=", 1)[1] for c in api.calls if "/workflows/" in c]
        self.assertEqual(pages, ["1", "2", "2", "3"])
        self.assertEqual(ch.summaries[0]["returned"], 105)

    def test_timeout_and_transport_error_are_retried(self):
        transport = 'Get "https://api.github.com/x": dial tcp 1.2.3.4:443: connect: connection refused'
        api = FakeApi(self.RUNS, self.JOBS, fail=[("/workflows/", TIMEOUT), ("/workflows/", transport)])
        manifest, _ = self.collect(api)
        self.assertEqual(self.sleeps, [10, 10])
        self.assertEqual(len(manifest), 1)

    def test_stream_reset_is_retried_with_same_path(self):
        reset = "stream error: stream ID 1; CANCEL; received from peer"  # seen 2026-12-08
        api = FakeApi(self.RUNS, self.JOBS, fail=[("/attempts/", reset)])
        manifest, _ = self.collect(api)
        job_calls = [c for c in api.calls if "/attempts/" in c]
        self.assertEqual(job_calls[0], job_calls[1])
        self.assertEqual(self.sleeps, [10])
        self.assertEqual(len(manifest), 1)

    def test_other_stream_error_text_is_not_retried(self):
        for err in ("stream error: unknown", "gh: stream error: stream ID 1; CANCEL"):
            self.sleeps.clear()
            with self.assertRaises(RuntimeError):
                self.collect(FakeApi(self.RUNS, self.JOBS, fail=[("/attempts/", err)]))
            self.assertEqual(self.sleeps, [], err)

    def test_eight_failures_stop_the_collection(self):
        api = FakeApi(self.RUNS, self.JOBS, fail=[("/attempts/", E502)] * 8)
        with self.assertRaises(RuntimeError) as e:
            self.collect(api)
        self.assertIn("failed 8 times", str(e.exception))
        self.assertEqual(self.sleeps, [10] * 7)
        self.assertEqual(len([c for c in api.calls if "/attempts/" in c]), 8)

    def test_seven_failures_then_success_continues(self):
        api = FakeApi(self.RUNS, self.JOBS, fail=[("/attempts/", E502)] * 7)
        manifest, _ = self.collect(api)
        self.assertEqual(self.sleeps, [10] * 7)
        self.assertEqual(len(manifest), 1)

    def test_permanent_errors_are_not_retried(self):
        for err in ("gh: Bad credentials (HTTP 401)", "gh: Not Found (HTTP 404)", "gh: Validation Failed (HTTP 422)"):
            self.sleeps.clear()
            with self.assertRaises(RuntimeError):
                self.collect(FakeApi(self.RUNS, self.JOBS, fail=[("/workflows/", err)]))
            self.assertEqual(self.sleeps, [], err)

    def test_malformed_json_is_not_retried(self):
        with self.assertRaises(json.JSONDecodeError):
            self.collect(FakeApi(self.RUNS, self.JOBS, fail=[("/workflows/", BAD_JSON)]))
        self.assertEqual(self.sleeps, [])

    def test_missing_field_is_not_retried(self):
        with self.assertRaises(KeyError):
            self.collect(FakeApi(self.RUNS, self.JOBS, fail=[("/attempts/", NO_FIELD)]))
        self.assertEqual(self.sleeps, [])


class TestCaps(Base):
    def test_per_run_cap_recorded(self):
        runs = [run(1, "2026-12-01T00:00:00Z")]
        jobs = {(1, 1): [job(11), job(12), job(13), job(14)]}
        manifest, cands = self.collect(FakeApi(runs, jobs))
        self.assertEqual(
            [c["outcome"] for c in cands],
            ["downloaded", "downloaded", "not selected (per-run cap)", "not selected (per-run cap)"],
        )
        self.assertEqual(len(manifest), 2)

    def test_repository_cap_recorded_for_later_runs_and_wins_over_per_run_cap(self):
        runs = [run(1, "2026-12-01T00:00:00Z"), run(2, "2026-12-02T00:00:00Z"), run(3, "2026-12-03T00:00:00Z")]
        jobs = {(1, 1): [job(11), job(12)], (2, 1): [job(21), job(22), job(23)], (3, 1): [job(31)]}
        manifest, cands = self.collect(FakeApi(runs, jobs))
        self.assertEqual(
            [(c["job_id"], c["outcome"]) for c in cands],
            [
                (11, "downloaded"),
                (12, "downloaded"),
                (21, "downloaded"),
                (22, "not selected (repository cap)"),
                (23, "not selected (repository cap)"),
                (31, "not selected (repository cap)"),
            ],
        )
        self.assertEqual(len(manifest), 3)

    def test_job_hitting_both_caps_is_recorded_as_repository_cap(self):
        runs = [run(1, "2026-12-01T00:00:00Z"), run(2, "2026-12-02T00:00:00Z")]
        jobs = {(1, 1): [job(11)], (2, 1): [job(21), job(22), job(23)]}
        _, cands = self.collect(FakeApi(runs, jobs))
        # after 22, the repository has 3 logs and run 2 has 2: both caps apply to 23
        self.assertEqual(cands[-1]["job_id"], 23)
        self.assertEqual(cands[-1]["outcome"], "not selected (repository cap)")

    def test_jobs_paginated_sorted_across_pages_then_capped(self):
        runs = [run(1, "2026-12-01T00:00:00Z")]
        ids = list(range(1105, 1000, -1))  # 105 jobs, newest first, so page 4 holds the smallest ids
        api = FakeApi(runs, {(1, 1): [job(i) for i in ids]})
        manifest, cands = self.collect(api)
        job_pages = [c for c in api.calls if "/attempts/" in c]
        self.assertEqual(len(job_pages), 5)  # 30, 30, 30, 15, then empty
        self.assertTrue(all("per_page=30&" in c for c in job_pages))
        self.assertEqual(len(cands), 105)  # every matching job is accounted for
        self.assertEqual([c["job_id"] for c in cands], sorted(ids))
        self.assertEqual([m["job_id"] for m in manifest], [1001, 1002])  # both from page 4, after sorting
        self.assertEqual({c["outcome"] for c in cands[2:]}, {"not selected (per-run cap)"})

    def test_run_attempt_with_291_jobs_listed_fully(self):  # the size that failed at 100 per page
        runs = [run(1, "2026-12-01T00:00:00Z")]
        api = FakeApi(runs, {(1, 1): [job(i) for i in range(5291, 5000, -1)]})
        manifest, cands = self.collect(api)
        job_pages = [c for c in api.calls if "/attempts/" in c]
        self.assertEqual(len(job_pages), 11)  # 9 full pages, 21, then empty
        self.assertEqual(len(cands), 291)
        self.assertEqual([m["job_id"] for m in manifest], [5001, 5002])


class TestDownload(Base):
    def test_failed_download_retried_twice_with_fresh_request_then_replaced_by_next_job(self):
        runs = [run(1, "2026-12-01T00:00:00Z")]
        jobs = {(1, 1): [job(11), job(12), job(13)]}
        api = FakeApi(runs, jobs, {11: ["HTTP 502", "HTTP 502", "HTTP 502"]})
        manifest, cands = self.collect(api)
        self.assertEqual(sum(1 for c in api.calls if c.endswith("/jobs/11/logs")), 3)
        self.assertEqual(self.sleeps, [60, 60])
        self.assertEqual([c["outcome"] for c in cands], ["download failed", "downloaded", "downloaded"])

    def test_retry_that_succeeds(self):
        runs = [run(1, "2026-12-01T00:00:00Z")]
        api = FakeApi(runs, {(1, 1): [job(11)]}, {11: ["HTTP 502", LOG]})
        _, cands = self.collect(api)
        self.assertEqual(cands[0]["outcome"], "downloaded")
        self.assertEqual(self.sleeps, [60])

    def test_size_limits_and_not_available(self):
        runs = [run(1, "2026-12-01T00:00:00Z"), run(2, "2026-12-02T00:00:00Z"), run(3, "2026-12-03T00:00:00Z")]
        jobs = {(1, 1): [job(11), job(12)], (2, 1): [job(21), job(22)], (3, 1): [job(31)]}
        logs = {
            11: [b"x" * 499],
            12: [b"x" * 500],
            21: [b"x" * 40_000_001],
            22: ["gh: Not Found (HTTP 404)"],
            31: [b"x" * 40_000_000],
        }
        _, cands = self.collect(FakeApi(runs, jobs, logs))
        self.assertEqual(
            [(c["job_id"], c["outcome"]) for c in cands],
            [(11, "too small"), (12, "downloaded"), (21, "too large"), (22, "not available"), (31, "downloaded")],
        )
        self.assertEqual(self.sleeps, [])  # 404 is not retried

    def test_gone_is_not_available_but_other_text_with_404_is_retried(self):
        runs = [run(1, "2026-12-01T00:00:00Z")]
        jobs = {(1, 1): [job(11), job(12)]}
        logs = {11: ["gh: Gone (HTTP 410)"], 12: ["error: job 4041 failed (HTTP 502)", LOG]}
        _, cands = self.collect(FakeApi(runs, jobs, logs))
        self.assertEqual([c["outcome"] for c in cands], ["not available", "downloaded"])
        self.assertEqual(self.sleeps, [60])

    def test_plain_text_with_bom_is_kept(self):
        runs = [run(1, "2026-12-01T00:00:00Z")]
        manifest, _ = self.collect(FakeApi(runs, {(1, 1): [job(11)]}, {11: [b"\xef\xbb\xbf2" + b"t" * 600]}))
        self.assertEqual(len(manifest), 1)

    def test_manifest_matches_written_file(self):
        runs = [run(1, "2026-12-01T00:00:00Z")]
        manifest, _ = self.collect(FakeApi(runs, {(1, 1): [job(11)]}, {11: [b"y" * 700]}))
        m = manifest[0]
        data = open(os.path.join(self.out, m["file"]), "rb").read()
        self.assertEqual((m["bytes"], m["sha256"]), (700, hashlib.sha256(data).hexdigest()))
        self.assertEqual((m["run_id"], m["attempt"], m["head_sha"], m["job_id"]), (1, 1, "sha1", 11))


class TestMain(Base):
    def main(self, argv, api, selected=None, reserve=None):
        saved = ch.SELECTED, ch.RESERVE
        ch.SELECTED = selected or [("jest", "o/r", "ci.yml")]
        ch.RESERVE = reserve or {"jest": [("jest", "o/res", "r.yml")], "playwright": []}
        ch.subprocess.run = api
        ch.queries.clear()
        ch.summaries.clear()
        sys.argv = ["x"] + argv
        try:
            ch.main()
        finally:
            ch.SELECTED, ch.RESERVE = saved

    def test_bad_arguments_give_usage(self):
        for argv in ([], [self.out, "--reserve"], [self.out, "--reserve", "pytest"], [self.out, "extra"]):
            with self.assertRaises(SystemExit) as e:
                self.main(argv, FakeApi([], {}))
            self.assertIn("usage", str(e.exception))

    def test_reserve_needs_a_complete_main_collection(self):
        with self.assertRaises(SystemExit) as e:
            self.main([os.path.join(self.tmp, "none"), "--reserve", "jest"], FakeApi([], {}))
        self.assertIn("no complete main collection", str(e.exception))

    def test_reserve_with_zero_candidates_is_recorded_and_not_repeated(self):
        out = os.path.join(self.tmp, "fresh")
        self.main([out], FakeApi([run(1, "2026-12-01T00:00:00Z")], {(1, 1): [job(11)]}))
        self.main([out, "--reserve", "jest"], FakeApi([], {}))  # reserve repo: no failed runs
        processed = json.load(open(os.path.join(out, "processed.json")))
        self.assertEqual(
            [(p["repo"], p["collection"]) for p in processed], [("o/r", "main"), ("o/res", "reserve jest")]
        )
        with self.assertRaises(SystemExit) as e:
            self.main([out, "--reserve", "jest"], FakeApi([], {}))
        self.assertIn("already used up", str(e.exception))
        self.assertEqual(len(json.load(open(os.path.join(out, "manifest.json")))), 1)

    def test_partial_collection_leaves_marker_and_blocks_reserve(self):
        out = os.path.join(self.tmp, "fresh")

        def failing(args, **kw):
            raise RuntimeError("network down")

        with self.assertRaises(RuntimeError):
            self.main([out], failing)
        self.assertTrue(os.path.exists(os.path.join(out, ch.IN_PROGRESS)))
        self.assertFalse(os.path.exists(os.path.join(out, "manifest.json")))
        with self.assertRaises(SystemExit):
            self.main([out, "--reserve", "jest"], FakeApi([], {}))

    def test_zip_signature_stops_collection_and_leaves_marker(self):
        out = os.path.join(self.tmp, "fresh")
        api = FakeApi([run(1, "2026-12-01T00:00:00Z")], {(1, 1): [job(11)]}, {11: [b"PK\x03\x04" + b"z" * 600]})
        with self.assertRaises(RuntimeError) as e:
            self.main([out], api)
        self.assertIn("ZIP archive", str(e.exception))
        self.assertTrue(os.path.exists(os.path.join(out, ch.IN_PROGRESS)))
        self.assertEqual(os.listdir(os.path.join(out, "logs", "jest")), [])  # the archive is not saved
        self.assertFalse(os.path.exists(os.path.join(out, "manifest.json")))

    def test_listing_failing_eight_times_leaves_marker(self):
        out = os.path.join(self.tmp, "fresh")
        api = FakeApi([run(1, "2026-12-01T00:00:00Z")], {(1, 1): [job(11)]}, fail=[("/attempts/", E502)] * 8)
        with self.assertRaises(RuntimeError):
            self.main([out], api)
        self.assertTrue(os.path.exists(os.path.join(out, ch.IN_PROGRESS)))
        self.assertFalse(os.path.exists(os.path.join(out, "manifest.json")))

    def test_complete_collection_removes_marker_and_escapes_job_names(self):
        out = os.path.join(self.tmp, "fresh")
        self.main([out], FakeApi([run(1, "2026-12-01T00:00:00Z")], {(1, 1): [job(11, "test | shard 1")]}))
        self.assertFalse(os.path.exists(os.path.join(out, ch.IN_PROGRESS)))
        report = open(os.path.join(out, "collection-report.md")).read()
        self.assertIn("| test \\| shard 1 |", report)

    def test_refuses_existing_folder(self):
        sys.argv = ["x", self.out]
        with self.assertRaises(SystemExit):
            ch.main()

    def test_report_marks_incomplete_workflow(self):
        out = os.path.join(self.tmp, "fresh")
        self.main([out], FakeApi([run(i, "2026-12-01T00:00:00Z") for i in range(1, 1001)], {}))
        report = open(os.path.join(out, "collection-report.md")).read()
        self.assertIn("INCOMPLETE: API 1,000-result limit reached", report)
        self.assertTrue(os.path.isdir(os.path.join(out, "labels")))


if __name__ == "__main__":
    unittest.main()
