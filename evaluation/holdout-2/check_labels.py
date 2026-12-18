"""Label check: compares the failure labels with the raw logs (SELECTION.md, "Label check").

Usage: python3 -I check_labels.py --labels <labels.json> --logs <dir> --out <new file>
       python3 -I check_labels.py --labels <labels.json> --original <check.json> --final <check.json>
           --resolutions <file>

The first form writes every finding to a new file; it never overwrites one and never
changes a label. The second form says whether every finding has a written resolution
that fits the finding and the final labels.
Exit codes: 0 nothing open, 1 findings (or findings without a resolution), 2 invalid input.

It has its own parsing and uses nothing from src/. It is narrow on purpose: it reads only
the representations in SELECTION.md's table. What looks like a failure but cannot be read
as one of them is reported as MANUAL_REVIEW_REQUIRED, never guessed and never skipped.
"""
import argparse
import collections
import dataclasses
import hashlib
import json
import os
import re
import sys

PASS = "PASS"
IDENTITY_MISMATCH = "IDENTITY_MISMATCH"
UNLABELLED_SECTION = "UNLABELLED_SECTION"
UNLABELLED_REPEAT = "UNLABELLED_REPEAT"
LABEL_WITHOUT_SOURCE = "LABEL_WITHOUT_SOURCE"
REPEAT_UNPAIRED = "REPEAT_UNPAIRED"
AMBIGUOUS = "AMBIGUOUS_FOR_REVIEW"
MANUAL = "MANUAL_REVIEW_REQUIRED"
TYPES = (IDENTITY_MISMATCH, UNLABELLED_SECTION, UNLABELLED_REPEAT, LABEL_WITHOUT_SOURCE, REPEAT_UNPAIRED,
         AMBIGUOUS, MANUAL)
RESOLUTIONS = ("accepted", "corrected", "excluded")

SECTION, REPEAT = "failure section", "repeated report"


class InputError(Exception):
    pass


@dataclasses.dataclass
class Report:
    """One place where the runner reports a failed test."""

    line: int
    runner: str
    kind: str  # SECTION or REPEAT
    identity: str  # as printed on that line (Jest title-line form: on the next line)
    file: str = ""  # Jest: the text of the FAIL line above it
    review: bool = False  # flaky, collection error or suite that did not run: a person decides
    summary: bool = False  # printed in the runner's list of failures, not as a section of its own


@dataclasses.dataclass
class Scan:
    """What one runner's reader found in a log."""

    reports: list = dataclasses.field(default_factory=list)
    unread: dict = dataclasses.field(default_factory=lambda: collections.defaultdict(list))  # reason -> lines
    counts: list = dataclasses.field(default_factory=list)  # (line, code, what the runner says, what was found)


# ---- Log lines ----
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
STAMP_RE = re.compile(r"^\ufeff?\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z ?")


def read_lines(data):
    """Lines as a person sees them, split only at newlines so that line numbers are the file's own."""
    return [STAMP_RE.sub("", ANSI_RE.sub("", x)).rstrip("\r") for x in data.decode("utf-8", "replace").split("\n")]


# ---- pytest ----
PY_BANNER_RE = re.compile(r"^=+ (.+?) =+$")
PY_HEADER_RE = re.compile(r"^_+ (.+?) _+$")
PY_SUMMARY_RE = re.compile(r"^(FAILED|ERROR) (.+)$")
PY_COUNT_RE = re.compile(r"^(?:=+ )?((?:\d+ [a-z]+(?:, )?)+) in [\d.]+s\b")
PY_CORE_RE = re.compile(r"^(?:ERROR at (?:setup|teardown) of |ERROR collecting |\[doctest\] )")


def pytest_node_id(text):
    """The node id before " - message", minding " - " inside [parameters]. None if unreadable."""
    depth = 0
    for i, ch in enumerate(text):
        depth += (ch == "[") - (ch == "]" and depth > 0)
        if depth == 0 and text.startswith(" - ", i):
            text = text[:i]
            break
    else:
        if depth:
            return None
    path = text.split("[")[0]
    return text.strip() if "::" in path or re.search(r"\.\w+$", path.strip()) else None


def pytest_dotted(node_id):
    """tests/a.py::TestX::test_y[p] -> TestX.test_y[p], the form used in section headers."""
    name, bracket, parameters = node_id.partition("[")
    parts = name.split("::")
    return ".".join(parts[1:] or parts) + bracket + parameters


