# MVP contract

**Status:** proposed. It is frozen when this file is committed, **before** the step 8
run. Any change after that is recorded at the end of this file as an amendment, with
its date and reason, and never silently edited in place.

The point of freezing it is to make it hard to move the goalposts when results are
uncomfortable. If the tool fails these criteria, that is the result: fix the tool and
rerun. Lowering a threshold because of a bad result is not an acceptable amendment.

## The product

Point Flaky Finder at a failed CI log and see in seconds which tests failed, where in
the log, and the exact evidence. It flags a known environment signature only when that
signature is in the failure's own evidence, and otherwise says plainly that it cannot
tell.

Finding failures is the main value. Classifying them is a bonus. The tool is judged
first on whether it finds the right failures without inventing, merging or missing
them, and only second on its verdicts.

## Acceptance criteria

Measured on the datasets in "Evaluation". A rate is **never** reported alone: always
with its numerator and denominator, for example `19/20 (95%)`. With samples this
small, a pass is weak evidence. `9/10` meets an 85% threshold but does not show that
the true rate is above 85%.

**Extraction is the release gate.** The extraction rows below decide whether the MVP
passes. Classification is evaluated and reported separately, and does not block
release unless an amendment says so. Neither result may be used to hide the other.

| Area | Condition |
| --- | --- |
| Extraction precision | ≥ 95% of extracted failures match a labelled failure |
| Extraction recall | ≥ 90% of labelled failures are extracted |
| Evidence attribution | ≥ 95% of matched failures have correct evidence and lines |
| Per framework | No supported framework below 85% recall, decided only when it has ≥ 10 labelled failures |
| Duplicate handling | ≥ 95% correct, decided only when there are ≥ 10 labelled repeat cases |
| DNS regression | The known `ModuleNotFoundError` case gives no environment verdict. This is a fix for one known bug, not a classification accuracy gate |
| Evidence shown | Every extracted failure shows its evidence in the text output, verdict or not |
| Input | A file path, or `-` for stdin |
| Packaging | `npm pack`, installed into a clean folder, runs `flaky-finder --version` and analyzes a log |
| Piping | `flaky-finder ... \| head` exits cleanly, with no stack trace |
| Determinism | Same input bytes, options, environment variables and tool version give byte-identical `--json` output, compared as the whole document: every field, including locations, diagnostics, groups and signals |
| Exit codes | Documented, and a verdict never changes them (see below) |
| GitHub Actions | One working example writes the result to the job summary |
| LLM | Off by default, labelled experimental, and excluded from every accuracy claim |
| Documentation | Supported formats, limitations and exit codes are written down |

The thresholds were proposed by an external review. They are engineering acceptance
criteria for this project, not established industry standards.

**No single overall score decides success.** pytest, Jest and Playwright are reported
separately. A framework or category below its minimum sample size is reported, and
marked "sample too small to decide".

## Exit codes

| Code | When |
| --- | --- |
| `0` | Analysis finished, whatever the verdicts, including all `UNVERIFIED`, and including a log with no recognizable failure structure |
| `1` | Runtime error: unreadable input, bad custom rules file |
| `2` | Usage error: unknown flag, missing argument |

`UNVERIFIED` never means the command failed.

## Evaluation

### Datasets

| Set | Logs | Role | Can it be tuned against? |
| --- | --- | --- | --- |
| Development | The 49 baseline logs | Baseline, and measuring fixes | Yes. Results here are not independent validation |
| Holdout | 20 to 30 new logs | Evidence that the extractor generalizes | No. If anything is fixed because of it, it becomes a development set and a new holdout is collected |

**Holdout selection:** logs are chosen by repository and framework only, never by
running Flaky Finder first. The set deliberately includes enough Jest and Playwright
failures (aim for ≥ 10 each), because the development set has only 6 Jest logs.

**Order:**

1. Run the development set against the current code and record the commit SHA. This is
   the baseline.
2. Fix the DNS false positive, with a regression test from the real excerpt, then rerun
   the development set. This measures the improvement, not generalization.
3. Select, label and freeze the holdout labels, then run the holdout once.

Every run saves its full JSON output, the commit SHA, and the exact command.

### What is labelled

- **Unit:** one failed test occurrence, as the test runner itself reports it. Labels
  are per failure, not per log. The existing `labels-v1` labels are per log and stay
  unchanged.
- **In scope:** failures in the supported frameworks (pytest, Jest, Playwright).
- **Out of scope, counted separately:**
  - logs from other frameworks (Vitest, Go)
  - non-test jobs (lint, rollup, notification)
  - job-level failures with no test, such as a setup step crashing

  These are reported as their own counts, and they affect neither precision nor
  recall.

