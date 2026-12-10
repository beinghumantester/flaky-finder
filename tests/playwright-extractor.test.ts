import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { cleanLog } from "../src/log-cleaning.js";
import { extractFailures, parseLog } from "../src/parser.js";

// Step 5: the Playwright extractor. Rules come from docs/design/failure-evidence-boundaries.md,
// section "Playwright". Small made-up logs test one rule each; the real excerpts are in
// extraction.acceptance.test.ts.

function log(...lines: string[]): string {
  return lines.join("\n") + "\n";
}

const ITEM_1 = "  1) [chromium] › login.spec.ts:10:5 › user can log in";
const ITEM_2 = "  2) [chromium] › checkout.spec.ts:22:5 › shows correct total";

test("each item gets its own span, and evidence stops at the next item", () => {
  const { failures } = extractFailures(
    log(ITEM_1, "", "    Error: Target closed", "", ITEM_2, "", "    Expected: 180", "  2 failed"),
  );
  assert.deepEqual(
    failures.map((f) => [f.testName, f.framework, f.extraction?.span, f.extraction?.boundary, f.extraction?.method]),
    [
      [
        "[chromium] › login.spec.ts:10:5 › user can log in",
        "playwright",
        { startLine: 1, endLine: 3 },
        "complete",
        "playwright-failure-item",
      ],
      [
        "[chromium] › checkout.spec.ts:22:5 › shows correct total",
        "playwright",
        { startLine: 5, endLine: 7 },
        "complete",
        "playwright-failure-item",
      ],
    ],
  );
  assert.equal(failures[0].rawText, `${ITEM_1}\n\n    Error: Target closed`);
  assert.deepEqual(failures[0].segments, [{ startLine: 1, endLine: 3, text: `${ITEM_1}\n\n    Error: Target closed` }]);
});

for (const [marker, text] of [
  ["a count line", "  1 failed"],
  ["a flaky count line", "  3 flaky"],
  ["a passed count line with a duration", "  44 passed (12.2m)"],
  ["a GitHub Actions ##[ marker", "##[error]Process completed with exit code 1."],
] as const) {
  test(`the last item ends at ${marker}, so later text is not attached to it`, () => {
    const { failures } = extractFailures(log(ITEM_1, "    Error: boom", text, "read ECONNRESET after the report"));
    assert.equal(failures.length, 1);
    assert.deepEqual(failures[0].extraction?.span, { startLine: 1, endLine: 2 });
    assert.equal(failures[0].extraction?.boundary, "complete");
    assert.ok(!failures[0].rawText.includes("ECONNRESET"));
  });
}

test("a log that ends inside an item is truncated", () => {
  const { failures } = extractFailures(log(ITEM_1, "    Error: cut off"));
  assert.equal(failures[0].extraction?.boundary, "truncated");
});

// ---- what is not an item ----

test("a shell line such as `124) echo` is not an item, and is reported with its line", () => {
  const { failures, diagnostics } = extractFailures(
    log(
      '    124) echo "::error::pnpm install timed out (exit 124)" ;;',
      '    137) echo "::error::received SIGKILL" ;;',
      ITEM_1,
      "    Error: boom",
      "  1 failed",
    ),
  );
  assert.deepEqual(
    failures.map((f) => f.testName),
    ["[chromium] › login.spec.ts:10:5 › user can log in"],
  );
  assert.deepEqual(
    diagnostics.filter((d) => d.code === "playwright-item-rejected").map((d) => [d.line, d.text]),
    [
      [1, '    124) echo "::error::pnpm install timed out (exit 124)" ;;'],
      [2, '    137) echo "::error::received SIGKILL" ;;'],
    ],
  );
});

test("a numbered line with a bullet but no file:line:col location is not an item", () => {
  const { failures, diagnostics } = extractFailures(
    log("  1) [chromium] › something went wrong with no location", "    Error: boom", "  1 failed"),
  );
  assert.equal(failures.filter((f) => f.framework === "playwright").length, 0);
  assert.equal(diagnostics.find((d) => d.code === "playwright-item-rejected")?.line, 1);
});

