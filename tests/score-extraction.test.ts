import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import {
  formatReport,
  runCli,
  scoreExtraction,
  ScoreInputError,
  type Label,
  type ScoreInput,
  type ToolResult,
} from "../evaluation/score-extraction.js";

// Hand-made cases. Each log is 60 lines of text unless a test says otherwise.
const LOG = "a.log";

function label(over: Partial<Label> & { id: string; startLine: number; endLine: number }): Label {
  return {
    logId: LOG,
    framework: "pytest",
    testName: "tests/test_a.py::test_one",
    headerName: "test_one",
    evidenceLines: [over.startLine + 1],
    repeatOf: null,
    labelStatus: "certain",
    notes: "",
    ...over,
  };
}

function result(startLine: number, endLine: number, over: Partial<ToolResult> = {}): ToolResult {
  return {
    testName: "test_one",
    framework: "pytest",
    verdict: "UNVERIFIED",
    extraction: { span: { startLine, endLine } },
    segments: [{ startLine, endLine }],
    ...over,
  };
}

function lines(n = 60, blank: number[] = []): string[] {
  return Array.from({ length: n }, (_, i) => (blank.includes(i + 1) ? "   " : `line ${i + 1}`));
}

function input(labels: Label[], results: ToolResult[], extra: Partial<ScoreInput> = {}): ScoreInput {
  return {
    labels: { labels, outOfScope: [] },
    outputs: { [LOG]: { results } },
    logLines: { [LOG]: lines() },
    ...extra,
  };
}

test("one exact match: matched, precision and recall 1/1, evidence correct", () => {
  const rep = scoreExtraction(input([label({ id: "a#1", startLine: 10, endLine: 20 })], [result(10, 20)]));
  assert.equal(rep.total.labelOutcomes.matched, 1);
  assert.deepEqual([rep.total.precision.num, rep.total.precision.den], [1, 1]);
  assert.deepEqual([rep.total.recall.num, rep.total.recall.den], [1, 1]);
  assert.equal(rep.evidence[0].correct, true);
  assert.deepEqual([rep.evidence[0].startDiff, rep.evidence[0].endDiff], [0, 0]);
});

test("the test name may match either testName or headerName, after trimming", () => {
  const l = label({ id: "a#1", startLine: 10, endLine: 20 });
  for (const name of ["test_one", "  tests/test_a.py::test_one "]) {
    const rep = scoreExtraction(input([l], [result(10, 20, { testName: name })]));
    assert.equal(rep.total.labelOutcomes.matched, 1, name);
  }
  const rep = scoreExtraction(input([l], [result(10, 20, { testName: "test_two" })]));
  assert.equal(rep.total.labelOutcomes.missed, 1);
  assert.equal(rep.total.observationOutcomes.invented, 1);
});

test("a different framework is not a candidate", () => {
  const rep = scoreExtraction(
    input([label({ id: "a#1", startLine: 10, endLine: 20 })], [result(10, 20, { framework: "jest" })]),
  );
  assert.equal(rep.total.labelOutcomes.missed, 1);
  assert.equal(rep.total.observationOutcomes.invented, 1);
});

test("one miss: recall 0/1, precision n/a", () => {
  const rep = scoreExtraction(input([label({ id: "a#1", startLine: 10, endLine: 20 })], []));
  assert.equal(rep.total.labelOutcomes.missed, 1);
  assert.deepEqual(rep.total.recall, { num: 0, den: 1, value: 0 });
  assert.deepEqual(rep.total.precision, { num: 0, den: 0, value: null });
});

test("one invented observation lowers precision", () => {
  const rep = scoreExtraction(
    input([label({ id: "a#1", startLine: 10, endLine: 20 })], [result(10, 20), result(40, 45, { testName: "x" })]),
  );
  assert.equal(rep.total.observationOutcomes.invented, 1);
  assert.deepEqual([rep.total.precision.num, rep.total.precision.den], [1, 2]);
  assert.deepEqual([rep.total.recall.num, rep.total.recall.den], [1, 1]);
});

