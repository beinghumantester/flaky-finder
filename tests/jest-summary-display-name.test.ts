import { test } from "node:test";
import assert from "node:assert/strict";
import { sameJestFile, summaryFileMatchesRunFile } from "../src/merge.js";
import { extractFailures } from "../src/parser.js";

// A Jest summary entry merges into a run failure whose FAIL line shows a project display
// name before the path, which the summary does not print. Rules come from
// docs/design/failure-evidence-boundaries.md, "Duplicate removal", "Jest summary",
// "Project display name". The first argument is the run failure's file, the second the
// summary entry's: the rule works in that direction only.

function log(...lines: string[]): string {
  return lines.join("\n") + "\n";
}

const SUITES = "Test Suites: 1 failed, 1 total";
const SUMMARY = "Summary of all failing tests";

// --- The file check ---

test("a run file with a display name before the summary's relative path matches", () => {
  assert.ok(summaryFileMatchesRunFile("channels src/components/Button.test.tsx", "src/components/Button.test.tsx"));
});

test("another display name, including one with spaces, matches", () => {
  assert.ok(summaryFileMatchesRunFile("web src/a.test.ts", "src/a.test.ts"));
  assert.ok(summaryFileMatchesRunFile("Core upload  admin/src/a.test.ts", "admin/src/a.test.ts"));
});

test("backslashes are read as / before comparing, as for the existing rules", () => {
  assert.ok(summaryFileMatchesRunFile("channels src\\a.test.ts", "src/a.test.ts"));
});

test("one direction only: a summary file longer than the run file does not match", () => {
  assert.ok(!summaryFileMatchesRunFile("src/a.test.ts", "channels src/a.test.ts"));
});

test("a summary file that is only a file name, with no folder, does not match", () => {
  assert.ok(!summaryFileMatchesRunFile("channels a.test.ts", "a.test.ts"));
});

test("the boundary must be a space: a hyphen or a folder boundary is not a display name", () => {
  assert.ok(!summaryFileMatchesRunFile("channels-admin/src/a.test.ts", "admin/src/a.test.ts"));
  assert.ok(!summaryFileMatchesRunFile("channels-src/a.test.ts", "src/a.test.ts"));
  assert.ok(!summaryFileMatchesRunFile("packages/admin/src/a.test.ts", "admin/src/a.test.ts"));
});

test("a blank display name does not match", () => {
  assert.ok(!summaryFileMatchesRunFile(" src/a.test.ts", "src/a.test.ts"));
  assert.ok(!summaryFileMatchesRunFile("   src/a.test.ts", "src/a.test.ts"));
});

test("known limitation: a path with a space reads the text before it as a display name", () => {
  assert.ok(summaryFileMatchesRunFile("some directory/src/a.test.ts", "directory/src/a.test.ts"));
  // The character before "src/" is "/", not a space, so this is no display name.
  assert.ok(!summaryFileMatchesRunFile("some directory/src/a.test.ts", "src/a.test.ts"));
});

test("an absolute summary file gets no display-name match", () => {
  assert.ok(!summaryFileMatchesRunFile("channels /r/src/a.test.ts", "/r/src/a.test.ts"));
});

test("the existing rules still hold: equal paths, and an absolute path ending in a relative one", () => {
  assert.ok(summaryFileMatchesRunFile("src/a.test.ts", "src/a.test.ts"));
  assert.ok(summaryFileMatchesRunFile("/home/r/repo/src/a.test.ts", "src/a.test.ts"));
  assert.ok(summaryFileMatchesRunFile("src/a.test.ts", "/home/r/repo/src/a.test.ts"));
  assert.ok(!summaryFileMatchesRunFile("src/a.test.ts", "lib/a.test.ts"));
  assert.ok(!summaryFileMatchesRunFile(undefined, "src/a.test.ts"));
  assert.ok(!summaryFileMatchesRunFile("channels src/a.test.ts", undefined));
});

test("sameJestFile itself is unchanged: a display name does not make two files the same", () => {
  assert.ok(!sameJestFile("channels src/a.test.ts", "src/a.test.ts"));
  assert.ok(!sameJestFile("src/a.test.ts", "channels src/a.test.ts"));
});

// --- Through extractFailures and the merge step ---

const codes = (text: string, code: string) =>
  extractFailures(text)
    .diagnostics.filter((d) => d.code === code)
    .map((d) => d.line);
const methods = (text: string) =>
  extractFailures(text).failures.map((f) => [f.extraction?.method, f.extraction?.span.startLine]);

test("a summary entry without the display name merges into its run failure", () => {
  const text = log(
    "FAIL channels src/a.test.ts (1494 MB heap size)",
    "  ● A › fails",
    "    boom",
    SUMMARY,
    "FAIL src/a.test.ts (1494 MB heap size)",
    "  ● A › fails",
    "    boom",
    SUITES,
  );
  assert.deepEqual(methods(text), [["jest-fail-block", 2]]);
  assert.deepEqual(codes(text, "duplicate-failure-block"), [6]);
});

test("the same file but a different test name is not merged", () => {
  const text = log(
    "FAIL channels src/a.test.ts",
    "  ● A › fails",
    "    boom",
    SUMMARY,
    "FAIL src/a.test.ts",
    "  ● A › other",
    "    boom",
    SUITES,
  );
  assert.deepEqual(methods(text), [
    ["jest-fail-block", 2],
    ["jest-summary-entry", 6],
  ]);
  assert.deepEqual(codes(text, "duplicate-failure-block"), []);
});

test("the same file and name but different text is not merged", () => {
  const text = log(
    "FAIL channels src/a.test.ts",
    "  ● A › fails",
    "    boom",
    SUMMARY,
    "FAIL src/a.test.ts",
    "  ● A › fails",
    "    bang",
    SUITES,
  );
  assert.deepEqual(methods(text), [
    ["jest-fail-block", 2],
    ["jest-summary-entry", 6],
  ]);
});

test("a summary entry of another run is not merged", () => {
  const text = log(
    "FAIL channels src/a.test.ts",
    "  ● A › fails",
    "    boom",
    SUITES,
    SUMMARY,
    "FAIL src/a.test.ts",
    "  ● A › fails",
    "    boom",
    SUITES,
  );
  assert.deepEqual(methods(text), [
    ["jest-fail-block", 2],
    ["jest-summary-entry", 7],
  ]);
});

test("two candidate run failures in two projects: the entry is kept, ambiguous, and nothing is merged", () => {
  const text = log(
    "FAIL web src/a.test.ts",
    "  ● A › fails",
    "    boom",
    "FAIL api src/a.test.ts",
    "  ● A › fails",
    "    boom",
    SUMMARY,
    "FAIL src/a.test.ts",
    "  ● A › fails",
    "    boom",
    SUITES,
  );
  assert.deepEqual(methods(text), [
    ["jest-fail-block", 2],
    ["jest-fail-block", 5],
    ["jest-summary-entry", 9],
  ]);
  assert.deepEqual(codes(text, "ambiguous-summary-match"), [9]);
  assert.deepEqual(codes(text, "duplicate-failure-block"), []);
});

test("reversed: a display name only in the summary does not merge", () => {
  const text = log(
    "FAIL src/a.test.ts",
    "  ● A › fails",
    "    boom",
    SUMMARY,
    "FAIL channels src/a.test.ts",
    "  ● A › fails",
    "    boom",
    SUITES,
  );
  assert.deepEqual(methods(text), [
    ["jest-fail-block", 2],
    ["jest-summary-entry", 6],
  ]);
});
