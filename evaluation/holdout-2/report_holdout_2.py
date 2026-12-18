"""Holdout 2 report (SELECTION.md, "Reporting"), from the scorer's --json output.

Usage: python3 -I report_holdout_2.py --score <score.json> --labels <labels.json>
           --manifest <manifest.json> --original <check.json> --final <check.json>
           --resolutions <file>

It scores nothing: every match is the scorer's. It adds the scorer's entries up per
repository and per log, and refuses to print if its sums differ from the scorer's own
totals. Label-check findings are shown on their own and change no rate.
Exit codes: 0 report printed, 2 invalid or inconsistent input.
"""
import argparse
import collections
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python3 -I leaves the script's folder out
import check_labels  # noqa: E402

FRAMEWORKS = ("pytest", "jest", "playwright")
# The scorer's outcomes that count in the precision denominator (docs/mvp.md).
CLAIMS = ("matched", "invented", "duplicate", "incorrect-merge", "incorrect-split", "ambiguous-relation")
TOO_SMALL = "sample too small to decide"


class ReportError(Exception):
    pass


class Tally:
    """Counts over any set of the scorer's entries."""

    def __init__(self):
        self.labels, self.claims = collections.Counter(), collections.Counter()
        self.evidence_ok = self.evidence_all = 0
        self.logs, self.repositories = set(), set()

    labelled = property(lambda self: sum(self.labels.values()))
    matched = property(lambda self: self.labels["matched"])
    missed = property(lambda self: self.labels["missed"])
    extracted = property(lambda self: sum(self.claims.values()))
    recall = property(lambda self: (self.matched, self.labelled))
    precision = property(lambda self: (self.claims["matched"], self.extracted))
    evidence = property(lambda self: (self.evidence_ok, self.evidence_all))


def rate(pair):
    number, of = pair
    return f"{number}/{of} ({100 * number / of:.1f}%)" if of else f"{number}/{of} (n/a)"


def mean(pairs):
    """Mean of the rates that have a denominator, and how many there are."""
    values = [number / of for number, of in pairs if of]
    return (sum(values) / len(values) if values else None), len(values)


def percent(value):
    return "n/a" if value is None else f"{100 * value:.1f}%"


def build_tallies(score, repository_of):
    """(framework or "all", repository or None, log or None) -> Tally."""
    tallies = collections.defaultdict(Tally)

    def places(framework, log):
        repository = repository_of[log]
        for f in (framework, "all"):
            for key in ((f, None, None), (f, repository, None), (f, repository, log)):
                tally = tallies[key]
                tally.logs.add(log)
                tally.repositories.add(repository)
                yield tally

    framework_of = {}
    for label in score["labels"]:
        framework_of[label["id"]] = label["framework"]
        for tally in places(label["framework"], label["logId"]):
            tally.labels[label["outcome"]] += 1
    for o in score["observations"]:
        if o["outcome"] in CLAIMS:
            for tally in places(o["framework"], o["logId"]):
                tally.claims[o["outcome"]] += 1
    for e in score["evidence"]:
        for tally in places(framework_of[e["labelId"]], e["logId"]):
            tally.evidence_all += 1
            tally.evidence_ok += e["correct"]
    return tallies


def reconcile(score, tallies):
    """Every framework's and the pooled counts must be the scorer's own."""
    theirs = {f["framework"]: f for f in score["frameworks"]}
    ours = {f for f, repository, _ in tallies if repository is None and f != "all"}
    if ours - set(theirs):
        raise ReportError(f"the scorer has no totals for: {', '.join(sorted(ours - set(theirs)))}")
    for name, t in [*theirs.items(), ("all", score["total"])]:
        per_log = [tally for (f, _, log), tally in tallies.items() if f == name and log]
        for what in ("precision", "recall", "evidence"):
            expected = (t[what]["num"], t[what]["den"])
            pooled = getattr(tallies[name, None, None], what)
            summed = tuple(sum(getattr(tally, what)[i] for tally in per_log) for i in (0, 1))
            if not expected == pooled == summed:
                raise ReportError(f"{name} {what}: the scorer has {expected}, this report {pooled}, its logs {summed}")


