# Holdout selection

**Status:** draft. It is fixed when this file is committed, **before** any holdout log
is downloaded. After that it changes only by a dated note at the end, with the reason.

**Why a window before the freeze:** these logs are unseen because none of these
repositories was ever looked at and the tool was never tuned on them, not because of
their date. A window that is already closed is reproducible and can be collected now.

The holdout tests whether the extractor generalizes ([MVP contract](../../docs/mvp.md),
"Datasets" and the amendment "step 8 results, fixes, and freeze"). Logs are chosen by
repository, workflow and framework only. No log is looked at, and the tool is not run,
before the labels are committed.

## Fixed points

| Item | Value |
| --- | --- |
| Frozen tool code | `4cd2bf2` |
| Freeze timestamp (UTC) | `2026-12-06T10:49:47Z`, the commit time of `9b0f618`, the amendment that froze it |
| Collection window | Runs **created** from `2026-11-29T10:49:47Z` up to, not including, `2026-12-06T10:49:47Z`: the 7 days before the freeze, already closed |
| Collection date | 2026-12-06, after this file is committed |
| Log retention | 90 days by default; a repository can set a shorter period (1 to 90 days for public repositories), so not every log in the window is guaranteed to be available. Source: GitHub Docs, "Configuring the retention period for … logs in your organization" |

## Eligibility of a repository

A repository is eligible when all of these are shown, from its own files on the default
branch at selection time (evidence below):

1. A workflow file whose job steps invoke the framework (Jest or Playwright).
2. That job's `name` matches the job filter below, so it can be found mechanically.
3. GitHub Actions logs for the repository are public.

**Excluded:** every repository in the development set's collection list, whether or not
it contributed a log: pytest-dev/pytest, pallets/flask, encode/httpx, psf/requests,
aio-libs/aiohttp, home-assistant/core, pandas-dev/pandas, apache/airflow, jestjs/jest,
calcom/cal.com, n8n-io/n8n, grafana/grafana, microsoft/playwright, strapi/strapi,
medusajs/medusa, saleor/saleor, getsentry/sentry, mlflow/mlflow.

Each repository is listed under one framework only, with one workflow file.

## Selected repositories

### Jest

| # | Repository | Workflow → job | Evidence: the command, and what it runs |
| --- | --- | --- | --- |
| 1 | babel/babel | `ci.yml` → `test`, `test-coverage`, and the other `test*` jobs | `node ./node_modules/.bin/jest --ci`; `yarn c8 jest --ci` |
| 2 | facebook/react | `compiler_typescript.yml` → `jest` ("Jest babel-plugin-react-compiler") | `yarn workspace babel-plugin-react-compiler jest` |
| 3 | prettier/prettier | `prod-test.yml` → `test` | `yarn test:production` → `"test:production": "cross-env NODE_ENV=production yarn test"` → `"test": "jest"` (`package.json`) |
| 4 | mattermost/mattermost | `webapp-ci.yml` → `test-platform`, `test-mattermost-redux`, `test-channels` ("test (…)") | in `webapp/channels`, `npm run test-ci -- --config jest.config.channels.js` (and `jest.config.mattermost-redux.js`) → `"test-ci": "cross-env … jest --ci …"` (`webapp/channels/package.json`); `test-platform` runs `npm run test-ci` in the `platform/client`, `platform/components` and `platform/shared` workspaces, each `"test-ci": "… jest --ci …"` |
| 5 | twentyhq/twenty | `ci-server.yaml` → `server-test` | `npx nx run twenty-server:test:ci` → target `test`, command `jest --config ./jest.config.mjs …` (`packages/twenty-server/project.json`) |

### Playwright