test("a repeat extracted as its own failure is a duplicate: lowers precision, not recall", () => {
  const labels = [
    label({ id: "a#1", startLine: 10, endLine: 20 }),
    label({ id: "a#2", startLine: 50, endLine: 50, evidenceLines: [50], repeatOf: "a#1" }),
  ];
  const rep = scoreExtraction(input(labels, [result(10, 20), result(50, 50)]));
  assert.equal(rep.total.observationOutcomes.duplicate, 1);
  assert.equal(rep.total.observationOutcomes.invented, 0);
  assert.deepEqual([rep.total.precision.num, rep.total.precision.den], [1, 2]);
  assert.deepEqual([rep.total.recall.num, rep.total.recall.den], [1, 1]);
  assert.deepEqual(rep.duplicates.repeatsReportedAsFailures, ["a#2"]);
  assert.deepEqual([rep.duplicates.rate.num, rep.duplicates.rate.den], [0, 1]);
});

test("a repeat the tool does not extract is handled correctly", () => {
  const labels = [
    label({ id: "a#1", startLine: 10, endLine: 20 }),
    label({ id: "a#2", startLine: 50, endLine: 50, evidenceLines: [50], repeatOf: "a#1" }),
  ];
  const rep = scoreExtraction(input(labels, [result(10, 20)]));
  assert.deepEqual([rep.duplicates.rate.num, rep.duplicates.rate.den], [1, 1]);
  assert.deepEqual([rep.total.precision.num, rep.total.precision.den], [1, 1]);
});

test("evidence: a missing evidence line fails coverage, extra lines cannot make up for it", () => {
  const l = label({ id: "a#1", startLine: 10, endLine: 20, evidenceLines: [12, 18] });
  const r = result(10, 20, { segments: [{ startLine: 10, endLine: 15 }] });
  const rep = scoreExtraction(input([l], [r]));
  assert.equal(rep.total.labelOutcomes.matched, 1, "still a match: the test was found");
  assert.equal(rep.evidence[0].correct, false);
  assert.match(rep.evidence[0].reasons.join(), /coverage: evidence line\(s\) 18/);
  assert.deepEqual([rep.total.evidence.num, rep.total.evidence.den], [0, 1]);
});

test("evidence: a segment outside the extracted span does not count and makes evidence wrong", () => {
  // Label 10-20, evidence on 15. The tool's span is 10-12 but its segment claims line 15.
  const l = label({ id: "a#1", startLine: 10, endLine: 20, evidenceLines: [15] });
  const r = result(10, 12, { segments: [{ startLine: 15, endLine: 15 }] });
  const rep = scoreExtraction(input([l], [r]));
  assert.equal(rep.total.labelOutcomes.matched, 1);
  assert.equal(rep.evidence[0].correct, false);
  assert.match(rep.evidence[0].reasons.join(), /evidence line\(s\) 15 not in primary evidence inside the span/);
  assert.match(rep.evidence[0].reasons.join(), /segment\(s\) 15-15 outside the extracted span/);
});

test("evidence: captured output does not count, only primary segments", () => {
  const l = label({ id: "a#1", startLine: 10, endLine: 20, evidenceLines: [12] });
  const r = result(10, 20, { segments: [] });
  const rep = scoreExtraction(input([l], [r]));
  assert.equal(rep.evidence[0].correct, false);
  assert.match(rep.evidence[0].reasons.join(), /no primary evidence/);
});

test("evidence: at most 2 non-blank lines outside the labelled range; blank lines are not counted", () => {
  const l = label({ id: "a#1", startLine: 10, endLine: 20 });
  const two = scoreExtraction(input([l], [result(8, 20)]));
  assert.equal(two.evidence[0].correct, true);
  assert.deepEqual([two.evidence[0].startDiff, two.evidence[0].endDiff], [-2, 0]);
  const three = scoreExtraction(input([l], [result(7, 20)]));
  assert.equal(three.evidence[0].correct, false);
  assert.match(three.evidence[0].reasons.join(), /3 non-blank lines/);
  const blanks = scoreExtraction(input([l], [result(10, 25)], { logLines: { [LOG]: lines(60, [21, 22, 23]) } }));
  assert.equal(blanks.evidence[0].correct, true, "lines 21-23 are blank, so only 24 and 25 count");
});

