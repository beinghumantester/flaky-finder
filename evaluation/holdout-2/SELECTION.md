# Holdout 2 selection

**Status:** frozen. It is fixed by the commit that adds this file, **before** any
holdout 2 log is downloaded. After that it changes only by a dated note at the end, with the
reason, and never after the frozen tool has been run on this set.

**Why a second holdout.** The first holdout ([`../holdout/SELECTION.md`](../holdout/SELECTION.md))
has been used: fixes were made because of its results, so it is now a development set
([MVP contract](../../docs/mvp.md), "Datasets"). It also had two weaknesses this
holdout is designed to reduce:

- **Concentration.** One repository supplied most of each framework's failures:
  prettier 452 of 481 Jest failures, AFFiNE 59 of 65 Playwright failures.
- **A labelling error found only after scoring.** The 16 immich labels left out the
  Playwright project name, against the labelling rule (amendment "2026-12-13: immich
  Playwright project name, a labelling error").

And one gap: **pytest has never been measured on unseen logs.**

## What "unseen" means here

- Repositories and workflows are selected from their **workflow and package files
  only**. No run, job or log of a selected repository is looked at during selection.
- Logs are downloaded only after this file is committed.
- A person reads and labels the raw logs. That is required, and allowed.
- **The tool is not run on any holdout 2 log until the labels are committed**, and no
  tool output for these logs is looked at before then.

## Fixed points

| Item | Value |
| --- | --- |
| Frozen tool | Repository commit `2e80d57`. Its tool code is the code of `54ad57d`: the `src/` tree (`68182349a5d7ecc3119498d2b5d0bb371e81b8ee`), `package.json` and `package-lock.json` are identical at both commits; the only file that differs is `docs/mvp.md`. |
| Freeze timestamp (UTC) | `2026-12-13T07:57:27Z`, the commit time of `2e80d57` |
| Collection window | Runs **created** from `2026-12-06T07:57:27Z` up to, not including, `2026-12-13T07:57:27Z`: the 7 days before the freeze, already closed. It overlaps the first holdout's window by about 3 hours; that does not matter, because no repository is in both sets. |
| Frameworks | pytest, Jest, Playwright |
| Repositories | 6 per framework, plus an ordered reserve list per framework |
| Logs | At most 2 per repository, from 2 different runs (different `run_id`) |
| Reserves | 3 per framework, in a fixed order, listed with their evidence below |
| Scorer and contract | Unchanged: `evaluation/score-extraction.ts` and the MVP contract as they are at `2e80d57` |
| Execution record | The single tool run records, as execution metadata (not part of the frozen tool): repository commit, `src/` tree hash, Node and npm versions, operating system and architecture, the install and build commands, the exact command line, and the names of the relevant environment variables with safe values only (the `FLAKY_FINDER_*` variables are unset; no secret or token value is ever recorded). The JSON outputs, the scorer output and their checksums are kept locally. |

**The window is not extended** if it gives too few logs. A shortfall is handled only
by the reserve rules below, and otherwise reported.

## Eligibility of a repository

As in the first holdout, a repository is eligible when all of these are shown, from its
own files on the default branch at selection time:

1. A workflow file whose job steps invoke the framework (pytest, Jest or Playwright),
   followed through scripts until the framework's own command is reached.
2. That job's `name` matches the job filter (collection rule 4).
3. GitHub Actions logs for the repository are public.
4. **The workflow runs as regular CI:** the selected file's own `on:` includes at
   least one of `push`, `pull_request` or `merge_group`; other triggers may be there
   too (for example `push` and `schedule` is eligible). A file whose only triggers are
   others (`workflow_call`, `workflow_dispatch`, `schedule`, …) is not selected,
   because the collector lists runs per workflow file and such a file has no regular
   runs of its own. For a called workflow (rule 5), this is checked on the **calling**
   file, never on the called one, which normally has only `workflow_call`.
5. **Called (reusable) workflows.** When a job of the selected file runs the tests
   through `uses: ./.github/workflows/<called file>`, the evidence chain is: the
   calling file and job, the called file, and the called job's steps followed through
   scripts to the framework command. The calling file is the collection entry point,
   and the evidence must show a test job inside the called file. At selection, the
   calling or the called job's `name` matches the job filter. **At collection only
   the job name that GitHub's jobs API returns counts**, filtered by rule 4 of the
   collection rules like any other; if no returned name matches, the repository
   gives 0 logs for that recorded reason. The filter is never overridden by hand.

**Excluded:** every repository in the development set's collection list, and every
repository selected for the first holdout:

- Development set: pytest-dev/pytest, pallets/flask, encode/httpx, psf/requests,
  aio-libs/aiohttp, home-assistant/core, pandas-dev/pandas, apache/airflow,
  jestjs/jest, calcom/cal.com, n8n-io/n8n, grafana/grafana, microsoft/playwright,
  strapi/strapi, medusajs/medusa, saleor/saleor, getsentry/sentry, mlflow/mlflow.
- First holdout: babel/babel, facebook/react, prettier/prettier,
  mattermost/mattermost, twentyhq/twenty, freeCodeCamp/freeCodeCamp,
  payloadcms/payload, toeverything/AFFiNE, immich-app/immich, supabase/supabase.

Exclusion is by repository, not by name: a repository renamed or moved since then is
still excluded. Checked on 2026-12-14 through `GET /repos/{owner}/{repo}`, which
follows the rename: `facebook/react` is now `react/react`, and `calcom/cal.com` is now
`calcom/cal.diy`; both are excluded.

The first holdout's reserves (nocodb/nocodb, documenso/documenso) and the
repositories it considered and did not use are **allowed**: only their workflow and
package files were read, never a run or a log. They must meet the eligibility rules
again here.

Each repository is listed under one framework only, with one workflow file. A
repository is not chosen or left out because of how well the tool is expected to do
on it.

## Candidate order

Repositories are found by a fixed, mechanical order, not picked by hand, so the choice
stays defensible even if the results are poor. It is a **star-ordered, purposive
sample**, not a representative sample of the projects that use pytest, Jest or
Playwright; the most-starred repositories are mostly large, active projects. Stars are
a selection mechanism, not a measure of project quality or test maturity. The top of
the Python list in particular holds many AI and LLM projects, curated lists and
tutorials; they are walked and recorded like any other repository, and rejected only
by the eligibility rules, never because they look unsuitable.

1. **Snapshot, taken once, before any repository is inspected.** GitHub's repository
   search API (`GET /search/repositories`), sorted by stars, descending:
   - pytest: `language:Python fork:false archived:false`;
   - Jest and Playwright: `language:TypeScript fork:false archived:false` and
     `language:JavaScript fork:false archived:false`, merged and deduplicated.

   Recorded: the UTC time, each exact query, the `total_count` and
   `incomplete_results` the API returns, and every returned repository with its star
   count. The search API returns at most 1,000 results per query, so each list is the
   **top of** the matching repositories, not all of them; the record says so. The
   lists are sorted locally by star count descending, then by full name ascending,
   and each repository keeps its position in its saved list.
2. **Walk in list order.** Excluded repositories are skipped. For each other
   repository, its workflow files and the package or project files they call are read,
   and each command is followed until the framework's own command is reached. A
   repository's language does not make it eligible; only its workflow evidence does.
   Every repository looked at is recorded, with its list position and the reason it
   was accepted or rejected.
   **The same fixed search procedure is used for every repository,** so that how far
   the search goes does not depend on the repository:
   - every workflow file whose own trigger is regular CI (eligibility rule 4), in
     lexical order, and every job in it whose name matches the filter, including
     jobs of a local called workflow (rule 5);
   - every `run` line of those jobs, except installs, `echo` lines and comments;
   - package-manager script names (`npm`, `pnpm`, `yarn`, `bun`) resolved through
     the `package.json` of the root, or of the folder the line names (`cd`,
     `--dir`, `-C`, `--prefix`, `--cwd`, `working-directory`), or, for
     `--filter`, `-F`, `--workspace` or `-w`, of the package whose `name` is the
     one given; followed up to 4 levels of scripts;
   - script files run directly (`node`, `tsx`, `bash`, `sh`, `./….sh`), whose text
     is searched for a call to the framework; for Python, the `Makefile`, `justfile`
     or script the line names, followed the same way.
   - **(added 2026-12-15, see the dated note)** for a job that calls a local
     workflow, a value the calling job passes under `with:` is followed only where
     the called workflow uses that input directly in a `run` line
     (`${{ inputs.<name> }}`); the value is then treated as that `run` line. An
     input the called workflow never uses in a `run` line is not evidence. This
     does not change which jobs are considered: the job-name rule still applies.

   A repository is eligible only if this procedure reaches the framework's own
   command (`pytest`, `jest`, or `playwright test`); otherwise it is rejected as
   "not shown by the procedure". A chain found this way is then checked by hand
   before the repository is accepted. A runner used only as a library by another
   runner (for example Playwright's browser inside Vitest) does not count.
3. **Selection.** For each framework, the first 6 eligible repositories are its
   selected repositories and the next 3 are its reserves, in that order. A framework
   that has 6 selected and 3 reserves takes no more candidates. The walk stops when
   every framework is full.
4. **A repository eligible for both Jest and Playwright** goes to the framework with
   fewer **selected (primary)** repositories so far; if those are equal, to the one
   with fewer reserves; if still equal, to Playwright. A full framework is not
   considered.
5. **A repository with several qualifying workflows** uses the one whose path,
   relative to `.github/workflows/`, comes first in ascending lexical order. The
   other qualifying workflows are recorded, but not used.

The snapshot and the walk record are committed in
[`candidates/`](candidates/), next to this file. They hold only public repository
names, star counts and file references; no run, job or log is read in this step.

## Selected repositories

From the candidate walk. The full evidence chain for each repository, and the reason
for every repository passed over, is in [`candidates/walk-python.md`](candidates/walk-python.md)
and [`candidates/walk-js-ts.md`](candidates/walk-js-ts.md). Reserves are used only in
the order given, and only as "Reserves and shortfall" allows.

### pytest

| Role | Pos. | Repository | Workflow → job | Reaches |
| --- | --- | --- | --- | --- |
| Selected 1 | 4 | vinta/awesome-python | `ci.yml` → `test` | `make test` → `uv run pytest website/tests/` |
| Selected 2 | 6 | NousResearch/hermes-agent | `ci.yaml` → "Python tests" → `tests.yml` | `just test-all` → `scripts/run_tests.sh` → `python -m pytest <file>` |
| Selected 3 | 8 | yt-dlp/yt-dlp | `challenge-tests.yml` → "Challenge tests" | `devscripts/run_tests.py` → `pytest …` |
| Selected 4 | 10 | microsoft/markitdown | `tests.yml` → `ocr-tests` | `pytest` |
| Selected 5 | 12 | Significant-Gravitas/AutoGPT | `classic-autogpt-ci.yml` → `test` | `poetry run pytest …` |
| Selected 6 | 13 | huggingface/transformers | `add-model-like.yml` → "Add new model like template tests" | `python -m pytest …` |
| Reserve 1 | 14 | AUTOMATIC1111/stable-diffusion-webui | `run_tests.yaml` → "tests on CPU with empty model" | `python -m pytest …` |
| Reserve 2 | 15 | nextlevelbuilder/ui-ux-pro-max-skill | `tests.yml` → `pytest` | `python3 -m pytest …` |
| Reserve 3 | 16 | langgenius/dify | `db-compatibility-matrix.yml` → "PostgreSQL N Integration" | `uv run --project api pytest …` |

### Jest

| Role | Pos. | Repository | Workflow → job | Reaches |
| --- | --- | --- | --- | --- |
| Selected 1 | 12 | trekhleb/javascript-algorithms | `CI.yml` → `test` | `npm run coverage` → `jest` |
| Selected 2 | 22 | vercel/next.js | `build_and_test.yml` → "test unit" → `build_reusable.yml` | input `afterBuild` → `run-tests.js` → `node_modules/.bin/jest` |
| Selected 3 | 42 | react/create-react-app | `build-and-test.yml` → "Integration Tests (…)" | `npm run test:integration` → `jest test/integration` |
| Selected 4 | 65 | ChatGPTNextWeb/NextChat | `test.yml` → `test` | `yarn test:ci` → `$(yarn bin jest) --ci` |
| Selected 5 | 75 | coder/code-server | `build.yaml` → "Run unit tests" | `pnpm run test:unit` → `test-unit.sh` → `jest` |
| Selected 6 | 76 | anuraghazra/github-readme-stats | `test.yml` → "Perform tests" | `npm run test` → `jest.js --coverage` |
| Reserve 1 | 99 | webpack/webpack | `test.yml` → `basic` | `yarn test:basic` → `jest-cli/bin/jest` |
| Reserve 2 | 100 | nocodb/nocodb | `jest-unit-test.yml` → `jest-unit-test` | `pnpm run test` → `jest …` |
| Reserve 3 | 134 | expo/expo | `cli.yml` → `jest-ubuntu` | `pnpm test:e2e` → `jest --config e2e/jest.config.js` |

### Playwright

| Role | Pos. | Repository | Workflow → job | Reaches |
| --- | --- | --- | --- | --- |
| Selected 1 | 13 | microsoft/vscode | `component-fixtures.yml` → "Playwright Fixture Tests" | `pnpm exec playwright test` |
| Selected 2 | 15 | stablyai/orca | `pr.yml` → `e2e` → `e2e.yml` | `pnpm run test:e2e` → `npx playwright test …` |
| Selected 3 | 38 | nexu-io/open-design | `ci.yml` → "Playwright critical (…)" | `pnpm -C e2e exec playwright test …` |
| Selected 4 | 56 | louislam/uptime-kuma | `auto-test.yml` → `e2e-test` | `npm run test-e2e` → `playwright test` |
| Selected 5 | 57 | OpenHands/OpenHands | `ci.yml` → `live-e2e` | `npm run test:e2e:live` → `["playwright", "test", …]` |
| Selected 6 | 60 | cheaper-inference/OmniRoute | `ci.yml` → "E2E Tests (N/9)" | `npx playwright test …` |
| Reserve 1 | 63 | mermaid-js/mermaid | `ci.yml` → "Visual baseline" | `pnpm exec playwright test …` |
| Reserve 2 | 86 | cline/cline | `ext-vscode-test-e2e.yml` → `e2e` | `bun run test:e2e` → `playwright test` |
| Reserve 3 | 87 | code-yeongyu/oh-my-openagent | `web-ci.yml` → `e2e` | `bun run test:e2e` → `bunx playwright test …` |

**Note for collection.** A job is collected only when GitHub's jobs API returns a
failed job whose name matches the filter (collection rule 4); the job named above is
the selection evidence, not the only job that may be collected. Some selected
workflows run their test jobs only on some events (for example OpenHands `live-e2e`
runs on pushes to `main`); that is not part of the eligibility rules and is left to
the collection outcome.

## Collection rules

These are the effective rules, in full. They are the first holdout's rules with its
dated retry and page-size changes, and with the changes marked **(changed)**. The
collector is a copy of the first holdout's collector in this folder, with its own
tests.

1. **Runs.** For each repository, its selected workflow only:
   `GET /repos/{owner}/{repo}/actions/workflows/{file}/runs?status=failure&created=<window>&per_page=100`,
   every page read until empty. Each returned run's `created_at` is then checked
   against the exact window (start included, end excluded). If a workflow reaches
   GitHub's limit of 1,000 results for such a search, the report says so and does
   not call that candidate list complete.
2. **Order.** Runs by `created_at` ascending, ties by run `id`; jobs by job `id`
   ascending. The collector sorts them itself.
3. **Attempt.** The run's `run_attempt` as returned at collection time is the one
   collected, and it is recorded. A rerun is the same run: **two attempts of one
   `run_id` are never two runs (changed: stated explicitly).** Runs that failed and
   then passed on rerun are not collected.
4. **Jobs (changed).** The jobs of that exact attempt
   (`GET /repos/{owner}/{repo}/actions/runs/{run_id}/attempts/{attempt_number}/jobs`,
   30 per page), with conclusion `failure` and a `name` matching
   `test|e2e|pytest|jest|playwright|unit|integration|spec` (case-insensitive). At most
   **1** downloaded log per run, so a repository's 2 logs have 2 different `run_id`
   values. Every matching job is a candidate, whether or not it runs the framework.
5. **Cap (changed).** At most **2** downloaded logs per repository. Both caps count
   successfully downloaded logs only.
6. **Download.** `GET /repos/{owner}/{repo}/actions/jobs/{job_id}/logs`, a fresh
   redirect URL for each try; 3 tries, 60 seconds apart. Kept only if between 500 and
   40,000,000 bytes. A download that starts with a ZIP signature stops the
   collection.
7. **Retries for listing calls.** Run and job listings are tried up to 8 times, 10
   seconds apart, on HTTP 5xx, a connection failure, or a stream reset. Each retry is
   recorded.
8. **Every candidate's outcome is recorded**, in order: downloaded, download failed,
   too small, too large, not available, not selected (per-run cap), not selected
   (repository cap). A job that is not downloaded is replaced only by the next job in
   the same order, never by choice.
9. **No log is dropped for its content.** Identical logs are both kept.
10. **The framework of a failure** is decided by its label, not by the list the
    repository is in.

**Recorded by the collection,** before the tool runs: the collector's commit; for
every log, the repository, workflow id, file and name, job id and name, `run_id`,
`run_attempt`, head commit SHA, the job's configured runner labels and runner name
exactly as the jobs API returns them (kept apart from the actual OS or image, which
is recorded only if the API gives it, and otherwise as unknown, never inferred from
labels),
URL, `created_at`, size and SHA-256 checksum; every candidate job and its outcome;
every retry; the exact API queries; which repositories and reserves were collected,
including those that gave nothing; and a `COLLECTION-IN-PROGRESS` marker, removed
only when every record is written. A folder that still has it is not used.

## Reserves and shortfall

Decided before collection. Reserves exist for **collection problems only**, never to
reach a number of failures.

1. **Three ordered reserves per framework** are selected, with their evidence, before
   collection. The number is an operational limit, not a statistical one, and it does
   not guarantee enough data.
2. **When a reserve is used.** A selected repository is replaced by its framework's
   next unused reserve, in list order, collected by the same rules, only when the
   frozen rules give it **0 kept logs** for one of these reasons, each recorded:
   - no failed run of its workflow in the window;
   - no failed job matching the job filter in those runs;
   - every matching job's log is reported not available by GitHub (HTTP 404 or 410);
   - every downloaded log is outside the size limits (under 500 or over 40,000,000
     bytes). Such a log is not kept and does not count as a kept log.

   This depends only on the collection outcome, not on log content.
3. **Infrastructure failures stop the collection; they never trigger a reserve.** If
   a listing call or a download still fails after its retries (HTTP 5xx, a
   connection failure, a stream reset, or anything not listed above), the
   collection stops, the folder keeps its `COLLECTION-IN-PROGRESS` marker and is not
   used, and the cause is investigated and recorded in a dated note before the next
   collection.
4. **When a reserve is not used.** A repository that gives 1 or 2 logs is kept, even
   if those logs hold few or no test failures. Such a repository is reported with its
   counts and `n/a` for any rate whose denominator is 0. No reserve is collected
   because of a low failure count, before or after labelling.
5. **Shortfall.** If a framework's reserves are used up and it still has fewer than 6
   repositories with logs, the shortfall is reported. The window is not extended and
   no log or repository is added by hand. Any further step needs a dated note in this
   file before the tool is run.
6. Reserve repositories are labelled and checked exactly like the others, and none is
   chosen by tool results.

## Labelling

As the MVP contract says ("What is labelled"), and as in the first holdout:

1. Label **every** failure in every collected log, however many there are. There is
   no first-N rule.
2. Labels are made without running the tool on these logs and without seeing its
   output.
3. A failed job is only a candidate: it may have failed outside the tests, and then it
   has no labelled test failure. Such logs are recorded as out of scope, by kind.
4. Names follow the runner's own summary list exactly, including the Playwright
   `[project] ›` part when the log prints one.

## Label check

Built because of the immich labelling error. **It must exist, be tested and be
committed before labelling starts**, and it does not change after that except by a
dated note made before any label is checked with it.

It keeps three things apart:

- **Test identity:** which test, as the runner prints it in full, including the
  Playwright `[project] ›` part where the log prints one.
- **Representation:** where that identity appears in the raw log. Each runner has its
  own kinds, fixed before labelling:

  | Runner | Failure section (one primary label each) | Repeated report (a `repeatOf` label each) |
  | --- | --- | --- |
  | pytest | a `___ <test> ___` section under `FAILURES` or `ERRORS` | a `FAILED` or `ERROR` line in the short test summary |
  | Jest | a `● <title>` block, or a title-line failure, under a `FAIL` line | the same block again under "Summary of all failing tests" |
  | Playwright | a numbered header `N) <identity>`; its `Retry #N` parts belong to it | a line under `N failed` or `N flaky` |

- **Label observation:** what the person labelled: a certain failure, an ambiguous
  observation, or a repeated report.

What it checks, per log:

1. **Identity.** Each label's `testName` is exactly the identity printed at its
   `startLine`.
2. **Coverage.** Every failure section and every repeated report it finds has exactly
   one label starting on that line, of the matching kind (primary or `repeatOf`). A
   failure left out of the labels is found this way, not only a wrong name.
3. **Multiplicity, by representation.** Each repeated report's `repeatOf` points to
   a primary label with the same identity. Retries inside one Playwright section are
   not separate failures. When the same identity has several failure sections, or
   repeated reports cannot be paired one to one, it is reported for a person to
   decide, never passed by counting names.
4. **Ambiguity.** A `flaky` entry, and every `ambiguous` label, is listed for review
   separately, not as an error.

Each finding has its own outcome, never one generic failure: `PASS`,
`IDENTITY_MISMATCH`, `UNLABELLED_SECTION`, `UNLABELLED_REPEAT`,
`LABEL_WITHOUT_SOURCE`, `REPEAT_UNPAIRED`, `AMBIGUOUS_FOR_REVIEW`, and
`MANUAL_REVIEW_REQUIRED`. A log needing manual review is **not** counted as passing
the check.

**`MANUAL_REVIEW_REQUIRED` covers partial parsing too,** not only a log with nothing
recognised. A log gets it when any of these holds:

- it finds no usable failure section or summary;
- a section or summary line looks like a failure representation (for example a
  `FAIL` line, a `●` line, a `N) ` header, a `___ ` section line, or a `FAILED`
  line) but cannot be read as one of the kinds in the table above;
- the runner's own count (pytest's `N failed`, Jest's `Tests: N failed`,
  Playwright's `N failed` and `N flaky`) differs from the number of sections or
  summary entries it found;
- a label's lines fall where it found no section or summary entry.

So a log with five sections read correctly and a sixth it could not read is never
`PASS`.

Rules for the check itself:

1. **It reports only. It never changes a label.** A person resolves each finding,
   and the resolution is recorded in the label notes.
2. **Independent of the extractor.** Its own parsing, in its own file; it does not
   import or reuse code from `src/`, so a parsing mistake in the tool cannot hide the
   same mistake in the labels.
3. **Its own tests,** with fixtures for each outcome above, including repeated
   entries, retries, flaky entries and logs without a summary; a log where some
   sections are read and one is deliberately malformed or unfamiliar, which must give
   `MANUAL_REVIEW_REQUIRED`; and a fixture reproducing the immich project-name
   omission, which it must report.
4. **Narrow on purpose.** It reads only the representations in the table above. It is
   not a general parser for CI output; anything else is manual review.

## Reporting

Decided before collection. Every rate is given with its numerator and denominator,
and the number of repositories and logs behind it.

1. **Overall, pooled (primary):** precision, recall, evidence attribution, duplicate
   handling, over every eligible labelled failure from every framework. It is a
   pooled result over the observations collected, dominated by whichever framework
   has the most failures; it is not evidence that each framework is well covered.
2. **Per framework:** precision, recall and evidence attribution for pytest, Jest and
   Playwright, for example `recall 94/120 (78.3%), 6 repositories, 12 logs`.
   Reporting states, using the MVP contract's existing rule unchanged:
   - `no data`: no eligible labelled failure;
   - `sample too small to decide`: fewer than 10 labelled failures (contract,
     "Per framework"); the rates are still shown, with their counts;
   - otherwise the rates, with their counts, and the contract's threshold decision.

   No new minimum is added. A small sample is described as small.
3. **Per repository:** logs, labelled failures, matched, missed, invented, precision
   and recall; `n/a` for a rate whose denominator is 0.
4. **Per log:** labelled failures in each log, so a single large log is visible.
5. **Macro-averages (secondary):** the mean of per-repository recall over repositories
   with at least 1 labelled certain failure, and of per-repository precision over
   repositories with at least 1 extracted failure, each with the number of
   repositories it covers. Also, if it can be computed from the scorer's output
   without changing the scorer, a framework-balanced figure: the mean of the three
   per-framework macro-averages, with any framework that has no data named.
6. **Counts:** logs with no eligible failure, out-of-scope logs by kind,
   unrecognised-format logs, missed and invented failures, ambiguous labels left out,
   and label-check findings by outcome.

The per-repository, per-log and macro figures come from a small reporting script that
reads the scorer's `--json` output. It is written and committed before the tool is
run, and it does not change how anything is scored.

**What a result can claim.** This is a purposive sample: public GitHub repositories
with public Actions logs, chosen by workflow and framework, in one 7-day window,
through a job-name filter. A result here is evidence of **cross-repository
generalisation within this selected public GitHub Actions sample**. It is not
evidence for private repositories, other CI systems, other frameworks, or the wider
CI ecosystem, and passing the thresholds is not proof of production readiness. Logs
from the same repository, workflow, commit or test suite are correlated: a different
`run_id` is not proof of independence.

## Order

1. This file, with the repositories and evidence (step 1b), committed.
2. The collector and its tests, committed.
3. The label check and its tests, and the reporting script, committed.
4. Collection, started from the user's own terminal.
5. Labelling; the label check; each report resolved by a person; labels committed.
6. The frozen tool run once; scoring; reporting; a dated amendment in `docs/mvp.md`.

## Storage

Local only, outside the repository, never pushed:
`~/Downloads/flaky-finder-holdout-2-2026-12-13/`, with `logs/pytest/`, `logs/jest/`,
`logs/playwright/`, `labels/`, and the collection records. Raw logs may contain
personal data.

## Dated notes

### 2026-12-15: commands passed as inputs to a called workflow (before this file was committed)

**What happened.** During the walk of the Jest and Playwright list (positions 1 to 210
scanned), some repositories were seen to run their tests through a local called
workflow that receives the test command as an input: the calling job passes it under
`with:` (for example `afterBuild: <command>`), and the called workflow runs
`${{ inputs.afterBuild }}`. The procedure as first written read only `run` lines, so
it could not see such a command.

**Earlier wording,** kept for the record: the procedure's steps were the four bullets
in "Candidate order", step 2, ending with "script files run directly …"; it had no
rule for inputs.

**Change.** A fifth bullet, marked "added 2026-12-15": a `with:` value is followed only
when the called workflow uses that input directly in a `run` line, and is then treated
as that line. Verified as: calling job's `with:` value → `${{ inputs.<name> }}` in a
`run` line of the called job → the framework's own command, then checked by hand. An
input used only elsewhere (for example through `env:`) is not followed.

**Scope.** Every position scanned so far, 1 to 210 of the Jest and Playwright list, is
scanned again with the changed procedure; the first scan's records are kept,
marked as version 1. The pytest walk is not affected: none of its accepted or
rejected repositories depended on an input.

**Unchanged.** The search queries, the snapshot and its order, the exclusions, the job
filter, the trigger rule, the tie rules, and the numbers of selected and reserve
repositories.

### 2026-12-17: how the collector applies the rules (before any log was downloaded)

These are **operational interpretations of the rules already frozen above**. The
sample, the eligibility rules, the window, the order, the caps and the reserve
conditions are unchanged.

1. **API rate limits.** A rate-limit answer (HTTP 403 or 429 that GitHub marks as a
   rate limit, primary or secondary) is not a result and not a failed try. It never
   counts as a missing run, job or log, and never leads to a reserve. The collector
   records the answer and its rate-limit headers, waits as GitHub says (`retry-after`;
   otherwise `x-ratelimit-reset` when `x-ratelimit-remaining` is 0), and makes the same
   call again. If the headers do not say how long to wait, if the wait is over 3,700
   seconds, or after 5 pauses on one call, it halts and can be resumed by hand. Source:
   GitHub Docs, "Rate limits for the REST API".
2. **Interrupted is not stopped.** A collection that was only interrupted (by the user,
   a restart, or a rate limit) may be resumed in the same folder: saved results are
   reused, never asked for again, and recorded failed tries still count. It must be the
   same collector, `selection.json` and `SELECTION.md`, checked by checksum.
   **An answer is reusable only after its result is saved in the journal.** If the
   process ends between receiving an answer and saving it, that answer is lost and the
   request is made again on resume. GitHub may then answer differently, for example
   with a new `run_attempt` after a rerun; the saved answer is the one that counts, and
   the record lists every request repeated for this reason. A collection that **stopped** on a failure (reserve
   rule 3), a ZIP archive or an unexpected answer is never resumed and not used.
3. **Failed downloads.** Collection rule 8 lists "download failed" as an outcome, and
   reserve rule 3 says that such a failure stops the collection. Both apply: after the
   third failed try the outcome and the tries are recorded, then the collection stops.
   No next job and no reserve is tried.
4. **Reserves are used in the same run,** right after the repository they replace, so
   nobody decides it by hand. Each use is recorded with the replaced repository, the
   reason and the reserve. If some logs are not available and all others are outside the
   size limits, the recorded reason is the size limits.
5. **`selection.json`** holds the selected repositories, reserves and window for the
   collector to read. This file stays the specification; a test checks that the two agree.
   The collector starts only if it, `selection.json`, this file and everything in
   `candidates/` are committed and the same as on GitHub's current `master`, and
   `selection.json` has the checksum written in the collector. The checksums of the three
   files and git's tree hash of `candidates/` are recorded.
6. **Operating system.** GitHub's jobs API has no field for it, so it is always recorded
   as unknown.

### 2026-12-17: how the label check applies its rules (before any log was downloaded)

A **clarification of label validation**. It changes nothing in the repository selection,
the collection rules, the scorer or the thresholds. The check's rules above are kept as
first written; where this note is more exact, the note applies.

1. **Identity.** Rule 1 says that `testName` is exactly the identity printed at
   `startLine`. The earlier label sets show that only Playwright prints the whole name
   there. A pytest section prints `TestClass.test_x` and a Jest block only the title; the
   file is printed elsewhere. So the check compares each part with the place that prints
   it, and reports each part on its own:
   - Playwright: `testName` with the whole header, including `[project] ›`, and
     `headerName` with the title in it;
   - pytest: `headerName` with the section header, the test part of `testName` with the
     same header, and the whole `testName` with a short test summary entry;
   - Jest: `headerName` and the title part of `testName` with the printed title, and the
     file part with the `FAIL` line above it.

   If the log does not print the file anywhere, the label is `MANUAL_REVIEW_REQUIRED`.
2. **Repeats that the table does not list,** such as a pytest section printed again or a
   `##[error]` annotation, are not added to the table. The check reports them with their
   lines and the log needs manual review.
3. **Lines known not to be failures:** Jest's `● Console` and `● … Warning`, and
   pytest-cov's `coverage:` heading. Any other line that looks like a failure and cannot
   be read is reported.
4. **Flaky tests, pytest collection errors and Jest suites that failed to run** are always
   listed as `AMBIGUOUS_FOR_REVIEW`, whatever their label says.
5. **Resolutions** are written in `label-check-resolutions.json`: finding id, log, type,
   label ids (exactly the finding's own), resolution (`accepted`, `corrected` or `excluded`)
   and reason. An `excluded` finding is refused unless each of its labels is now
   `ambiguous`; a finding about a whole log has no labels and may be excluded with a
   reason. This replaces the label notes as the place for them, because some findings are
   about a whole log. The first output of the check is kept unchanged. The report is refused while a finding has
   no resolution, and no finding changes a score.
6. **A summary entry with no failure section of the same test in the log** is that test's
   first report, as `LABELLING.md` says; the check reads it so. "Same test" means the same
   test name and, for Jest, the same test file, with or without a project name before the
   path. Only sections the check can read count; a log with sections it cannot read is
   already sent to manual review. Where a run has no failure section at all, the runner's
   count is compared with its summary entries only.
7. **Labelling rules** are in [`LABELLING.md`](LABELLING.md). Rules marked "(new)" there
   had no earlier decision.
8. **Trial on used data.** Before this note was committed, the check was run on the
   development set and the first holdout (49 and 24 logs), whose labels were not changed.
   It reported all 16 immich labels without their project name, and no other identity
   mismatch. Two faults in the check were found and corrected: a Playwright title with line
   breaks ended the list early, and a Jest summary entry was not joined to its section when
   only one of the two `FAIL` lines printed a project name (3 mattermost logs). The trial also showed that 8 mattermost labels start at the
   `FAIL` line and not at the `●` line, against the first holdout's own labelling rule;
   they stay as they are.

### 2026-12-18: the first collection stopped on a download time limit

1. **What happened.** The first collection, started on 2026-12-18 in
   `~/Downloads/flaky-finder-holdout-2-2026-12-13/`, stopped at 03:26:45 UTC under
   "Reserves and shortfall" rule 3. The log of yt-dlp/yt-dlp job 146027763969 (pytest,
   Selected 3) timed out on all 3 download tries, each limited to 120 seconds. It had
   kept 3 logs before that (AUTOMATIC1111/stable-diffusion-webui 1, NousResearch/hermes-agent 2).
2. **Cause.** The job's details and the response headers of its log, read without
   downloading the log, show a normal answer from GitHub (redirect, then HTTP 200) and a
   plain-text log of 32,482,986 bytes, inside the 500 to 40,000,000 bytes of rule 6. The
   120-second limit was a choice in the collector, not a frozen rule, and was too short for
   a log of that size on this connection.
3. **Change.** Each download try may now take up to 900 seconds, enough for a
   40,000,000-byte log at about 45 KB/s. Listing calls keep their 60 seconds. Rule 6
   (3 tries, 60 seconds apart, the size limits) and every other rule are unchanged.
4. **The stopped folder** keeps its `COLLECTION-IN-PROGRESS` marker and is not used; no
   log from it is labelled or scored. The new collection starts in a new, empty folder
   with the same window, repositories, reserves and order.