test("a numbered line inside an item's text is reported but does not split the item", () => {
  const { failures, diagnostics } = extractFailures(
    log(ITEM_1, "    Steps to fix:", "    1) restart the server", "    2) retry", "  1 failed"),
  );
  assert.equal(failures.length, 1);
  assert.deepEqual(failures[0].extraction?.span, { startLine: 1, endLine: 4 });
  assert.deepEqual(
    diagnostics.map((d) => d.line),
    [3, 4],
  );
});

// ---- retries ----

test("Retry lines stay inside one observation and each starts a new span in attempts", () => {
  const { failures } = extractFailures(
    log(
      ITEM_1,
      "    Error: first attempt",
      "",
      "    Retry #1 ────────────────────",
      "    Error: second attempt",
      "",
      "    Retry #2 ────────────────────",
      "    Error: third attempt",
      "",
      ITEM_2,
      "    Error: boom",
      "  2 failed",
    ),
  );
  assert.equal(failures.length, 2);
  assert.deepEqual(failures[0].extraction?.attempts, [
    { startLine: 1, endLine: 2 },
    { startLine: 4, endLine: 5 },
    { startLine: 7, endLine: 8 },
  ]);
  assert.deepEqual(failures[0].extraction?.span, { startLine: 1, endLine: 8 });
  assert.equal(failures[0].segments?.length, 1);
  assert.ok(failures[0].rawText.includes("third attempt"));
  assert.equal(failures[1].extraction?.attempts, undefined);
});

test("a Retry line as the last line of a truncated log gives a one-line attempt and a truncated item", () => {
  const { failures } = extractFailures(log(ITEM_1, "    Error: first", "    Retry #1 ──────"));
  assert.equal(failures[0].extraction?.boundary, "truncated");
  assert.deepEqual(failures[0].extraction?.attempts, [
    { startLine: 1, endLine: 2 },
    { startLine: 3, endLine: 3 },
  ]);
});

test("retry markers with empty bodies give one-line attempts, in order", () => {
  const { failures } = extractFailures(
    log(ITEM_1, "    Retry #1 ──", "    Retry #2 ──", "    Error: boom", "  1 failed"),
  );
  assert.deepEqual(failures[0].extraction?.attempts, [
    { startLine: 1, endLine: 1 },
    { startLine: 2, endLine: 2 },
    { startLine: 3, endLine: 4 },
  ]);
});

test("a Retry line before any item, or a malformed one inside an item, starts no attempt", () => {
  const { failures } = extractFailures(
    log("    Retry #1 ── stray", ITEM_1, "    Retry # (no number)", "    Error: boom", "  1 failed"),
  );
  assert.equal(failures.length, 1);
  assert.equal(failures[0].extraction?.attempts, undefined);
  assert.deepEqual(failures[0].extraction?.span, { startLine: 2, endLine: 4 });
});

