import { test } from "node:test";
import assert from "node:assert/strict";
import { EVIDENCE_LINE_LIMIT, formatEvidenceLines } from "../src/evidence-text.js";

test("evidence lines are numbered from each segment's own start line", () => {
  const lines = formatEvidenceLines([
    { startLine: 8, endLine: 9, text: "first\nsecond" },
    { startLine: 12, endLine: 12, text: "third" },
  ]);
  assert.deepEqual(lines, [" 8 | first", " 9 | second", "12 | third"]);
});

test("a blank evidence line keeps its number and gets no trailing space", () => {
  assert.deepEqual(formatEvidenceLines([{ startLine: 1, endLine: 3, text: "a\n\nc" }]), ["1 | a", "2 |", "3 | c"]);
});

test("at most 20 lines are shown, then how many more there are", () => {
  assert.equal(EVIDENCE_LINE_LIMIT, 20);
  const text = Array.from({ length: 25 }, (_, i) => `line ${i + 1}`).join("\n");
  const lines = formatEvidenceLines([{ startLine: 100, endLine: 124, text }]);
  assert.equal(lines.length, 21);
  assert.equal(lines[0], "100 | line 1");
  assert.equal(lines[19], "119 | line 20");
  assert.equal(lines[20], "... 5 more line(s) (see --json)");
});

test("the limit counts lines, not segments", () => {
  const segments = Array.from({ length: 3 }, (_, s) => ({
    startLine: 1 + s * 10,
    endLine: 8 + s * 10,
    text: Array.from({ length: 8 }, (_, i) => `s${s} l${i}`).join("\n"),
  }));
  const lines = formatEvidenceLines(segments);
  assert.equal(lines.length, 21);
  assert.equal(lines[19], "24 | s2 l3");
  assert.equal(lines[20], "... 4 more line(s) (see --json)");
});

test("exactly 20 lines are all shown, with no 'more' line", () => {
  const text = Array.from({ length: 20 }, (_, i) => `l${i}`).join("\n");
  const lines = formatEvidenceLines([{ startLine: 1, endLine: 20, text }]);
  assert.equal(lines.length, 20);
  assert.doesNotMatch(lines.join("\n"), /more line/);
});

test("no segments give no lines", () => {
  assert.deepEqual(formatEvidenceLines([]), []);
});
