import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { cleanLog } from "../src/log-cleaning.js";
import { extractFailures, parseLog } from "../src/parser.js";

// Step 4: the Jest extractor. Rules come from docs/design/failure-evidence-boundaries.md,
// section "Jest". Small made-up logs test one rule each; the real excerpts are in
// extraction.acceptance.test.ts.

function log(...lines: string[]): string {
  return lines.join("\n") + "\n";
}

const SUITES = "Test Suites: 1 failed, 1 total";

test("each failure gets its own span, and evidence stops at the next bullet", () => {
  const { failures } = extractFailures(
    log(
      "FAIL src/cart.test.js",
      "  ● Cart › retries",
      "",
      "    ECONNRESET: socket hang up",
      "",
      "  ● Cart › applies discount",
      "",
      "    Expected: 90",
      SUITES,
    ),
  );
  assert.deepEqual(
    failures.map((f) => [f.testName, f.framework, f.extraction?.span, f.extraction?.boundary, f.extraction?.method]),
    [
      ["Cart › retries", "jest", { startLine: 2, endLine: 4 }, "complete", "jest-fail-block"],
      ["Cart › applies discount", "jest", { startLine: 6, endLine: 8 }, "complete", "jest-fail-block"],
    ],
  );
  assert.equal(failures[0].rawText, "  ● Cart › retries\n\n    ECONNRESET: socket hang up");
  assert.deepEqual(failures[0].segments, [
    { startLine: 2, endLine: 4, text: "  ● Cart › retries\n\n    ECONNRESET: socket hang up" },
  ]);
});

for (const [marker, text] of [
  ["a later FAIL line", "FAIL src/b.test.js"],
  ["a later PASS line", "PASS src/b.test.js"],
  ["Test Suites:", SUITES],
  ["Summary of all failing tests", "Summary of all failing tests"],
  ["a GitHub Actions ##[ marker", "##[group]Run next step"],
] as const) {
  test(`a block ends at ${marker}, so later text is not attached to the failure`, () => {
    const { failures } = extractFailures(
      log("FAIL src/a.test.js", "  ● A › fails", "    boom", text, "ECONNRESET after the block"),
    );
    assert.equal(failures.length, 1);
    assert.deepEqual(failures[0].extraction?.span, { startLine: 2, endLine: 3 });
    assert.equal(failures[0].extraction?.boundary, "complete");
    assert.ok(!failures[0].rawText.includes("ECONNRESET"));
  });
}

test("a log that ends inside a block is truncated", () => {
  const { failures } = extractFailures(log("FAIL src/a.test.js", "  ● A › fails", "    cut off"));
  assert.equal(failures[0].extraction?.boundary, "truncated");
});

// ---- indentation: nested output stays inside the outer block ----

test("indented FAIL, PASS, Test Suites: and bullet lines are nested output, not markers", () => {
  const { failures } = extractFailures(
    log(
      "FAIL e2e/outer.test.ts",
      "  ● outer › fails",
      "    FAIL __tests__/inner.test.js",
      "      ● Test suite failed to run",
      "    PASS __tests__/other.test.js",
      "    Test Suites: 2 failed, 2 total",
      "    still the outer failure",
      SUITES,
    ),
  );
  assert.deepEqual(
    failures.map((f) => [f.testName, f.extraction?.span, f.extraction?.boundary]),
    [["outer › fails", { startLine: 2, endLine: 7 }, "complete"]],
  );
});

test("a bullet indented more than 2 spaces is not a failure header, even under FAIL", () => {
  const { failures } = extractFailures(log("FAIL a.test.js", "    ● Cart › old style", "    boom", SUITES));
  assert.equal(failures.filter((f) => f.framework === "jest").length, 0);
});

// ---- what is not a failure ----

for (const [label, bullet, code] of [
  ["Console", "● Console", "jest-console-block"],
  ["Validation Warning", "● Validation Warning:", "jest-validation-warning-block"],
] as const) {
  for (const indent of ["", "  "]) {
    for (const context of ["FAIL src/a.test.js", "PASS src/a.test.js"]) {
      test(`${label} at indent ${indent.length} under ${context.slice(0, 4)} is not a failure, and its lines go nowhere else`, () => {
        const { failures, diagnostics } = extractFailures(
          log(
            "FAIL src/first.test.js",
            "  ● First › really fails",
            "    real failure text",
            context,
            `${indent}${bullet}`,
            "    console.log ECONNRESET from a console line",
            "",
            "  ● Second › really fails too",
            "    more failure text",
            SUITES,
          ),
        );
        assert.deepEqual(
          failures.map((f) => f.testName),
          context.startsWith("FAIL") ? ["First › really fails", "Second › really fails too"] : ["First › really fails"],
        );
        assert.ok(failures.every((f) => !f.rawText.includes("ECONNRESET")));
        const d = diagnostics.find((x) => x.code === code);
        assert.equal(d?.line, 5);
        assert.equal(d?.text, `${indent}${bullet}`);
      });
    }
  }
}