test("every attempt span starts on its marker line and covers the evidence up to the next marker", () => {
  const { failures } = extractFailures(
    log(ITEM_1, "    Error: a", "", "    Retry #1 ──", "    Error: b", "    at x.ts:1:1", "", "  1 failed"),
  );
  const attempts = failures[0].extraction?.attempts ?? [];
  assert.deepEqual(attempts, [
    { startLine: 1, endLine: 2 },
    { startLine: 4, endLine: 6 },
  ]);
  const lines = failures[0].rawText.split("\n");
  assert.match(lines[attempts[1].startLine - 1], /Retry #1/);
});

// ---- adversarial formats: the expected result is abstention, never a loosened pattern ----

test("an item whose location was stripped by a wrapper is rejected and reported, not extracted", () => {
  const { failures, diagnostics } = extractFailures(
    log("  1) [chromium] › user can log in", "    Error: Timed out", "  1 failed"),
  );
  assert.equal(failures.filter((f) => f.framework === "playwright").length, 0);
  assert.equal(diagnostics.find((d) => d.code === "playwright-item-rejected")?.line, 1);
});

test("an item at unusual indentation is still an item, and its title wraps to the first line only", () => {
  const { failures } = extractFailures(
    log(
      "      1) [chromium] › a.spec.ts:1:1 › a long title that",
      "         continues here",
      "    Error: boom",
      "  1 failed",
    ),
  );
  assert.equal(failures.length, 1);
  assert.equal(failures[0].testName, "[chromium] › a.spec.ts:1:1 › a long title that");
  assert.ok(failures[0].rawText.includes("continues here"));
});

// ---- detection and consistency ----

// The Jest block has no end marker, so it is truncated and runs to the end; the item
// starts inside it, so the merge step treats the item as the Jest failure's output.
test("a Playwright item inside a truncated Jest block is nested in it, not a second failure", () => {
  const failures = parseLog(log("FAIL a.test.js", "  ● A › fails", "    boom", ITEM_1, "  1 failed"));
  assert.deepEqual(
    failures.map((f) => f.framework),
    ["jest"],
  );
});

test("extractFailures and parseLog return the same failures", () => {
  const text = readFileSync("fixtures/playwright-sample.log", "utf8");
  assert.deepEqual(parseLog(text), extractFailures(text).failures);
});

// For every log that yields Playwright failures: spans are in order and do not overlap,
// attempts sit inside their span, and each segment's text is exactly the cleaned
// original lines it names.
const PLAYWRIGHT_LOGS = [
  "fixtures/playwright-sample.log",
  ...readdirSync("fixtures/real-excerpts")
    // The load failure has no numbered item at all, so there is nothing to trace. It is
    // the known gap the unknown handling in step 6 covers.
    .filter((f) => f.startsWith("playwright-") && f.endsWith(".log") && f !== "playwright-load-failure.log")
    .map((f) => `fixtures/real-excerpts/${f}`),
];

for (const file of PLAYWRIGHT_LOGS) {
  test(`traceability: ${file} has ordered, non-overlapping spans, and every segment's text is its original lines`, () => {
    const raw = readFileSync(file, "utf8");
    const originalLines = raw.split(/\r?\n/);
    const textOf = (start: number, end: number) => cleanLog(originalLines.slice(start - 1, end).join("\n"));
    let previousEnd = 0;
    const found = extractFailures(raw).failures.filter((x) => x.framework === "playwright");
    assert.ok(found.length > 0, "the log should contain Playwright failures, or this test checks nothing");
    for (const f of found) {
      const span = f.extraction?.span;
      assert.ok(span && span.startLine > previousEnd && span.endLine >= span.startLine, `${f.testName}: span`);
      previousEnd = span.endLine;
      let previousAttemptEnd = span.startLine - 1;
      for (const a of f.extraction?.attempts ?? []) {
        assert.ok(a.startLine > previousAttemptEnd && a.endLine <= span.endLine, `${f.testName}: attempt inside span`);
        previousAttemptEnd = a.endLine;
      }
      for (const s of f.segments ?? []) {
        assert.equal(s.text, textOf(s.startLine, s.endLine), `${f.testName}: segment text`);
      }
      assert.equal(f.rawText, (f.segments ?? []).map((s) => s.text).join("\n"), `${f.testName}: rawText is derived`);
    }
  });
}

// ---- fix P2: Playwright's header padding is not part of the test name ----

// Pads a header the way Playwright's separator() does: one space, then "─" up to `width`.
const pad = (header: string, width = 100) => `${header} ${"─".repeat(width - header.length - 1)}`;
const HEADER = "  1) [firefox] › tests/mcp/sse.spec.ts:196:1 › sse transport browser lifecycle (persistent)";
const first = (text: string) => extractFailures(text).failures[0];

test("padding: a 100-character header loses its padding in the name; evidence is unchanged", () => {
  const line = pad(HEADER);
  assert.equal(line.length, 100);
  assert.ok(line.endsWith(" ────────"), "the real log's 8 dashes");
  const f = first(log(line, "    Error: expect(received).toEqual(expected)", "  1 failed"));
  assert.equal(f.testName, "[firefox] › tests/mcp/sse.spec.ts:196:1 › sse transport browser lifecycle (persistent)");
  assert.equal(f.framework, "playwright");
  assert.deepEqual(f.extraction?.span, { startLine: 1, endLine: 2 });
  assert.equal(
    f.rawText,
    `${line}\n    Error: expect(received).toEqual(expected)`,
    "the padded line stays in the evidence",
  );
});

test("padding: the width counts the whole line, indent and number included (100 yes, 101 no)", () => {
  const at100 = pad("  1) [chromium] › a.spec.ts:1:1 › t");
  const at101 = pad("  1) [chromium] › a.spec.ts:1:1 › t", 101);
  assert.equal(first(log(at100, "    boom", "  1 failed")).testName, "[chromium] › a.spec.ts:1:1 › t");
  assert.equal(first(log(at101, "    boom", "  1 failed")).testName, at101.slice(5));
});

test("padding: another width (PLAYWRIGHT_FORCE_TTY) is not removed (known limitation)", () => {
  const at80 = pad("  1) [chromium] › a.spec.ts:1:1 › t", 80);
  assert.equal(first(log(at80, "    boom", "  1 failed")).testName, at80.slice(5));
});

test("padding: a header of 100 or more with no padding keeps its name", () => {
  const long = "  1) [chromium] › tests/a.spec.ts:1:1 › " + "x".repeat(70);
  assert.ok(long.length >= 100);
  assert.equal(first(log(long + " ", "    boom", "  1 failed")).testName, long.slice(5));
});

test("padding: a ─ inside the title, or the title's own trailing ─, is kept", () => {
  const middle = pad("  1) [chromium] › tests/example.spec.ts:3:1 › handles ─ unusual output");
  assert.equal(
    first(log(middle, "    boom", "  1 failed")).testName,
    "[chromium] › tests/example.spec.ts:3:1 › handles ─ unusual output",
  );
  // Playwright puts a space before its padding, so a title ending in ─ keeps it.
  const ownDash = pad("  1) [chromium] › tests/example.spec.ts:3:1 › ends with ─");
  assert.equal(
    first(log(ownDash, "    boom", "  1 failed")).testName,
    "[chromium] › tests/example.spec.ts:3:1 › ends with ─",
  );
});

test("padding: other dash characters, or ─ with no space before it, are not padding", () => {
  for (const dash of ["-", "—", "═"]) {
    const header = "  1) [chromium] › a.spec.ts:1:1 › t";
    const line = `${header} ${dash.repeat(100 - header.length - 1)}`;
    assert.equal(first(log(line, "    boom", "  1 failed")).testName, line.slice(5), dash);
  }
  const noSpace = "  1) [chromium] › a.spec.ts:1:1 › t" + "─".repeat(65);
  assert.equal(noSpace.length, 100);
  assert.equal(first(log(noSpace, "    boom", "  1 failed")).testName, noSpace.slice(5));
});

test("padding (accepted limitation): if trailing whitespace is lost downstream, a title's own ' ─' is read as padding", () => {
  // Playwright always adds a space after the header, even with no padding, so its own
  // output ends "… ─ " and is not matched. Only if a later step trims that space does a
  // 100-character line end in " ─"; then the title's ─ is removed. This has not been
  // observed; the test pins the behaviour.
  const header = "  1) [chromium] › a.spec.ts:1:1 › " + "y".repeat(64) + " ─";
  assert.equal(header.length, 100);
  assert.equal(first(log(header, "    boom", "  1 failed")).testName, "[chromium] › a.spec.ts:1:1 › " + "y".repeat(64));
  const untrimmed = header + " ";
  assert.equal(first(log(untrimmed, "    boom", "  1 failed")).testName, untrimmed.trim().slice(3));
});

test("padding: colour codes around the padding, as Playwright prints it, are cleaned first", () => {
  // separator() wraps the dashes in dim; the caller wraps the header in red. Colour codes
  // do not count towards the 100 characters, in Playwright or here.
  const plain = pad(HEADER);
  const dashes = plain.slice(HEADER.length + 1);
  const coloured = `\x1b[31m${HEADER}\x1b[39m \x1b[2m${dashes}\x1b[22m`;
  const f = first(log(coloured, "    Error: boom", "  1 failed"));
  assert.equal(f.testName, "[firefox] › tests/mcp/sse.spec.ts:196:1 › sse transport browser lifecycle (persistent)");
  assert.equal(f.rawText, `${plain}\n    Error: boom`, "the evidence is the cleaned line, padding included");
});

test("padding: Retry lines and their attempts are unchanged", () => {
  const f = first(log(pad(HEADER), "    Error: first", pad("    Retry #1"), "    Error: second", "  1 failed"));
  assert.deepEqual(f.extraction?.attempts, [
    { startLine: 1, endLine: 2 },
    { startLine: 3, endLine: 4 },
  ]);
});
