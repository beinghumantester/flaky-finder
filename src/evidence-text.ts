import type { EvidenceSegment } from "./types.js";

/** The most evidence lines the text output shows for one failure; `--json` has them all. */
export const EVIDENCE_LINE_LIMIT = 20;

/**
 * A failure's primary evidence as text-output lines: each line with its number in
 * the original log, in log order, at most EVIDENCE_LINE_LIMIT lines (counted across
 * all segments), then one line saying how many more there are.
 */
export function formatEvidenceLines(segments: EvidenceSegment[]): string[] {
  const all = segments.flatMap((s) => s.text.split("\n").map((text, i) => ({ line: s.startLine + i, text })));
  const shown = all.slice(0, EVIDENCE_LINE_LIMIT);
  const width = String(shown.at(-1)?.line ?? "").length;
  const lines = shown.map(({ line, text }) => `${String(line).padStart(width)} |${text ? ` ${text}` : ""}`);
  if (all.length > shown.length) lines.push(`... ${all.length - shown.length} more line(s) (see --json)`);
  return lines;
}