test("a bullet with no FAIL or summary context creates no failure and is reported with its line", () => {
  const { failures, diagnostics } = extractFailures(
    log("PASS src/a.test.js", "  ● Installing template", "    npm output ECONNRESET", "PASS src/b.test.js"),
  );
  assert.equal(failures.filter((f) => f.framework === "jest").length, 0);
  const d = diagnostics.find((x) => x.code === "jest-bullet-outside-fail-context");
  assert.equal(d?.line, 2);
  assert.equal(d?.text, "  ● Installing template");
});

test("bullets inside 'Summary of all failing tests' are failures, even though no FAIL block precedes them", () => {
  const { failures } = extractFailures(
    log("Summary of all failing tests", " FAIL src/a.test.js", "  ● A › fails", "    boom", SUITES),
  );
  assert.deepEqual(
    failures.map((f) => [f.testName, f.extraction?.method]),
    [["A › fails", "jest-summary-entry"]],
  );
});

test("a PASS line after the summary ends summary mode, so a later bullet is not a failure", () => {
  const { failures, diagnostics } = extractFailures(
    log(
      "Summary of all failing tests",
      " FAIL src/a.test.js",
      "  ● A › fails",
      "    boom",
      "PASS src/b.test.js",
      "  ● B › a bullet under a passing file",
      "    text",
      SUITES,
    ),
  );
  assert.deepEqual(
    failures.map((f) => f.testName),
    ["A › fails"],
  );
  assert.equal(diagnostics.find((d) => d.code === "jest-bullet-outside-fail-context")?.line, 6);
});

// ---- adversarial formats: the expected result is abstention, never a loosened pattern ----

test("FAIL indented 2 spaces is not a marker, so its bullet has no context and is reported, not extracted", () => {
  const { failures, diagnostics } = extractFailures(log("  FAIL src/a.test.js", "  ● A › fails", "    boom", SUITES));
  assert.equal(failures.filter((f) => f.framework === "jest").length, 0);
  assert.equal(diagnostics.find((d) => d.code === "jest-bullet-outside-fail-context")?.line, 2);
});

test("Jest output wrapped by a CI step prefix on every line is not recognized, and nothing is invented", () => {
  const { failures } = extractFailures(
    log("[step] FAIL src/a.test.js", "[step]   ● A › fails", "[step]     boom", "[step] Test Suites: 1 failed"),
  );
  assert.equal(failures.filter((f) => f.framework === "jest").length, 0);
});

test("a bullet whose title wraps onto the next line keeps only the first line as the name", () => {
  const { failures } = extractFailures(
    log(
      "FAIL src/a.test.js",
      "  ● A very long describe block › with a test name that",
      "    continues here",
      "    boom",
      SUITES,
    ),
  );
  assert.equal(failures[0].testName, "A very long describe block › with a test name that");
  assert.ok(failures[0].rawText.includes("continues here"));
});

test("a suite that failed to run is a failure, like any other bullet under FAIL", () => {
  const { failures } = extractFailures(
    log("FAIL src/a.test.js", "  ● Test suite failed to run", "    Cannot find module 'x'", SUITES),
  );
  assert.deepEqual(
    failures.map((f) => f.testName),
    ["Test suite failed to run"],
  );
});

test("after Test Suites: a bullet is not a failure until a new FAIL line", () => {
  const { failures } = extractFailures(
    log("FAIL a.test.js", "  ● A › fails", SUITES, "  ● Late bullet", "    text", "FAIL b.test.js", "  ● B › fails"),
  );
  assert.deepEqual(
    failures.map((f) => f.testName),
    ["A › fails", "B › fails"],
  );
});

// ---- detection and consistency ----

