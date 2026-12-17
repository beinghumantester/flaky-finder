# Candidate walk: pytest

List: [`ordered-python.json`](ordered-python.json), from
[`search-snapshot.json`](search-snapshot.json) (taken 2026-12-13T15:00:50Z). Rules:
[`../SELECTION.md`](../SELECTION.md), "Eligibility of a repository" and "Candidate
order". Workflow and script files were read on the default branch through
`GET /repos/{owner}/{repo}/contents/{path}` on 2026-12-14 (workflow files fetched from
02:38Z to 02:40Z). No run, job or log was read. On 2026-12-15 the cached files were
re-checked against each repository's workflow listing with a strict fetch (only HTTP
404 counts as missing): positions 1 to 16 were complete, and the three "no
`.github/workflows` directory" results are real HTTP 404 responses.

"Regular CI" means the file's own `on:` includes `push`, `pull_request` or
`merge_group` (eligibility rule 4). The job filter is
`test|e2e|pytest|jest|playwright|unit|integration|spec`, case-insensitive.

| Pos. | Repository | Decision | Reason or evidence |
| --- | --- | --- | --- |
| 1 | public-apis/public-apis | rejected | The only regular-CI test job (`test_of_validate_package.yml`, "Run tests of validate package") runs `python -m unittest discover tests/`, not pytest. |
| 2 | EbookFoundation/free-programming-books | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 3 | donnemartin/system-design-primer | rejected | No `.github/workflows` directory. |
| 4 | vinta/awesome-python | **selected 1** | `ci.yml` (push, pull_request) → job `test` → `make test` → `Makefile` target `test`: `uv run pytest website/tests/ -v`. |
| 5 | practical-tutorials/project-based-learning | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 6 | NousResearch/hermes-agent | **selected 2** | `ci.yaml` (push, pull_request) → job "Python tests" → `uses: ./.github/workflows/tests.yml` → job "Run tests (N/6)" → `just test-all` → `justfile` `test-all`: `scripts/run_tests.sh` → `scripts/run_tests_parallel.py` → `scripts/run_tests_launch.py`: `[sys.executable, "-m", "pytest", str(file), *pytest_args]`. First qualifying file in lexical order; others with matching jobs: `docker.yml`, `label-rerun.yml`, `windows-install-update-e2e.yml`, `windows-venv-e2e.yml` (not used). |
| 7 | TheAlgorithms/Python | rejected | pytest is run (`build.yml`, `project_euler.yml`), but no job in a regular-CI file has a name matching the filter (rule 2). |
| 8 | yt-dlp/yt-dlp | **selected 3** | `challenge-tests.yml` (push, pull_request) → job "Challenge tests" → `python ./devscripts/run_tests.py test/test_jsc -k download` → `devscripts/run_tests.py`: `arguments = ['pytest', '-Werror', '--tb=short', …]`, run with `subprocess.call`; it falls back to `unittest` only if no `pytest` executable is found, and the job first installs `bundle/requirements/test.txt`. First in lexical order; `core.yml`, `quick-test.yml` also qualify (not used). |
| 9 | anthropics/skills | rejected | No `.github/workflows` directory. |
| 10 | microsoft/markitdown | **selected 4** | `tests.yml` (pull_request) → job `ocr-tests` → `pytest`; job `mcp-tests` → `pytest`. |
| 11 | 521xueweihan/HelloGitHub | rejected | No `.github/workflows` directory. |
| 12 | Significant-Gravitas/AutoGPT | **selected 5** | `classic-autogpt-ci.yml` (push, pull_request) → job `test` → `poetry run pytest -vv …`. First in lexical order; `classic-autogpt-docker-ci.yml`, `classic-forge-ci.yml`, `local-executor-ci.yml`, `platform-backend-ci.yml` and others also have matching jobs (not used). |
| 13 | huggingface/transformers | **selected 6** | `add-model-like.yml` (push) → job "Add new model like template tests" → `python -m pytest -n 2 --dist=loadfile -s --make-reports=tests_new_models tests/bert_new/test_modeling_bert_new.py`. First in lexical order. |
| 14 | AUTOMATIC1111/stable-diffusion-webui | **reserve 1** | `run_tests.yaml` (push, pull_request) → job "tests on CPU with empty model" → `python -m pytest -vv --junitxml=test/results.xml … test`. |
| 15 | nextlevelbuilder/ui-ux-pro-max-skill | **reserve 2** | `tests.yml` (push, pull_request) → job `pytest` → `python3 -m pytest .claude/skills -v`. |
| 16 | langgenius/dify | **reserve 3** | `db-compatibility-matrix.yml` (pull_request, also schedule, workflow_call, workflow_dispatch) → job "PostgreSQL N Integration" → `uv run --project api pytest …`. First in lexical order. |

pytest is full after position 16 (6 selected, 3 reserves); the walk stops here for
this list.