Each labelled failure records:

| Field | Meaning |
| --- | --- |
| `logId` | Which log |
| `framework` | `pytest`, `jest` or `playwright` |
| `testName` | As the runner prints it |
| `startLine`, `endLine` | The failure's own output in the original log: from its header line to its last line, ignoring trailing blank lines |
| `evidenceLines` | The essential lines: the ones a person would point to as the reason it failed |
| `repeatOf` | Set when this occurrence is a repeated report of an earlier one, for example a summary entry or a reprinted section |
| `labelStatus` | `certain` or `ambiguous` |
| `notes` | Why, when `ambiguous`; anything else worth knowing |

**Line numbers are always from the original log file**, read directly from it. They
are never worked out from an excerpt or a copied fragment.

**Ambiguous labels are kept apart, never forced.** An uncertain ground truth is worse
than none. An `ambiguous` label is left out of precision and recall, and so is an
extracted failure that matches only an ambiguous label. Their count is reported next
to every result, so a large number of them is visible.

**Who labels:** a person. An AI assistant may draft entries, but every entry is
checked and signed off by a person, as with the excerpts. Labels are made **without
looking at Flaky Finder's output for that log**. The runner's own summary (pytest's
`short test summary info`, Jest's failure counts, Playwright's `N failed` list) is the
starting list of failing tests, because it is independent of this tool.

### Matching an extracted failure to a label

An extracted failure and a label are candidates when the framework matches, the test
name matches (after trimming whitespace), and their line ranges overlap.

| Situation | Counted as |
| --- | --- |
| One extracted failure, one label | Matched |
| A label with no extracted failure | Missed |
| An extracted failure with no label | Invented |
| One extracted failure covering two labels | Incorrect merge |
| One label split into several extracted failures | Incorrect split, unless the labels mark them as separate occurrences |
| Anything else that is not one to one | Ambiguous, reported, and never counted as correct |

**The unknown-format observation is not a failure claim.** When nothing is recognized,
the tool reports one `unrecognized-log-format` observation that cannot get a verdict.
It is not counted as invented. Any labelled failures in that log count as missed.

### Correct evidence

Exact boundary equality is too harsh: one extra line can still hold exactly the right
evidence. A generous tolerance is too weak: an extractor could include a lot of
unrelated text and still pass. So correctness is two conditions, both required:

1. **Coverage:** every labelled `evidenceLine` is inside the extracted failure's primary
   evidence. Captured output and lines outside the span do not count.
2. **No unrelated content:** the extracted span contains **at most 2** non-blank lines
   outside the labelled `startLine` to `endLine`, and **none** inside another labelled
   failure's range.

For example, with a labelled failure on lines 100 to 110 and essential evidence on
103 to 108, an extraction of 101 to 110 is correct, but 80 to 150 is not.

Every failed check records which condition failed. The start and end differences
(extracted minus labelled) are reported for every matched failure, correct or not, as
diagnostic data, so boundary drift is visible even when it passes.

### Duplicate handling

Measured on labels with `repeatOf`, and on labels for distinct occurrences that look
alike. A repeated report must not become an extra failure, and a distinct occurrence
must not be merged away. The development set has only a few such cases, so this is
expected to be reported as "sample too small to decide".

### What every report contains

Per framework, with counts:

- matched, missed, invented, incorrect merges and splits, ambiguous
- precision and recall
- evidence attribution, with each failure's reason
- duplicate handling
- out-of-scope counts
- verdicts as a secondary table, with the LLM excluded

## Not in the MVP

- **Not promoted:** failure history and failure grouping. Their code stays unless it
  gets in the way.
- **Out entirely:** Jev, dashboards, PR bots, automatic flaky marking, new rules,
  Vitest.
- **The LLM step** stays behind `--llm`, experimental, and outside every accuracy
  claim.

## Amendments

### 2026-12-06: labelling decisions and scoring details, before the step 8 run

Recorded after the per-failure labels were signed off and before any scoring run. No
threshold changes. The scoring script is `evaluation/score-extraction.ts`.

1. **Test name.** A name matches when it equals the label's `testName` (the runner's
   own id, such as pytest's node id) or its `headerName` (the name in the failure's
   own header), after trimming. Reason: the runners print both forms, and the label
   file records both.
2. **Labelled as ambiguous, so left out of precision and recall:** pytest rerun
   `FLAKES (original error)` sections, pytest collection errors, the second and third
   attempts of a job-level retry action (labelled as repeats of the first), and
   Playwright tests listed as `flaky`. A repeat of an ambiguous label is ambiguous too.
