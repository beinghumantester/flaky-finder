"""Holdout collector: implements evaluation/holdout/SELECTION.md (flaky-finder), rule by rule.

Usage: python3 -I collect_holdout.py <out_dir> [--reserve jest|playwright]
Writes only into <out_dir>, which must not exist (or, with --reserve, must already hold
a complete main collection). Never runs flaky-finder or parses log contents: it checks
the first 4 bytes for a ZIP signature and computes a SHA-256 checksum of the original
bytes. COLLECTION-IN-PROGRESS stays in <out_dir> if a collection stops part way,
including when a ZIP signature is found.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import time

WINDOW = "2026-11-29T10:49:47Z..2026-12-06T10:49:47Z"  # created >= start and < end
WINDOW_START, WINDOW_END = "2026-11-29T10:49:47Z", "2026-12-06T10:49:47Z"
JOB_FILTER = re.compile(r"test|e2e|pytest|jest|playwright|unit|integration|spec", re.I)
PER_RUN, PER_REPO = 2, 3
MIN_BYTES, MAX_BYTES = 500, 40_000_000

SELECTED = [
    ("jest", "babel/babel", "ci.yml"),
    ("jest", "facebook/react", "compiler_typescript.yml"),
    ("jest", "prettier/prettier", "prod-test.yml"),
    ("jest", "mattermost/mattermost", "webapp-ci.yml"),
    ("jest", "twentyhq/twenty", "ci-server.yaml"),
    ("playwright", "freeCodeCamp/freeCodeCamp", "e2e-playwright.yml"),
    ("playwright", "payloadcms/payload", "main.yml"),
    ("playwright", "toeverything/AFFiNE", "build-test.yml"),
    ("playwright", "immich-app/immich", "test.yml"),
    ("playwright", "supabase/supabase", "studio-e2e-test.yml"),
]
RESERVE = {
    "jest": [("jest", "nocodb/nocodb", "jest-unit-test.yml")],
    "playwright": [("playwright", "documenso/documenso", "e2e-tests.yml")],
}

queries = []  # every API path called, in order, for collection-report.md
summaries = []  # per workflow: runs returned, runs in window, logs, 1,000-limit flag
API_SEARCH_LIMIT = 1000  # GitHub Docs, "List workflow runs for a workflow"
NOT_AVAILABLE_RE = re.compile(rb"\(HTTP (?:404|410)\)")
# Transient: a 5xx ("gh: Server Error (HTTP 502)") or a transport error, which gh prints as
# 'Get "https://api.github.com/…": <reason>' (e.g. connection refused); no HTTP status then.
# Also an HTTP/2 stream reset, seen 2026-12-08 as "stream error: stream ID 1; CANCEL; received from peer".
TRANSIENT_RE = re.compile(r'\(HTTP 5\d\d\)|^Get "https://|^stream error: stream ID \d+; ')
ZIP_SIGNATURE = b"PK\x03\x04"  # the job-logs endpoint returns plain text; a ZIP stops the collection
IN_PROGRESS = "COLLECTION-IN-PROGRESS"  # present while a collection runs; left behind if it stops part way
# Listing calls only (dated note 2026-12-10): twenty job listings failed ~1 in 5 times on
# 2026-12-08, so 3 tries 60 s apart stopped runs 5 and 6. Downloads keep 3 tries, 60 s apart.
LIST_TRIES = 8
LIST_WAIT = 10  # seconds between listing tries
# Page sizes (dated note 2026-12-10, seventh collection): a 100-job page of a 291-job run
# attempt failed with HTTP 502 every time (about 12 s, a server timeout); 50 and 20 per page
# worked. 30 is GitHub's default. Every page is read and jobs are sorted by id, so the page
# size changes the number of calls, not the jobs listed. Run listings never failed: 100.
RUN_PAGE = 100
JOB_PAGE = 30
USAGE = "usage: collect_holdout.py <out_dir> [--reserve jest|playwright]"


def api_json(path):
    """A run or job listing call. Transient failures (HTTP 5xx, connection error, timeout)
    are tried up to LIST_TRIES times, LIST_WAIT s apart, with the same path (dated notes
    2026-12-06 and 2026-12-10 in SELECTION.md). Any other error, malformed JSON or a missing
    field stops at once."""
    for attempt in range(LIST_TRIES):
        if attempt:
            time.sleep(LIST_WAIT)
        queries.append(path)
        try:
            r = subprocess.run(["gh", "api", path], capture_output=True, text=True, timeout=60)
        except subprocess.TimeoutExpired:
            error = "timed out after 60 s"
            continue
        if r.returncode == 0:
            return json.loads(r.stdout)  # malformed JSON raises here and is not retried
        error = r.stderr.strip()[:200]
        if not TRANSIENT_RE.search(error):
            raise RuntimeError(f"API call failed: {path}: {error}")
    raise RuntimeError(f"API call failed {LIST_TRIES} times: {path}: {error}")


def all_pages(path, key, per_page):
    items, page = [], 1
    while True:
        sep = "&" if "?" in path else "?"
        data = api_json(f"{path}{sep}per_page={per_page}&page={page}")
        batch = data[key]
        items.extend(batch)
        if not batch:
            return items
        page += 1


def download(repo, job_id):
    """Rule 6: up to 3 tries, 60 s apart. Returns (outcome, bytes or None)."""
    path = f"repos/{repo}/actions/jobs/{job_id}/logs"
    for attempt in range(3):
        if attempt:
            time.sleep(60)
        queries.append(path)
        r = subprocess.run(["gh", "api", path], capture_output=True, timeout=120)
        if r.returncode == 0:
            n = len(r.stdout)
            if n < MIN_BYTES:
                return "too small", None
            if n > MAX_BYTES:
                return "too large", None
            return "downloaded", r.stdout
        if NOT_AVAILABLE_RE.search(r.stderr):  # gh prints e.g. "gh: Not Found (HTTP 404)"
            return "not available", None
    return "download failed", None


def collect(framework, repo, workflow, out, manifest, candidates):
    runs = all_pages(
        f"repos/{repo}/actions/workflows/{workflow}/runs?status=failure&created={WINDOW}", "workflow_runs", RUN_PAGE
    )
    returned = len(runs)
    # Rule 1: the window end is exclusive; the search syntax range is inclusive, so trim.
    runs = [r for r in runs if WINDOW_START <= r["created_at"] < WINDOW_END and r["conclusion"] == "failure"]
    runs.sort(key=lambda r: (r["created_at"], r["id"]))  # rule 2
    got = 0
    for run in runs:
        attempt = run["run_attempt"]  # rule 3, recorded below
        jobs = all_pages(f"repos/{repo}/actions/runs/{run['id']}/attempts/{attempt}/jobs", "jobs", JOB_PAGE)
        jobs = [j for j in jobs if j["conclusion"] == "failure" and JOB_FILTER.search(j["name"])]  # rule 4
        jobs.sort(key=lambda j: j["id"])  # rule 2
        taken = 0
        for j in jobs:
            record = dict(
                repo=repo, framework_list=framework, workflow=workflow, run_id=run["id"],
                run_created_at=run["created_at"], attempt=attempt, head_sha=run["head_sha"],
                job_id=j["id"], job_name=j["name"], url=j["html_url"],
            )
            # rule 7: every matching job gets an outcome; the repository cap wins when both apply
            if got >= PER_REPO:
                candidates.append(dict(record, outcome="not selected (repository cap)"))
                continue
            if taken >= PER_RUN:
                candidates.append(dict(record, outcome="not selected (per-run cap)"))
                continue
            outcome, data = download(repo, j["id"])
            candidates.append(dict(record, outcome=outcome))
            if outcome != "downloaded":
                continue  # replaced only by the next job in the same order
            if data.startswith(ZIP_SIGNATURE):
                raise RuntimeError(f"job {j['id']} of {repo} returned a ZIP archive, not a plain-text log: "
                                   "collection stopped, nothing written for it")
            name = f"{repo.replace('/', '__')}__{j['id']}.log"
            path = os.path.join(out, "logs", framework, name)
            with open(path, "wb") as fh:
                fh.write(data)  # rule 8: written as is, never inspected
            manifest.append(dict(record, outcome=outcome, file=f"logs/{framework}/{name}",
                                 bytes=len(data), sha256=hashlib.sha256(data).hexdigest()))
            got += 1
            taken += 1
    at_limit = returned >= API_SEARCH_LIMIT
    summaries.append(dict(repo=repo, workflow=workflow, returned=returned, in_window=len(runs),
                          logs=got, at_limit=at_limit))
    print(f"{repo}: {len(runs)} failed runs in window, {got} logs"
          f"{' (API 1,000-result limit reached: list may be incomplete)' if at_limit else ''}", flush=True)


def md_cell(value):
    return str(value).replace("|", "\\|").replace("\n", " ")


def parse_args(argv):
    if len(argv) == 2:
        return argv[1], None
    if len(argv) == 4 and argv[2] == "--reserve" and argv[3] in RESERVE:
        return argv[1], argv[3]
    sys.exit(USAGE)


def main():
    out, reserve = parse_args(sys.argv)
    marker = os.path.join(out, IN_PROGRESS)
    if reserve:
        needed = ("manifest.json", "candidates.json", "processed.json")
        missing = [f for f in needed if not os.path.isfile(os.path.join(out, f))]
        if missing:
            sys.exit(f"refusing: {out} has no complete main collection (missing {', '.join(missing)})")
        if os.path.exists(marker):
            sys.exit(f"refusing: {out} holds a collection that stopped part way ({IN_PROGRESS})")
        manifest = json.load(open(os.path.join(out, "manifest.json")))
        candidates = json.load(open(os.path.join(out, "candidates.json")))
        processed = json.load(open(os.path.join(out, "processed.json")))
        done = {(p["repo"], p["workflow"]) for p in processed}
        targets = [t for t in RESERVE[reserve] if (t[1], t[2]) not in done][:1]
        if not targets:
            sys.exit(f"refusing: the {reserve} reserve list is already used up")
    else:
        if os.path.exists(out):
            sys.exit(f"refusing: {out} already exists")
        for d in ("logs/jest", "logs/playwright", "labels"):
            os.makedirs(os.path.join(out, d))
        manifest, candidates, processed, targets = [], [], [], SELECTED
    open(marker, "w").close()
    label = "reserve " + reserve if reserve else "main"
    first_new = len(candidates)
    for framework, repo, workflow in targets:
        collect(framework, repo, workflow, out, manifest, candidates)
        processed.append(dict(repo=repo, workflow=workflow, collection=label))
    json.dump(manifest, open(os.path.join(out, "manifest.json"), "w"), indent=1)
    json.dump(candidates, open(os.path.join(out, "candidates.json"), "w"), indent=1)
    json.dump(processed, open(os.path.join(out, "processed.json"), "w"), indent=1)
    with open(os.path.join(out, "checksums.sha256"), "w") as fh:
        for m in manifest:
            fh.write(f"{m['sha256']}  {m['file']}\n")
    with open(os.path.join(out, "collection-report.md"), "a") as fh:
        fh.write(f"# Collection {label}, {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}\n\n")
        fh.write(f"Window: {WINDOW} (end exclusive). Rules: evaluation/holdout/SELECTION.md.\n\n")
        fh.write("| Repo | Workflow | Runs returned | Runs in window | Logs | Candidate list |\n"
                 "|---|---|---|---|---|---|\n")
        for w in summaries:
            status = "INCOMPLETE: API 1,000-result limit reached" if w["at_limit"] else "complete"
            fh.write(f"| {w['repo']} | {w['workflow']} | {w['returned']} | {w['in_window']} | {w['logs']} | {status} |\n")
        fh.write("\n")
        fh.write("| Repo | Run | Attempt | Job | Job name | Outcome |\n|---|---|---|---|---|---|\n")
        for c in candidates[first_new:]:
            fh.write(f"| {c['repo']} | {c['run_id']} | {c['attempt']} | {c['job_id']} | "
                     f"{md_cell(c['job_name'])} | {c['outcome']} |\n")
        fh.write("\nAPI queries, in order:\n\n")
        for q in queries:
            fh.write(f"- `{q}`\n")
    os.remove(marker)  # only after every record is written
    print("done:", len(manifest), "logs,", len(candidates), "candidate jobs")


if __name__ == "__main__":
    main()
