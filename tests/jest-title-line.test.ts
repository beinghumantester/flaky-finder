import { test } from "node:test";
import assert from "node:assert/strict";
import { extractFailures } from "../src/parser.js";
import type { Failure } from "../src/types.js";

// The Jest title-line form: a FAIL line, then the test's title at column 0 with its
// parts joined by " > ", then an indented body, and no ● line. Rules come from
// docs/design/failure-evidence-boundaries.md, section "Jest", bullet "Title-line form".
// Every test goes through extractFailures, so section state, runs and the summary
// merge are exercised together, not a recognition helper on its own.

function log(...lines: string[]): string {
  return lines.join("\n") + "\n";
}

const SUITES = "Test Suites: 1 failed, 1 total";
const SUMMARY = "Summary of all failing tests";

function jest(input: string): { failures: Failure[]; codes: [string, number | undefined][] } {
  const { failures, diagnostics } = extractFailures(input);
  return {
    failures: failures.filter((f) => f.framework === "jest"),
    codes: diagnostics.map((d) => [d.code, d.line]),
  };
}

function shape(f: Failure): [string, string | undefined, number, number, string, string] {
  const s = f.extraction!.span;
  return [f.testName, f.suiteFile, s.startLine, s.endLine, f.extraction!.boundary, f.extraction!.method];
}

const TITLE_DIAGNOSTIC = "jest-title-without-body";

// --- Recognition ---

test("two failures in one file: separate names, the first starts at FAIL, the second at its title", () => {
  const { failures, codes } = jest(
    log(
      "FAIL tests/format/a.test.js",
      "a.md > format",
      "    Expected: x",
      "    Received: y",
      "",
      "b.md > format",
      "    snapshot mismatch",
      "",
      " › 2 snapshots failed.",
      SUITES,
    ),
  );
  assert.deepEqual(failures.map(shape), [
    ["a.md > format", "tests/format/a.test.js", 1, 4, "complete", "jest-fail-block"],
    ["b.md > format", "tests/format/a.test.js", 6, 7, "complete", "jest-fail-block"],
  ]);
  assert.equal(failures[0].rawText, "FAIL tests/format/a.test.js\na.md > format\n    Expected: x\n    Received: y");
  assert.equal(failures[1].rawText, "b.md > format\n    snapshot mismatch");
  assert.ok(!codes.some(([c]) => c === TITLE_DIAGNOSTIC));
});

test("a body indented by one space is accepted", () => {
  const { failures } = jest(log("FAIL a.test.js", "x > one", " boom", SUITES));
  assert.deepEqual(failures.map(shape), [["x > one", "a.test.js", 1, 3, "complete", "jest-fail-block"]]);
});

test("a body indented by four spaces is accepted", () => {
  const { failures } = jest(log("FAIL a.test.js", "x > one", "    boom", SUITES));
  assert.deepEqual(failures.map(shape), [["x > one", "a.test.js", 1, 3, "complete", "jest-fail-block"]]);
});

test("the duration on the FAIL line is not part of the file", () => {
  const { failures } = jest(log("FAIL a.test.js (5.2 s)", "x > one", "    boom", SUITES));
  assert.equal(failures[0]?.suiteFile, "a.test.js");
});

// --- Rejection ---

for (const [what, body] of [
  ["a tab", "\tboom"],
  ["an unindented line", "boom"],
] as const) {
  test(`a title whose next line is ${what} is no failure and gets ${TITLE_DIAGNOSTIC}`, () => {
    const { failures, codes } = jest(log("FAIL a.test.js", "x > one", body, SUITES));
    assert.deepEqual(failures, []);
    assert.deepEqual(
      codes.filter(([c]) => c === TITLE_DIAGNOSTIC),
      [[TITLE_DIAGNOSTIC, 2]],
    );
  });
}

test(`a blank line between title and body: no failure, and ${TITLE_DIAGNOSTIC}`, () => {
  const { failures, codes } = jest(log("FAIL a.test.js", "x > one", "", "    boom", SUITES));
  assert.deepEqual(failures, []);
  assert.deepEqual(
    codes.filter(([c]) => c === TITLE_DIAGNOSTIC),
    [[TITLE_DIAGNOSTIC, 2]],
  );
});