3. **Repeats.** GitHub `##[error]` annotations, summary entries and reprints are
   labels with `repeatOf`. They are not failures and are not in recall. An extracted
   failure that matches only a repeat is a **duplicate**. It stays in the precision
   denominator, as "Extraction precision" above requires, and is reported in its own
   count and under duplicate handling. Playwright's own `Retry #N` sections are part
   of one failure.
4. **One to one.** Matches are decided from the connected groups of candidate pairs
   (extracted failure and certain, non-repeat label), using the table in "Matching an
   extracted failure to a label". Input order never changes a result. Evidence is
   scored only for matched failures.
5. **Readings of existing text**, fixed now so they cannot be chosen after the results:
   - "Another labelled failure's range" in "Correct evidence" means any other label in
     the same log, repeats included.
   - Extraction precision, recall and evidence attribution are decided on all three
     frameworks together, **micro-aggregated**: counts are pooled, then divided (for
     example 90/100, 9/10 and 8/10 give 107/120), never an average of the framework
     percentages. Each framework's numbers are still reported separately, and its
     recall is decided against 85% when it has at least 10 labelled failures.
   - Duplicate handling counts, as one case each: every certain repeat label (correct
     when no extracted failure is reported for it alone), and every certain failure
     occurrence that shares its test name with another certain failure in the same log
     and framework (correct only when it gets its own separate match). Three such
     failures are three cases, not three pairs.
   - Primary evidence counts only where it lies inside the extracted span, so an
     evidence segment outside its own span makes the evidence incorrect. A malformed
     span or segment (not whole line numbers from 1, or start after end) is rejected as
     invalid input.
   - "Blank" is decided on the log after the same cleaning the tool applies (timestamps
     and colour codes removed).

### 2026-12-06: step 8 results, fixes, and freeze before the holdout

Recorded after the step 8 baseline, the fixes it led to, and an official rerun of the
development set. No threshold changes. Scoring script `c33c21e` and labels `ecc6c16`
are the same in every run below.

1. **Baseline** (tool code `733900d`): precision 42/56 (75.0%), recall 42/47 (89.4%),
   evidence 42/42, duplicate handling 57/61 (93.4%). Three extraction problems were
   found: Jest output quoted in multi-line `##[error]` annotations was read as
   failures; jestjs/jest's retry runs introduce a failure with a bare test-file path
   instead of a `FAIL` line, so the failure was missed; a Playwright test name kept
   the reporter's `─` padding.
2. **Fixes**, each designed, reviewed, tested and measured on the development set on
   its own, in this order (rules in
   [the extraction design](design/failure-evidence-boundaries.md)):
   - `64d56ce` Jest markers inside multi-line `##[` annotations are annotation text.
   - `2042218` a test-file path before a failure bullet acts as its `FAIL` line; a
     summary entry merges only with one failure of its own run, same file, same text.
   - `89e50c8` a dot-reporter progress line ends a Jest block; the excluded range is
     reported (`jest-progress-line-ends-block`, with the new optional `endLine`).
   - `35ab045` the duration on a Jest `FAIL` line is not part of the file's path.
   - `9471182` Playwright's padding after a 100-column header is not part of the name.
   - `4cd2bf2` the DNS release gate: `ENOTFOUND` must be a whole word, so
     `ModuleNotFoundError` and `FileNotFoundError` no longer give a DNS environment
     verdict (ruleset version 2). Order step 2 above.
3. **Official development-set run at `4cd2bf2`:** precision 47/47, recall 47/47,
   evidence 47/47, duplicate handling 61/61. Against the baseline, 7 of 49 outputs
   changed (the 4 jestjs logs, 1 Playwright log, and the 2 logs with false DNS
   matches), and every change was inspected. The known `ModuleNotFoundError` case
   now gives `UNVERIFIED`. Run records are kept outside the repository, because they
   contain log text.
4. **What this does not show.** Every fix above was designed against these 49 logs,
   so 100% here measures the fixes on the logs that shaped them, not accuracy on new
   logs. The development set contains no real DNS failure: DNS detection is covered
   by tests only. The Jest and Playwright samples stay below 10 labelled failures, so
   their recall is not decided.
5. **Freeze.** From this amendment until the holdout has run once, the evaluated tool
   code (`4cd2bf2`, the whole tool, CLI included), its extraction logic and
   classification rules, the scoring script, the development labels, this evaluation
   contract and the thresholds are frozen. If something must change before the
   holdout run, it is recorded here first with the reason, and the development set is
   rerun. The new tool version is then frozen again, by commit, before the holdout
   runs, and the holdout labels stay unseen during that change. A change made because
   of a holdout result makes the holdout a development set, as "Datasets" says:
   problems the holdout shows are recorded as findings, not fixed before it is scored.