def scan_pytest(lines):
    scan, area = Scan(), None
    found = collections.Counter()

    for n, x in enumerate(lines, 1):
        count = PY_COUNT_RE.match(x)
        if count:
            said = {word: int(number) for number, word in re.findall(r"(\d+) ([a-z]+)", count[1])}
            for word, area_name in (("failed", "FAILURES"), ("error", "ERRORS")):
                number = said.get(word, said.get(word + "s", 0))
                sections = found["FAILURES"] + found["ERRORS"]
                for where in (area_name, "summary " + area_name):
                    if found[where] != number and (sections or where.startswith("summary")):
                        scan.counts.append((n, "pytest " + where, f"{number} {word}", found[where]))
            found.clear()
            area = None
            continue
        banner = PY_BANNER_RE.match(x)
        if banner:
            area = banner[1] if banner[1] in ("FAILURES", "ERRORS", "short test summary info") else None
            continue
        header = PY_HEADER_RE.match(x)
        if header and header[1].strip("_ "):
            title = header[1]
            if area in ("FAILURES", "ERRORS"):
                found[area] += 1
                scan.reports.append(Report(n, "pytest", SECTION, title, review=title.startswith("ERROR collecting ")))
            elif not title.startswith("coverage: "):  # pytest-cov's own heading
                scan.unread["pytest section line outside FAILURES and ERRORS"].append(n)
            continue
        entry = PY_SUMMARY_RE.match(x)
        node_id = pytest_node_id(entry[2]) if entry else None
        if entry and area == "short test summary info" and node_id:
            found["summary FAILURES" if entry[1] == "FAILED" else "summary ERRORS"] += 1
            scan.reports.append(Report(n, "pytest", REPEAT, node_id, summary=True,
                                       review=entry[1] == "ERROR" and "::" not in node_id))
        elif re.match(r"^(?:[\w@/.-]+: +)?(?:FAILED|SUBFAIL\w*) ?\S", x) or (entry and area == "short test summary info"):
            scan.unread["pytest FAILED or ERROR line that cannot be read"].append(n)
    return scan


# ---- Jest ----
JEST_FAIL_RE = re.compile(r"^ ?FAIL +(\S.*?)(?: \([^()]*\))?$")
JEST_TEST_FILE_RE = re.compile(r"(?:^| )\S+\.[cm]?[jt]sx?$")
JEST_BULLET_RE = re.compile(r"^  ● (\S.*)$")
JEST_NOT_A_FAILURE_RE = re.compile(r"^\s*● (?:Console|[\w ]+ Warning:?)\s*$")
JEST_COUNT_RE = re.compile(r"^Tests: +(?:(\d+) failed, )?.*\d+ total$")
JEST_SUITE_FAILED = "Test suite failed to run"


def scan_jest(lines):
    scan = Scan()
    file, file_line, title_lines, used, in_summary = None, 0, False, True, False
    found = collections.Counter()

    def close_file():
        if not used:
            scan.unread["Jest FAIL line with no failure that can be read"].append(file_line)

    def add(line, title):
        kind = REPEAT if in_summary else SECTION
        suite = title == JEST_SUITE_FAILED
        found[kind] += not suite  # Jest's "Tests:" line does not count suites that did not run
        scan.reports.append(Report(line, "jest", kind, title, file, review=suite, summary=in_summary))

    for n, x in enumerate(lines, 1):
        following = lines[n] if n < len(lines) else ""
        fail = JEST_FAIL_RE.match(x)
        bullet = JEST_BULLET_RE.match(x)
        if fail and JEST_TEST_FILE_RE.search(fail[1]):
            close_file()
            file, file_line, used = fail[1], n, False
            title_lines = " > " in following and not following.startswith(" ")
            if title_lines:
                add(n, following.strip())
                used = True
        elif x == "Summary of all failing tests":
            close_file()
            file, used, in_summary = None, True, True
        elif re.match(r"^ ?PASS +\S|^Test Suites: ", x):
            close_file()
            file, used = None, True
        elif JEST_COUNT_RE.match(x):
            close_file()
            number = int(JEST_COUNT_RE.match(x)[1] or 0)
            for kind in (SECTION, REPEAT):
                if found[kind] != number and (in_summary if kind == REPEAT else found[SECTION] or not in_summary):
                    scan.counts.append((n, "Jest " + kind, f"{number} failed", found[kind]))
            found.clear()
            file, used, in_summary = None, True, False
        elif JEST_NOT_A_FAILURE_RE.match(x):
            continue
        elif bullet and file and not title_lines:
            add(n, bullet[1].strip())
            used = True
        elif title_lines and file and n > file_line + 1 and " > " in x and not x.startswith(" ") and not lines[n - 2].strip():
            add(n, x.strip())
        elif re.search(r"\bFAIL\s+\S", x) and (re.match(r"^\s*FAIL\s", x) or re.search(r"FAIL\s+\S*\.[cm]?[jt]sx?\b", x)):
            scan.unread["FAIL line that cannot be read"].append(n)
        elif re.search(r"(?:^|\s)● ", x):
            scan.unread["● line that cannot be read"].append(n)
    close_file()
    return scan