test("evidence: a span that reaches into another label is wrong", () => {
  const labels = [
    label({ id: "a#1", startLine: 10, endLine: 20 }),
    label({ id: "a#2", startLine: 21, endLine: 21, evidenceLines: [21], repeatOf: "a#1" }),
  ];
  const rep = scoreExtraction(input(labels, [result(10, 21)]));
  assert.equal(rep.evidence[0].correct, false);
  assert.match(rep.evidence[0].reasons.join(), /other label\(s\) a#2/);
});

test("an observation matching only an ambiguous label is left out of precision", () => {
  const l = label({ id: "a#1", startLine: 10, endLine: 20, labelStatus: "ambiguous" });
  const rep = scoreExtraction(input([l], [result(10, 20)]));
  assert.equal(rep.total.observationOutcomes["excluded-ambiguous-label"], 1);
  assert.equal(rep.total.precision.den, 0);
  assert.equal(rep.total.labelled, 0, "ambiguous labels are not in recall");
  assert.equal(rep.total.ambiguousLabels, 1);
});

test("a repeat of an ambiguous failure is itself ambiguous", () => {
  const labels = [
    label({ id: "a#1", startLine: 10, endLine: 20, labelStatus: "ambiguous" }),
    label({ id: "a#2", startLine: 50, endLine: 50, evidenceLines: [50], repeatOf: "a#1" }),
  ];
  const rep = scoreExtraction(input(labels, [result(50, 50)]));
  assert.equal(rep.total.observationOutcomes["excluded-ambiguous-label"], 1);
  assert.equal(rep.duplicates.repeatCases, 0);
});

test("a repeat is ambiguous when any label in its chain is ambiguous, not only the first one", () => {
  // Like a retry: attempt 1 (certain) <- attempt 2 (ambiguous) <- attempt 2's summary (certain).
  const labels = [
    label({ id: "a#1", startLine: 10, endLine: 20 }),
    label({ id: "a#2", startLine: 30, endLine: 40, repeatOf: "a#1", labelStatus: "ambiguous" }),
    label({ id: "a#3", startLine: 50, endLine: 50, evidenceLines: [50], repeatOf: "a#2" }),
  ];
  const rep = scoreExtraction(input(labels, [result(10, 20), result(50, 50)]));
  assert.equal(rep.total.observationOutcomes["excluded-ambiguous-label"], 1);
  assert.equal(rep.total.observationOutcomes.duplicate, 0);
  assert.deepEqual([rep.total.precision.num, rep.total.precision.den], [1, 1]);
  assert.equal(rep.duplicates.repeatCases, 0);
});

test("an observation matching a certain and an ambiguous label is scored against the certain one", () => {
  const labels = [
    label({ id: "a#1", startLine: 10, endLine: 20 }),
    label({ id: "a#2", startLine: 21, endLine: 30, labelStatus: "ambiguous" }),
  ];
  const rep = scoreExtraction(input(labels, [result(10, 30)]));
  assert.equal(rep.total.labelOutcomes.matched, 1);
  assert.equal(rep.total.observationOutcomes.matched, 1);
});

test("one observation covering two labelled failures is an incorrect merge, not a match", () => {
  const labels = [label({ id: "a#1", startLine: 10, endLine: 20 }), label({ id: "a#2", startLine: 21, endLine: 30 })];
  const rep = scoreExtraction(input(labels, [result(10, 30)]));
  assert.equal(rep.total.labelOutcomes["incorrect-merge"], 2);
  assert.equal(rep.total.observationOutcomes["incorrect-merge"], 1);
  assert.deepEqual([rep.total.precision.num, rep.total.precision.den], [0, 1]);
  assert.deepEqual([rep.total.recall.num, rep.total.recall.den], [0, 2]);
  assert.equal(rep.evidence.length, 0, "evidence is scored only for matches");
});

test("two observations for one labelled failure are an incorrect split, not a match", () => {
  const rep = scoreExtraction(
    input([label({ id: "a#1", startLine: 10, endLine: 30 })], [result(10, 15), result(16, 30)]),
  );
  assert.equal(rep.total.labelOutcomes["incorrect-split"], 1);
  assert.equal(rep.total.observationOutcomes["incorrect-split"], 2);
  assert.deepEqual([rep.total.precision.num, rep.total.precision.den], [0, 2]);
  assert.deepEqual([rep.total.recall.num, rep.total.recall.den], [0, 1]);
});

test("a many-to-many tangle is an ambiguous relation, never counted as correct", () => {
  const labels = [label({ id: "a#1", startLine: 10, endLine: 20 }), label({ id: "a#2", startLine: 21, endLine: 30 })];
  const rep = scoreExtraction(input(labels, [result(10, 25), result(15, 30)]));
  assert.equal(rep.total.labelOutcomes["ambiguous-relation"], 2);
  assert.equal(rep.total.observationOutcomes["ambiguous-relation"], 2);
  assert.equal(rep.total.precision.num, 0);
});

test("look-alike distinct failures must both be matched for duplicate handling", () => {
  const labels = [label({ id: "a#1", startLine: 10, endLine: 20 }), label({ id: "a#2", startLine: 21, endLine: 30 })];
  const ok = scoreExtraction(input(labels, [result(10, 20), result(21, 30)]));
  assert.deepEqual([ok.duplicates.rate.num, ok.duplicates.rate.den], [2, 2]);
  const merged = scoreExtraction(input(labels, [result(10, 30)]));
  assert.deepEqual(merged.duplicates.lookAlikesNotMatched, ["a#1", "a#2"]);
});

test("three same-name failures: each occurrence is one duplicate-handling case", () => {
  const labels = [
    label({ id: "a#1", startLine: 10, endLine: 20 }),
    label({ id: "a#2", startLine: 21, endLine: 30 }),
    label({ id: "a#3", startLine: 31, endLine: 40 }),
  ];
  const all = scoreExtraction(input(labels, [result(10, 20), result(21, 30), result(31, 40)]));
  assert.equal(all.duplicates.lookAlikeCases, 3);
  assert.deepEqual([all.duplicates.rate.num, all.duplicates.rate.den], [3, 3]);
  const missing = scoreExtraction(input(labels, [result(10, 20), result(31, 40)]));
  assert.deepEqual([missing.duplicates.rate.num, missing.duplicates.rate.den], [2, 3]);
  assert.deepEqual(missing.duplicates.lookAlikesNotMatched, ["a#2"]);
  const merged = scoreExtraction(input(labels, [result(10, 30), result(31, 40)]));
  assert.deepEqual([merged.duplicates.rate.num, merged.duplicates.rate.den], [1, 3]);
  assert.deepEqual(merged.duplicates.lookAlikesNotMatched, ["a#1", "a#2"]);
});

test("the same name in two frameworks in one log is not a look-alike group", () => {
  const labels = [
    label({ id: "a#1", startLine: 10, endLine: 20 }),
    label({ id: "a#2", startLine: 21, endLine: 30, framework: "jest" }),
  ];
  const rep = scoreExtraction(input(labels, [result(10, 20), result(21, 30, { framework: "jest" })]));
  assert.equal(rep.duplicates.lookAlikeCases, 0);
  assert.equal(rep.total.labelOutcomes.matched, 2);
});

test("the unknown-format observation is not invented; the log's labels count as missed", () => {
  const unknown: ToolResult = { testName: "unrecognized-log-format", framework: "generic", verdict: "UNVERIFIED" };
  const rep = scoreExtraction(input([label({ id: "a#1", startLine: 10, endLine: 20 })], [unknown]));
  assert.equal(rep.total.observationOutcomes["unknown-format"], 1);
  assert.equal(rep.total.observationOutcomes.invented, 0);
  assert.equal(rep.total.labelOutcomes.missed, 1);
  assert.equal(rep.total.precision.den, 0);
});

test("out-of-scope logs are counted on their own and never scored", () => {
  const i = input([label({ id: "a#1", startLine: 10, endLine: 20 })], [result(10, 20)]);
  i.labels.outOfScope = [{ logId: "lint.log", reason: "non-test-job", notes: "" }];
  i.outputs["lint.log"] = { results: [result(1, 5, { testName: "whatever" })] };
  const rep = scoreExtraction(i);
  assert.deepEqual(rep.outOfScope, { logs: 1, byReason: { "non-test-job": 1 }, observations: 1 });
  assert.deepEqual([rep.total.precision.num, rep.total.precision.den], [1, 1]);
});

test("a framework below 10 labels is 'sample too small to decide'; at 10 it is decided", () => {
  const make = (n: number) =>
    Array.from({ length: n }, (_, k) =>
      label({ id: `a#${k + 1}`, startLine: k * 5 + 1, endLine: k * 5 + 4, testName: `t${k}`, headerName: `t${k}` }),
    );
  const nine = scoreExtraction({ ...input(make(9), []), logLines: { [LOG]: lines(100) } });
  assert.equal(nine.thresholds.find((t) => t.name === "Recall, pytest")?.status, "sample too small to decide");
  const ten = scoreExtraction({ ...input(make(10), []), logLines: { [LOG]: lines(100) } });
  assert.equal(ten.thresholds.find((t) => t.name === "Recall, pytest")?.status, "below");
});

test("zero denominators print as n/a, never NaN or Infinity", () => {
  const rep = scoreExtraction(input([], [], { outputs: {}, logLines: {} }));
  const text = formatReport(rep);
  assert.doesNotMatch(text, /NaN|Infinity/);
  assert.match(text, /0\/0 \(n\/a\)/);
  assert.equal(rep.thresholds.find((t) => t.name === "Extraction precision")?.status, "n/a");
});

test("the same inputs in a different order give the same report", () => {
  const labels = [
    label({ id: "a#1", startLine: 10, endLine: 20 }),
    label({ id: "a#2", startLine: 21, endLine: 30, testName: "t2", headerName: "t2" }),
    label({ id: "a#3", startLine: 50, endLine: 50, evidenceLines: [50], repeatOf: "a#1" }),
    label({ id: "a#4", startLine: 31, endLine: 40, labelStatus: "ambiguous", testName: "t4", headerName: "t4" }),
  ];
  const results = [
    result(10, 20),
    result(21, 26, { testName: "t2" }),
    result(27, 30, { testName: "t2" }),
    result(50, 50),
    result(55, 56, { testName: "zz" }),
  ];
  const a = scoreExtraction(input(labels, results));
  const b = scoreExtraction(input([...labels].reverse(), results));
  assert.deepEqual(a, b, "label order must not matter");
  // Result order changes each observation's index, so compare everything except it.
  const strip = (r: ReturnType<typeof scoreExtraction>) => ({
    ...r,
    observations: r.observations.map((o) => ({ ...o, index: 0 })),
  });
  const c = scoreExtraction(input(labels, [...results].reverse()));
  assert.deepEqual(strip(a), strip(c), "result order must not matter");
});

test("invalid input is rejected", () => {
  const l = label({ id: "a#1", startLine: 10, endLine: 20 });
  assert.throws(() => scoreExtraction(input([l], [], { outputs: {} })), ScoreInputError, "missing tool output");
  assert.throws(() => scoreExtraction(input([{ ...l, repeatOf: "nope" }], [])), /does not exist/);
  assert.throws(() => scoreExtraction(input([{ ...l, id: "a#2", repeatOf: "a#2" }], [])), /loop/);
  assert.throws(() => scoreExtraction(input([{ ...l, evidenceLines: [99] }], [])), /outside its range/);
  assert.throws(
    () => scoreExtraction(input([l], [], { outputs: { [LOG]: { results: [] }, "b.log": { results: [] } } })),
    /no labels/,
  );
  const bad = (r: unknown) => () => scoreExtraction(input([l], [r as ToolResult]));
  assert.throws(bad(result(20, 10)), /malformed extraction\.span/, "start after end");
  assert.throws(bad(result(0, 10)), /malformed extraction\.span/, "line 0");
  assert.throws(bad(result(10, 20, { extraction: {} as ToolResult["extraction"] })), /malformed extraction\.span/);
  assert.throws(bad(result(10, 20, { segments: [{ startLine: 12, endLine: 11 }] })), /malformed segments/);
  assert.throws(bad(result(10, 20, { segments: [{ startLine: 1.5, endLine: 2 }] })), /malformed segments/);
  assert.throws(bad({ ...result(10, 20), segments: "x" }), /malformed segments/);
});

test("command line: prints a report, exits 1 on bad input, never writes files", () => {
  const dir = mkdtempSync(join(tmpdir(), "score-"));
  mkdirSync(join(dir, "out"));
  mkdirSync(join(dir, "logs"));
  writeFileSync(
    join(dir, "labels.json"),
    JSON.stringify({ labels: [label({ id: "a#1", startLine: 2, endLine: 4 })], outOfScope: [] }),
  );
  writeFileSync(join(dir, "logs", LOG), "x\nhead\nE boom\nend\n");
  writeFileSync(join(dir, "out", "a.json"), JSON.stringify({ results: [result(2, 4)] }));
  const args = ["--labels", join(dir, "labels.json"), "--outputs", join(dir, "out"), "--logs", join(dir, "logs")];
  const ok = runCli(args);
  assert.equal(ok.code, 0, ok.stderr);
  assert.match(ok.stdout, /Extraction precision: 1\/1 \(100\.0%\)/);
  assert.equal(JSON.parse(runCli([...args, "--json"]).stdout).total.labelOutcomes.matched, 1);
  assert.equal(runCli([]).code, 1);
  writeFileSync(join(dir, "out", "stray.json"), "{}");
  const bad = runCli(args);
  assert.equal(bad.code, 1);
  assert.match(bad.stderr, /no label or out-of-scope entry/);
});