6. **Holdout, next.** 20 to 30 new logs, chosen by repository and framework only,
   never by running the tool first. The chosen repositories and log file names, with
   the logs' checksums, are recorded before the tool runs. At least 10 labelled Jest
   failures and 10 labelled Playwright failures, counted as labelled failures, not as
   logs. Labels are written and committed before the tool runs on any of these logs.
   The holdout is run once, at the frozen code. Its report gives the number of
   labelled failures per framework, and each framework's results separately; a
   framework below 10 labelled failures stays "sample too small to decide".
7. **Open questions, after the holdout:**
   - Error-code boundaries: check whether `ECONNRESET`, `EADDRINUSE`, `ETIMEDOUT` and
     the other error-code rules can match inside unrelated words or ordinary text.
     Review each rule against real log examples before changing its pattern, each as
     its own change.
   - Jest: a project name before the path on a `FAIL` line (`FAIL Core upload  admin/…`)
     stays part of the file's path.
   - Playwright: header padding at a width other than 100 stays in the name.

### 2026-12-12: holdout results

Recorded after the one holdout run. No threshold, label or scoring change. Tool code
`4cd2bf2` (unchanged since the freeze), scoring script `c33c21e`, holdout labels
`105503c`, committed before the run. 24 logs, chosen as
[the holdout selection](../evaluation/holdout/SELECTION.md) describes: 12 Jest and 12
Playwright, 3 from each of 8 repositories. 8 Playwright logs have no labelled test
failure: 6 failed at job level and 2 were non-test jobs (all 3 from payloadcms/payload,
all 3 from supabase/supabase, 1 from immich-app/immich, 1 from toeverything/AFFiNE).
Each `analyze --json` run exited with code 0 and printed nothing to stderr. Run records
are kept outside the repository, because they contain log text.

1. **Overall**, against the thresholds above:

   | Measure | Result | Threshold | |
   | --- | --- | --- | --- |
   | Extraction precision | 80/106 (75.5%) | ≥ 95% | below |
   | Extraction recall | 80/546 (14.7%) | ≥ 90% | below |
   | Evidence attribution | 80/80 (100%) | ≥ 95% | meets |
   | Duplicate handling | 761/779 (97.7%) | ≥ 95% | meets |

2. **Per framework.** Both have at least 10 labelled failures, so both are decided.

   | Framework | Labelled | Recall (≥ 85%) | Precision |
   | --- | --- | --- | --- |
   | Jest | 481 | 21/481 (4.4%), below | 21/39 (53.8%) |
   | Playwright | 65 (+ 2 ambiguous) | 59/65 (90.8%), meets | 59/67 (88.1%) |

3. **Per repository.**

   | Repository | Framework | Found | Missed | Wrongly extracted |
   | --- | --- | --- | --- | --- |
   | babel/babel | Jest | 3 | 5 | 0 |
   | mattermost/mattermost | Jest | 18 | 0 | 18 duplicates |
   | prettier/prettier | Jest | 0 | 452 | 0 |
   | twentyhq/twenty | Jest | 0 | 3 | 0 |
   | immich-app/immich | Playwright | 0 | 6 | 8 invented |
   | toeverything/AFFiNE | Playwright | 59 | 0 | 0 |
   | payloadcms/payload | Playwright | — | — | — |
   | supabase/supabase | Playwright | — | — | — |

   payloadcms/payload and supabase/supabase have no labelled test failure: all 6 of
   their logs are out of scope, so no extraction result is calculated for them.

4. **Findings**, recorded and not fixed before scoring:
   - **Jest logs not recognized.** On 8 Jest logs (2 babel, all 3 prettier, all 3
     twenty) the tool reported `unrecognized-log-format` and no failure. That gives
     460 of the 466 missed failures; prettier alone has 452.
   - **Repeats reported as failures.** On mattermost, 18 repeat entries were reported
     as failures besides the failures they repeat.
   - **Playwright project name.** On immich, every extracted name starts with the
     project, `[maintenance] ›`; the labelled names do not, so no failure matched.
     The 2 extra invented entries are the test labelled as ambiguous (`flaky`), so
     they were counted as invented instead of being left out.
   - Evidence was correct for every matched failure.
5. **What this shows.** The extractor does not meet the MVP criteria on new logs:
   precision and overall recall are below their thresholds, and Jest recall is far
   below. Playwright meets its recall threshold pooled, but 59 of its 65 failures come
   from one repository, and immich scored 0 of 6. With 8 repositories, logs from the
   same repository are not independent, so a repository-level result says more than
   the pooled one.