test("a Playwright log with spinner bullets is not read as Jest", () => {
  const failures = parseLog(
    log(
      "       ●  Installing template /__w/app-template",
      "  1) [chromium] › tests/e2e/login.spec.ts:10:5 › user can log in",
      "    Error: Timed out",
      "  1 failed",
    ),
  );
  assert.deepEqual(
    failures.map((f) => f.framework),
    ["playwright"],
  );
});

test("a pytest log is still read as pytest even when it also prints Jest-looking lines", () => {
  const failures = parseLog(
    log("=== FAILURES ===", "___ test_a ___", "FAIL a.test.js", "  ● A › fails", "=== short test summary info ==="),
  );
  assert.deepEqual(
    failures.map((f) => f.framework),
    ["pytest"],
  );
});

// A multi-line GitHub Actions annotation quoting a nested Jest run, unindented.
const TS = "2026-11-03T12:09:30.8405940Z ";
const ANNOTATED = [
  TS + "##[error]expect(received).toMatch(expected)",
  "",
  'Received string:  "FAIL __tests__/b.test.js',
  "  ● Test suite failed to run",
  "    leaking memory",
  "FAIL __tests__/a.test.js",
  "  ● Test suite failed to run",
  "    leaking memory",
  'Test Suites: 2 failed, 2 total"',
  "    at Object.toMatch (e2e/__tests__/x.test.ts:50:18)",
  TS + "FAIL e2e/__tests__/real.test.ts",
  TS + "  ● the real test",
  TS + "    expect(received).toBe(expected)",
  TS + SUITES,
];

test("markers inside a multi-line ##[ annotation are annotation text, not failures", () => {
  const { failures, diagnostics } = extractFailures(log(...ANNOTATED));
  assert.deepEqual(
    failures.map((f) => [f.testName, f.extraction?.span.startLine]),
    [["the real test", 12]],
  );
  assert.deepEqual(
    diagnostics.filter((d) => d.code === "jest-marker-in-annotation").map((d) => d.line),
    [4, 6, 7, 9],
  );
});

test("PASS, FAIL and bullet lines inside an annotation are all skipped, each with its line", () => {
  const { failures, diagnostics } = extractFailures(
    log(TS + "##[error]quoted run", "PASS __tests__/c.test.js", "FAIL __tests__/d.test.js", "  ● inner", TS + SUITES),
  );
  assert.deepEqual(
    failures.map((f) => f.framework),
    ["generic"],
    "no Jest failure, so the log is unrecognized",
  );
  assert.deepEqual(
    diagnostics.filter((d) => d.code === "jest-marker-in-annotation").map((d) => [d.line, d.text]),
    [
      [2, "PASS __tests__/c.test.js"],
      [3, "FAIL __tests__/d.test.js"],
      [4, "  ● inner"],
    ],
  );
});

test("without timestamps nothing marks the annotation's end, so behaviour is unchanged (known limitation)", () => {
  const plain = ANNOTATED.map((l) => (l.startsWith(TS) ? l.slice(TS.length) : l));
  const { failures, diagnostics } = extractFailures(log(...plain));
  assert.ok(failures.some((f) => f.testName === "Test suite failed to run"));
  assert.ok(!diagnostics.some((d) => d.code === "jest-marker-in-annotation"));
});

test("an ordinary line with no timestamp is not treated as annotation text", () => {
  const { failures } = extractFailures(
    log(TS + "some step output", "FAIL src/a.test.js", "  ● real", "    boom", TS + SUITES),
  );
  assert.deepEqual(
    failures.map((f) => f.testName),
    ["real"],
  );
});

// ---- fix B: a test-file path line as a file header ----

const names = (text: string) =>
  extractFailures(text)
    .failures.filter((f) => f.framework === "jest")
    .map((f) => f.testName);

test("path header: a test-file path, blank lines, then a failure bullet is a failure of that file", () => {
  const { failures, diagnostics } = extractFailures(
    log("/home/runner/work/r/r/e2e/x.test.ts", "", "  ● Test suite failed to run", "    boom", SUITES),
  );
  assert.deepEqual(
    failures.map((f) => [f.testName, f.suiteFile, f.extraction?.span.startLine]),
    [["Test suite failed to run", "/home/runner/work/r/r/e2e/x.test.ts", 3]],
  );
  assert.deepEqual(
    diagnostics.filter((d) => d.code === "jest-path-as-file-header").map((d) => d.line),
    [1],
  );
});