| # | Repository | Workflow → job | Evidence: the command, and what it runs |
| --- | --- | --- | --- |
| 1 | freeCodeCamp/freeCodeCamp | `e2e-playwright.yml` → `playwright-run` ("Run Playwright Tests") | `pnpm run playwright:run --project=…` → `"playwright:run": "pnpm -F e2e run playwright:run"` (root `package.json`) → `"playwright:run": "turbo run setup && playwright test"` (`e2e/package.json`, package `@freecodecamp/e2e`) |
| 2 | payloadcms/payload | `main.yml` → `tests-e2e` ("E2E - …") | `pnpm test:e2e:prod:server:run …` → `"pnpm runts ./test/runE2E.ts --prod-server"` (root `package.json`) → `test/runE2E.ts` runs `${playwrightBin} test … -c ${playwrightCfg}`, where `playwrightBin` is `node_modules/.bin/playwright` |
| 3 | toeverything/AFFiNE | `build-test.yml` → `e2e-test` and the other `e2e-*` jobs | `yarn affine @affine-test/affine-local e2e` → `"e2e": "yarn playwright test"` (`tests/affine-local/package.json`) |
| 4 | immich-app/immich | `test.yml` → `e2e-tests-web` ("End-to-End Tests (Web)") | working directory `./e2e`, `pnpm test:web` → `"pnpm exec playwright test --project=web"` (`e2e/package.json`) |
| 5 | supabase/supabase | `studio-e2e-test.yml` → `test` ("E2E tests") | `pnpm e2e` → `"pnpm --prefix e2e/studio run e2e"` (root `package.json`) → `"e2e": "playwright test"` (`e2e/studio/package.json`) |

### Reserve, used in this order only

| Framework | # | Repository | Workflow → job | Evidence |
| --- | --- | --- | --- | --- |
| Jest | R1 | nocodb/nocodb | `jest-unit-test.yml` → `jest-unit-test` | in `./packages/nocodb`, `pnpm run test` → `"test": "jest --runInBand --forceExit --passWithNoTests"` |
| Playwright | R1 | documenso/documenso | `e2e-tests.yml` → `e2e_tests` ("E2E Tests (…)") | `npm run test:e2e -w @documenso/app-tests` → `start-server-and-test … "playwright test …"` (`packages/app-tests/package.json`) |

Considered and not used: formbricks/formbricks (its E2E job also runs Vitest in the
same job); vercel/next.js (no job found whose steps call Jest or Playwright directly);
Budibase/budibase, directus/directus (no workflow job found calling either).

## Collection rules

Based on the development set's `collect.py`, with the changes marked **(changed)**.
Implemented by [`collect_holdout.py`](collect_holdout.py); its checks against a fake
API are in [`test_collect_holdout.py`](test_collect_holdout.py)
(`python3 -I evaluation/holdout/test_collect_holdout.py`).

