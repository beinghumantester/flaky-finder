import type { BoundaryState, Diagnostic, EvidenceSegment, Failure, LineSpan } from "./types.js";

// The Jest extractor. Its rules are in docs/design/failure-evidence-boundaries.md,
// section "Jest". Like the pytest extractor it reads cleaned lines (one to one with
// the original log) and never reads a rule.
//
// Indentation separates real output from nested output: Jest's own tests print whole
// runs, with their own FAIL, PASS and bullet lines, indented, inside a failure. Across
// the 49 real logs, markers have 0 or 1 leading spaces, and a failure bullet at most 2.
// This is a rule for Jest only, not a general one for other runners.
// Captures the file path, so a bullet can be tied to the file it belongs to —
// testName (describe › test) alone is not unique across files.
const FAIL_RE = /^ {0,1}FAIL\s+(\S.*)$/;
const PASS_RE = /^ {0,1}PASS\s+\S/;
const SUITES_RE = /^ {0,1}Test Suites:/;
const SUMMARY_RE = /^ {0,1}Summary of all failing tests/;
const ACTIONS_MARKER_RE = /^##\[/;
const BULLET_RE = /^ {0,2}●\s+(\S.*)$/;
const CONSOLE_RE = /^Console\b/;
const VALIDATION_WARNING_RE = /^Validation Warning/;
// A line that is only a path to a Jest test file, with at most 1 leading space. Some
// reporters (seen in jestjs/jest's own CI) print this instead of `FAIL <file>` before a
// failure. No spaces in the path; files not named *.test.* or *.spec.* are not covered.
const TEST_PATH_RE = /^ ?(\S*[^\s/\\]\.(?:test|spec)\.(?:js|jsx|ts|tsx|mjs|cjs|mts|cts))$/;
// A progress line of Jest's dot reporter, as seen in jestjs/jest's own CI: the maximal
// run of 2 or more dots at column 0, not followed by "/" (a path such as ../x). The
// reporter prints no newline after its dots, so other output is often glued on. This is
// an observed pattern, not a Jest convention; the other conditions are in extractJest.
const PROGRESS_RE = /^\.{2,}(?![./])/;
// The time Jest adds after a slow test file on its FAIL line, as in `FAIL a.test.ts (5.787 s)`.
// Only this observed form, anchored at the end; it is not part of the file's path.
const FAIL_DURATION_RE = / \(\d+(?:\.\d+)? s\)$/;
// The title-line form (design doc, "Title-line form"): a FAIL line, then the test's
// title at column 0 with its parts joined by " > ", then a body indented with spaces.
// Observed in babel and prettier CI logs; which reporter prints it is not known.
const TITLE_SEPARATOR = " > ";
// Lines that are never a title, even with " > ": Jest's file-level snapshot lines.
const SNAPSHOT_SUMMARY_RE = /^Snapshot Summary/;
// ` › 1 snapshot failed.`: a count for the whole file. It ends a failure, never starts one.
const SNAPSHOT_COUNT_RE = /^ ?›/;

type FileContext = "none" | "fail" | "pass";

interface OpenBlock {
  /** 0-based index of the bullet line. */
  start: number;
  name: string;
  /** "jest-summary-entry" for a bullet in `Summary of all failing tests`, which repeats an earlier failure. */
  method: "jest-fail-block" | "jest-summary-entry";
  /** The file from the FAIL line this bullet sits under, for merge.ts's identity check. */
  file: string | undefined;
  /** The Jest run this bullet was printed in, for merge.ts. */
  run: number;
}

/** A bullet that names a failure: not `Console` or `Validation Warning`. */
function failureBulletName(line: string): string | null {
  const bullet = BULLET_RE.exec(line.trimEnd());
  if (bullet === null) return null;
  const name = bullet[1].trim();
  return CONSOLE_RE.test(name) || VALIDATION_WARNING_RE.test(name) ? null : name;
}