6. **Next.** This set has now been used. A fix made because of these findings is
   measured on it as a development set, and a claim about new logs needs a new
   holdout, as "Datasets" says.

### 2026-12-12: release fixes after the holdout

Recorded after the holdout results. No threshold, label or scoring change. These four
gaps were found in a read-only check before the holdout and left until it was scored,
because the source was frozen. None of them was informed by the holdout results, and
none changes extraction or classification.

1. **Fixes**, each tested and reviewed on its own:
   - `7d12fed` **Input:** `-` reads the log from stdin, in full, before analysis. The
     `--json` output is the same as for the file, except `input`, which is `-`.
   - `5090935` **Piping:** when stdout is closed early (`| head`), the write error
     `EPIPE` ends the CLI quietly with exit code 0. Any other stdout error still fails
     with exit code 1. Only stdout is handled: with `2>&1 | head`, a message written
     to stderr after `head` stops can still end with an error.
   - `8522f93` **Packaging:** the package holds only `dist/`, `package.json`, README
     and LICENSE (25 files instead of 150), and `dist/` is rebuilt before packing.
     `npm run check:package` packs the tarball, installs it into a clean folder and
     runs the installed command there; it runs in CI.
   - `1a3f9c8` **Evidence shown:** a failure that no rule decided shows its evidence
     lines in the text output, numbered as in the original log.
2. **Reading of "Evidence shown"**, fixed here: the text output shows at most 20
   evidence lines per failure, then how many more there are; `--json` always has all
   of them. A failure that a rule decided, including one with an `UNVERIFIED`
   verdict, shows that rule's one evidence line, as before. The
   `unrecognized-log-format` observation gets no evidence lines, because it is not a
   failure ("Matching an extracted failure to a label").
3. **Regression check on the development set**, at `1a3f9c8`, with the same run
   script as the official run at `4cd2bf2`: the 49 `--json` outputs are
   byte-identical to that run's, with the same exit codes, empty stderr, and the
   same score (precision 47/47, recall 47/47, evidence 47/47, duplicate handling
   61/61). This shows the fixes did not change the analysis; it is not a new
   accuracy result.
4. **Still open:** the extraction thresholds, which the holdout did not meet, and the
   GitHub Actions example that writes the result to the job summary.

### 2026-12-12: GitHub Actions job summary example

Recorded after the release fixes. No threshold, label or scoring change, and no tool
code change.

1. **Example.** [`example-usage.yml`](../.github/workflows/example-usage.yml) runs
   `analyze` and writes the text output to the job summary, in a code block whose
   fence is longer than any run of backticks in the output. The output is cut at 900
   KiB, counted in UTF-8 bytes with the heading and fences, to stay under GitHub's
   limit of 1 MiB per step, with a note when it is cut. Its comments show how to run
   it with `if: failure()` on a team's own test output, and warn that the summary
   shows log text to anyone who can see the run. It also runs on pull requests that
   change it.
2. **Working run:** <https://github.com/beinghumantester/flaky-finder/actions/runs/48995164243>,
   at `487f56a`, on the pull request that added it. Every step passed, and the
   summary showed the full text output for `fixtures/pytest-sample.log`. This shows
   the example's mechanics on the sample log; it does not test it on real CI logs.
   The fence and the size limit were tested locally, with a 7-backtick run and a 2 MB
   multi-byte output.
