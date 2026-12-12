import { test } from "node:test";
import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import {
  closeSync,
  existsSync,
  mkdtempSync,
  openSync,
  readdirSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { cleanLog } from "../src/log-cleaning.js";

// End-to-end: runs the real CLI in a child process, so argument parsing,
// exit codes and stdout shape are tested exactly as a CI step would see them.
function cli(...args: string[]) {
  return cliWithEnv({}, ...args);
}

function cliWithEnv(env: Record<string, string>, ...args: string[]) {
  const result = spawnSync(process.execPath, ["--import", "tsx", "src/cli.ts", ...args], {
    encoding: "utf8",
    env: { ...process.env, FLAKY_FINDER_API_KEY: "", FLAKY_FINDER_RULES_FILE: "", ...env },
  });
  return { code: result.status, stdout: result.stdout, stderr: result.stderr };
}

test("--version prints the package.json version", () => {
  const { code, stdout } = cli("--version");
  assert.equal(code, 0);
  assert.equal(stdout.trim(), JSON.parse(readFileSync("package.json", "utf8")).version);
});

test("--help prints usage and exits 0; no arguments prints usage and exits 2", () => {
  assert.match(cli("--help").stdout, /flaky-finder analyze <ci-log-file>/);
  assert.equal(cli("--help").code, 0);
  const none = cli();
  assert.equal(none.code, 2);
  assert.match(none.stderr, /No command given/);
});

test("an unknown flag is a usage error (exit 2), not silently ignored", () => {
  const { code, stderr } = cli("analyze", "fixtures/pytest-sample.log", "--jsn");
  assert.equal(code, 2);
  assert.match(stderr, /Unknown option '--jsn'/);
});

test("analyze --json prints exactly one parseable JSON object with a zero-filled summary", () => {
  const { code, stdout } = cli("analyze", "fixtures/pytest-sample.log", "--json");
  assert.equal(code, 0);
  const output = JSON.parse(stdout);
  assert.equal(output.schemaVersion, 2);
  assert.equal(output.results.length, 2);
  assert.equal(output.results[0].ruleId, "network-reset");
  assert.deepEqual(output.summary, { ENVIRONMENT_SIGNAL_DETECTED: 1, SUSPECTED_REGRESSION: 0, UNVERIFIED: 1 });
  assert.equal(output.customRules, null);
});

test("a bare file argument still works the same as `analyze`", () => {
  const bare = cli("fixtures/jest-sample.log", "--json");
  const explicit = cli("analyze", "fixtures/jest-sample.log", "--json");
  assert.deepEqual(JSON.parse(bare.stdout).results, JSON.parse(explicit.stdout).results);
});

test("FLAKY_FINDER_RULES_FILE loads custom rules, and a bad rules file exits 1 with the reason", () => {
  const dir = mkdtempSync(join(tmpdir(), "flaky-finder-cli-"));
  try {
    const good = join(dir, "rules.json");
    writeFileSync(
      good,
      JSON.stringify({
        rules: [
          {
            id: "team-api-reset",
            category: "network",
            verdict: "ENVIRONMENT_SIGNAL_DETECTED",
            matchStrength: "exact",
            pattern: "Connection reset by peer",
          },
        ],
      }),
    );
    const output = JSON.parse(
      cliWithEnv({ FLAKY_FINDER_RULES_FILE: good }, "analyze", "fixtures/pytest-sample.log", "--json").stdout,
    );
    assert.deepEqual(output.customRules, { path: good, count: 1 });
    assert.equal(output.results[0].ruleId, "team-api-reset");
    assert.equal(output.results[0].ruleOrigin, "custom");

    const bad = join(dir, "bad.json");
    writeFileSync(bad, JSON.stringify({ rules: [{ id: "x", verdict: "SUSPECTED_REGRESSION" }] }));
    const failed = cliWithEnv({ FLAKY_FINDER_RULES_FILE: bad }, "analyze", "fixtures/pytest-sample.log");
    assert.equal(failed.code, 1);
    assert.match(failed.stderr, /rules\[0\]/);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("a missing log file exits 1 with a readable message", () => {
  const { code, stderr } = cli("analyze", "does-not-exist.log");
  assert.equal(code, 1);
  assert.match(stderr, /Could not read does-not-exist\.log/);
});

// `-` reads the log from stdin. Every log fixture is analyzed both ways, and the whole
// JSON document must be the same except `input`, which records what was given.
const LOG_FIXTURES = [
  ...readdirSync("fixtures")
    .filter((f) => f.endsWith(".log"))
    .map((f) => join("fixtures", f)),
  ...readdirSync(join("fixtures", "real-excerpts"))
    .filter((f) => f.endsWith(".log"))
    .map((f) => join("fixtures", "real-excerpts", f)),
];

// Absolute paths, so the CLI can also run from another working directory.
const CLI_PATH = resolve("src/cli.ts");

function cliStdin(input: string | Buffer, args: string[], cwd?: string) {
  const result = spawnSync(process.execPath, ["--import", import.meta.resolve("tsx"), CLI_PATH, ...args], {
    input,
    cwd,
    encoding: "utf8",
    env: { ...process.env, FLAKY_FINDER_API_KEY: "", FLAKY_FINDER_RULES_FILE: "" },
  });
  return { code: result.status, stdout: result.stdout, stderr: result.stderr };
}

test("analyze - reads stdin and gives the same JSON as the file, except input", () => {
  assert.ok(LOG_FIXTURES.length >= 10, "expected the fixture logs to be found");
  for (const fixture of LOG_FIXTURES) {
    const fromFile = cli("analyze", fixture, "--json");
    const fromStdin = cliStdin(readFileSync(fixture), ["analyze", "-", "--json"]);
    assert.equal(fromFile.code, 0, fixture);
    assert.equal(fromStdin.code, 0, fixture);
    assert.equal(fromStdin.stderr, fromFile.stderr, fixture);
    const fileJson = JSON.parse(fromFile.stdout);
    const stdinJson = JSON.parse(fromStdin.stdout);
    assert.equal(fileJson.input, fixture);
    assert.equal(stdinJson.input, "-");
    assert.deepEqual({ ...stdinJson, input: fixture }, fileJson, fixture);
  }
});

test("analyze - text output matches the file's, except the name in the first line", () => {
  const fixture = "fixtures/pytest-sample.log";
  const fromFile = cli("analyze", fixture);
  const fromStdin = cliStdin(readFileSync(fixture), ["analyze", "-"]);
  assert.equal(fromStdin.code, 0);
  assert.match(fromStdin.stdout, /^Parsed 2 failure\(s\) from -\n/);
  assert.equal(fromStdin.stdout.replace(/ from -\n/, ` from ${fixture}\n`), fromFile.stdout);
});

test("a bare - works like analyze -", () => {
  const input = readFileSync("fixtures/jest-sample.log");
  const bare = cliStdin(input, ["-", "--json"]);
  const explicit = cliStdin(input, ["analyze", "-", "--json"]);
  assert.equal(bare.code, 0);
  assert.equal(bare.stdout, explicit.stdout);
});

test("empty stdin is analyzed like an empty file, without crashing", () => {
  const dir = mkdtempSync(join(tmpdir(), "flaky-finder-cli-"));
  try {
    const empty = join(dir, "empty.log");
    writeFileSync(empty, "");
    const fromFile = cli("analyze", empty, "--json");
    const fromStdin = cliStdin("", ["analyze", "-", "--json"]);
    assert.equal(fromStdin.code, 0);
    assert.deepEqual({ ...JSON.parse(fromStdin.stdout), input: empty }, JSON.parse(fromFile.stdout));
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("- never opens a file named -, even when one exists", () => {
  const dir = mkdtempSync(join(tmpdir(), "flaky-finder-cli-"));
  try {
    writeFileSync(join(dir, "-"), readFileSync("fixtures/jest-sample.log"));
    const { code, stdout } = cliStdin(readFileSync("fixtures/pytest-sample.log"), ["analyze", "-", "--json"], dir);
    assert.equal(code, 0);
    assert.equal(JSON.parse(stdout).results[0].framework, "pytest");
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

// Closed stdout: the reading end of the pipe is closed before the child writes
// anything, as `| head` does after its first lines, so every write fails with EPIPE.
function runWithClosedStdout(args: string[]): Promise<{ code: number | null; stderr: string }> {
  return new Promise((done, fail) => {
    const child = spawn(process.execPath, args, {
      stdio: ["ignore", "pipe", "pipe"],
      env: { ...process.env, FLAKY_FINDER_API_KEY: "", FLAKY_FINDER_RULES_FILE: "" },
    });
    child.stdout.destroy();
    let stderr = "";
    child.stderr.on("data", (chunk) => (stderr += chunk));
    child.on("error", fail);
    child.on("close", (code) => done({ code, stderr }));
  });
}

test("closed-stdout check: a plain Node script that writes after start-up gets EPIPE", async () => {
  // Shows the method really triggers EPIPE, so the CLI tests below are not passing
  // only because nothing was ever written.
  const { code, stderr } = await runWithClosedStdout([
    "-e",
    "setTimeout(() => { for (let i = 0; i < 10; i++) process.stdout.write('line\\n'); }, 200);",
  ]);
  assert.equal(code, 1);
  assert.match(stderr, /Error: write EPIPE/);
});

test("a closed stdout (as with | head) ends analyze quietly with exit 0", async () => {
  for (const args of [
    ["analyze", "fixtures/pytest-sample.log"],
    ["analyze", "fixtures/playwright-sample.log"],
    ["analyze", "fixtures/pytest-sample.log", "--json"],
    ["--help"],
  ]) {
    const { code, stderr } = await runWithClosedStdout(["--import", "tsx", "src/cli.ts", ...args]);
    assert.equal(code, 0, `${args.join(" ")}: ${stderr}`);
    assert.doesNotMatch(stderr, /EPIPE|Unhandled 'error' event|\n\s+at /, args.join(" "));
  }
});

test("a stdout error other than EPIPE still fails (exit 1)", { skip: !existsSync("/dev/full") }, () => {
  // /dev/full fails every write with ENOSPC (Linux).
  const full = openSync("/dev/full", "w");
  try {
    const result = spawnSync(
      process.execPath,
      ["--import", "tsx", "src/cli.ts", "analyze", "fixtures/pytest-sample.log"],
      { stdio: ["ignore", full, "pipe"], encoding: "utf8", env: { ...process.env, FLAKY_FINDER_API_KEY: "" } },
    );
    assert.equal(result.status, 1);
    assert.match(result.stderr, /ENOSPC/);
  } finally {
    closeSync(full);
  }
});

test("history ingest/show/report --json round-trip through a throwaway database", () => {
  const dir = mkdtempSync(join(tmpdir(), "flaky-finder-cli-"));
  const db = join(dir, "history.db");
  try {
    const ingest = JSON.parse(
      cli("history", "ingest", "fixtures/junit-sample.xml", "--commit", "c1", "--run-id", "r1", "--db", db, "--json")
        .stdout,
    );
    assert.equal(ingest.schemaVersion, 1);
    assert.equal(ingest.skipped, false);

    const show = JSON.parse(cli("history", "show", "test_fetch_user_retries", "--db", db, "--json").stdout);
    assert.equal(show.tests.length, 1);
    assert.equal(show.tests[0].assessment, "INSUFFICIENT_HISTORY");

    const report = JSON.parse(cli("history", "report", "--db", db, "--json").stdout);
    assert.equal(report.tests.length, ingest.totalCases);
    assert.equal(Object.keys(report.summary).length, 4);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("analyze groups repeated rule matches, excludes weak rules by default, and never touches the ungrouped results", () => {
  const defaultRun = JSON.parse(cli("analyze", "fixtures/pytest-grouping-sample.log", "--json").stdout);
  assert.equal(defaultRun.results.length, 6, "all 6 failures still present, ungrouped, regardless of grouping");

  // 3 ECONNRESET failures (exact) — one repeated test name — form a group.
  // 2 teardown-hang failures (weak) do not, by default.
  assert.equal(defaultRun.failureGroups.length, 1);
  const [group] = defaultRun.failureGroups;
  assert.equal(group.groupingMethod, "rule_id");
  assert.equal(group.ruleId, "network-reset");
  assert.equal(group.ruleOrigin, "builtin");
  assert.equal(group.matchStrength, "exact");
  assert.equal(group.occurrenceCount, 3);
  assert.equal(group.affectedTestCount, 3, "three distinct test names in this fixture");
  assert.match(group.limitation, /not a confirmed shared root cause/);
  assert.equal(group.observations.length, 3);
  // Grouping is read-only: an observation is the exact same object shape as
  // its entry in the top-level, ungrouped results array.
  assert.deepEqual(
    group.observations.find((o: { testName: string }) => o.testName === "test_checkout_flow"),
    defaultRun.results.find((r: { testName: string }) => r.testName === "test_checkout_flow"),
  );

  const weakRun = JSON.parse(
    cli("analyze", "fixtures/pytest-grouping-sample.log", "--include-weak-groups", "--json").stdout,
  );
  assert.equal(weakRun.failureGroups.length, 2, "teardown-hang now also forms a group");
  const teardownGroup = weakRun.failureGroups.find((g: { ruleId: string }) => g.ruleId === "teardown-hang");
  assert.equal(teardownGroup.matchStrength, "weak");
  assert.equal(teardownGroup.occurrenceCount, 2);
});

test("the text output's failure signature section is omitted when nothing repeats, and shown with the limitation sentence when it does", () => {
  const noGroups = cli("analyze", "fixtures/pytest-sample.log");
  assert.doesNotMatch(noGroups.stdout, /Failure signature groups/);

  const withGroups = cli("analyze", "fixtures/pytest-grouping-sample.log");
  assert.match(withGroups.stdout, /Failure signature groups/);
  assert.match(withGroups.stdout, /3x network-reset/);
  assert.match(withGroups.stdout, /not a confirmed shared root cause/);
});

test("a misspelled history flag is rejected instead of silently recording a run without it", () => {
  const { code, stderr } = cli("history", "ingest", "fixtures/junit-sample.xml", "--comit", "abc");
  assert.equal(code, 2);
  assert.match(stderr, /Unknown option '--comit'/);
});

// Contract tests for docs/json-output.md. If one of these fails, either the
// change was accidental, or it's intentional and needs the doc updated —
// and, if a field was removed or changed meaning, a schemaVersion bump.
function keys(value: object): string[] {
  return Object.keys(value).sort();
}

test("JSON contract: analyze output keeps its documented fields", () => {
  const output = JSON.parse(cli("analyze", "fixtures/pytest-sample.log", "--json").stdout);
  assert.deepEqual(keys(output), [
    "customRules",
    "diagnostics",
    "failureGroups",
    "input",
    "llmFallback",
    "results",
    "schemaVersion",
    "summary",
    "tool",
    "unattributedSignals",
  ]);
  const [ruleResult, noneResult] = output.results;
  assert.deepEqual(keys(ruleResult), [
    "alsoMatched",
    "category",
    "confidence",
    "evidenceLine",
    "evidenceLocation",
    "explanation",
    "extraction",
    "framework",
    "ruleId",
    "ruleOrigin",
    "segments",
    "source",
    "testName",
    "unattributedSignals",
    "verdict",
  ]);
  assert.deepEqual(keys(noneResult), [
    "abstainReason",
    "confidence",
    "explanation",
    "extraction",
    "framework",
    "segments",
    "source",
    "testName",
    "unattributedSignals",
    "verdict",
  ]);
});

test("JSON contract: history ingest/show/report keep their documented fields", () => {
  const dir = mkdtempSync(join(tmpdir(), "flaky-finder-cli-"));
  const db = join(dir, "history.db");
  const ingestArgs = ["history", "ingest", "fixtures/junit-sample.xml", "--run-id", "r1", "--db", db, "--json"];
  try {
    assert.deepEqual(keys(JSON.parse(cli(...ingestArgs).stdout)), [
      "commitSha",
      "counts",
      "db",
      "environmentId",
      "file",
      "framework",
      "ingestionId",
      "runId",
      "schemaVersion",
      "skipped",
      "totalCases",
      "warnings",
    ]);
    assert.deepEqual(keys(JSON.parse(cli(...ingestArgs).stdout)), [
      "db",
      "existingIngestedAt",
      "existingIngestionId",
      "file",
      "reason",
      "schemaVersion",
      "skipped",
    ]);

    const show = JSON.parse(cli("history", "show", "test_fetch_user_retries", "--db", db, "--json").stdout);
    assert.deepEqual(keys(show), ["db", "query", "schemaVersion", "tests"]);
    assert.deepEqual(keys(show.tests[0]), [
      "assessment",
      "assessmentExplanation",
      "classname",
      "counts",
      "distinctCommits",
      "firstSeen",
      "framework",
      "lastSeen",
      "recentRuns",
      "testId",
      "testName",
      "totalRuns",
    ]);
    assert.deepEqual(keys(show.tests[0].recentRuns[0]), [
      "commitSha",
      "evidenceLine",
      "outcome",
      "recordedAt",
      "ruleId",
      "runId",
    ]);

    const report = JSON.parse(cli("history", "report", "--db", db, "--json").stdout);
    assert.deepEqual(keys(report), ["db", "schemaVersion", "summary", "tests"]);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

// Text output, evidence of failures without a verdict: the block under "evidence lines:".
function evidenceBlocks(stdout: string): string[][] {
  const blocks: string[][] = [];
  const lines = stdout.split("\n");
  for (let i = 0; i < lines.length; i++) {
    if (lines[i] !== "   evidence lines:") continue;
    const block: string[] = [];
    while (lines[i + 1]?.startsWith("     ")) block.push(lines[++i].slice(5));
    blocks.push(block);
  }
  return blocks;
}

test("text output shows a failure's evidence lines when it has no verdict, numbered as in the original log", () => {
  // The GitHub Actions copy has timestamps and \r\n, so the shown text is the cleaned
  // line, and its number is the line's number in the file as downloaded.
  const fixture = "fixtures/github-actions-pytest.log";
  const logLines = cleanLog(readFileSync(fixture, "utf8")).split("\n");
  const { code, stdout } = cli("analyze", fixture);
  assert.equal(code, 0);
  const blocks = evidenceBlocks(stdout);
  assert.equal(blocks.length, 1);
  const segments = JSON.parse(cli("analyze", fixture, "--json").stdout).results.find(
    (r: { verdict: string }) => r.verdict === "UNVERIFIED",
  ).segments;
  const expected = segments.reduce(
    (n: number, s: { startLine: number; endLine: number }) => n + s.endLine - s.startLine + 1,
    0,
  );
  assert.equal(blocks[0].length, expected);
  for (const shown of blocks[0]) {
    const [, number, text = ""] = /^\s*(\d+) \|(?: (.*))?$/.exec(shown) ?? [];
    assert.ok(number, `numbered line: ${shown}`);
    assert.equal(text, logLines[Number(number) - 1], `line ${number}`);
  }
});

test("text output shows at most 20 evidence lines, then how many more --json has", () => {
  const fixture = "fixtures/real-excerpts/pytest-separators-captured-output.log";
  const result = JSON.parse(cli("analyze", fixture, "--json").stdout).results[0];
  const total = result.segments.reduce(
    (n: number, s: { startLine: number; endLine: number }) => n + s.endLine - s.startLine + 1,
    0,
  );
  assert.ok(total > 20, "the fixture has more than 20 evidence lines");
  const [block] = evidenceBlocks(cli("analyze", fixture).stdout);
  assert.equal(block.length, 21);
  assert.equal(block[20], `... ${total - 20} more line(s) (see --json)`);
});

test("a failure with a verdict keeps its one evidence line, with no evidence block", () => {
  const { stdout } = cli("analyze", "fixtures/pytest-sample.log");
  const block = stdout.split("\n\n")[1];
  assert.equal(
    block,
    [
      "🟡 ENVIRONMENT_SIGNAL_DETECTED  (signature-match: exact, via rule)",
      "   test: test_fetch_user_retries",
      "   lines: 2-9 (complete, pytest-failures-section, call)",
      "   evidence (line 7): E       requests.exceptions.ConnectionError: ('Connection aborted.', ConnectionResetError(104, 'Connection reset by peer'))",
      "   why: The connection was reset mid-request (E       requests.exceptions.ConnectionError: ('Connection aborted.', ConnectionResetError(104, 'Connection reset by peer'))). This is a network signature — it can occur for several different reasons, and the log alone does not establish which one, or whether the test is actually intermittent. Treat this as a lead to check, not a confirmed diagnosis.",
    ].join("\n"),
  );
  assert.equal(evidenceBlocks(stdout).length, 1, "only the UNVERIFIED failure gets a block");
});

test("an UNVERIFIED failure decided by a rule keeps its one evidence line, with no evidence block", () => {
  const dir = mkdtempSync(join(tmpdir(), "flaky-finder-cli-"));
  try {
    const rules = join(dir, "rules.json");
    writeFileSync(
      rules,
      JSON.stringify({
        rules: [
          {
            id: "team-cart-assertion",
            category: "assertion",
            verdict: "UNVERIFIED",
            matchStrength: "exact",
            pattern: "assert 200 == 180",
          },
        ],
      }),
    );
    const { code, stdout } = cliWithEnv({ FLAKY_FINDER_RULES_FILE: rules }, "analyze", "fixtures/pytest-sample.log");
    assert.equal(code, 0);
    const block = stdout.split("\n\n").find((b) => b.includes("test: test_discount_calculation")) ?? "";
    assert.match(block, /^⚪ UNVERIFIED .*via custom rule team-cart-assertion\)/);
    assert.match(block, /\n {3}evidence \(line 15\): E {7}assert 200 == 180\n/);
    assert.match(block, /\n {3}abstained: rule-abstained\n/);
    assert.deepEqual(evidenceBlocks(stdout), []);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("each evidence segment's text has exactly one line per line of its span", () => {
  // The text output numbers segment lines from startLine, so this must hold for the
  // numbers to point at the right log lines.
  for (const fixture of LOG_FIXTURES) {
    for (const result of JSON.parse(cli("analyze", fixture, "--json").stdout).results) {
      for (const s of result.segments ?? []) {
        assert.equal(s.text.split("\n").length, s.endLine - s.startLine + 1, `${fixture} ${s.startLine}-${s.endLine}`);
      }
    }
  }
});

test("the unrecognized-log-format observation gets no evidence block: it is not a failure", () => {
  const { stdout } = cli("analyze", "fixtures/real-excerpts/unknown-format-shell-script.log");
  assert.match(stdout, /test: unrecognized-log-format/);
  assert.deepEqual(evidenceBlocks(stdout), []);
});

test("--json writes only JSON to stdout; warnings and errors go to stderr", () => {
  const dir = mkdtempSync(join(tmpdir(), "flaky-finder-cli-"));
  try {
    // On Node versions where node:sqlite prints an ExperimentalWarning, it
    // must land on stderr, never inside the JSON on stdout.
    const { stdout } = cli("history", "report", "--db", join(dir, "h.db"), "--json");
    assert.doesNotThrow(() => JSON.parse(stdout));
    assert.doesNotMatch(stdout, /Warning/);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