def check_inputs(score, labels, manifest, original, final, resolutions, labels_sha):
    repository_of = {os.path.basename(log["file"]): log["repository"] for log in manifest["logs"]}
    if manifest["status"] != "complete":
        raise ReportError(f"the collection is {manifest['status']}, not complete")
    covered = {x["logId"] for x in labels["labels"]} | {x["logId"] for x in labels["outOfScope"]}
    if covered != set(repository_of):
        raise ReportError(f"labelled logs and collected logs differ: {sorted(covered ^ set(repository_of))}")
    collected = {os.path.basename(log["file"]): log["sha256"] for log in manifest["logs"]}
    if {log["logId"]: log["logSha256"] for log in final["logs"]} != collected:
        raise ReportError("the final label check was not run on exactly the collected logs")
    if final["labelsSha256"] != labels_sha:
        raise ReportError("the final label check was run on another version of the labels")
    certain = {x["id"] for x in labels["labels"] if x["labelStatus"] == "certain" and x["repeatOf"] is None}
    if {x["id"] for x in score["labels"]} != certain:
        raise ReportError("the score is not about these labels")
    problems = check_labels.resolution_problems(original, final, resolutions, labels)
    if problems:
        raise ReportError("label-check findings are still open:\n  " + "\n  ".join(problems))
    return repository_of


def table(header, rows):
    def line(cells):
        return "| " + " | ".join(str(c).replace("|", "\\|") for c in cells) + " |"

    return [line(header), line(["---"] * len(header)), *map(line, rows), ""]


def plural(number, word):
    return f"{number} {word if number == 1 else word[:-1] + 'ies' if word.endswith('y') else word + 's'}"