3. **Criterion "GitHub Actions"** ("One working example writes the result to the job
   summary") is met by this example. Still open: the extraction thresholds, which the
   holdout did not meet.

### 2026-12-13: Jest title-line form, regression check

Recorded after the change. No threshold, label or scoring change. The change answers
the first holdout finding ("Jest logs not recognized") for 5 of its 8 logs: 2 babel
and 3 prettier logs print a failure as a `FAIL` line, the test's title at column 0
with its parts joined by ` > `, and an indented body, with no `●` line. The rule is
in the design doc, section "Jest", "Title-line form"
([failure-evidence-boundaries.md](design/failure-evidence-boundaries.md)). It was
written **after seeing these holdout logs**, so the holdout no longer measures it.

1. **Change:** `2ad1635` tests and design, `6b68e47` extractor. The new form reuses
   the existing failure model, run and file tracking, and summary merge.
2. **Regression check on the development set**, at `6b68e47`, with the same run
   script as before: the 49 `--json` outputs are byte-identical to the 2026-12-12
   run, with the same exit codes, empty stderr, and the same score (precision
   47/47, recall 47/47, evidence 47/47). None of these logs has the title-line form.
3. **Regression check on the used holdout**, at `6b68e47`, on the same 24 logs and
   labels as the holdout run. Only the 5 changed logs' outputs differ; the other 19
   are byte-identical, exit codes are the same, and stderr is empty. **This is not
   an independent validation:** the holdout informed the change.

   | Measure | Holdout run (`4cd2bf2`) | Now (`6b68e47`) | Threshold |
   | --- | --- | --- | --- |
   | Extraction precision | 80/106 (75.5%) | 537/567 (94.7%) | ≥ 95%, below |
   | Extraction recall | 80/546 (14.7%) | 537/546 (98.4%) | ≥ 90% |
   | Evidence attribution | 80/80 (100%) | 537/537 (100%) | ≥ 95% |
   | Duplicate handling | 761/779 (97.7%) | 757/779 (97.2%) | ≥ 95% |
   | Jest recall | 21/481 (4.4%) | 478/481 (99.4%) | ≥ 85% |
   | Jest precision | 21/39 (53.8%) | 478/500 (95.6%) | — |
   | Playwright | unchanged | unchanged | — |

   Jest precision is now above 95%; overall precision is still below it.

4. **Per repository**, changed rows only:

   | Repository | Found | Missed | Wrongly extracted |
   | --- | --- | --- | --- |
   | babel/babel | 8 (was 3) | 0 (was 5) | 0 |
   | prettier/prettier | 452 (was 0) | 0 (was 452) | 4 repeats |

   All 457 newly found failures start on their labelled line. In 152 the label ends
   1 or 2 lines later, on a trailing blank line or on Jest's whole-file snapshot
   count (`› N snapshots failed.`), which the rule leaves out; the labels are not
   consistent on this (4 others stop before that line), and no evidence line falls
   there. Labels were not changed.
5. **Known limitation, new:** in 4 prettier summary entries (2 logs) the summary
   prints replacement characters where the failure printed `🇯🇵`, so the text differs
   and the existing exact-match rule keeps each as a separate failure. This lowered
   duplicate handling from 761 to 757. Matching was not loosened, because a false
   merge can hide a real failure.
6. **Still open, existing findings, not caused by this change:** 18 mattermost
   repeats reported as failures; 8 invented and 6 missed immich Playwright failures
   (the `[maintenance] ›` project prefix); 3 twenty Jest failures in logs still not
   recognized (a `twenty-server:` prefix on each line).
7. **What this shows.** The 5 affected logs are now extracted as intended. The
   other 19 holdout outputs and all 49 development outputs remain byte-identical to
   their previous runs. It does not show general Jest support: the form was
   observed only in these 5 logs, and other reporters were not checked. A claim
   about new logs needs a new, independently selected and labelled holdout.

Run records are kept outside the repository, because they contain log text.

### 2026-12-13: Jest behind an Nx stream prefix, regression check

Recorded after the change. No threshold, label or scoring change. The change answers
the rest of the first holdout finding ("Jest logs not recognized"): in the 3 twenty
logs, every line of the test step (`nx affected --outputStyle=stream`) starts with a
coloured project name, so no Jest marker was at the start of a line. The rule is in
the design doc, section "Jest", "Nx stream prefix"
([failure-evidence-boundaries.md](design/failure-evidence-boundaries.md)). It was
written **after seeing these holdout logs**, so the holdout no longer measures it.

1. **Change:** `5ea2b5f` tests and design, `867eae9` implementation. Only the exact
   raw form is a prefix: bold, a bright colour (90 to 97), the project name, `:`,
   the colour and bold resets, then one space. It is detected on the raw line; the
   Jest extractor reads markers on the cleaned line without it. Cleaning, evidence
   text, the scorer, pytest and Playwright are unchanged.
2. **Regression check on the development set**, at `867eae9`: the 49 `--json`
   outputs are byte-identical to the run at `6b68e47`, with the same exit codes,
   empty stderr, and the same score (precision 47/47, recall 47/47, evidence
   47/47). None of these logs has the prefix.
3. **Regression check on the used holdout**, at `867eae9`, on the same 24 logs and
   labels. Only the 3 twenty outputs differ from the run at `6b68e47`; the other 21
   are byte-identical, exit codes are the same, and stderr is empty. **This is not
   an independent validation:** the holdout informed the change.

   | Measure | Before (`6b68e47`) | Now (`867eae9`) | Threshold |
   | --- | --- | --- | --- |
   | Extraction precision | 537/567 (94.7%) | 540/572 (94.4%) | ≥ 95%, below |
   | Extraction recall | 537/546 (98.4%) | 540/546 (98.9%) | ≥ 90% |
   | Evidence attribution | 537/537 (100%) | 540/540 (100%) | ≥ 95% |
   | Duplicate handling | 757/779 (97.2%) | 757/779 (97.2%) | ≥ 95% |
   | Jest recall | 478/481 (99.4%) | 481/481 (100%) | ≥ 85% |
   | Jest precision | 478/500 (95.6%) | 481/505 (95.2%) | — |

4. **twentyhq/twenty:** the 3 missed failures are found, each starting and ending
   exactly on its labelled lines, with all evidence lines covered; the evidence text
   keeps the prefix and the original line numbers. One new diagnostic,
   `jest-console-block`, marks a real `● Console` block that is now readable.
5. **Known limitation, new:** in all 3 logs the `Summary of all failing tests` part
   is chopped into pieces of a few characters, with colour codes split across lines
   (cause unknown). It is not reconstructed. Two pieces are read as malformed
   summary entries (`MCP role`, and a name made of a cut colour code) that match no
   label, so they are scored as **invented**. This is why precision fell from
   537/567 to 540/572: false positives went from 30 to 32. The cut colour code also
   reaches the text output as is; text rendering is not changed here.
6. **Still open, existing findings, not caused by this change:** 6 missed and 8
   invented immich Playwright failures (the `[maintenance] ›` project prefix); 18
   mattermost repeats and the 4 prettier replacement-character entries reported as
   failures (22 duplicates).
7. **What this shows.** The 3 twenty logs are now read as intended. The other 21
   holdout outputs and all 49 development outputs remain byte-identical to their
   previous runs. It does not show general Nx or Jest support: the prefix was
   observed only in these 3 logs, in one colour, and other Nx output styles were
   not checked. Jest recall of 481/481 is on a used holdout; a claim about new logs
   needs a new, independently selected and labelled holdout.

Run records are kept outside the repository, because they contain log text.

### 2026-12-13: Jest summary entries without a project display name, regression check

Recorded after the change. No threshold, label or scoring change. The change answers
the second holdout finding ("Repeats reported as failures"): in 3 mattermost logs a
run's `FAIL` line shows the Jest project's display name before the path
(`FAIL channels src/…`), and the summary's does not (`FAIL src/…`), so no summary
entry merged into its failure. The rule is in the design doc, "Duplicate removal",
"Jest summary", "Project display name"
([failure-evidence-boundaries.md](design/failure-evidence-boundaries.md)). It was
written **after seeing these holdout logs**, so the holdout no longer measures it.

1. **Change:** `c2d67d5` tests and design, `54ad57d` implementation. In the summary
   merge only, and in one direction, a failure's file also matches a summary entry's
   when it ends with a space plus the entry's relative path (with a folder), and the
   text before it is not blank. Same run, same name and identical text are still
   required. Extraction, stored file names and labels are unchanged.
2. **Regression check on the development set**, at `54ad57d`: the 49 `--json`
   outputs are byte-identical to the run at `867eae9`, with the same exit codes,
   empty stderr, and the same score (precision 47/47, recall 47/47, evidence
   47/47). Its only log with a display name, strapi, has no summary.
3. **Regression check on the used holdout**, at `54ad57d`, on the same 24 logs and
   labels. Only the 3 mattermost outputs differ from the run at `867eae9`; the
   other 21 are byte-identical, exit codes are the same, and stderr is empty. All
   18 summary entries merge into their failures; no correct, missed or invented
   result changed. **This is not an independent validation:** the holdout informed
   the change.

   | Measure | Before (`867eae9`) | Now (`54ad57d`) | Threshold |
   | --- | --- | --- | --- |
   | Extraction precision | 540/572 (94.4%) | 540/554 (97.5%) | ≥ 95% |
   | Extraction recall | 540/546 (98.9%) | 540/546 (98.9%) | ≥ 90% |
   | Evidence attribution | 540/540 (100%) | 540/540 (100%) | ≥ 95% |
   | Duplicate handling | 757/779 (97.2%) | 775/779 (99.5%) | ≥ 95% |
   | Jest precision | 481/505 (95.2%) | 481/487 (98.8%) | — |

4. **Known limitation:** the rule assumes the text before the space is a display
   name; a path that itself contains a space cannot be told apart.
5. **Still open, existing findings, not caused by this change:** 6 missed and 8
   invented immich Playwright failures (the `[maintenance] ›` prefix); 2 invented
   twenty summary pieces; 4 prettier replacement-character entries reported as
   failures.
6. **What this shows.** Every threshold now reads "meets" on this holdout, but the
   holdout informed this change and the two before it (Jest title-line form, Nx
   stream prefix). These are regression results on known examples. They do not
   show that the extractor meets the MVP criteria on new logs; that needs a new,
   independently selected and labelled holdout.

Run records are kept outside the repository, because they contain log text.

### 2026-12-13: immich Playwright project name, a labelling error

Recorded after an investigation. **No code, threshold, label or scoring change.** It
answers the third holdout finding ("Playwright project name"): on 2 immich logs no
failure matched, giving 6 missed and 8 invented. The cause is in the labels, not in
the extractor.

1. **What the prefix is.** `[maintenance] ›` is the Playwright project name. The job
   runs `playwright test --project=maintenance`. Playwright's `formatTestTitle` puts
   the project name before the file location when the project has a name (in
   `packages/playwright/src/reporters/base.ts`, `microsoft/playwright` at
   `50b9a9c`). In these logs, the prefix appears as `[maintenance] ›`. The source
   read there showed `>` as the separator, not `›`; why they differ was not
   established, and the conclusion does not depend on it. In both logs the prefix
   appears the same way in all 4 numbered failure headers and in all 4 lines of the
   final `failed` and `flaky` lists. It is not part of the file path.
2. **The extractor keeps it, on purpose.** The project is part of a test's
   identity: the same test can fail in one project and pass in another, so removing
   the name could merge separate results. The extractor keeps it in every Playwright
   log, and the development labels include it (for example
   `[firefox] › tests/…`), where all 7 Playwright failures match. **This is not an
   extractor defect.**
3. **The labels break their own rule.** The holdout's labelling rule, in the label
   sheet and in the `_comment` of `evaluation/labels/holdout-failure-labels.json`,
   is that a Playwright `testName` is `[project] › <file:line:col> › <title>` as in
   the summary list, with the `[project] ›` part only when the log prints one. The
   16 immich labels (8 per log) leave it out. They are 6 certain failures, 2
   ambiguous (`flaky`) observations of one test, and 8 repeat entries from the
   summary lists (6 certain, 2 ambiguous). Immich is the only holdout Playwright log
   that prints a project, so no other label is affected.
4. **The official result is unchanged.** It is the score against the committed labels,
   as in "2026-12-13: Jest summary entries without a project display name", at
   `54ad57d`: precision 540/554 (97.5%), recall 540/546 (98.9%), evidence 540/540
   (100%), duplicate handling 775/779 (99.5%), Playwright recall 59/65.
5. **Diagnostic rescoring, method.** To measure the effect, the same holdout outputs
   from `54ad57d` were scored again with a copy of the labels in which only those 16
   `testName` values start with `[maintenance] ›` and a space. Nothing else changed:
   same outputs, scorer, logs and other labels. **The copy was used only for this
   rescoring; it was not committed and does not replace the committed labels.**
6. **Diagnostic result,** separate from the official one:

   | Measure | Official (committed labels) | Diagnostic (copy) | Threshold |
   | --- | --- | --- | --- |
   | Extraction precision | 540/554 (97.5%) | 546/552 (98.9%) | ≥ 95% |
   | Extraction recall | 540/546 (98.9%) | 546/546 (100%) | ≥ 90% |
   | Evidence attribution | 540/540 (100%) | 546/546 (100%) | ≥ 95% |
   | Duplicate handling | 775/779 (99.5%) | 775/779 (99.5%) | ≥ 95% |
   | Playwright recall | 59/65 | 65/65 | ≥ 85% |

   The 6 certain failures match their labels one to one, by label id. In each, the
   start line is exact and the end is one line earlier (start +0, end −1), because
   the labelled `endLine` is a blank line before the next header; evidence coverage
   is complete. The 2 ambiguous observations are left out, as for any ambiguous
   label, and no longer count as invented. What remains is 2 invented twenty summary
   pieces and 4 prettier entries reported as failures.
7. **Where the omission came from.** It is already in the earliest local labelling
   file for these logs, the Playwright batch CSV that the label sheet and the JSON
   were built from. In that file the test name starts at the file path, which is also
   the content of its "Header name / test file" column. That suggests the name was
   built from the file path rather than copied from the summary line. **This is an
   inference:** how that CSV was produced is not recorded.
8. **Decision.** The labels and the extractor stay as they are. The official score
   stays the official score; the diagnostic figure explains it and does not replace
   it.
9. **For the next holdout.** Before the labels are frozen, an automated check compares
   every Playwright `testName` with the matching line in the raw log's summary list
   and reports any difference. As with every result since the holdout was used, none
   of this is an independent validation; that still needs a new, independently
   selected and labelled holdout.