test("path header: one leading space is accepted, two are not", () => {
  assert.deepEqual(names(log(" src/x.test.js", "  ● t", "    boom", SUITES)), ["t"]);
  assert.deepEqual(names(log("  src/x.test.js", "  ● t", "    boom", SUITES)), []);
});

test("path header: a Console bullet after the path is not a failure, and the path changes nothing", () => {
  const { failures, diagnostics } = extractFailures(log("src/x.test.js", "  ● Console", "    log", SUITES));
  assert.deepEqual(
    failures.map((f) => f.framework),
    ["generic"],
  );
  assert.ok(!diagnostics.some((d) => d.code === "jest-path-as-file-header"));
});

test("path header: a Validation Warning bullet after the path is not a failure, and the path changes nothing", () => {
  const { failures, diagnostics } = extractFailures(
    log("src/x.test.js", "  ● Validation Warning:", "    Unknown option", SUITES),
  );
  assert.deepEqual(
    failures.map((f) => f.framework),
    ["generic"],
  );
  assert.ok(!diagnostics.some((d) => d.code === "jest-path-as-file-header"));
});

test("path header: only the next non-blank line counts; other text before the bullet cancels it", () => {
  assert.deepEqual(names(log("src/x.test.js", "", "some text", "  ● t", "    boom", SUITES)), []);
  assert.deepEqual(names(log("src/x.test.js", "some text", "  ● t", "    boom", SUITES)), []);
});

test("path header: a path that is not a *.test.* or *.spec.* file is not a header", () => {
  assert.deepEqual(names(log("src/x.ts", "  ● t", "    boom", SUITES)), []);
  assert.deepEqual(names(log("src/x.spec.tsx", "  ● t", "    boom", SUITES)), ["t"]);
  assert.deepEqual(names(log("C:\\a\\x.test.ts", "  ● t", "    boom", SUITES)), ["t"]);
});

test("path header: inside an annotation it has no effect", () => {
  const TSP = "2026-11-03T12:09:30.8405940Z ";
  const { failures } = extractFailures(
    log(TSP + "##[error]quoted", "src/x.test.js", "  ● t", "    boom", TSP + SUITES),
  );
  assert.deepEqual(
    failures.map((f) => f.framework),
    ["generic"],
  );
});

test("path header: a later PASS line ends its file context, like after FAIL", () => {
  assert.deepEqual(names(log("src/x.test.js", "  ● a", "    boom", "PASS src/y.test.js", "  ● b", SUITES)), ["a"]);
});

test("extractFailures and parseLog return the same failures", () => {
  const text = readFileSync("fixtures/jest-sample.log", "utf8");
  assert.deepEqual(parseLog(text), extractFailures(text).failures);
});

// For every log that yields Jest failures: spans are in order and do not overlap, and
// each segment's text is exactly the cleaned original lines it names.
const JEST_LOGS = [
  "fixtures/jest-sample.log",
  ...readdirSync("fixtures/real-excerpts")
    .filter((f) => f.startsWith("jest-") && f.endsWith(".log"))
    .map((f) => `fixtures/real-excerpts/${f}`),
];

for (const file of JEST_LOGS) {
  test(`traceability: ${file} has ordered, non-overlapping spans, and every segment's text is its original lines`, () => {
    const raw = readFileSync(file, "utf8");
    const originalLines = raw.split(/\r?\n/);
    const textOf = (start: number, end: number) => cleanLog(originalLines.slice(start - 1, end).join("\n"));
    let previousEnd = 0;
    for (const f of extractFailures(raw).failures.filter((x) => x.framework === "jest")) {
      const span = f.extraction?.span;
      assert.ok(span && span.startLine > previousEnd && span.endLine >= span.startLine, `${f.testName}: span`);
      previousEnd = span.endLine;
      for (const s of f.segments ?? []) {
        assert.equal(s.text, textOf(s.startLine, s.endLine), `${f.testName}: segment text`);
      }
      assert.equal(f.rawText, (f.segments ?? []).map((s) => s.text).join("\n"), `${f.testName}: rawText is derived`);
    }
  });
}

// ---- fix C: a dot-reporter progress line ends a Jest block ----

