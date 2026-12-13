import { test } from "node:test";
import assert from "node:assert/strict";
import { cleanLog, nxStreamPrefixes } from "../src/log-cleaning.js";
import { extractFailures } from "../src/parser.js";
import type { Failure } from "../src/types.js";

// Jest output behind an observed Nx stream prefix. Rules come from
// docs/design/failure-evidence-boundaries.md, section "Jest", bullet "Nx stream prefix".

const TS = "2026-01-01T00:00:00.0000000Z ";
const ESC = "\x1b";

/** The exact coloured prefix seen in the logs, before cleaning. */
function prefix(name = "twenty-server", colour = "92"): string {
  return `${ESC}[1m${ESC}[${colour}m${name}:${ESC}[39m${ESC}[22m `;
}

/** Each line gets a timestamp and the prefix, as in the downloaded logs. */
function prefixed(...lines: string[]): string {
  return lines.map((l) => TS + prefix() + l).join("\n") + "\n";
}

const SUITES = "Test Suites: 1 failed, 1 total";

function shape(f: Failure): [string, string | undefined, number, number, string, string] {
  const s = f.extraction!.span;
  return [f.testName, f.suiteFile, s.startLine, s.endLine, f.extraction!.boundary, f.extraction!.method];
}

function jest(input: string): Failure[] {
  return extractFailures(input).failures.filter((f) => f.framework === "jest");
}

// --- Detection ---

test("the exact coloured prefix after a timestamp is recognised, as it reads after cleaning", () => {
  assert.deepEqual(nxStreamPrefixes(TS + prefix() + " FAIL a.test.js\n"), ["twenty-server: ", undefined]);
});

test("another project name is recognised", () => {
  assert.deepEqual(nxStreamPrefixes(TS + prefix("my-app_2.web/ui@x") + "text"), ["my-app_2.web/ui@x: "]);
});

test("the prefix without a timestamp, and after a byte order mark and a timestamp, is recognised", () => {
  assert.deepEqual(nxStreamPrefixes(prefix() + "text\n﻿" + TS + prefix() + "text"), [
    "twenty-server: ",
    "twenty-server: ",
  ]);
});

for (const [what, line] of [
  ["plain text without colour codes", TS + "twenty-server: FAIL a.test.js"],
  ["a normal colour (32) instead of a bright one", TS + prefix("twenty-server", "32") + "x"],
  ["a code outside 90 to 97 (98)", TS + prefix("twenty-server", "98") + "x"],
  ["a missing bold reset", TS + `${ESC}[1m${ESC}[92mtwenty-server:${ESC}[39m x`],
  ["no space after the reset", TS + `${ESC}[1m${ESC}[92mtwenty-server:${ESC}[39m${ESC}[22mx`],
  ["an empty project name", TS + `${ESC}[1m${ESC}[92m:${ESC}[39m${ESC}[22m x`],
  ["the form inside a line, not at its start", TS + "see " + prefix() + "x"],
] as const) {
  test(`not a prefix: ${what}`, () => {
    assert.deepEqual(nxStreamPrefixes(line), [undefined]);
  });
}

test("prefixes are listed one per line, with CRLF line endings too", () => {
  assert.deepEqual(nxStreamPrefixes(TS + prefix() + "a\r\nplain\r\n" + TS + prefix() + "b"), [
    "twenty-server: ",
    undefined,
    "twenty-server: ",
  ]);
});

// --- Extraction through the marker view ---

test("a prefixed ● failure is found; its evidence keeps the prefix and its original lines", () => {
  const input =
    TS +
    "##[group]Run npx nx affected\n" +
    prefixed(" FAIL  test/a.test.ts", "  ● A › fails", "", "    Expected: 1", "    Received: 2", "", SUITES);
  const failures = jest(input);
  assert.deepEqual(failures.map(shape), [["A › fails", "test/a.test.ts", 3, 6, "complete", "jest-fail-block"]]);
  const cleaned = cleanLog(input).split("\n");
  const seg = failures[0].segments![0];
  assert.equal(seg.text, cleaned.slice(seg.startLine - 1, seg.endLine).join("\n"));
  assert.ok(seg.text.startsWith("twenty-server:   ● A › fails"));
  assert.equal(failures[0].rawText, seg.text);
});