/**
 * `annotationSpans`: continuation lines of multi-line GitHub Actions `##[...]` entries
 * (log-cleaning.ts, annotationContinuationSpans). A `FAIL`, `PASS` or `●` line there is
 * text of the annotation, often an assertion message quoting a nested Jest run, printed
 * without the indentation that would otherwise mark it as nested. It is never a marker.
 *
 * `nxPrefixes`: per line, the Nx stream prefix as it reads after cleaning, or undefined
 * (log-cleaning.ts, nxStreamPrefixes). Markers, blank lines and indentation are read on
 * a view of each cleaned line without its prefix; evidence text keeps the cleaned line.
 */
export function extractJest(
  cleanedLines: string[],
  annotationSpans: LineSpan[] = [],
  nxPrefixes: (string | undefined)[] = [],
): { failures: Failure[]; diagnostics: Diagnostic[] } {
  // The marker view. Only text the cleaned line really starts with is skipped.
  const lines = cleanedLines.map((l, i) => {
    const p = nxPrefixes[i];
    return p !== undefined && l.startsWith(p) ? l.slice(p.length) : l;
  });
  const failures: Failure[] = [];
  const inAnnotation = (i: number) => annotationSpans.some((s) => s.startLine <= i + 1 && i + 1 <= s.endLine);
  const diagnostics: Diagnostic[] = [];
  let context: FileContext = "none";
  let inSummary = false;
  // The file named on the most recent FAIL line. A summary bullet is always preceded
  // by its own file's FAIL line (Jest prints one per entry), so this is also the
  // summary entry's own file when we're inSummary.
  let currentFile: string | undefined;
  // Incremented after each Test Suites: line, the end of a Jest run.
  let run = 0;
  // The bullet being read. A block that is not a failure (Console, Validation Warning,
  // a bullet with no failure context) is still "open", so that its lines are consumed
  // and cannot be attached to the failure before it.
  let block: OpenBlock | "ignored" | null = null;
  // Set when a progress line ended a block: the 0-based index of that line. Until the
  // next marker, no bullet starts a block. File context and run are left unchanged.
  let suppressedFrom: number | null = null;
  // A log ending with a newline has no line after it: split gives an empty last element.
  const lastLine = lines.length > 0 && lines[lines.length - 1] === "" ? lines.length - 1 : lines.length;

  /** FAIL, PASS, Test Suites:, the summary heading or ##[: the lines that end a section. */
  const isSectionMarker = (line: string): boolean =>
    FAIL_RE.test(line) ||
    PASS_RE.test(line) ||
    SUITES_RE.test(line) ||
    SUMMARY_RE.test(line) ||
    ACTIONS_MARKER_RE.test(line);

  /** Column 0, contains " > ", and is not a marker. Position and body are checked separately. */
  const isTitleShape = (line: string): boolean =>
    /^\S/.test(line) &&
    line.includes(TITLE_SEPARATOR) &&
    !isSectionMarker(line) &&
    !BULLET_RE.test(line) &&
    !SNAPSHOT_SUMMARY_RE.test(line) &&
    !SNAPSHOT_COUNT_RE.test(line);

  /**
   * A FAIL section (to the next section marker) is read in the title-line form only when
   * the line directly after its FAIL line is title-shaped and the section has no ● line
   * anywhere. A section with a ● line keeps the bullet rules, so the forms never mix.
   */
  const isTitleSection = (failIndex: number): boolean => {
    const first = failIndex + 1;
    if (first >= lines.length || inAnnotation(first) || !isTitleShape(lines[first].trimEnd())) return false;
    for (let j = first; j < lines.length; j++) {
      if (inAnnotation(j)) continue;
      const l = lines[j].trimEnd();
      if (isSectionMarker(l)) break;
      if (BULLET_RE.test(l)) return false;
    }
    return true;
  };

  /** The line after a title is its body: it starts with a space and is not blank or a marker. */
  const isBodyLine = (index: number): boolean => {
    if (index >= lines.length || inAnnotation(index)) return false;
    const l = lines[index].trimEnd();
    return (
      l.startsWith(" ") && l.trim() !== "" && !isSectionMarker(l) && !BULLET_RE.test(l) && !SNAPSHOT_COUNT_RE.test(l)
    );
  };

  // The 0-based index of the FAIL line of the section being read in the title-line form,
  // or null when the current section (if any) uses the bullet rules.
  let titleSectionFail: number | null = null;

  /** Ends suppression; `lastExcluded` is the 1-based last line of the excluded range. */
  const endSuppression = (lastExcluded: number): void => {
    if (suppressedFrom === null) return;
    diagnostics.push({
      code: "jest-progress-line-ends-block",
      message:
        "A dot-reporter progress line ends the Jest failure block; the lines from line to endLine belong to no failure.",
      line: suppressedFrom + 1,
      endLine: lastExcluded,
      text: lines[suppressedFrom].trimEnd(),
    });
    suppressedFrom = null;
  };

  const closeBlock = (endExclusive: number, boundary: BoundaryState): void => {
    const current = block;
    block = null;
    if (current === null || current === "ignored") return;
    let end = endExclusive;
    while (end > current.start + 1 && lines[end - 1].trim() === "") end--;
    const segment: EvidenceSegment = {
      startLine: current.start + 1,
      endLine: end,
      // Evidence is the cleaned lines, prefix included, not the marker view.
      text: cleanedLines.slice(current.start, end).join("\n"),
    };
    failures.push({
      testName: current.name,
      framework: "jest",
      rawText: segment.text,
      segments: [segment],
      ...(current.file !== undefined ? { suiteFile: current.file } : {}),
      jestRun: current.run,
      extraction: {
        method: current.method,
        boundary,
        span: { startLine: segment.startLine, endLine: segment.endLine },
        // Jest output does not say whether a failure happened in setup, the test or teardown.
        phase: "unknown",
      },
    });
  };

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trimEnd();
    const bullet = BULLET_RE.exec(line);

    // A progress line ends an open failure block or summary entry when it follows a blank
    // line and the block already has a body. Its lines, and everything up to the next
    // marker, belong to no block.
    if (
      block !== null &&
      block !== "ignored" &&
      PROGRESS_RE.test(line) &&
      lines[i - 1].trim() === "" &&
      !inAnnotation(i) &&
      lines.slice(block.start + 1, i).some((l) => l.trim() !== "")
    ) {
      closeBlock(i, "complete");
      suppressedFrom = i;
      continue;
    }

    // A test-file path counts as a file header only when the next non-blank line is a
    // failure bullet, checked before any state changes. Otherwise it is ordinary text.
    const pathMatch = TEST_PATH_RE.exec(line);
    if (pathMatch && !inAnnotation(i)) {
      let j = i + 1;
      while (j < lines.length && lines[j].trim() === "") j++;
      if (j < lines.length && !inAnnotation(j) && failureBulletName(lines[j]) !== null) {
        endSuppression(i);
        closeBlock(i, "complete");
        titleSectionFail = null;
        context = "fail";
        currentFile = pathMatch[1];
        diagnostics.push({
          code: "jest-path-as-file-header",
          message: "A test-file path followed by a failure bullet is read as that file's FAIL line.",
          line: i + 1,
          text: line,
        });
        continue;
      }
    }

    const isMarker =
      FAIL_RE.test(line) ||
      PASS_RE.test(line) ||
      SUITES_RE.test(line) ||
      SUMMARY_RE.test(line) ||
      ACTIONS_MARKER_RE.test(line) ||
      bullet !== null;

    // Inside a title-line section, a non-blank line that does not start with a space ends
    // the open failure, and starts the next one only if it is a title in the right
    // position with a body. The snapshot count ends a failure too. Indented lines are body.
    if (!isMarker && titleSectionFail !== null && suppressedFrom === null && !inAnnotation(i)) {
      if (SNAPSHOT_COUNT_RE.test(line)) {
        closeBlock(i, "complete");
      } else if (line !== "" && !line.startsWith(" ")) {
        closeBlock(i, "complete");
        const directlyAfterFail = i === titleSectionFail + 1;
        if (isTitleShape(line) && (directlyAfterFail || lines[i - 1].trim() === "")) {
          if (isBodyLine(i + 1)) {
            block = {
              start: directlyAfterFail ? titleSectionFail : i,
              name: line,
              method: inSummary ? "jest-summary-entry" : "jest-fail-block",
              file: currentFile,
              run,
            };
          } else {
            diagnostics.push({
              code: "jest-title-without-body",
              message:
                "A test title under a FAIL line is not followed by an indented body on the next line, so it is not treated as a failure.",
              line: i + 1,
              text: line,
            });
          }
        }
      }
      continue;
    }
    if (!isMarker) continue;

    // The `##[` line that starts the annotation already closed any open block and reset
    // the context, so skipping here attaches these lines to nothing.
    if (inAnnotation(i)) {
      diagnostics.push({
        code: "jest-marker-in-annotation",
        message:
          "A Jest marker inside a multi-line GitHub Actions annotation is text of that annotation, not Jest's own report.",
        line: i + 1,
        text: line,
      });
      continue;
    }

    // While suppressed, a bullet is reported and attached to nothing; any other marker
    // ends suppression and is then handled as usual.
    if (suppressedFrom !== null) {
      if (bullet !== null) {
        diagnostics.push({
          code: "jest-bullet-after-progress",
          message:
            "A bullet after a dot-reporter progress line, before the next marker, cannot be tied to a file and run, so it is not treated as a failure.",
          line: i + 1,
          text: line,
        });
        continue;
      }
      endSuppression(i);
    }

    closeBlock(i, "complete");
    block = null;
    titleSectionFail = null;

    if (bullet === null) {
      const failMatch = FAIL_RE.exec(line);
      if (failMatch) {
        context = "fail";
        // Used for FAIL lines in runs and in the summary alike, so both get the same path.
        currentFile = failMatch[1].trim().replace(FAIL_DURATION_RE, "");
        if (isTitleSection(i)) titleSectionFail = i;
      } else if (PASS_RE.test(line)) {
        // The summary lists only failing files, so a PASS line means a new run has
        // started and summary mode is over.
        context = "pass";
        inSummary = false;
      } else if (SUMMARY_RE.test(line)) {
        inSummary = true;
        context = "none";
      } else {
        // Test Suites: or a ##[ marker ends everything before it. Test Suites: also
        // ends the run.
        inSummary = false;
        context = "none";
        if (SUITES_RE.test(line)) run++;
      }
      continue;
    }

    const name = bullet[1].trim();
    if (CONSOLE_RE.test(name)) {
      diagnostics.push({
        code: "jest-console-block",
        message: "A Console block is output of a test, not a failure.",
        line: i + 1,
        text: line,
      });
      block = "ignored";
    } else if (VALIDATION_WARNING_RE.test(name)) {
      diagnostics.push({
        code: "jest-validation-warning-block",
        message: "A Validation Warning is a Jest configuration warning, not a failure.",
        line: i + 1,
        text: line,
      });
      block = "ignored";
    } else if (context === "fail" || inSummary) {
      block = { start: i, name, method: inSummary ? "jest-summary-entry" : "jest-fail-block", file: currentFile, run };
    } else {
      diagnostics.push({
        code: "jest-bullet-outside-fail-context",
        message: "A bullet outside a FAIL block and the failing tests summary is not treated as a failure.",
        line: i + 1,
        text: line,
      });
      block = "ignored";
    }
  }

  endSuppression(lastLine);
  // The log ended while a block was still open, so its end was never seen.
  closeBlock(lines.length, "truncated");
  return { failures, diagnostics };
}