# ---- Playwright ----
PW_IDENTITY = r"(?:\[[^\]]+\] › )?\S.*?:\d+:\d+ › \S.*?"
PW_HEADER_RE = re.compile(rf"^ +\d+\) ({PW_IDENTITY})[\s─]*$")
PW_BLOCK_RE = re.compile(r"^  (\d+) (failed|flaky)$")
PW_ENTRY_RE = re.compile(rf"^    ({PW_IDENTITY})[\s─]*$")


def scan_playwright(lines):
    scan, n, sections, listed = Scan(), 0, 0, 0
    flaky, pending = set(), []
    while n < len(lines):
        x = lines[n]
        n += 1
        header, block = PW_HEADER_RE.match(x), PW_BLOCK_RE.match(x)
        if header:
            report = Report(n, "playwright", SECTION, header[1])
            scan.reports.append(report)
            pending.append(report)
            sections += 1
        elif block:
            start, entries = n, 0
            while n < len(lines) and (PW_ENTRY_RE.match(lines[n]) or (entries and re.match(r"^ {5}", lines[n]))):
                entry = PW_ENTRY_RE.match(lines[n])
                n += 1
                if not entry:  # a deeper line: the rest of a title that has line breaks
                    continue
                identity = entry[1]
                entries += 1
                scan.reports.append(Report(n, "playwright", REPEAT, identity, review=block[2] == "flaky", summary=True))
                if block[2] == "flaky":
                    flaky.add(identity)
            if entries != int(block[1]):
                scan.counts.append((start, f"Playwright {block[2]} list", f"{block[1]} {block[2]}", entries))
            listed += int(block[1])
            if n >= len(lines) or not PW_BLOCK_RE.match(lines[n]):  # last list of this run
                if sections and sections != listed:  # no sections: the list is the only report
                    scan.counts.append((start, "Playwright sections", f"{listed} failed and flaky", sections))
                for report in pending:
                    report.review = report.identity in flaky
                sections, listed, flaky, pending = 0, 0, set(), []
        elif re.match(r"^\s*\d+ (?:failed|flaky|interrupted)\s*$", x):
            scan.unread["Playwright count line that cannot be read"].append(n)
        elif re.search(r"(?:^|\s|\])\d+\) .*›", x):
            scan.unread["numbered header that cannot be read"].append(n)
    return scan


SCANNERS = (scan_pytest, scan_jest, scan_playwright)


# ---- Identity: each part of a label's name against what the log prints ----
def name_problems(label, report, node_ids):
    """Yields (type, code, message). The test's title and its file are checked separately."""
    name, header, printed = label["testName"].strip(), label["headerName"].strip(), report.identity

    def differ(code, expected, got):
        return IDENTITY_MISMATCH, code, f"{code}: the log prints {expected!r}, the label has {got!r}"

    if report.runner == "playwright":
        if name != printed:
            yield differ("testName", printed, name)
        title = re.split(r":\d+:\d+ › ", printed, maxsplit=1)[1]
        if header != title:
            yield differ("headerName", title, header)
    elif report.runner == "jest":
        if header != printed:
            yield differ("headerName", printed, header)
        ending = " › " + printed
        if not name.endswith(ending):
            yield differ("testName title", printed, name)
        else:
            file = name[: -len(ending)]
            # Jest may print a project name before the path: "FAIL  project path/to/a.test.js"
            if not file or not (report.file == file or report.file.endswith(" " + file)):
                yield differ("testName file", report.file, file)
    elif report.summary:
        if name != printed:
            yield differ("testName", printed, name)
        if PY_CORE_RE.sub("", header) != pytest_dotted(printed):
            yield differ("headerName", pytest_dotted(printed), header)
    else:
        if header != printed:
            yield differ("headerName", printed, header)
        if pytest_dotted(name) != PY_CORE_RE.sub("", printed):
            yield differ("testName title", printed, name)
        elif name not in node_ids:
            yield (MANUAL, "testName file not printed",
                   f"no short test summary entry prints {name!r}, so its file cannot be checked")