const FAIL_A = ["FAIL src/a.test.js", "  ● test A", "    Assertion failed", ""];
const jestRun = (text: string) => {
  const { failures, diagnostics } = extractFailures(text);
  const jest = failures.filter((f) => f.framework === "jest");
  return {
    names: jest.map((f) => f.testName),
    spans: jest.map((f) => [f.extraction?.span.startLine, f.extraction?.span.endLine]),
    progress: diagnostics.filter((d) => d.code === "jest-progress-line-ends-block").map((d) => [d.line, d.endLine]),
    after: diagnostics.filter((d) => d.code === "jest-bullet-after-progress").map((d) => d.line),
    diagnostics,
    failures: jest,
  };
};

test("progress: a [SKIP] dot line ends the block; later dot lines and blanks are in one inclusive range", () => {
  const r = jestRun(log(...FAIL_A, "....[SKIP] Does not work on Jasmine", "......", "", SUITES));
  assert.deepEqual(r.spans, [[2, 3]]);
  assert.deepEqual(r.progress, [[5, 7]], "one diagnostic, lines 5-7, blank line 7 included");
});

test("progress: dots with other output glued on, and dots alone, end the block", () => {
  const glued = jestRun(
    log(...FAIL_A, "..Mercurial (hg) is not installed - skipping some tests", "Sapling (sl) is not installed", SUITES),
  );
  assert.deepEqual(glued.spans, [[2, 3]]);
  assert.deepEqual(glued.progress, [[5, 6]]);
  assert.deepEqual(jestRun(log(...FAIL_A, "...............", SUITES)).spans, [[2, 3]]);
});

test("progress: lines that are not progress lines stay in the block", () => {
  const cases: [string, string][] = [
    ["    ..indented", "indented"],
    [".example.com was not reachable", "a single dot"],
    ["../src/x.js:3", "two dots then /"],
    [".../v11/8ee | Progress: resolved 1", "the maximal run (3 dots) is followed by /"],
  ];
  for (const [line, why] of cases) {
    const r = jestRun(log(...FAIL_A, line, "    at test.js:42", SUITES));
    assert.deepEqual(r.spans, [[2, 6]], why);
    assert.deepEqual(r.progress, [], why);
  }
});

test("progress: no blank line before it, or no body yet, and the dot line stays in the block", () => {
  const noBlank = jestRun(log("FAIL src/a.test.js", "  ● test A", "    Assertion failed", "..more", SUITES));
  assert.deepEqual(noBlank.spans, [[2, 4]]);
  assert.deepEqual(noBlank.progress, []);
  const noBody = jestRun(log("FAIL src/a.test.js", "  ● test A", "", "....", SUITES));
  assert.deepEqual(noBody.spans, [[2, 4]]);
  assert.deepEqual(noBody.progress, []);
});

test("progress: a dot line inside a ##[ annotation is annotation text, never a progress line", () => {
  const r = jestRun(
    log(
      TS + "FAIL src/a.test.js",
      TS + "  ● test A",
      TS + "    Assertion failed",
      TS + "##[error]quoted output",
      "",
      "....[SKIP] quoted",
      TS + SUITES,
    ),
  );
  assert.deepEqual(r.spans, [[2, 3]], "the ##[ line ends the block, as before");
  assert.deepEqual(r.progress, []);
});

test("progress: timestamps and colour codes before the dots are cleaned first", () => {
  const r = jestRun(
    log(
      TS + "FAIL src/a.test.js",
      TS + "  ● test A",
      TS + "    Assertion failed",
      TS,
      TS + "\x1b[2m....[SKIP] Does not work on Jasmine\x1b[22m",
      TS + SUITES,
    ),
  );
  assert.deepEqual(r.spans, [[2, 3]]);
  assert.deepEqual(r.progress, [[5, 5]]);
});

test("progress: a bullet before the next marker is reported and not extracted (review example)", () => {
  const r = jestRun(
    log(
      ...FAIL_A,
      "....[SKIP] Reporter output",
      "some unrelated output",
      "  ● another test title",
      "    Another failure",
      "  ● Console",
      SUITES,
    ),
  );
  assert.deepEqual(r.names, ["test A"]);
  assert.deepEqual(r.after, [7, 9], "every bullet, Console included");
  assert.deepEqual(r.progress, [[5, 9]]);
  assert.ok(!r.diagnostics.some((d) => d.code === "jest-console-block"), "nothing in the range is classified");
});

test("progress: a FAIL line ends suppression, and its bullet is a failure of the new file", () => {
  const r = jestRun(log(...FAIL_A, "....", "FAIL src/b.test.js", "  ● test B", "    boom", SUITES));
  assert.deepEqual(r.names, ["test A", "test B"]);
  assert.equal(r.failures[1].suiteFile, "src/b.test.js");
  assert.deepEqual(r.progress, [[5, 5]]);
});

