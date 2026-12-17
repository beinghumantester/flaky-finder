# Candidate walk: Jest and Playwright

List: [`ordered-js-ts.json`](ordered-js-ts.json) (TypeScript and JavaScript lists merged), from
[`search-snapshot.json`](search-snapshot.json) (taken 2026-12-13T15:00:50Z). Rules:
[`../SELECTION.md`](../SELECTION.md), "Eligibility of a repository" and "Candidate
order", including the dated note of 2026-12-15 (inputs to called workflows). Files
were read on the default branch through `GET /repos/{owner}/{repo}/contents/{path}` and
`GET /repos/{owner}/{repo}/git/trees/HEAD` on 2026-12-14 and 2026-12-15. No run, job or
log was read.

**How the record was made.** The fixed search procedure was run by a script over
positions 1 to 210. Every "hit" it reported was then checked by hand; a hit alone is
only a candidate. Rows marked "rejected" without "hand check" are the procedure's
own result.

**Scan versions.** Version 1 (2026-12-14) is superseded: it read only `run` lines, and
API rate-limit and other temporary errors were recorded as missing files, which
wrongly rejected repositories. Version 2 (2026-12-15) added inputs, strict fetching
(only HTTP 404 counts as missing; other errors stop or mark the repository for a
rescan) and a broad text pre-filter for script files. Version 3 (2026-12-15) fixed a
pattern that missed `jest` called by path (for example `node_modules/.bin/jest`). Up
to and including position 134, version 3 changed no eligibility result: every
repository it reports as a hit there was already a hit in version 2, including
134 expo/expo (both Jest and Playwright hits in both versions). Its output differs
from version 2 at three positions only, none of which changes a decision: 66
career-ops (a version 2 fetch error, now a Playwright hit, rejected by hand), 76
github-readme-stats (a different first matching script, same Jest result) and 99
webpack (a different first matching job, same Jest result). This record is
version 3.