1. **Runs.** For each selected repository, its selected workflow only **(changed:
   collect.py read all of a repository's runs)**:
   `GET /repos/{owner}/{repo}/actions/workflows/{file}/runs?status=failure&created=<window>&per_page=100`,
   every page read until empty. `status=failure` is the documented filter for runs
   whose conclusion is failure. Each returned run's `created_at` is then checked
   against the exact window (start included, end excluded); the API query is not
   relied on for the boundary. GitHub returns at most 1,000 results for a search
   with `created` or `status`; if a workflow reaches that limit, the collection
   report says so and does not call that workflow's candidate list complete.
2. **Order (changed).** GitHub does not document the order of runs or jobs, so the
   collector sorts them itself: runs by `created_at` ascending (the earliest in the
   window first), ties by run `id`; jobs by job `id` ascending.
3. **Attempt.** The run's `run_attempt` as returned at collection time, its latest
   attempt then, as in collect.py; the attempt actually collected is recorded, so a
   later rerun of the same run cannot change which log is in the set. A rerun is the
   same run, not a new one. Runs that failed and then
   passed on rerun are not collected **(changed: the 3-log cap leaves no room for a
   second kind)**.
4. **Jobs.** The jobs of that exact attempt, from
   `GET /repos/{owner}/{repo}/actions/runs/{run_id}/attempts/{attempt_number}/jobs`,
   so jobs of different attempts are never mixed. Jobs with conclusion `failure`
   whose `name` matches collect.py's filter
   `test|e2e|pytest|jest|playwright|unit|integration|spec` (case-insensitive), at most
   2 per run. **Every job matching the filter is a candidate**, whether or not it
   runs the framework: the evidence above shows that the workflow runs the framework,
   not that every matching job does. For example, Babel's `ci.yml` also has jobs
   named `test262`, "Third-party Parser Tests" and "Test @babel/runtime integrations".
5. **Cap.** At most 3 logs per repository, taken in the order above. Both caps (2 per
   run, 3 per repository) count **successfully downloaded logs** only: a job whose
   download fails, or whose log is too small, too large or not available, does not use
   up a place.
6. **Download.** `GET /repos/{owner}/{repo}/actions/jobs/{job_id}/logs`. This
   returns a redirect URL that expires after 1 minute, so each try requests a fresh
   URL from this endpoint. A failed download is retried twice, 60 seconds apart.
   Kept only if between 500 bytes and 40,000,000 bytes, as in collect.py.
7. **Outcome of every candidate job is recorded**, in order: downloaded, download
   failed, too small, too large, not available, not selected (per-run cap), or not
   selected (repository cap). Every failed workflow run returned for the window (rule 1)
   has its jobs listed, even after the repository cap is reached, so every matching
   failed job appears in the report.
   When both caps apply, the repository cap is recorded. A job that is not downloaded
   is replaced only by the next job in the same order, never by choice.
8. **No log is dropped for its content.** Identical logs are both kept, with their own
   metadata. Strange or unfamiliar formats are kept.
9. **The framework of a failure** is decided by its label, not by the list the
   repository is in. A Playwright failure in a Jest repository counts as Playwright.

## Recorded before the tool runs

- `manifest.json`: per log, file name, repository, workflow, run id, attempt, job id
  and name, head commit, URL, `created_at`, size, and collection outcome.
- `checksums.sha256` of every log. The job-logs endpoint returns plain text (GitHub
  Docs: "a plain text file of logs for a workflow job"). If a download starts with a
  ZIP signature, the collection stops, that file is not saved, and
  `COLLECTION-IN-PROGRESS` stays in place.
- `processed.json`: every repository and workflow collected, by the main or a reserve
  collection, even one that gave no candidate job, so a reserve is never collected twice.
- `COLLECTION-IN-PROGRESS`: present while a collection runs and removed only after
  every record is written. If it is still there, the collection stopped part way and is
  not used.
- `collection-report.md`: every candidate job and its outcome, and the exact API
  queries used.
- Per repository, where identifiable from its files: framework version and reporter.

## Storage

Local only, outside both repositories, never pushed:
`~/Downloads/flaky-finder-holdout-2026-12-06/` with `logs/jest/`, `logs/playwright/`,
`labels/` (empty until collection is complete), and the files above. Raw logs can
hold personal data; the development logs held 115 email-shaped strings.

## Labelling and the reserve list

1. Collect the selected repositories by the rules above.
2. Label every collected log without running the tool. A failed job is only a
   candidate: it may have failed in install, build, lint or another non-test step,
   and then it has no labelled test failure.
3. Count **labelled test failures** per framework, not logs or failed jobs.
4. If Jest or Playwright has fewer than 10, collect that framework's next reserve
   repository by the same rules and window, label it, and count again. Individual logs
   are never added by hand.
5. If a framework still has fewer than 10 labelled test failures after its reserve
   repository, its holdout is marked **insufficient** for a framework-level result.
   The threshold is not lowered and no log is added by hand. Any further expansion
   needs a dated note in this file before the tool is run.
6. Commit the labels, then run the frozen tool once.

## Reporting

Results are reported at three levels, so a weak repository is not hidden by a strong
pooled score:

1. **Overall:** pooled precision, recall, evidence attribution and duplicate handling.
2. **Per framework:** Jest and Playwright separately, with their sample sizes.
3. **Per repository:** failures found, missed and wrongly extracted.

Logs from the same repository are not independent observations. With 5 repositories
per framework, even a perfect score does not prove the extractor generalizes across
Jest or Playwright.

Once the frozen tool has been run on this set, any fix informed by its results means
the set is no longer an untouched holdout for the fixed tool.

## Evidence

Workflow files and the `package.json` / `project.json` / `runE2E.ts` files named above were read
on 2026-12-06 through the GitHub API (`GET /repos/{owner}/{repo}/contents/{path}`, on
the default branch). For each job, the command was followed until it reaches `jest` or
`playwright test`. No run or log was read.

## Dated notes

### 2026-12-06: retry for listing calls

**What happened.** The first collection, at commit `9a41310`, stopped part way: GitHub
returned `HTTP 502` while the collector listed the jobs of a twentyhq/twenty run. It had
reached 4 of the 10 repositories. Downloads were retried (rule 6), but run and job
listings were not. `COLLECTION-IN-PROGRESS` stayed in place, so the folder is not used.
It is kept, renamed to `~/Downloads/flaky-finder-holdout-2026-12-06-partial-1/`, and
none of its logs is opened.

**Change.** Run and job listing calls (rules 1 and 4) are now tried up to 3 times, 60
seconds apart, with the same path and page, only for transient failures: an HTTP 5xx, a
transport error (connection refused or similar, with no HTTP status), or a timeout. Any
other error (for example HTTP 401, 404 or 422), malformed JSON or a missing field stops
the collection at once. If all 3 tries fail, the collection stops as before.

**Unchanged.** The repositories, workflows, window, ordering, caps, job filter,
download rules and thresholds. The whole collection is run again from the start into a
new folder, by the same rules. A run rerun on GitHub since the first attempt is taken at
its latest attempt then (rule 3).

### 2026-12-08: retry for a stream reset

**What happened.** The second collection, at commit `6af49fc`, stopped part way, with
12 Jest logs and 0 Playwright logs. Its error output was not saved, so its cause is not
known. It is kept, renamed to `~/Downloads/flaky-finder-holdout-2026-12-06-partial-2/`.
The third collection, at the same commit, with its output saved, stopped while listing
the jobs of a payloadcms/payload run, with this error from `gh`:
`stream error: stream ID 1; CANCEL; received from peer`. This is a transient failure,
but the retry did not recognise this format, so the collection stopped at once. It had
12 Jest logs and 3 Playwright logs. It is kept, renamed to
`~/Downloads/flaky-finder-holdout-2026-12-06-partial-3/`, with its saved output. No log
in either folder is opened.

**Change.** Errors that start with `stream error: stream ID <number>; ` are now also
treated as transient, so they are tried up to 3 times, 60 seconds apart, with the same
path and page, as the 2026-12-06 note describes. Only this observed format was added.

**Unchanged.** The repositories, workflows, window, ordering, caps, job filter,
download rules, thresholds, the 3-try limit and the 60-second wait. Other errors (for
example HTTP 401, 404 or 422), malformed JSON or a missing field still stop the
collection at once. The whole collection is run again from the start into a new folder,
by the same rules, and no log from a partial folder is reused.

### 2026-12-08: fourth collection stopped by a shutdown

The fourth collection, at commit `dcf5285`, started 2026-12-08T02:37:32Z, was stopped
when the laptop shut down, while it collected payloadcms/payload (12 Jest and 3
Playwright logs). Its output has no error and no exit line. It is kept, renamed to
`~/Downloads/flaky-finder-holdout-2026-12-06-partial-4/`, with its output; no log in it
is opened. Nothing in the collector or the rules changed: the fifth collection runs the
collector as committed in `dcf5285`, from the start, into a new folder.

### 2026-12-08: fifth collection stopped by a GitHub outage

The fifth collection (collector unchanged since `dcf5285`, started
2026-12-08T15:56:20Z) stopped while listing the jobs of a twentyhq/twenty run: the call
returned `gh: Server Error (HTTP 502)` three times, 60 seconds apart, so the retry from
the 2026-12-06 note worked as written and then stopped the collection. The same call
succeeded three times about 20 minutes later. It is kept, renamed to
`~/Downloads/flaky-finder-holdout-2026-12-06-partial-5/`, with its output; no log in it
is opened. Nothing in the collector or the rules changed for the sixth collection.

The counts of failed runs in the window are not fixed between collections:
across the collections whose output was kept, prettier/prettier ranged from 26 to 28
and mattermost/mattermost from 37 to 40. Runs created in the window can still be rerun on GitHub,
which changes their latest attempt and result (rule 3). The collection that completes
is the one used, and its recorded run, attempt and job ids fix the set.

### 2026-12-10: sixth collection stopped; more, shorter retries for listing calls

The sixth collection (collector unchanged since `dcf5285`, started 2026-12-08T16:33:21Z)
stopped the same way as the fifth, on a different twentyhq/twenty run:
`API call failed 3 times: repos/twentyhq/twenty/actions/runs/46466433722/attempts/1/jobs?per_page=100&page=1: gh: Server Error (HTTP 502)`.
It is kept, renamed to `~/Downloads/flaky-finder-holdout-2026-12-06-partial-6/`, with its
output; no log in it is opened.

**Measured on 2026-12-08.** Repeating job listing calls (no logs downloaded):
twentyhq/twenty failed 6 of 30 times with `HTTP 502` (5 of 20 on one run, 1 of 10 on
another), with replies taking 4 to 12 seconds; a babel/babel run failed 0 of 10 times.
So the failures are intermittent, not an outage. With about 700 twentyhq/twenty listing
calls per collection and about 1 in 5 failing, 3 tries in a row fail on about 0.8% of
calls, about 5 to 6 times per collection, so the 2026-12-06 retry cannot reliably finish.

**Change.** Run and job listing calls (rules 1 and 4) are now tried up to 8 times,
10 seconds apart (`LIST_TRIES`, `LIST_WAIT` in the collector). At 1 in 5, 8 failures in a
row is about 1 in 400,000 per call. Which errors are retried is unchanged
(`TRANSIENT_RE`, timeouts); other errors, malformed JSON and a missing field still stop at
once. If all 8 tries fail, the collection stops as before.

**Unchanged.** Downloads (rule 6: 3 tries, 60 seconds apart), the window, repositories,
workflows, caps, sort order, outcomes and every other rule. The seventh collection starts
again from the beginning in a fresh folder.

### 2026-12-10: seventh collection stopped; smaller pages for job listings

The seventh collection (`b938c46`, started 2026-12-10T01:34:58Z) got through all five Jest
repositories, including all 356 twentyhq/twenty runs, then stopped on payloadcms/payload:
`API call failed 8 times: repos/payloadcms/payload/actions/runs/46531059601/attempts/2/jobs?per_page=100&page=1: gh: Server Error (HTTP 502)`.
It is kept, renamed to `~/Downloads/flaky-finder-holdout-2026-12-06-partial-7/`, with its
output; no log in it is opened.

**Measured on 2026-12-10** (job listings only, no logs downloaded). That call failed 6 of
6 times, each after about 12 seconds. Attempt 1 of the same run and another payload run
worked 3 of 3 times. That run attempt has 291 jobs; listing it at 50 per page worked
(10 seconds) and at 20 per page worked (4 seconds). The run-level endpoint
(`/runs/{run_id}/jobs?filter=latest`) also failed at 100 per page and worked at 20. So a
100-job page of a large run is not intermittent: GitHub times out building it, and no
number of retries helps. The twentyhq/twenty failures (replies of 4 to 12 seconds, about
1 in 5 failing) may have the same cause; that is not proven.

**Change.** Job listings (rule 4) now ask for 30 jobs per page (`JOB_PAGE`), GitHub's
default page size (GitHub Docs, "List jobs for a workflow run attempt": `per_page`
default 30, max 100). Every page is still read until an empty page, and jobs are still
sorted by id before any outcome, so the page size changes the number of calls, not the
jobs listed or selected. Run listings (rule 1) stay at 100 per page (`RUN_PAGE`); they
have not failed. The retry from the earlier 2026-12-10 note (8 tries, 10 seconds apart)
stays.

**Unchanged.** Downloads, the window, repositories, workflows, caps, sort order, outcomes
and every other rule. The eighth collection starts again from the beginning in a fresh
folder.