test("a blank line between FAIL and the first title: the section has no titles and no diagnostic", () => {
  const { failures, codes } = jest(log("FAIL a.test.js", "", "x > one", "    boom", SUITES));
  assert.deepEqual(failures, []);
  assert.ok(!codes.some(([c]) => c === TITLE_DIAGNOSTIC));
});

test("a column-0 line without ' > ' is not a title and gets no diagnostic", () => {
  const { failures, codes } = jest(log("FAIL a.test.js", "x one", "    boom", SUITES));
  assert.deepEqual(failures, []);
  assert.ok(!codes.some(([c]) => c === TITLE_DIAGNOSTIC));
});

test("a title-shaped line not after a blank line ends the failure and starts nothing", () => {
  const { failures, codes } = jest(log("FAIL a.test.js", "x > one", "    boom", "x > two", "    bang", SUITES));
  assert.deepEqual(failures.map(shape), [["x > one", "a.test.js", 1, 3, "complete", "jest-fail-block"]]);
  assert.ok(!codes.some(([c]) => c === TITLE_DIAGNOSTIC));
});

test("known limitation: a title directly after an unrecognised column-0 line is not extracted", () => {
  const { failures, codes } = jest(
    log("FAIL a.test.js", "x > one", "    boom", "", "Some other text", "x > two", "    bang", SUITES),
  );
  assert.deepEqual(failures.map(shape), [["x > one", "a.test.js", 1, 3, "complete", "jest-fail-block"]]);
  assert.ok(!codes.some(([c]) => c === TITLE_DIAGNOSTIC));
});

// Probes: the next line is a tab, so a line that reached the title check would get
// jest-title-without-body. No diagnostic proves the position or section rule
// rejected it before that check, not merely that nothing was extracted.

test("probe: after a blank line following FAIL, a title-shaped line is never checked", () => {
  const { failures, codes } = jest(log("FAIL a.test.js", "", "x > one", "\tboom", SUITES));
  assert.deepEqual(failures, []);
  assert.ok(!codes.some(([c]) => c === TITLE_DIAGNOSTIC));
});

test("probe: a title-shaped line not after a blank line is never checked", () => {
  const { failures, codes } = jest(log("FAIL a.test.js", "x > one", "    boom", "x > two", "\tbang", SUITES));
  assert.deepEqual(failures.map(shape), [["x > one", "a.test.js", 1, 3, "complete", "jest-fail-block"]]);
  assert.ok(!codes.some(([c]) => c === TITLE_DIAGNOSTIC));
});

test("probe: a title-shaped line directly after an unrecognised column-0 line is never checked", () => {
  const { failures, codes } = jest(
    log("FAIL a.test.js", "x > one", "    boom", "", "Some other text", "x > two", "\tbang", SUITES),
  );
  assert.deepEqual(failures.map(shape), [["x > one", "a.test.js", 1, 3, "complete", "jest-fail-block"]]);
  assert.ok(!codes.some(([c]) => c === TITLE_DIAGNOSTIC));
});

test("probe: in a section with a ● line, a title-shaped line is never checked", () => {
  const { failures, codes } = jest(
    log("FAIL a.test.js", "x > one", "\tboom", "  ● x › two", "", "    Expected 1", SUITES),
  );
  assert.deepEqual(failures.map(shape), [["x › two", "a.test.js", 4, 6, "complete", "jest-fail-block"]]);
  assert.ok(!codes.some(([c]) => c === TITLE_DIAGNOSTIC));
});

test("a first line after FAIL that fails the shape rule: a later valid title is not extracted either", () => {
  const { failures, codes } = jest(
    log("FAIL a.test.js", "not a title", "    some body", "", "x > two", "    another body", SUITES),
  );
  assert.deepEqual(failures, []);
  assert.ok(!codes.some(([c]) => c === TITLE_DIAGNOSTIC));
});

test("a first title that fails the body rule still lets later titles count, and the next one starts at its title", () => {
  const { failures, codes } = jest(log("FAIL a.test.js", "x > one", "\tboom", "", "x > two", "    bang", SUITES));
  assert.deepEqual(failures.map(shape), [["x > two", "a.test.js", 5, 6, "complete", "jest-fail-block"]]);
  assert.deepEqual(
    codes.filter(([c]) => c === TITLE_DIAGNOSTIC),
    [[TITLE_DIAGNOSTIC, 2]],
  );
});