test("progress: an accepted path header ends suppression (the retry runs start this way)", () => {
  const r = jestRun(log(...FAIL_A, "....", "", "/r/src/b.test.js", "", "  ● test B", "    boom", SUITES));
  assert.deepEqual(r.names, ["test A", "test B"]);
  assert.equal(r.failures[1].suiteFile, "/r/src/b.test.js");
  assert.deepEqual(r.progress, [[5, 6]]);
});

test("progress: PASS ends suppression and sets the pass context, so a later bullet is not a failure", () => {
  const r = jestRun(log(...FAIL_A, "....", "PASS src/c.test.js", "  ● stray", SUITES));
  assert.deepEqual(r.names, ["test A"]);
  assert.deepEqual(r.progress, [[5, 5]]);
  assert.deepEqual(r.after, []);
  assert.deepEqual(
    r.diagnostics.filter((d) => d.code === "jest-bullet-outside-fail-context").map((d) => d.line),
    [7],
  );
});

test("progress: a ##[ marker ends suppression and is handled as before", () => {
  const r = jestRun(log(...FAIL_A, "....", "##[group]Next step", "  ● stray", SUITES));
  assert.deepEqual(r.names, ["test A"]);
  assert.deepEqual(r.progress, [[5, 5]]);
  assert.deepEqual(r.after, []);
  assert.deepEqual(
    r.diagnostics.filter((d) => d.code === "jest-bullet-outside-fail-context").map((d) => d.line),
    [7],
  );
});

test("progress: after Summary of all failing tests, the entry is read and merges with the block", () => {
  const r = jestRun(
    log(
      ...FAIL_A,
      "....",
      "",
      "Summary of all failing tests",
      " FAIL src/a.test.js",
      "  ● test A",
      "    Assertion failed",
      SUITES,
    ),
  );
  assert.deepEqual(r.names, ["test A"]);
  assert.deepEqual(r.progress, [[5, 6]]);
  assert.deepEqual(
    r.diagnostics.filter((d) => d.code === "duplicate-failure-block").map((d) => d.line),
    [9],
  );
});

test("progress: Test Suites ends suppression and still ends the run", () => {
  // If the run did not advance, the summary entry would have two candidates.
  const r = jestRun(
    log(
      ...FAIL_A,
      "....",
      SUITES,
      "FAIL src/a.test.js",
      "  ● test A",
      "    Assertion failed",
      "Summary of all failing tests",
      " FAIL src/a.test.js",
      "  ● test A",
      "    Assertion failed",
      SUITES,
    ),
  );
  assert.deepEqual(r.spans, [
    [2, 3],
    [8, 9],
  ]);
  // The two runs' blocks are byte-identical, so the existing possible-duplicate flag
  // also appears; only the merge and the absence of ambiguity are this test's point.
  assert.deepEqual(
    r.diagnostics.filter((d) => /duplicate-failure-block|ambiguous/.test(d.code)).map((d) => [d.code, d.line]),
    [["duplicate-failure-block", 12]],
  );
});

test("progress: at the end of the log, endLine is the last line, never the empty element after a final newline", () => {
  const lines = [...FAIL_A, "...."];
  assert.deepEqual(jestRun(log(...lines)).progress, [[5, 5]], "with a trailing newline");
  assert.deepEqual(jestRun(lines.join("\n")).progress, [[5, 5]], "without one");
  assert.deepEqual(jestRun(log(...lines, "")).progress, [[5, 6]], "a real blank last line counts");
});

test("progress: with no open block, or in a Console block, a dot line changes nothing", () => {
  const none = jestRun(log("", "....x", "FAIL src/a.test.js", "  ● test A", "    boom", SUITES));
  assert.deepEqual(none.names, ["test A"]);
  assert.deepEqual(none.progress, []);
  const consoleBlock = jestRun(
    log("FAIL src/a.test.js", "  ● Console", "    log", "", "....", "  ● test B", "    boom", SUITES),
  );
  assert.deepEqual(consoleBlock.names, ["test B"]);
  assert.deepEqual(consoleBlock.progress, []);
});