def same_test(report):
    """What a failure section and a summary entry of the same test have in common. Jest may
    print a project name before the path on one FAIL line and not on the other."""
    if report.runner == "pytest":
        return pytest_dotted(report.identity) if report.summary else PY_CORE_RE.sub("", report.identity)
    if report.runner == "jest":
        return report.file.rsplit(" ", 1)[-1], report.identity
    return report.file, report.identity


# ---- One log ----
def check_log(log_id, lines, labels, out_of_scope):
    findings = []

    def add(kind, line, code, message, label_ids=()):
        findings.append(dict(id=f"{log_id}:{line}:{kind}:{code}", logId=log_id, type=kind, line=line, code=code,
                             labelIds=sorted(label_ids), message=message))

    scans = [scan(lines) for scan in SCANNERS]
    reports = sorted((r for s in scans for r in s.reports), key=lambda r: (r.line, r.runner))
    # A summary entry is a repeat only if the log has a failure section of the same test.
    # Otherwise it is the only report, so it is the first report (LABELLING.md, "Repeats").
    have_section = {(r.runner, same_test(r)) for r in reports if not r.summary}
    for r in reports:
        if r.summary:
            r.kind = REPEAT if (r.runner, same_test(r)) in have_section else SECTION
    node_ids = {r.identity for r in reports if r.runner == "pytest" and r.kind == REPEAT}
    starting = collections.defaultdict(list)
    for label in labels:
        starting[label["framework"], label["startLine"]].append(label)

    if not reports:
        add(MANUAL, 0, "nothing read", "no failure section or summary entry was read"
            + (f"; listed as out of scope: {out_of_scope['reason']}" if out_of_scope else ""))
    if not labels and not out_of_scope:
        add(MANUAL, 0, "log not labelled", "the log has no label and is not listed as out of scope")
    for scan in scans:
        for reason, at in scan.unread.items():
            add(MANUAL, at[0], reason, f"{reason}: line(s) {', '.join(map(str, at))}")
        for line, code, said, found in scan.counts:
            add(MANUAL, line, "count, " + code, f"the runner says {said}, the check found {found} ({code})")

    # Every report has exactly one label of its kind, with the printed name.
    attached = {}  # label id -> report
    for r in reports:
        here = starting.pop((r.runner, r.line), [])
        ids = [label["id"] for label in here]
        if not here:
            add(UNLABELLED_SECTION if r.kind == SECTION else UNLABELLED_REPEAT, r.line, r.runner,
                f"{r.runner} {'summary entry' if r.summary else 'failure section'} without a label"
                + (" (no failure section of this test was read)" if r.summary and r.kind == SECTION else "") + f": {r.identity}")
            continue
        if len(here) > 1:
            add(MANUAL, r.line, "several labels", f"{len(here)} labels start on this line", ids)
        for label in here:
            attached[label["id"]] = r
            if (label["repeatOf"] is None) != (r.kind == SECTION):
                labelled = "a first report" if label["repeatOf"] is None else "a repeat"
                what = ("summary entry, with no failure section of this test read," if r.summary and r.kind == SECTION
                        else "summary entry" if r.summary else "failure section")
                add(MANUAL, r.line, "kind", f"{r.runner} {what} is labelled as {labelled}", [label["id"]])
            for kind, code, message in name_problems(label, r, node_ids):
                add(kind, r.line, code, message, [label["id"]])
            if r.review or label["labelStatus"] == "ambiguous":
                add(AMBIGUOUS, r.line, "ambiguous", f"labelled {label['labelStatus']}"
                    + ("; the runner reports it as flaky, as a collection error or as a suite that did not run"
                       if r.review else "") + f": {r.identity}", [label["id"]])
    for (_, line), rest in sorted(starting.items(), key=lambda item: item[0][1]):
        for label in rest:
            add(LABEL_WITHOUT_SOURCE, line, label["id"], "no failure section or summary entry that the check reads "
                f"starts here ({label['framework']})", [label["id"]])
            if label["labelStatus"] == "ambiguous":
                add(AMBIGUOUS, line, label["id"], "labelled ambiguous", [label["id"]])

    # Repeats: each points to a first report with the same name, one to one.
    by_id = {label["id"]: label for label in labels}
    groups = collections.defaultdict(lambda: {SECTION: [], REPEAT: []})
    for label_id, r in attached.items():
        label = by_id[label_id]
        groups[r.runner, label["testName"].strip()][r.kind].append(label_id)
        if r.kind == REPEAT and label["repeatOf"] is not None:
            target = by_id.get(label["repeatOf"])
            problem = ("does not exist in this log" if target is None
                       else "is itself a repeat" if target["repeatOf"] is not None
                       else "has another name" if target["testName"].strip() != label["testName"].strip()
                       else "is not at a first report" if target["id"] not in attached
                       or attached[target["id"]].kind != SECTION else None)
            if problem:
                add(REPEAT_UNPAIRED, r.line, "repeatOf", f"repeatOf {label['repeatOf']} {problem}", [label_id])
    for (_, name), group in groups.items():
        sections, repeats = group[SECTION], group[REPEAT]
        if len(sections) > 1 or (repeats and len(repeats) != len(sections)):
            ids = sections + repeats
            add(REPEAT_UNPAIRED, min(attached[i].line for i in ids), "several reports",
                f"{len(sections)} first report(s) and {len(repeats)} repeated report(s) of {name}", ids)

    findings.sort(key=lambda f: (f["line"], TYPES.index(f["type"]), f["code"]))
    seen = collections.Counter()
    for f in findings:  # ids stay unique and do not depend on label ids or on the wording
        seen[f["id"]] += 1
        if seen[f["id"]] > 1:
            f["id"] += f"#{seen[f['id']]}"
    return dict(
        logId=log_id, outOfScope=out_of_scope["reason"] if out_of_scope else None, labels=len(labels),
        sectionsRead=sum(r.kind == SECTION for r in reports), repeatsRead=sum(r.kind == REPEAT for r in reports),
        result=PASS if not findings else "FINDINGS",
        manualReviewRequired=any(f["type"] in (MANUAL, LABEL_WITHOUT_SOURCE) for f in findings),
        findings=findings,
    )