for (const marker of ["Snapshot Summary > x", "##[error]a > b", "Test Suites: a > b", "PASS a > b.test.js"]) {
  test(`a marker never becomes a title, even with ' > ': ${JSON.stringify(marker)}`, () => {
    const { failures, codes } = jest(log("FAIL a.test.js", marker, "    body", SUITES));
    assert.deepEqual(failures, []);
    assert.ok(!codes.some(([c]) => c === TITLE_DIAGNOSTIC));
  });
}

test("a title under a PASS line is not a failure", () => {
  const { failures } = jest(
    log("FAIL a.test.js", "x > one", "    boom", "PASS b.test.js", "y > two", "    body", SUITES),
  );
  assert.deepEqual(failures.map(shape), [["x > one", "a.test.js", 1, 3, "complete", "jest-fail-block"]]);
});

test("a title inside a multi-line ##[ annotation is annotation text, not a failure", () => {
  const ts = "2026-01-01T00:00:00.0000000Z ";
  const { failures } = jest(
    [`${ts}##[error]Assertion failed`, "FAIL a.test.js", "x > one", "    boom", `${ts}done`].join("\n") + "\n",
  );
  assert.deepEqual(failures, []);
});

// --- Section handling ---

test("a ● line anywhere in the section, even after a title, means the ● rules read the whole section", () => {
  const { failures } = jest(log("FAIL a.test.js", "x > one", "    boom", "  ● x › two", "", "    Expected 1", SUITES));
  assert.deepEqual(failures.map(shape), [["x › two", "a.test.js", 4, 6, "complete", "jest-fail-block"]]);
});

// --- Boundaries ---

test("the snapshot count ends a failure, is not part of it, and starts nothing", () => {
  const { failures } = jest(
    log("FAIL a.test.js", "x > one", "    boom", "", " › 1 snapshot failed.", "    indented after", SUITES),
  );
  assert.deepEqual(failures.map(shape), [["x > one", "a.test.js", 1, 3, "complete", "jest-fail-block"]]);
});

test("a column-0 line without ' > ' ends a failure, and the lines after it belong to none", () => {
  const { failures } = jest(log("FAIL a.test.js", "x > one", "    boom", "Snapshot Summary", "    indented", SUITES));
  assert.deepEqual(failures.map(shape), [["x > one", "a.test.js", 1, 3, "complete", "jest-fail-block"]]);
});

test("a ##[ marker ends a failure as complete", () => {
  const { failures } = jest(log("FAIL a.test.js", "x > one", "    boom", "##[group]Run next step", "    later"));
  assert.deepEqual(failures.map(shape), [["x > one", "a.test.js", 1, 3, "complete", "jest-fail-block"]]);
});

test("a log that ends inside a failure is truncated", () => {
  const { failures } = jest(log("FAIL a.test.js", "x > one", "    boom"));
  assert.deepEqual(failures.map(shape), [["x > one", "a.test.js", 1, 3, "truncated", "jest-fail-block"]]);
});

// --- Identity ---

test("the same title in two files gives two failures, and each summary entry merges into its own file's", () => {
  const { failures, codes } = jest(
    log(
      "FAIL a.test.js",
      "x > one",
      "    boom",
      "FAIL b.test.js",
      "x > one",
      "    boom",
      SUMMARY,
      "FAIL b.test.js",
      "x > one",
      "    boom",
      "FAIL a.test.js",
      "x > one",
      "    boom",
      SUITES,
    ),
  );
  assert.deepEqual(failures.map(shape), [
    ["x > one", "a.test.js", 1, 3, "complete", "jest-fail-block"],
    ["x > one", "b.test.js", 4, 6, "complete", "jest-fail-block"],
  ]);
  const { diagnostics } = extractFailures(
    log(
      "FAIL a.test.js",
      "x > one",
      "    boom",
      "FAIL b.test.js",
      "x > one",
      "    boom",
      SUMMARY,
      "FAIL b.test.js",
      "x > one",
      "    boom",
      "FAIL a.test.js",
      "x > one",
      "    boom",
      SUITES,
    ),
  );
  assert.deepEqual(
    diagnostics.filter((d) => d.code === "duplicate-failure-block").map((d) => [d.line, d.message]),
    [
      [8, 'Repeats the failure at line 4: an entry in "Summary of all failing tests".'],
      [11, 'Repeats the failure at line 1: an entry in "Summary of all failing tests".'],
    ],
  );
  assert.ok(!codes.some(([c]) => c === "possible-duplicate"));
});

