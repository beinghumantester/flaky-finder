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