# ---- All logs ----
def sha256(data):
    return hashlib.sha256(data).hexdigest()


def read_file(path):
    with open(path, "rb") as fh:
        return fh.read()


def check_all(labels_path, logs_dir):
    raw = read_file(labels_path)
    label_file = json.loads(raw)
    paths = {}
    for folder, _, names in os.walk(logs_dir):
        for name in names:
            if name.endswith(".log"):
                if name in paths:
                    raise InputError(f"two logs named {name}")
                paths[name] = os.path.join(folder, name)
    by_log = collections.defaultdict(list)
    for label in label_file["labels"]:
        by_log[label["logId"]].append(label)
    out_of_scope = {o["logId"]: o for o in label_file["outOfScope"]}
    missing = sorted((set(by_log) | set(out_of_scope)) - set(paths))
    if missing:
        raise InputError(f"no log file for: {', '.join(missing)}")
    both = sorted(set(by_log) & set(out_of_scope))
    if both:
        raise InputError(f"both labelled and out of scope: {', '.join(both)}")
    logs = []
    for name in sorted(paths):
        data = read_file(paths[name])
        logs.append(dict(check_log(name, read_lines(data), by_log[name], out_of_scope.get(name)), logSha256=sha256(data)))
    return dict(
        schemaVersion=1, checkSha256=sha256(read_file(os.path.abspath(__file__))), labelsSha256=sha256(raw),
        counts=dict(logs=len(logs), passed=sum(log["result"] == PASS for log in logs),
                    manualReviewRequired=sum(log["manualReviewRequired"] for log in logs),
                    findings={t: sum(f["type"] == t for log in logs for f in log["findings"]) for t in TYPES}),
        logs=logs,
    )


# ---- Resolutions ----
def all_findings(check):
    return {f["id"]: f for log in check["logs"] for f in log["findings"]}