test("the same title twice in one section gives two failures", () => {
  const { failures } = jest(log("FAIL a.test.js", "x > one", "    boom", "", "x > one", "    boom", SUITES));
  assert.deepEqual(failures.map(shape), [
    ["x > one", "a.test.js", 1, 3, "complete", "jest-fail-block"],
    ["x > one", "a.test.js", 5, 6, "complete", "jest-fail-block"],
  ]);
});

// --- Summary merging ---

test("a summary entry identical to its run failure is merged, with duplicate-failure-block", () => {
  const { failures, codes } = jest(
    log("FAIL a.test.js", "x > one", "    boom", SUMMARY, "FAIL a.test.js", "x > one", "    boom", SUITES),
  );
  assert.deepEqual(failures.map(shape), [["x > one", "a.test.js", 1, 3, "complete", "jest-fail-block"]]);
  assert.deepEqual(
    codes.filter(([c]) => c === "duplicate-failure-block"),
    [["duplicate-failure-block", 5]],
  );
});

test("a summary entry whose text differs (replacement characters) is kept as its own failure, not merged", () => {
  const { failures, codes } = jest(
    log(
      "FAIL a.test.js",
      "x > one",
      '    title: "ABC 🇯🇵"',
      SUMMARY,
      "FAIL a.test.js",
      "x > one",
      '    title: "ABC ����"',
      SUITES,
    ),
  );
  assert.deepEqual(failures.map(shape), [
    ["x > one", "a.test.js", 1, 3, "complete", "jest-fail-block"],
    ["x > one", "a.test.js", 5, 7, "complete", "jest-summary-entry"],
  ]);
  assert.ok(!codes.some(([c]) => c === "duplicate-failure-block" || c === "ambiguous-summary-match"));
});

test("a summary entry matching two identical run failures is kept, with ambiguous-summary-match", () => {
  const { failures, codes } = jest(
    log(
      "FAIL a.test.js",
      "x > one",
      "    boom",
      "FAIL a.test.js",
      "x > one",
      "    boom",
      SUMMARY,
      "FAIL a.test.js",
      "x > one",
      "    boom",
      SUITES,
    ),
  );
  assert.deepEqual(
    failures.map((f) => [f.extraction!.span.startLine, f.extraction!.method]),
    [
      [1, "jest-fail-block"],
      [4, "jest-fail-block"],
      [8, "jest-summary-entry"],
    ],
  );
  assert.deepEqual(
    codes.filter(([c]) => c === "ambiguous-summary-match"),
    [["ambiguous-summary-match", 8]],
  );
  assert.ok(!codes.some(([c]) => c === "duplicate-failure-block"));
});

test("a summary entry from another run is not merged", () => {
  const { failures } = jest(
    log("FAIL a.test.js", "x > one", "    boom", SUITES, SUMMARY, "FAIL a.test.js", "x > one", "    boom", SUITES),
  );
  assert.deepEqual(
    failures.map((f) => [f.extraction!.span.startLine, f.extraction!.method]),
    [
      [1, "jest-fail-block"],
      [6, "jest-summary-entry"],
    ],
  );
});

// --- Evidence ---

test("spans use original line numbers, and each segment is exactly its lines of the log", () => {
  const input = log(
    "##[group]Run yarn test",
    "yarn run v1.22.22",
    "##[endgroup]",
    "FAIL a.test.js",
    "x > one",
    "    Expected: 1",
    "    Received: 2",
    "",
    "x > two",
    "    TypeError: nope",
    SUITES,
  );
  const lines = input.split("\n");
  const { failures } = jest(input);
  assert.deepEqual(
    failures.map((f) => [f.extraction!.span.startLine, f.extraction!.span.endLine]),
    [
      [4, 7],
      [9, 10],
    ],
  );
  for (const f of failures) {
    assert.equal(f.segments!.length, 1);
    const seg = f.segments![0];
    assert.equal(seg.text, lines.slice(seg.startLine - 1, seg.endLine).join("\n"));
    assert.equal(f.rawText, seg.text);
  }
  // The evidence lines a label would mark sit inside their own failure's segment.
  const covers = (f: Failure, line: number) => f.segments!.some((s) => s.startLine <= line && line <= s.endLine);
  assert.ok(covers(failures[0], 6) && covers(failures[0], 7));
  assert.ok(covers(failures[1], 10) && !covers(failures[0], 10));
});