def build_report(score, labels, manifest, original, final, resolutions, labels_sha):
    repository_of = check_inputs(score, labels, manifest, original, final, resolutions, labels_sha)
    tallies = build_tallies(score, repository_of)
    reconcile(score, tallies)
    thresholds = {t["name"]: t for t in score["thresholds"]}

    def decision(name):
        t = thresholds.get(name)
        return "n/a" if t is None else f"{t['status']} (needs >= {100 * t['threshold']:.0f}%)"

    def size(tally):
        return f"{plural(len(tally.repositories), 'repository')}, {plural(len(tally.logs), 'log')}"

    everything = tallies["all", None, None]
    duplicates = (score["duplicates"]["rate"]["num"], score["duplicates"]["rate"]["den"])
    out = ["# Holdout 2 results", "", "## 1. Overall, pooled (primary)", "",
           f"Over {size(everything)} with a labelled or an extracted failure.", ""]
    out += table(("Measure", "Result", "Decision"), [
        ("Precision", rate(everything.precision), decision("Extraction precision")),
        ("Recall", rate(everything.recall), decision("Extraction recall")),
        ("Evidence attribution", rate(everything.evidence), decision("Evidence attribution")),
        ("Duplicate handling", rate(duplicates), decision("Duplicate handling"))])

    out += ["## 2. Per framework", ""]
    rows = []
    for f in FRAMEWORKS:
        t = tallies[f, None, None]
        rows.append((f, rate(t.precision), rate(t.recall), rate(t.evidence), size(t),
                     decision(f"Recall, {f}") if t.labelled else "no data"))
    out += table(("Framework", "Precision", "Recall", "Evidence", "Behind it", "Recall decision"), rows)
    other = sorted({f for f, _, _ in tallies} - {*FRAMEWORKS, "all"})
    if other:
        out += [f"Extracted failures with another framework name, counted in the pooled precision: {', '.join(other)}.", ""]

    out += ["## 3. Per repository", "",
            "Other claims: duplicates, incorrect merges and splits, and relations that are not one to one.", ""]
    rows, logs_of = [], collections.Counter(repository_of.values())
    for r in manifest["repositories"]:
        t = tallies["all", r["repository"], None]
        others = t.extracted - t.claims["matched"] - t.claims["invented"]
        rows.append((r["repository"], f"{r['framework']}, {r['role']} {r['order']}", logs_of[r["repository"]], t.labelled,
                     t.matched, t.missed, t.claims["invented"], others, rate(t.precision), rate(t.recall)))
    out += table(("Repository", "List", "Logs", "Labelled", "Matched", "Missed", "Invented", "Other claims", "Precision",
                  "Recall"), rows)
    for e in manifest["reserve_activations"]:
        out.append(f"- {e['replaced']} was replaced by {e['reserve']} ({e['framework']} reserve {e['reserve_order']}): {e['reason']}.")
    for e in manifest["shortfalls"]:
        out.append(f"- Shortfall, {e['framework']}: no reserve left for {e['replaced']}: {e['reason']}.")
    out += [""] if manifest["reserve_activations"] or manifest["shortfalls"] else []

    out += ["## 4. Per log", ""]
    reasons = {o["logId"]: o["reason"] for o in labels["outOfScope"]}
    rows = []
    for log in sorted(repository_of):
        t = tallies["all", repository_of[log], log]
        share = f"{100 * t.labelled / everything.labelled:.1f}%" if everything.labelled else "n/a"
        rows.append((log, t.labelled, share, t.matched, t.extracted, reasons.get(log, "")))
    out += table(("Log", "Labelled", "Share of all labelled", "Matched", "Extracted", "Out of scope"), rows)

    out += ["## 5. Macro-averages (secondary)", "", "Each repository counts once, whatever its size.", ""]
    rows, framework_means = [], collections.defaultdict(list)
    for f in ("all", *FRAMEWORKS):
        mine = [t for (name, repository, log), t in tallies.items() if name == f and repository and not log]
        cells = [f]
        for what in ("precision", "recall"):
            value, count = mean(getattr(t, what) for t in mine)
            cells.append(f"{percent(value)} over {plural(count, 'repository')}")
            if f != "all":
                framework_means[what].append((f, value))
        rows.append(cells)
    out += table(("Framework", "Mean precision", "Mean recall"), rows)
    for what, values in framework_means.items():
        known = [v for _, v in values if v is not None]
        none = [f for f, v in values if v is None]
        out.append(f"- Framework-balanced {what}: {percent(sum(known) / len(known) if known else None)}, the mean of "
                   f"{plural(len(known), 'framework')}{'; no data: ' + ', '.join(none) if none else ''}.")

    observations = collections.Counter(o["outcome"] for o in score["observations"])
    unrecognised = {o["logId"] for o in score["observations"] if o["outcome"] == "unknown-format"}
    missing = [log for log in repository_of if not tallies["all", repository_of[log], log].labelled]
    kinds = collections.Counter(reasons.values())
    out += ["", "## 6. Counts", "",
            f"- Logs with no eligible failure: {len(missing)} of {len(repository_of)}.",
            f"- Out-of-scope logs: {len(reasons)}" + "".join(f"; {k} {n}" for k, n in sorted(kinds.items())) + ".",
            f"- Extracted failures in out-of-scope logs, not scored: {score['outOfScope']['observations']}.",
            f"- In-scope logs whose format the tool did not recognise: {len(unrecognised)}.",
            f"- Failures not matched, by outcome: " + (", ".join(
                f"{k} {n}" for k, n in sorted(everything.labels.items()) if k != "matched") or "none") + ".",
            f"- Extracted failures not matched, by outcome: " + (", ".join(
                f"{k} {n}" for k, n in sorted(everything.claims.items()) if k != "matched") or "none") + ".",
            f"- Ambiguous labels left out: {score['total']['ambiguousLabels']}; extracted failures that match only an "
            f"ambiguous label: {observations['excluded-ambiguous-label']}.", ""]

    out += ["## 7. Label check", "", "Kept apart from the scores above: no finding changes a rate.", ""]
    first, last = original["counts"], final["counts"]
    out += table(("Outcome", "Original check", "Final check"),
                 [("Logs checked", first["logs"], last["logs"]), ("Logs that PASS", first["passed"], last["passed"]),
                  ("Logs needing manual review", first["manualReviewRequired"], last["manualReviewRequired"]),
                  *((t, first["findings"][t], last["findings"][t]) for t in check_labels.TYPES)])
    by_resolution = collections.Counter((r["type"], r["resolution"]) for r in resolutions["resolutions"])
    if by_resolution:
        out += table(("Finding", "Resolution", "Count"), [(t, r, n) for (t, r), n in sorted(by_resolution.items())])
    for r in resolutions["resolutions"]:
        if r["resolution"] == "excluded":
            out.append(f"- Excluded: {r['findingId']}: {r['reason']}")
    return "\n".join(out).rstrip() + "\n"


def main(argv):
    parser = argparse.ArgumentParser(description="Prints the holdout 2 report as Markdown.")
    names = ("score", "labels", "manifest", "original", "final", "resolutions")
    for name in names:
        parser.add_argument("--" + name, required=True)
    a = parser.parse_args(argv)
    try:
        raw = {name: check_labels.read_file(getattr(a, name)) for name in names}
        data = {name: json.loads(raw[name]) for name in names}
        text = build_report(**data, labels_sha=hashlib.sha256(raw["labels"]).hexdigest())
    except (ReportError, OSError, ValueError, KeyError, TypeError) as e:
        print(f"Refused: {e if isinstance(e, ReportError) else type(e).__name__ + ': ' + str(e)}", file=sys.stderr)
        return 2
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
