import type { LineSpan } from "./types.js";

// Real CI logs are rarely the clean text a test runner prints to a local
// terminal. GitHub Actions and GitLab both force color output on by default
// (so every line can carry ANSI escape codes), and a log downloaded from the
// GitHub Actions UI/API prefixes every line with an ISO-8601 timestamp. The
// block splitters in parser.ts are anchored to line starts (`^_{5,}`,
// `^\s*●`, `^\s*\d+\)`), so either one silently breaks detection: the log
// falls through to "unrecognized-log-format" and every failure in it is
// reported as one. Cleaning happens once, before any parsing, so no parser
// has to know about it.

// Cleaning must keep lines one to one: failure evidence records line numbers,
// and a cleaned line index is only a valid original line number while no line
// is added or removed. Nothing here may match across a newline.

// CSI sequences (colors, cursor movement: ESC [ ... final-byte) and OSC
// sequences (e.g. hyperlinks: ESC ] ... BEL or ESC \). An OSC sequence stops at
// a line end, so an unterminated one can't swallow the lines after it.
// eslint-disable-next-line no-control-regex
const ANSI_RE = /\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b\r\n]*(?:\x07|\x1b\\)/g;

// Exactly the shape GitHub Actions prepends to downloaded log lines, e.g.
// "2026-11-03T05:27:43.1234567Z ". Only stripped at the very start of a line,
// so a timestamp that's part of a test's own output is left alone.
const CI_TIMESTAMP_PREFIX_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z /gm;

export function stripAnsi(text: string): string {
  return text.replace(ANSI_RE, "");
}

// GitHub Actions logs start with a byte order mark, and a log joined from parts
// can have one at the start of a later line. Either hides that line's timestamp.
// Only a mark at a line start is removed; one inside a line is kept.
const LINE_START_BOM_RE = /^\ufeff/gm;

/**
 * Normalizes line endings, removes byte order marks at the start of any line,
 * then removes ANSI escape codes and CI timestamp prefixes, in that order. Line
 * count is preserved.
 */
export function cleanLog(raw: string): string {
  const lf = raw.replace(/\r\n/g, "\n");
  return stripAnsi(lf.replace(LINE_START_BOM_RE, "")).replace(CI_TIMESTAMP_PREFIX_RE, "");
}

// A GitHub Actions command such as `##[error]` can carry a multi-line message. In the
// downloaded log, only its first line has a timestamp; the lines that continue it have
// none (seen in all 49 real logs: every multi-line `##[...]` entry looks like this).
// Those lines are text of the annotation, for example an assertion message quoting a
// nested test run, not output of the step.
const TIMESTAMP_START_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z /;

/**
 * The continuation lines of every multi-line `##[...]` entry, as 1-based inclusive
 * spans in original line numbers. A span starts on the line after a timestamped line
 * whose message starts with `##[`, includes blank lines, and ends before the next
 * timestamped line or at the end of the log. A log without timestamps has none: there
 * is no way to tell where such a message ends. Reads the raw log and changes nothing;
 * cleanLog is unaffected.
 */
export function annotationContinuationSpans(raw: string): LineSpan[] {
  const lines = raw.replace(/\r\n/g, "\n").split("\n");
  // A trailing newline ends the last line; it does not start another.
  if (lines.length > 0 && lines[lines.length - 1] === "") lines.pop();
  const spans: LineSpan[] = [];
  let inAnnotation = false;
  let open: LineSpan | null = null;
  const close = () => {
    if (open !== null) spans.push(open);
    open = null;
  };
  lines.forEach((rawLine, i) => {
    const line = rawLine.replace(/^\ufeff/, "");
    if (TIMESTAMP_START_RE.test(line)) {
      close();
      inAnnotation = stripAnsi(line.replace(TIMESTAMP_START_RE, "")).startsWith("##[");
      return;
    }
    if (!inAnnotation) return;
    if (open === null) open = { startLine: i + 1, endLine: i + 1 };
    else open.endLine = i + 1;
  });
  close();
  return spans;
}

// An observed Nx stream prefix (`nx ... --outputStyle=stream`): a coloured project name
// at the start of each line of a task's output. Only this exact raw form, with its colour
// codes, after an optional byte order mark and CI timestamp: bold, a bright colour (90 to
// 97), the name, ":", the colour and bold resets, then one space. Rules in
// docs/design/failure-evidence-boundaries.md, section "Jest", "Nx stream prefix".
const NX_STREAM_PREFIX_RE =
  // eslint-disable-next-line no-control-regex
  /^\ufeff?(?:\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z )?\x1b\[1m\x1b\[9[0-7]m([\w@./-]+):\x1b\[39m\x1b\[22m /;

/**
 * One entry per line, split exactly as `cleanLog(raw).split("\n")` is (CRLF read as LF,
 * the empty element after a final newline kept), so index i is line i + 1. An entry is
 * the prefix as it reads after cleaning (the name, ":" and a space), or undefined. It
 * reads the raw log, where the colour codes still exist, and changes no line; it records
 * text, never an offset into the raw line.
 */
export function nxStreamPrefixes(raw: string): (string | undefined)[] {
  return raw
    .replace(/\r\n/g, "\n")
    .split("\n")
    .map((line) => {
      const m = NX_STREAM_PREFIX_RE.exec(line);
      return m ? `${m[1]}: ` : undefined;
    });
}
