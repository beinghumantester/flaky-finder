# Holdout 2 labelling rules

Fixed before any holdout 2 log is collected or opened. They put in one place the rules of
the [MVP contract](../../docs/mvp.md) ("What is labelled" and its amendments) and of the
two earlier label sheets. Rules marked **(new)** had no earlier decision. After labelling
starts, they change only by a dated note in [`SELECTION.md`](SELECTION.md).

## Before and while labelling

- **Flaky Finder is not run on these logs, and none of its output is looked at,** until
  the labels are committed. The scoring script is not run either.
- Label **every** failure in every collected log. Labels may be drafted, but a person
  compares every entry with the raw log and signs it off.
- Line numbers are those of the original log file, never of an excerpt. Timestamps and
  colour codes at the start of a line are not part of the text.
- Start from the runner's own list: pytest's `short test summary info`, Jest's
  `Summary of all failing tests` and `Tests: N failed`, Playwright's `N failed` list.
- Never guess. If the log does not settle it, the label is `ambiguous`, with the reason
  in `notes`.

## Fields

The file has the same shape as the earlier label files, which the scorer reads: `labels`
and `outOfScope`.

| Field | Rule |
| --- | --- |
| `id` | Unique: `<logId without .log>#<number>` |
| `logId` | The log's file name |
| `framework` | `pytest`, `jest` or `playwright`: the runner that printed the failure, whatever list the repository is in |
| `testName` | The full name, with the file (table below) |
| `headerName` | The name in the failure's own header, exactly as printed |
| `startLine`, `endLine` | From the header line to the last line of the failure's own output, without trailing blank lines |
| `evidenceLines` | The lines a person would point to as the reason it failed |
| `repeatOf` | `null` for the first report; for a repeat, the `id` of the **first** report, never of another repeat |
| `labelStatus` | `certain` or `ambiguous` |
| `notes` | Why, when `ambiguous`; the kind of repeat; anything else worth knowing |

## Names and start lines

| Runner | `startLine` | `headerName` | `testName` |
| --- | --- | --- | --- |
| pytest | the `___ <name> ___` line | all of `<name>`, for example `TestA.test_one[x]` or `ERROR at setup of test_one` | the node id in the short test summary: `tests/a.py::TestA::test_one[x]` |
| Jest, with `●` | the `● <title>` line, **also for the first failure under a `FAIL` line** | `<title>` | `<test file> › <title>`, the file from the `FAIL` line, without a project name before it |
| Jest, without `●` | first failure: the `FAIL` line; later ones: their title line | the title line | as above |
| Playwright | the `N) …` line | the part after `<file>:<line>:<column> ›` | everything after `N) `, **including `[project] ›`**, without the trailing `───` |

Separators are copied as printed (`›` or `>`). If a title has line breaks, the name is its
first line.

## Where a failure ends

- **pytest:** before the next `___ <name> ___` or `=== … ===` line. Captured output
  belongs to the failure.
- **Jest:** before the next `●`, `PASS` or `FAIL` line, title line, `Summary of all
  failing tests`, `Test Suites:` or `Tests:`.
- **Playwright:** before the next `N) ` header or the count lines. `Retry #1`, `Retry #2`
  and so on belong to the same failure.
- **A summary entry** is its own line, plus the lines that continue its message.

## Repeats

Each of these is its own label with `repeatOf` set:

- an entry in pytest's short test summary, in Jest's `Summary of all failing tests`, or
  under Playwright's `N failed` or `N flaky`;
- a GitHub `##[error]` annotation that reports the failure again;
- a section printed again, or a third-party reporter's copy.

Progress lines (`✘`, `test_x FAILED [ 5%]`, dots) are not labelled.

**(new)** If a failure has no section of its own and only a summary entry reports it,
that entry is the first report: `repeatOf` is `null`. This applies only when no failure
section for that test exists anywhere in the log, and the entry names exactly one test.
For Jest, the same test means the same title in the same file, whether or not one of the
two `FAIL` lines prints a project name before the path.
Otherwise the entry is a repeat, so that no failure is counted twice. Such a label has:

- `startLine`: the entry's line; `endLine`: its last line;
- `headerName`: the name a section header would print. pytest: the test part of the node
  id, for example `TestA.test_one[x]` for `tests/a.py::TestA::test_one[x]`, or the path for
  a collection error; Jest: the title; Playwright: the part after `<file>:<line>:<column> ›`;
- `testName`: as in the table above.

The check finds these entries itself: an entry is a repeat only if the log has a failure
section of the same test. If the same test has several such entries, a person decides.

## Ambiguous

- A Playwright test listed under `N flaky`: its section and its list entry.
- A pytest collection error (`ERROR collecting …`), and a rerun plugin's
  `FLAKES (original error)` section.
- The second and later attempts of a job-level retry: a repeat of the first attempt, and
  `ambiguous`.
- A repeat of an ambiguous label.
- **(new)** Jest's `● Test suite failed to run`, for the same reason as a pytest
  collection error: no test ran. `testName` is `<test file> › Test suite failed to run`.
  It is one label for the file; no failure of any single test in that file is inferred
  from it.

**(new)** A pytest `ERROR at setup of …` or `ERROR at teardown of …` is `certain`: pytest
reports it for a named test and counts it as an error. This applies only when the header
and a short test summary entry name the same single test item; otherwise it is
`ambiguous`.

## Out of scope

A log without a pytest, Jest or Playwright failure goes in `outOfScope`, with one reason:

- `job-level`: the job failed outside the tests (setup, install, server start, crash);
- `non-test-job`: the job does not run tests (lint, build, notification);
- `other-framework`: the failures are from another runner (Vitest, Go, …).

A missing `Tests:` or count line alone does not make a log out of scope: the job may have
stopped early. Look for `FAIL`, `●`, `N) ` and `___` lines first.

## After labelling

1. Run the check and keep its first output unchanged, as the original:

   ```bash
   python3 -I evaluation/holdout-2/check_labels.py --labels <labels.json> \
     --logs <collection folder>/logs --out <collection folder>/labels/check-original.json
   ```

2. Decide each finding from the raw log. Write it in `label-check-resolutions.json`:

   ```json
   {
     "resolutions": [
       {
         "findingId": "<id from the check output>",
         "logId": "<log file name>",
         "type": "IDENTITY_MISMATCH",
         "labelIds": ["<label id>"],
         "resolution": "corrected",
         "reason": "<what the raw log shows>"
       }
     ]
   }
   ```

   `resolution` is one of:
   - `accepted`: the finding is right about the log, and the label stays as it is;
   - `corrected`: the label was wrong and was corrected; the finding must be gone from
     the final output;
   - `excluded`: the log cannot settle it, so every label of the finding is now
     `ambiguous`; the check refuses the resolution otherwise. A finding about the whole log
     has no label and can be excluded with its reason. The report lists each one.

   `labelIds` must be exactly the finding's own.

3. Run the check again with `--out …/check-final.json`, then check the resolutions:

   ```bash
   python3 -I evaluation/holdout-2/check_labels.py --labels <labels.json> \
     --original <check-original.json> --final <check-final.json> \
     --resolutions <label-check-resolutions.json>
   ```

   Every finding in either output needs a resolution. Only then are the labels committed.

**What the check cannot see:** it does not check `endLine` or `evidenceLines`, and it
cannot tell whether a failure in a format it does not read was labelled correctly. Those
depend on the person comparing each entry with the raw log.
