"""Holdout 2 collector: implements evaluation/holdout-2/SELECTION.md, rule by rule.

Usage: python3 -I collect_holdout_2.py <out_dir>            start (out_dir must not exist)
       python3 -I collect_holdout_2.py --resume <out_dir>   continue an interrupted collection

Never runs flaky-finder and never parses a log: it looks only at the size, the first 4
bytes (ZIP signature) and the SHA-256 checksum.

How resume works: every API result is appended to journal.jsonl before any decision uses
it. A resume runs the same code from the start and takes each saved result from the
journal, so it asks GitHub only for what is missing.

What is guaranteed: an answer is reused only once its result is in the journal. If the
process ends after an answer arrived and before that, the answer is lost, the request is
made again on resume, and GitHub may answer differently (for example after a rerun). The
journal and the manifest record every such request as "unanswered_request".

  interrupted (Ctrl-C, reboot, rate limit with unclear timing)  -> can be resumed
  stopped (failed call or download, ZIP, unexpected answer)     -> never resumed, not used
"""
import collections
import fcntl
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SELECTION_FILE = os.path.join(HERE, "selection.json")
RULES_FILE = os.path.join(HERE, "SELECTION.md")  # the frozen specification
EVIDENCE_DIR = os.path.join(HERE, "candidates")  # snapshot, ordered lists, walk records, scanner
# The reviewed selection.json. Any other content is refused, committed or not.
SELECTION_SHA256 = "2098851227449fa9d05dab8eff595cd30ed8b5b891a36bf7cbd994cdbfe9db56"
REVIEWED = "origin/master"  # the collector and its rules are used only as merged there

# ---- Fixed rules (SELECTION.md, "Collection rules") ----
FRAMEWORKS = ("pytest", "jest", "playwright")
JOB_FILTER = re.compile(r"test|e2e|pytest|jest|playwright|unit|integration|spec", re.I)
PER_RUN, PER_REPO = 1, 2
MIN_BYTES, MAX_BYTES = 500, 40_000_000
RUN_PAGE, JOB_PAGE = 100, 30
LIST_TRIES, LIST_WAIT = 8, 10  # rule 7
DOWNLOAD_TRIES, DOWNLOAD_WAIT = 3, 60  # rule 6
LIST_TIMEOUT = 60  # seconds per listing call
# Seconds per download try: a 40,000,000-byte log at about 45 KB/s. 120 s stopped the first
# collection on a 32 MB log (SELECTION.md, dated note of 2026-12-18).
DOWNLOAD_TIMEOUT = 900
API_SEARCH_LIMIT = 1000  # rule 1
ZIP_SIGNATURE = b"PK\x03\x04"

# ---- Operational limits for rate-limit pauses (dated note 2026-12-17) ----
RESET_MARGIN = 5  # seconds added after the time GitHub gives
MAX_PAUSE = 3700  # the primary limit resets hourly; a longer wait is treated as unclear
MAX_PAUSES_PER_CALL = 5

# gh's messages when no HTTP answer arrived: connection failure and HTTP/2 stream reset.
TRANSPORT_RE = re.compile(r'^Get "https://|^stream error: stream ID \d+; ')
RATE_LIMIT_HEADERS = ("retry-after", "x-ratelimit-limit", "x-ratelimit-remaining",
                      "x-ratelimit-reset", "x-ratelimit-resource")
IN_PROGRESS = "COLLECTION-IN-PROGRESS"
CHECKSUMS = ("collector_sha256", "selection_sha256", "rules_sha256")
IDENTITY = (*CHECKSUMS, "candidates_tree")  # must be the same on resume
USAGE = "usage: collect_holdout_2.py <out_dir> | --resume <out_dir>"

Response = collections.namedtuple("Response", "status headers body error")


class Stopped(Exception):
    """A failure. The folder is not used and cannot be resumed."""


class DownloadFailed(Stopped):
    """Rule 6: the third try failed too."""


class Halted(Exception):
    """A rate limit whose end is unclear. Nothing failed; a person may resume later."""


def utc(seconds=None):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() if seconds is None else seconds))


# ---- Persistence ----
def write_atomic(path, data):
    """The file is either the old one or the complete new one, never a partial one."""
    tmp = path + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