test("progress (accepted risk): test output starting with .. after a blank line ends the block early, visibly", () => {
  const r = jestRun(
    log("FAIL src/a.test.js", "  ● test A", "    Expected: 1", "", "..printed by the test", "    Received: 2", SUITES),
  );
  assert.deepEqual(r.spans, [[2, 3]]);
  assert.deepEqual(r.progress, [[5, 6]], "the diagnostic shows the lines that left the block");
});

test("progress: an annotation starting during suppression ends it, and its quoted run invents nothing", () => {
  const r = jestRun(
    log(
      TS + "FAIL src/a.test.js",
      TS + "  ● test A",
      TS + "    Assertion failed",
      TS,
      TS + "....[SKIP] Reporter output",
      TS + "##[error]quoted nested output",
      "FAIL src/b.test.js",
      "  ● inner test",
      "    inner failure",
      TS + SUITES,
    ),
  );
  assert.deepEqual(r.names, ["test A"], "no failure for src/b.test.js");
  assert.deepEqual(r.progress, [[5, 5]], "the ##[ line ends suppression");
  assert.deepEqual(r.after, [], "the quoted bullet is annotation text, not a suppressed bullet");
  assert.deepEqual(
    r.diagnostics.filter((d) => d.code === "jest-marker-in-annotation").map((d) => d.line),
    [7, 8],
  );
});

// ---- fix D: the duration Jest adds to a FAIL line is not part of the path ----

const merged = (r: ReturnType<typeof jestRun>) =>
  r.diagnostics.filter((d) => d.code === "duplicate-failure-block").map((d) => d.line);

test("duration: removed from the FAIL line in a run; evidence text and lines unchanged", () => {
  const r = jestRun(log("FAIL src/a.test.ts (5.787 s)", "  ● test A", "    boom", SUITES));
  assert.equal(r.failures[0].suiteFile, "src/a.test.ts");
  assert.deepEqual(r.spans, [[2, 3]]);
  assert.equal(r.failures[0].rawText, "  ● test A\n    boom");
});

test("duration: removed from the summary's FAIL line too, so the copy merges (absolute vs relative)", () => {
  const r = jestRun(
    log(
      "FAIL /workspace/jest/src/a.test.ts",
      "  ● test A",
      "    boom",
      "Summary of all failing tests",
      " FAIL src/a.test.ts (5.787 s)",
      "  ● test A",
      "    boom",
      SUITES,
    ),
  );
  assert.deepEqual(r.names, ["test A"]);
  assert.deepEqual(merged(r), [6]);
});

test("duration: different durations on the two FAIL lines give the same file", () => {
  const r = jestRun(
    log(
      "FAIL /workspace/jest/src/a.test.ts (5.787 s)",
      "  ● test A",
      "    boom",
      "Summary of all failing tests",
      " FAIL src/a.test.ts (6.123 s)",
      "  ● test A",
      "    boom",
      SUITES,
    ),
  );
  assert.equal(r.failures[0].suiteFile, "/workspace/jest/src/a.test.ts");
  assert.deepEqual(merged(r), [6]);
});

test("duration: a whole number of seconds is removed too", () => {
  assert.equal(
    jestRun(log("FAIL src/a.test.ts (5 s)", "  ● t", "    boom", SUITES)).failures[0].suiteFile,
    "src/a.test.ts",
  );
});

test("duration: other endings stay part of the path, and the copy is not merged", () => {
  for (const ending of [" (5.787 ms)", " (slow)", " (5.787s)"]) {
    const r = jestRun(
      log(
        `FAIL src/a.test.ts${ending}`,
        "  ● test A",
        "    boom",
        "Summary of all failing tests",
        " FAIL src/a.test.ts",
        "  ● test A",
        "    boom",
        SUITES,
      ),
    );
    assert.equal(r.failures[0].suiteFile, `src/a.test.ts${ending}`, ending);
    assert.deepEqual(merged(r), [], ending);
  }
});

test("duration: parentheses elsewhere in the path are untouched", () => {
  const r = jestRun(log("FAIL src/(group)/a.test.ts", "  ● t", "    boom", SUITES));
  assert.equal(r.failures[0].suiteFile, "src/(group)/a.test.ts");
});

test("duration: a project-name prefix is not removed (known limitation)", () => {
  const r = jestRun(log("FAIL Core upload  admin/src/a.test.tsx (112.728 s)", "  ● t", "    boom", SUITES));
  assert.equal(r.failures[0].suiteFile, "Core upload  admin/src/a.test.tsx");
});
