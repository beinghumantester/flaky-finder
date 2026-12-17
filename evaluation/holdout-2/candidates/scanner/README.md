# Scanner used for the holdout-2 walk

These scripts produced the version 3 scan recorded in
[`../walk-js-ts.md`](../walk-js-ts.md). They read workflow and package files
only, through the GitHub contents API (`gh api`). They never read runs, jobs or
logs.

| File                | What it does                                                                                       |
| ------------------- | -------------------------------------------------------------------------------------------------- |
| `fetchwf.py`        | `api()` and `file()` helpers; caches fetched files on disk.                                        |
| `fetchwf2.py`       | Strict workflow fetch: only HTTP 404 counts as missing; other errors retry, then stop.             |
| `detail2.py`        | Loads cached workflows; trigger check (`push`, `pull_request`, `merge_group`) and job-name filter. |
| `closure.py`        | The fixed search procedure from `SELECTION.md`; prints one line per position.                      |
| `v3-scan-1-210.txt` | Output of `closure.py` for JS/TS positions 1 to 210.                                               |

Every hit in the scan output was then checked by hand. The decisions are in
the walk records, not here: a scan hit is discovery, not acceptance.

The cache folder is `~/Downloads/flaky-finder-holdout-2-selection-work/`.
Rerunning against live GitHub can give different results if a repository has
changed its files since 2026-12-15.