test("with CRLF line endings and a byte order mark, prefixes stay on their own lines", () => {
  const input = "﻿" + prefixed("FAIL a.test.js", "  ● A › fails", "    boom", "", SUITES).replace(/\n/g, "\r\n");
  const failures = jest(input);
  assert.deepEqual(failures.map(shape), [["A › fails", "a.test.js", 2, 3, "complete", "jest-fail-block"]]);
  const cleaned = cleanLog(input).split("\n");
  assert.equal(failures[0].segments![0].text, cleaned.slice(1, 3).join("\n"));
  assert.equal(failures[0].segments![0].text, "twenty-server:   ● A › fails\ntwenty-server:     boom");
});

test("a line that is only the prefix is blank, so trailing blank lines are dropped", () => {
  const failures = jest(prefixed("FAIL a.test.js", "  ● A › fails", "    boom", "", "", SUITES));
  assert.deepEqual(failures.map(shape), [["A › fails", "a.test.js", 2, 3, "complete", "jest-fail-block"]]);
});

test("indentation is read after the prefix: a bullet with 2 spaces counts, with 3 it is nested", () => {
  const two = jest(prefixed("FAIL a.test.js", "  ● A › fails", "    boom", SUITES));
  assert.deepEqual(
    two.map((f) => f.testName),
    ["A › fails"],
  );
  const three = jest(prefixed("FAIL a.test.js", "   ● A › fails", "    boom", SUITES));
  assert.deepEqual(three, []);
});

test("a marker directly after the prefix is read: FAIL with 0 and 1 leading spaces, not 2", () => {
  for (const [fail, found] of [
    ["FAIL a.test.js", true],
    [" FAIL a.test.js", true],
    ["  FAIL a.test.js", false],
  ] as const) {
    const failures = jest(prefixed(fail, "  ● A › fails", "    boom", SUITES));
    assert.equal(failures.length, found ? 1 : 0, fail);
  }
});

test("the same lines with a plain, uncoloured prefix are not recognised", () => {
  const plain = ["FAIL a.test.js", "  ● A › fails", "    boom", SUITES]
    .map((l) => TS + "twenty-server: " + l)
    .join("\n");
  assert.deepEqual(jest(plain), []);
});

test("an intact prefixed summary entry is merged into its failure", () => {
  const { failures, diagnostics } = extractFailures(
    prefixed(
      "FAIL a.test.js",
      "  ● A › fails",
      "    boom",
      "Summary of all failing tests",
      "FAIL a.test.js",
      "  ● A › fails",
      "    boom",
      SUITES,
    ),
  );
  assert.deepEqual(failures.map(shape), [["A › fails", "a.test.js", 2, 3, "complete", "jest-fail-block"]]);
  assert.deepEqual(
    diagnostics.filter((d) => d.code === "duplicate-failure-block").map((d) => d.line),
    [6],
  );
});

test("known limitation: a summary chopped into pieces is not reconstructed, and a piece can be a malformed entry", () => {
  const failures = jest(
    prefixed(
      "FAIL test/a.test.ts",
      "  ● A tools › fails",
      "    boom",
      "Summary of all failing tests",
      "FAIL test/a.te",
      "st.ts",
      "  ● A",
      " tools › fails",
      "    boom",
      SUITES,
    ),
  );
  assert.deepEqual(
    failures.map((f) => [f.testName, f.suiteFile, f.extraction!.method]),
    [
      ["A tools › fails", "test/a.test.ts", "jest-fail-block"],
      ["A", "test/a.te", "jest-summary-entry"],
    ],
  );
});

// --- Other extractors are unchanged ---

test("a prefixed pytest log is still not read by the pytest extractor", () => {
  const input = prefixed(
    "=================================== FAILURES ===================================",
    "___________________________________ test_a ____________________________________",
    "E   assert 1 == 2",
    "=========================== short test summary info ============================",
  );
  const { failures } = extractFailures(input);
  assert.deepEqual(
    failures.map((f) => [f.framework, f.testName]),
    [["generic", "unrecognized-log-format"]],
  );
});

test("a log without the prefix gives the same result as before", () => {
  const input = ["FAIL a.test.js", "  ● A › fails", "    boom", SUITES].join("\n") + "\n";
  assert.deepEqual(nxStreamPrefixes(input), [undefined, undefined, undefined, undefined, undefined]);
  assert.deepEqual(jest(input).map(shape), [["A › fails", "a.test.js", 2, 3, "complete", "jest-fail-block"]]);
});