def resolution_problems(original, final, resolutions, labels):
    """What is still open. The original output is never edited: a resolution explains a
    finding in it, "corrected" must show as gone in the final output, and "excluded" must
    show as every label of the finding now being ambiguous. labels: the final label file."""
    problems, first, last, by_id = [], all_findings(original), all_findings(final), {}
    status = {label["id"]: label["labelStatus"] for label in labels["labels"]}
    if original["checkSha256"] != final["checkSha256"]:
        problems.append("the two outputs come from different versions of the check")
    sums = [{log["logId"]: log["logSha256"] for log in check["logs"]} for check in (original, final)]
    if sums[0] != sums[1]:
        problems.append("the two outputs are not about the same logs")
    for r in resolutions["resolutions"]:
        finding_id = r.get("findingId")
        finding = last.get(finding_id) or first.get(finding_id)
        if finding_id in by_id:
            problems.append(f"{finding_id}: resolved twice")
        elif finding is None:
            problems.append(f"{finding_id}: no such finding")
        elif (r.get("logId"), r.get("type")) != (finding["logId"], finding["type"]):
            problems.append(f"{finding_id}: logId or type differs from the finding")
        if r.get("resolution") not in RESOLUTIONS:
            problems.append(f"{finding_id}: resolution must be one of {', '.join(RESOLUTIONS)}")
        if not str(r.get("reason") or "").strip():
            problems.append(f"{finding_id}: no reason given")
        if not isinstance(r.get("labelIds"), list):
            problems.append(f"{finding_id}: labelIds must be a list")
        elif finding is not None and sorted(r["labelIds"]) != finding["labelIds"]:
            problems.append(f"{finding_id}: labelIds differ from the finding's {finding['labelIds']}")
        elif r.get("resolution") == "excluded":
            for label_id in r["labelIds"]:
                if label_id not in status:
                    problems.append(f"{finding_id}: excluded, but label {label_id} is not in the labels")
                elif status[label_id] != "ambiguous":
                    problems.append(f"{finding_id}: excluded, but label {label_id} is still {status[label_id]}")
        by_id[finding_id] = r
    for finding_id in [*first, *(i for i in last if i not in first)]:
        r = by_id.get(finding_id)
        if r is None:
            problems.append(f"{finding_id}: no resolution")
        elif r.get("resolution") == "corrected" and finding_id in last:
            problems.append(f"{finding_id}: marked corrected, but still in the final output")
        elif r.get("resolution") == "accepted" and finding_id not in last:
            problems.append(f"{finding_id}: marked accepted, but the final output no longer has it")
    return problems


# ---- Command line ----
def format_check(check):
    c = check["counts"]
    text = [f"{c['logs']} logs: {c['passed']} PASS, {c['manualReviewRequired']} need manual review"]
    text += [f"  {t}: {n}" for t, n in c["findings"].items()]
    for log in check["logs"]:
        if log["findings"]:
            text.append(f"\n{log['logId']}")
            text += [f"  line {f['line']}: {f['type']}: {f['message'][:300]}" for f in log["findings"]]
    return "\n".join(text)


def main(argv):
    parser = argparse.ArgumentParser(description="Checks failure labels against the raw logs. Reports only.")
    for name in ("labels", "logs", "out", "original", "final", "resolutions"):
        parser.add_argument("--" + name)
    a = parser.parse_args(argv)
    check_form, resolve_form = (a.logs, a.out), (a.original, a.final, a.resolutions)
    if not a.labels or not ((all(check_form) and not any(resolve_form)) or (all(resolve_form) and not any(check_form))):
        parser.error("give --labels, --logs and --out, or --labels, --original, --final and --resolutions")
    try:
        if a.logs:
            check = check_all(a.labels, a.logs)
            with open(a.out, "x", encoding="utf-8") as fh:  # "x": never over an earlier output
                json.dump(check, fh, indent=1, ensure_ascii=False)
                fh.write("\n")
            print(format_check(check))
            return 0 if check["counts"]["passed"] == check["counts"]["logs"] else 1
        raw = read_file(a.labels)
        problems = resolution_problems(*(json.loads(read_file(p)) for p in resolve_form), json.loads(raw))
        if json.loads(read_file(a.final))["labelsSha256"] != sha256(raw):
            problems.append("the final output was made from another version of the labels")
    except (InputError, OSError, ValueError, KeyError, TypeError) as e:
        print(f"Invalid input: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    print("\n".join(problems) or "every finding has a resolution")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