| Pos. | Repository | Decision | Reason or evidence |
| --- | --- | --- | --- |
| 1 | morluto/rea | rejected | Not shown by the procedure: none of its 19 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 2 | freeCodeCamp/freeCodeCamp | excluded | In the exclusion list. |
| 3 | openclaw/openclaw | rejected | Not shown by the procedure: none of its 8 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 4 | nilbuild/developer-roadmap | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 5 | affaan-m/ECC | rejected | Not shown by the procedure: none of its 2 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 6 | deepseek-ai/deepseek-harness | rejected | Hand check: the only chain found (`sandbox.yml` → `scripts/run-gates.ts`) runs `playwright install`, never `playwright test`; its test jobs run Vitest. |
| 7 | react/react | excluded | In the exclusion list (as `facebook/react`, same repository id). |
| 8 | firecrawl/firecrawl | rejected | Not shown by the procedure: none of its 17 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 9 | n8n-io/n8n | excluded | In the exclusion list. |
| 10 | vuejs/vue | rejected | Not shown by the procedure: none of its 4 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 11 | DietrichGebert/ponytail | rejected | Not shown by the procedure: none of its 3 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 12 | trekhleb/javascript-algorithms | **Jest selected 1** | `CI.yml` (push, pull_request) → job `test` → `npm run coverage` → `npm run test -- --coverage` → `test`: `jest`. |
| 13 | microsoft/vscode | **Playwright selected 1** | `component-fixtures.yml` (push, pull_request, merge_group) → job "Playwright Fixture Tests" → in `test/componentFixtures/playwright`: `pnpm exec playwright test`. Also found: `pr.yml` (not used). |
| 14 | CyC2018/CS-Notes | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 15 | stablyai/orca | **Playwright selected 2** | `pr.yml` (pull_request) → job `e2e` → `uses: ./.github/workflows/e2e.yml` → job `e2e` → `pnpm run test:e2e …` → `test:e2e`: `… npx playwright test --config tests/playwright.config.ts …`. |
| 16 | twbs/bootstrap | rejected | Not shown by the procedure: none of its 1 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 17 | clash-verge-rev/clash-verge-rev | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 18 | Snailclimb/JavaGuide | rejected | Not shown by the procedure: none of its 1 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 19 | anthropics/claude-code | rejected | Not shown by the procedure: none of its 1 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 20 | airbnb/javascript | rejected | Not shown by the procedure: none of its 3 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 21 | iptv-org/iptv | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 22 | vercel/next.js | **Jest selected 2** | `build_and_test.yml` (push, pull_request) → job "test unit" → `uses: ./.github/workflows/build_reusable.yml` with `afterBuild: exec node run-tests.js --type unit` → called job runs `${{ inputs.afterBuild }}` → `run-tests.js`: `spawn(jestPath, …)`, `jestPath` = `node_modules/.bin/jest`. Its Playwright matches are Playwright used as a browser library inside Jest tests, which does not count. |
| 23 | yangshun/tech-interview-handbook | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 24 | garrytan/gstack | rejected | Not shown by the procedure: none of its 5 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 25 | excalidraw/excalidraw | rejected | Not shown by the procedure: none of its 1 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 26 | shadcn-ui/ui | rejected | Not shown by the procedure: none of its 4 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 27 | Chalarangelo/30-seconds-of-code | rejected | Not shown by the procedure: none of its 1 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 28 | Leonxlnx/taste-skill | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 29 | earendil-works/pi | rejected | Not shown by the procedure: none of its 3 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 30 | TauricResearch/TradingAgents | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 31 | addyosmani/agent-skills | rejected | Not shown by the procedure: none of its 2 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 32 | nodejs/node | rejected | Not shown by the procedure: none of its 6 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 33 | thedotmack/claude-mem | rejected | Not shown by the procedure: none of its 4 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 34 | paperclipai/paperclip | rejected | Not shown by the procedure: none of its 10 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 35 | immich-app/immich | excluded | In the exclusion list. |
| 36 | mrdoob/three.js | rejected | Not shown by the procedure: none of its 2 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 37 | supabase/supabase | excluded | In the exclusion list. |
| 38 | nexu-io/open-design | **Playwright selected 3** | `ci.yml` (pull_request, merge_group) → job "Playwright critical (…)" → `pnpm -C e2e exec playwright test -c playwright.config.ts … --grep '@critical'`. |
| 39 | google-gemini/gemini-cli | rejected | Not shown by the procedure: none of its 10 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 40 | axios/axios | rejected | Not shown by the procedure: none of its 8 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 41 | tt-a1i/archify | rejected | Not shown by the procedure: none of its 3 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 42 | react/create-react-app | **Jest selected 3** | `build-and-test.yml` (push, pull_request) → job "Integration Tests (…)" → `npm run test:integration` → `jest test/integration`. |
| 43 | microsoft/playwright | excluded | In the exclusion list. |
| 44 | angular/angular | rejected | Not shown by the procedure: none of its 4 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 45 | heygen-com/hyperframes | rejected | Not shown by the procedure: none of its 19 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 46 | ant-design/ant-design | rejected | Not shown by the procedure: none of its 8 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 47 | OpenCut-app/OpenCut | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 48 | mui/material-ui | rejected | Not shown by the procedure: none of its 3 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 49 | tailwindlabs/tailwindcss | rejected | Not shown by the procedure: none of its 1 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 50 | pingdotgg/t3code | rejected | Hand check: the only chain found (`release.yml` → `apps/web/scripts/verify-built-boot.ts`) uses Playwright as a library, not `playwright test`. |
| 51 | Stirling-Tools/Stirling-PDF | rejected | Hand check: the Playwright jobs run tests through `task e2e:…` (a Taskfile), which the procedure does not follow for JavaScript repositories; the step found, `report-flaky-tests.mts`, only reads a report. |
| 52 | Ebony-Vinyl/dsh-our-free-model | rejected | Not shown by the procedure: none of its 2 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 53 | microsoft/Web-Dev-For-Beginners | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 54 | Egonex-AI/Understand-Anything | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 55 | puppeteer/puppeteer | rejected | Hand check: in `packages/ng-schematics/tools/smoke.mjs`, `jest` appears only as a name in a list of runners, not as a call. |
| 56 | louislam/uptime-kuma | **Playwright selected 4** | `auto-test.yml` (push, pull_request) → job `e2e-test` → `npm run test-e2e` → `test-e2e`: `playwright test`. |
| 57 | OpenHands/OpenHands | **Playwright selected 5** | `ci.yml` (push, pull_request) → job `live-e2e` → `npm run test:e2e:live` → `tests/e2e/live/scripts/run-live-e2e.mjs`: spawns `["playwright", "test", …]`. Also found: `mock-llm-e2e.yml`, `windows-install-e2e.yml` (not used). |
| 58 | ryanmcdermott/clean-code-javascript | rejected | No `.github/workflows` directory (HTTP 404). |
| 59 | koala73/worldmonitor | rejected | Not shown by the procedure: none of its 9 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 60 | cheaper-inference/OmniRoute | **Playwright selected 6** | `ci.yml` (push, pull_request, merge_group) → job "E2E Tests (N/9)" → `npx playwright test $(…) --reporter=line,junit`. Its Jest match (`check-test-masking.mjs`) is a check script, not a call to Jest. |
| 61 | modelcontextprotocol/servers | rejected | Not shown by the procedure: none of its 4 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 62 | storybookjs/storybook | rejected | Not shown by the procedure: none of its 5 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 63 | mermaid-js/mermaid | **Playwright reserve 1** | `ci.yml` (push, pull_request, merge_group) → job "Visual baseline" → `pnpm exec playwright test rendering/mmd-snapshots.spec.ts --project chromium`. |
| 64 | sveltejs/svelte | rejected | Not shown by the procedure: none of its 2 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 65 | ChatGPTNextWeb/NextChat | **Jest selected 4** | `test.yml` (push, pull_request) → job `test` → `yarn test:ci` → `test:ci`: `node … $(yarn bin jest) --ci`. |
| 66 | career-ops-hq/career-ops | rejected | Hand check: `test-all.mjs` is the project's own runner; its only Playwright match is the regular expression `/playwright mcp/i`, not `playwright test`. |
| 67 | cloudflare/security-audit-skill | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 68 | lobehub/lobehub | rejected | Not shown by the procedure: none of its 10 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 69 | vitejs/vite | rejected | Not shown by the procedure: none of its 4 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 70 | realworld-apps/realworld | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 71 | ruvnet/ruflo | rejected | Not shown by the procedure: none of its 17 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 72 | toeverything/AFFiNE | excluded | In the exclusion list. |
| 73 | hoppscotch/hoppscotch | rejected | Not shown by the procedure: none of its 1 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 74 | colbymchenry/codegraph | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 75 | coder/code-server | **Jest selected 5** | Eligible for both. Jest: `build.yaml` (push, pull_request) → job "Run unit tests" → `pnpm run test:unit` → `./ci/dev/test-unit.sh` → `./test/node_modules/.bin/jest …`. Playwright: job "Run e2e tests" → `pnpm run test:e2e` → `./ci/dev/test-e2e.sh` → `./node_modules/.bin/playwright test`. Tie rule 4: Jest had fewer selected repositories (4 against 6), so Jest. |
| 76 | anuraghazra/github-readme-stats | **Jest selected 6** | `test.yml` (push, pull_request) → job "Perform tests" → `npm run test` → `test`: `node --experimental-vm-modules node_modules/jest/bin/jest.js --coverage`. |
| 77 | remotion-dev/remotion | rejected | Not shown by the procedure: none of its 9 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 78 | nestjs/nest | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 79 | FortAwesome/Font-Awesome | rejected | No `.github/workflows` directory (HTTP 404). |
| 80 | Fission-AI/OpenSpec | rejected | Not shown by the procedure: none of its 2 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 81 | Eugeny/tabby | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 82 | typicode/json-server | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 83 | juliangarnier/anime | rejected | No `.github/workflows` directory (HTTP 404). |
| 84 | strapi/strapi | excluded | In the exclusion list. |
| 85 | hakimel/reveal.js | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 86 | cline/cline | **Playwright reserve 2** | `ext-vscode-test-e2e.yml` (push, pull_request) → job `e2e` → in `apps/vscode`: `bun run test:e2e` → `test:e2e`: `… && playwright test`. |
| 87 | code-yeongyu/oh-my-openagent | **Playwright reserve 3** | `web-ci.yml` (push, pull_request) → job `e2e` → in `packages/web`: `bun run test:e2e` → `bunx playwright test …`. Playwright is full after this position. |
| 88 | byoungd/up | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 89 | gorhill/uBlock | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 90 | expressjs/express | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 91 | bilawalsidhu/gods-eye-view | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 92 | Mintplex-Labs/anything-llm | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 93 | apache/echarts | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 94 | chartjs/Chart.js | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 95 | meta/docusaurus | rejected | Not shown by the procedure: none of its 8 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 96 | leonardomso/33-js-concepts | rejected | Not shown by the procedure: none of its 1 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 97 | upstash/context7 | rejected | Not shown by the procedure: none of its 1 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 98 | coreyhaines31/marketingskills | rejected | Not shown by the procedure: none of its 1 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 99 | webpack/webpack | **Jest reserve 1** | `test.yml` (push, pull_request) → job `basic` → `yarn test:basic` → `yarn test:base` → `node … node_modules/jest-cli/bin/jest …`. |
| 100 | nocodb/nocodb | **Jest reserve 2** | `jest-unit-test.yml` (push, pull_request) → job `jest-unit-test` → in `packages/nocodb`: `pnpm run test` → `jest --runInBand --forceExit --passWithNoTests`. |
| 101 | tashfeenahmed/freellmapi | rejected | Not shown by the procedure: none of its 1 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 102 | marktext/marktext | not used | Playwright only, and Playwright was full (after position 87). Not hand-checked. |
| 103 | withastro/astro | not used | Playwright only, and Playwright was full. Not hand-checked. |
| 104 | jgraph/drawio-desktop | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 105 | sansan0/TrendRadar | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 106 | makeplane/plane | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 107 | ChromeDevTools/chrome-devtools-mcp | rejected | Not shown by the procedure: none of its 2 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 108 | socketio/socket.io | rejected | Not shown by the procedure: none of its 12 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 109 | resume/resume.github.com | rejected | No `.github/workflows` directory (HTTP 404). |
| 110 | twentyhq/twenty | excluded | In the exclusion list. |
| 111 | reduxjs/redux | rejected | Not shown by the procedure: none of its 4 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 112 | lodash/lodash | not used | Playwright only, and Playwright was full. Not hand-checked. |
| 113 | nuxt/nuxt | rejected | Not shown by the procedure: none of its 6 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 114 | adam-p/markdown-here | rejected | No `.github/workflows` directory (HTTP 404). |
| 115 | jquery/jquery | rejected | Not shown by the procedure: none of its 2 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 116 | agalwood/Motrix | rejected | Not shown by the procedure: none of its 4 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 117 | pmndrs/zustand | rejected | Not shown by the procedure: none of its 4 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 118 | appwrite/appwrite | not used | Playwright only, and Playwright was full. Not hand-checked. |
| 119 | scutan90/DeepLearning-500-questions | rejected | No `.github/workflows` directory (HTTP 404). |
| 120 | h5bp/html5-boilerplate | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 121 | laurent22/joplin | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 122 | remix-run/react-router | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 123 | lyswhut/lx-music-desktop | rejected | Not shown by the procedure: none of its 1 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 124 | TryGhost/Ghost | not used | Playwright only, and Playwright was full. Not hand-checked. |
| 125 | gatsbyjs/gatsby | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 126 | azl397985856/leetcode | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 127 | vuejs/core | rejected | Not shown by the procedure: none of its 8 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 128 | chinese-poetry/chinese-poetry | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 129 | CherryHQ/cherry-studio | rejected | Not shown by the procedure: none of its 7 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 130 | mozilla/pdf.js | rejected | Not shown by the procedure: none of its 3 filter-matching regular-CI jobs reaches `jest` or `playwright test`. |
| 131 | upscayl/upscayl | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 132 | DavidHDev/react-bits | rejected | No `.github/workflows` directory (HTTP 404). |
| 133 | poteto/hiring-without-whiteboards | rejected | No regular-CI workflow has a job whose name matches the filter. |
| 134 | expo/expo | **Jest reserve 3** | Eligible for both; Playwright was full, so Jest. `cli.yml` (push, pull_request) → job `jest-ubuntu` → in `packages/@expo/cli`: `pnpm test:e2e …` → `test:e2e`: `jest --config e2e/jest.config.js`. The scanner's first matching job in `cli.yml` is `install-e2e-debian`; `jest-ubuntu` also qualifies. Both match the job-name filter and run `pnpm test:e2e`, which runs Jest. The selection evidence names `jest-ubuntu`. Jest is full after this position. |

Jest and Playwright are both full after position 134 (6 selected and 3 reserves each);
the walk stops here.