class Journal:
    """Append-only record, one JSON event per line, saved to disk event by event."""

    def __init__(self, path):
        self.events, self.results, self.marks = [], {}, {}
        self.failures = collections.defaultdict(list)
        self.pauses = collections.defaultdict(list)
        self.unanswered = None  # path of the last request while no outcome of it is recorded
        self.fh = open(path, "a+b")
        try:
            fcntl.flock(self.fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit("refusing: another collector is using this folder")
        self.fh.seek(0)
        raw = self.fh.read()
        complete = raw[: raw.rfind(b"\n") + 1]
        if len(complete) != len(raw):  # last line cut off while it was being written
            self.fh.truncate(len(complete))
        for line in complete.splitlines():
            self._index(json.loads(line))  # a damaged earlier line raises here

    def _index(self, event):
        self.events.append(event)
        kind = event["event"]
        if kind == "request":
            self.unanswered = event["path"]
        elif kind in ("result", "failed_try", "pause", "rate_limit_unclear", "stopped", "unanswered_request"):
            self.unanswered = None
        if kind == "result":
            self.results[event["path"]] = event["value"]
        elif kind == "failed_try":
            self.failures[event["path"]].append(event)
        elif kind == "pause":
            self.pauses[event["path"]].append(event)
        elif "key" in event:
            self.marks[event["key"]] = event

    def add(self, kind, **fields):
        event = dict(event=kind, at=utc(), **fields)
        self.fh.write(json.dumps(event).encode() + b"\n")
        self.fh.flush()
        os.fsync(self.fh.fileno())
        self._index(event)
        return event

    def once(self, key, kind, **fields):
        """An event that a replay must not write a second time."""
        return self.marks.get(key) or self.add(kind, key=key, **fields)

    def of(self, kind):
        return [e for e in self.events if e["event"] == kind]


# ---- GitHub calls ----
def gh(path, timeout):
    """One `gh api -i` call: final status line, headers, raw body."""
    try:
        r = subprocess.run(["gh", "api", "-i", path], capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return Response(None, {}, b"", f"timed out after {timeout} s")
    status, headers, body = None, {}, b""
    head, separator, rest = r.stdout.partition(b"\r\n\r\n")
    first = re.match(rb"HTTP/[\d.]+ (\d{3})", head)
    if first and separator:
        status, body = int(first[1]), rest
        for line in head.decode("latin-1").splitlines()[1:]:
            name, _, value = line.partition(":")
            headers[name.strip().lower()] = value.strip()
    if r.returncode == 0 and status == 200:
        return Response(status, headers, body, None)
    error = r.stderr.decode("utf-8", "replace").strip() or f"unexpected answer, HTTP status {status}"
    return Response(status, headers, body, error)


def safe_text(error):
    return re.sub(r"\?[^\s\"]*", "?…", error)[:300]  # a signed download URL keeps its key in the query


def is_rate_limit(resp):
    if resp.status not in (403, 429):
        return False
    return (resp.status == 429 or "retry-after" in resp.headers
            or resp.headers.get("x-ratelimit-remaining") == "0"
            or "rate limit" in (resp.error + resp.body[:2000].decode("utf-8", "replace")).lower())


def pause_seconds(headers):
    """GitHub Docs, "Rate limits for the REST API": retry-after first, then the reset time
    when nothing remains. None when neither says how long to wait."""
    if headers.get("retry-after", "").isdigit():
        wait = int(headers["retry-after"])
    elif headers.get("x-ratelimit-remaining") == "0" and headers.get("x-ratelimit-reset", "").isdigit():
        wait = max(0, int(headers["x-ratelimit-reset"]) - int(time.time()))
    else:
        return None
    return wait + RESET_MARGIN if wait <= MAX_PAUSE else None


def wait_for_pause(journal, pause):
    """Also used on resume: waits only for what is left of the recorded pause."""
    left = pause["resume_at"] - time.time()
    if left > 0:
        print(f"rate limit: waiting until {utc(pause['resume_at'])}", flush=True)
        time.sleep(left)
    journal.once(f"pause-end {pause['path']} {pause['number']}", "pause_end", path=pause["path"])


def request(journal, path, timeout):
    """One answer that is not a rate limit. A rate-limited call is not a try."""
    if journal.pauses[path]:
        wait_for_pause(journal, journal.pauses[path][-1])
    while True:
        journal.add("request", path=path)
        resp = gh(path, timeout)
        if resp.error is None or not is_rate_limit(resp):
            return resp
        record = dict(path=path, status=resp.status, message=safe_text(resp.error),
                      headers={h: resp.headers[h] for h in RATE_LIMIT_HEADERS if h in resp.headers})
        wait, number = pause_seconds(resp.headers), len(journal.pauses[path]) + 1
        if wait is None or number > MAX_PAUSES_PER_CALL:
            journal.add("rate_limit_unclear", **record)
            raise Halted(f"rate limit on {path}, and it is not clear when to try again")
        wait_for_pause(journal, journal.add("pause", number=number, resume_at=int(time.time()) + wait, **record))


def failed_try(journal, path, resp, final):
    journal.add("failed_try", path=path, number=len(journal.failures[path]) + 1,
                status=resp.status, error=safe_text(resp.error), final=final)


def list_page(journal, path, key, trim):
    """Rule 7. Returns the trimmed items of one page, from the journal if already read."""
    while path not in journal.results:
        tries = len(journal.failures[path])
        if tries and journal.failures[path][-1]["final"]:
            raise Stopped(f"listing failed {tries} times: {path}: {journal.failures[path][-1]['error']}")
        if tries:
            time.sleep(LIST_WAIT)
        resp = request(journal, path, LIST_TIMEOUT)
        if resp.error is None:
            try:
                value = [trim(item) for item in json.loads(resp.body)[key]]
            except (ValueError, KeyError, TypeError) as e:
                raise Stopped(f"unexpected answer: {path}: {type(e).__name__}: {e}")
            journal.add("result", path=path, value=value)
            continue
        transient = (resp.status is not None and resp.status >= 500) or (
            resp.error.startswith("timed out") or TRANSPORT_RE.search(resp.error))
        failed_try(journal, path, resp, final=not transient or tries + 1 >= LIST_TRIES)
    return journal.results[path]


def list_all(journal, path, key, per_page, trim):
    """Every page until an empty one. Returns (items without repeated ids, number returned)."""
    items, returned, page = {}, 0, 1
    while True:
        sep = "&" if "?" in path else "?"
        batch = list_page(journal, f"{path}{sep}per_page={per_page}&page={page}", key, trim)
        if not batch:
            return list(items.values()), returned
        returned += len(batch)
        for item in batch:
            items.setdefault(item["id"], item)
        page += 1


# ---- Discovery: failed runs and matching jobs (rules 1 to 4) ----
def trim_run(r):
    return dict(id=r["id"], created_at=r["created_at"], conclusion=r["conclusion"], run_attempt=r["run_attempt"],
                head_sha=r["head_sha"], workflow_id=r.get("workflow_id"))


def trim_job(j):
    return dict(id=j["id"], name=j["name"], conclusion=j["conclusion"], html_url=j["html_url"],
                workflow_name=j.get("workflow_name"), labels=j.get("labels"), runner_name=j.get("runner_name"))


def failed_runs(journal, selection, target):
    start, end = selection["window_start"], selection["window_end"]
    runs, returned = list_all(
        journal, f"repos/{target['repository']}/actions/workflows/{target['workflow']}/runs"
                 f"?status=failure&created={start}..{end}", "workflow_runs", RUN_PAGE, trim_run)
    # The search range includes its end; the window does not.
    runs = [r for r in runs if start <= r["created_at"] < end and r["conclusion"] == "failure"]
    return sorted(runs, key=lambda r: (r["created_at"], r["id"])), returned


def matching_jobs(journal, repository, run):
    jobs, _ = list_all(journal, f"repos/{repository}/actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs",
                       "jobs", JOB_PAGE, trim_job)
    jobs = [j for j in jobs if j["conclusion"] == "failure" and JOB_FILTER.search(j["name"])]
    return sorted(jobs, key=lambda j: j["id"])


# ---- Collection: downloads and caps (rules 4 to 9) ----
def download(journal, out, framework, repository, job_id):
    """Rule 6. Returns the outcome record. Raises DownloadFailed after the third failed try."""
    path = f"repos/{repository}/actions/jobs/{job_id}/logs"
    while path not in journal.results:
        tries = len(journal.failures[path])
        if tries and journal.failures[path][-1]["final"]:
            raise DownloadFailed(f"download failed {tries} times: {path}: {journal.failures[path][-1]['error']}")
        if tries:
            time.sleep(DOWNLOAD_WAIT)
        resp = request(journal, path, DOWNLOAD_TIMEOUT)
        if resp.error is None:
            if resp.body.startswith(ZIP_SIGNATURE):
                raise Stopped(f"ZIP archive instead of a plain-text log: {path}")
            size = len(resp.body)
            if size < MIN_BYTES:
                value = dict(outcome="too small", bytes=size)
            elif size > MAX_BYTES:
                value = dict(outcome="too large", bytes=size)
            else:
                name = f"logs/{framework}/{repository.replace('/', '__')}__{job_id}.log"
                write_atomic(os.path.join(out, name), resp.body)  # first the file, then its record
                value = dict(outcome="downloaded", bytes=size, file=name,
                             sha256=hashlib.sha256(resp.body).hexdigest())
            journal.add("result", path=path, value=value)
        elif resp.status in (404, 410):
            journal.add("result", path=path, value=dict(outcome="not available", http_status=resp.status))
        else:
            failed_try(journal, path, resp, final=tries + 1 >= DOWNLOAD_TRIES)
    value = journal.results[path]
    if value["outcome"] == "downloaded":
        with open(os.path.join(out, value["file"]), "rb") as fh:
            if hashlib.sha256(fh.read()).hexdigest() != value["sha256"]:
                raise Stopped(f"{value['file']} does not match its recorded checksum")
    return value


def collect_repository(journal, selection, out, target, candidates):
    """One repository. Appends every matching job with its outcome; returns its summary."""
    repository, kept, mine = target["repository"], 0, []
    runs, returned = failed_runs(journal, selection, target)
    for run in runs:
        taken = 0
        for job in matching_jobs(journal, repository, run):
            record = dict(
                repository=repository, framework_list=target["framework"], workflow_file=target["workflow"],
                workflow_id=run["workflow_id"], workflow_name=job["workflow_name"], run_id=run["id"],
                run_attempt=run["run_attempt"], run_created_at=run["created_at"], head_sha=run["head_sha"],
                job_id=job["id"], job_name=job["name"], url=job["html_url"], runner_labels=job["labels"],
                runner_name=job["runner_name"],
                runner_os="unknown",  # the jobs API has no such field; never inferred from labels
            )
            candidates.append(record)
            mine.append(record)
            if kept >= PER_REPO:
                record["outcome"] = "not selected (repository cap)"
            elif taken >= PER_RUN:
                record["outcome"] = "not selected (per-run cap)"
            else:
                record["outcome"] = "not finished"  # stays only if the collection ends inside download()
                try:
                    record.update(download(journal, out, target["framework"], repository, job["id"]))
                except DownloadFailed:
                    record["outcome"] = "download failed"
                    raise
                if record["outcome"] == "downloaded":
                    kept, taken = kept + 1, taken + 1
    print(f"{repository}: {len(runs)} failed runs in window, {kept} logs", flush=True)
    return dict(target, runs_returned=returned, runs_in_window=len(runs), candidate_jobs=len(mine), logs_kept=kept,
                run_list_complete=returned < API_SEARCH_LIMIT, zero_log_reason=zero_log_reason(runs, mine, kept))


# ---- Selection: which repository is next ("Reserves and shortfall") ----
def zero_log_reason(runs, candidates, kept):
    """One of the four reasons that allow a reserve, or None when a log was kept."""
    if kept:
        return None
    if not runs:
        return "no failed run of the workflow in the window"
    if not candidates:
        return "no failed job matching the job filter"
    outcomes = {c["outcome"] for c in candidates}
    if outcomes == {"not available"}:
        return "every matching job's log is not available (HTTP 404 or 410)"
    if outcomes <= {"not available", "too small", "too large"}:
        return "every downloaded log is outside the size limits"
    raise Stopped(f"0 logs without an allowed reason: {sorted(outcomes)}")


def collect_all(journal, selection, out, candidates, repositories):
    def targets(framework, role):
        rows = [r for r in selection["repositories"] if (r["framework"], r["role"]) == (framework, role)]
        return sorted(rows, key=lambda r: r["order"])

    for framework in FRAMEWORKS:
        reserves = iter(targets(framework, "reserve"))
        for target in targets(framework, "selected"):
            while target:
                summary = collect_repository(journal, selection, out, target, candidates)
                repositories.append(summary)
                if summary["logs_kept"]:
                    break
                replacement = next(reserves, None)
                event = dict(framework=framework, replaced=target["repository"], reason=summary["zero_log_reason"])
                if replacement:
                    journal.once(f"reserve {target['repository']}", "reserve_activated", **event,
                                 reserve=replacement["repository"], reserve_order=replacement["order"])
                else:
                    journal.once(f"shortfall {target['repository']}", "shortfall", **event)
                target = replacement


# ---- Reporting ----
def build_manifest(journal, selection, candidates, repositories, status, cause=None):
    start = journal.of("start")[0]
    return dict(
        status=status, cause=cause, rules=selection["rules"],
        window=dict(start=selection["window_start"], end_excluded=selection["window_end"]),
        collector={k: start[k] for k in ("commit", *IDENTITY, "environment")},
        started_at=start["at"], finished_at=journal.events[-1]["at"],
        api_requests=len(journal.of("request")),
        repositories=repositories,
        reserve_activations=journal.of("reserve_activated"), shortfalls=journal.of("shortfall"),
        logs=[c for c in candidates if c["outcome"] == "downloaded"],
        candidates=candidates,
        failed_tries=journal.of("failed_try"), pauses=journal.of("pause"), pause_ends=journal.of("pause_end"),
        unanswered_requests=journal.of("unanswered_request"),
        interruptions=journal.of("interrupted") + journal.of("rate_limit_unclear"), resumes=journal.of("resume"),
    )


def md_row(*cells):
    return "| " + " | ".join(str(c).replace("|", "\\|").replace("\n", " ") for c in cells) + " |\n"


def build_report(m):
    text = (f"# Holdout 2 collection: {m['status']}\n\n"
            f"Window: {m['window']['start']} up to, not including, {m['window']['end_excluded']}. Rules: {m['rules']}.\n"
            f"Collector commit: {m['collector']['commit']}. {m['api_requests']} API requests, each in order in "
            f"journal.jsonl. {len(m['failed_tries'])} failed tries, {len(m['pauses'])} rate-limit pauses, "
            f"{len(m['resumes'])} resumes, {len(m['unanswered_requests'])} requests made again because their answer "
            f"was not saved before an interruption.\n\n")
    if m["cause"]:
        text += f"**Cause:** {m['cause']}\n\n"
    text += md_row("Framework", "Role", "Repository", "Workflow", "Runs returned", "Runs in window", "Candidate jobs",
                   "Logs", "Run list") + md_row(*["---"] * 9)
    for r in m["repositories"]:
        text += md_row(r["framework"], f"{r['role']} {r['order']}", r["repository"], r["workflow"], r["runs_returned"],
                       r["runs_in_window"], r["candidate_jobs"], r["logs_kept"],
                       "complete" if r["run_list_complete"] else "INCOMPLETE: API 1,000-result limit reached")
    text += "\n## Reserves\n\n"
    for e in m["reserve_activations"]:
        text += f"- {e['framework']}: {e['replaced']} replaced by reserve {e['reserve_order']}, {e['reserve']}: {e['reason']}\n"
    for e in m["shortfalls"]:
        text += f"- {e['framework']}: SHORTFALL, no reserve left after {e['replaced']}: {e['reason']}\n"
    if not m["reserve_activations"] and not m["shortfalls"]:
        text += "None used.\n"
    text += "\n## Candidate jobs\n\n" + md_row("Repository", "Run", "Attempt", "Job", "Job name", "Outcome")
    text += md_row(*["---"] * 6)
    for c in m["candidates"]:
        text += md_row(c["repository"], c["run_id"], c["run_attempt"], c["job_id"], c["job_name"], c["outcome"])
    return text


def write_records(out, manifest, final):
    """manifest.json exists only for a complete collection; otherwise manifest.partial.json."""
    part = "" if final else ".partial"
    sums = "".join(f"{log['sha256']}  {log['file']}\n" for log in manifest["logs"])
    write_atomic(os.path.join(out, f"collection-report{part}.md"), build_report(manifest).encode())
    write_atomic(os.path.join(out, f"checksums{part}.sha256"), sums.encode())
    write_atomic(os.path.join(out, f"manifest{part}.json"), json.dumps(manifest, indent=1).encode())


# ---- Start, resume, finish ----
def identity():
    """The exact collector, selection, rules and environment used. The three files
    and the selection evidence in candidates/ must be committed and the same as on the reviewed branch as GitHub has it now, and selection.json
    must have its reviewed checksum. SELECTION.md is recorded but not pinned here, because the
    rules require dated notes in it, for example after a stopped collection."""
    files = [os.path.abspath(__file__), SELECTION_FILE, RULES_FILE]

    def git(*args):
        return subprocess.run(["git", *args], cwd=HERE, capture_output=True, text=True, check=True).stdout.strip()

    if git("status", "--porcelain", "--", *files, EVIDENCE_DIR):
        sys.exit("refusing: the collector, selection.json, SELECTION.md or candidates/ has uncommitted changes")
    remote = git("ls-remote", "origin", "refs/heads/master").split()
    if not remote or remote[0] != git("rev-parse", REVIEWED):
        sys.exit(f"refusing: the local {REVIEWED} is not GitHub's current one; run: git fetch origin")
    if git("diff", "--name-only", REVIEWED, "--", *files, EVIDENCE_DIR):
        sys.exit(f"refusing: the collector, selection.json, SELECTION.md or candidates/ is not the version on {REVIEWED}")
    sums = []
    for f in files:
        with open(f, "rb") as fh:
            sums.append(hashlib.sha256(fh.read()).hexdigest())
    if sums[1] != SELECTION_SHA256:
        sys.exit("refusing: selection.json is not the reviewed version (checksum differs)")
    gh_version = subprocess.run(["gh", "--version"], capture_output=True, text=True, check=True).stdout.splitlines()[0]
    # Standard library only, so Python, gh and the system are the whole environment.
    return dict(commit=git("rev-parse", "HEAD"), **dict(zip(CHECKSUMS, sums)),
                candidates_tree=git("rev-parse", "HEAD:./candidates"),  # git's checksum of the whole folder
                environment=dict(python=platform.python_version(), gh=gh_version, system=platform.system(),
                                 release=platform.release(), machine=platform.machine()))


def open_folder(out, resume, who):
    marker, journal_path = os.path.join(out, IN_PROGRESS), os.path.join(out, "journal.jsonl")
    if not resume:
        if os.path.exists(out):
            sys.exit(f"refusing: {out} already exists")
        for d in [f"logs/{f}" for f in FRAMEWORKS] + ["labels"]:
            os.makedirs(os.path.join(out, d))
        write_atomic(marker, b"")
        journal = Journal(journal_path)
        journal.add("start", **who)
        return journal
    if not os.path.exists(marker) or not os.path.exists(journal_path):
        sys.exit(f"refusing: {out} holds no interrupted collection")
    journal = Journal(journal_path)
    refusal = None
    if not journal.events:
        refusal = "nothing was recorded before the interruption; start again in a new folder"
    elif journal.of("stopped"):
        refusal = f"this collection stopped on a failure and is not used: {journal.of('stopped')[0]['cause']}"
    elif any(journal.events[0][k] != who[k] for k in IDENTITY):
        refusal = "the collector, selection.json, SELECTION.md or candidates/ changed since this collection started"
    if refusal:
        journal.fh.close()
        sys.exit(f"refusing: {refusal}")
    journal.add("resume", commit=who["commit"], environment=who["environment"])
    if journal.unanswered:
        journal.add("unanswered_request", path=journal.unanswered)
    return journal


def main(argv):
    if len(argv) == 2 and argv[0] == "--resume":
        out, resume = argv[1], True
    elif len(argv) == 1 and not argv[0].startswith("-"):
        out, resume = argv[0], False
    else:
        sys.exit(USAGE)
    who = identity()
    with open(SELECTION_FILE) as fh:
        selection = json.load(fh)
    journal = open_folder(out, resume, who)
    with journal.fh:
        return run_collection(journal, selection, out)


def run_collection(journal, selection, out):
    candidates, repositories = [], []

    def partial(status, cause):
        write_records(out, build_manifest(journal, selection, candidates, repositories, status, cause), final=False)

    try:
        collect_all(journal, selection, out, candidates, repositories)
    except Stopped as e:
        journal.add("stopped", cause=str(e))
        partial("stopped", str(e))
        print(f"STOPPED: {e}\nThis folder is not used. Investigate, then record it in a dated note.", file=sys.stderr)
        return 1
    except (Halted, KeyboardInterrupt) as e:
        cause = str(e) or "interrupted by the user"
        journal.add("interrupted", cause=cause)
        partial("interrupted", cause)
        print(f"INTERRUPTED: {cause}\nContinue with: --resume {out}", file=sys.stderr)
        return 3
    journal.once("complete", "complete")
    write_records(out, build_manifest(journal, selection, candidates, repositories, "complete"), final=True)
    for name in ("collection-report.partial.md", "checksums.partial.sha256", "manifest.partial.json"):
        if os.path.exists(os.path.join(out, name)):
            os.remove(os.path.join(out, name))
    os.remove(os.path.join(out, IN_PROGRESS))  # only after every record is written
    kept = sum(r["logs_kept"] for r in repositories)
    print(f"complete: {kept} logs, {len(candidates)} candidate jobs")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
