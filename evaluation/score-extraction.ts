// Scores flaky-finder's extraction against the per-failure labels (MVP step 8b).
//
// The rules are the ones frozen in docs/mvp.md ("Evaluation") and its amendments.
// This file only reads: it never runs flaky-finder, and never writes labels, tool
// output or logs. The scoring logic is importable; the command-line part at the
// bottom only reads files and prints.

import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { parseArgs } from "node:util";
import { cleanLog } from "../src/log-cleaning.js";

export const FRAMEWORKS = ["pytest", "jest", "playwright"] as const;
export type Framework = (typeof FRAMEWORKS)[number];

/** Minimum labelled cases before a threshold is decided (docs/mvp.md). */
export const MIN_SAMPLE = 10;

export const THRESHOLDS = {
  precision: 0.95,
  recall: 0.9,
  evidence: 0.95,
  frameworkRecall: 0.85,
  duplicates: 0.95,
} as const;

const UNKNOWN_FORMAT = "unrecognized-log-format";

// ---------- inputs ----------

export interface Label {
  id: string;
  logId: string;
  framework: Framework;
  testName: string;
  headerName: string;
  startLine: number;
  endLine: number;
  evidenceLines: number[];
  repeatOf: string | null;
  labelStatus: "certain" | "ambiguous";
  notes: string;
}

export interface OutOfScopeEntry {
  logId: string;
  reason: string;
  notes: string;
}

export interface LabelFile {
  labels: Label[];
  outOfScope: OutOfScopeEntry[];
}

interface LineSpan {
  startLine: number;
  endLine: number;
}

/** The fields of one `--json` result that scoring reads. */
export interface ToolResult {
  testName: string;
  framework: string;
  verdict?: string;
  extraction?: { span: LineSpan };
  segments?: LineSpan[];
}

export interface ToolOutput {
  results: ToolResult[];
}

export interface ScoreInput {
  labels: LabelFile;
  /** flaky-finder `--json` output per logId. */
  outputs: Record<string, ToolOutput>;
  /** Each in-scope log's lines after cleanLog (index 0 is line 1). Used only to tell blank lines apart. */
  logLines: Record<string, string[]>;
}

export class ScoreInputError extends Error {}

function fail(message: string): never {
  throw new ScoreInputError(message);
}

function isObject(x: unknown): x is Record<string, unknown> {
  return typeof x === "object" && x !== null && !Array.isArray(x);
}

function isLine(x: unknown): x is number {
  return Number.isInteger(x) && (x as number) >= 1;
}

/** Checks the label file's shape and its internal references. Throws ScoreInputError. */
export function validateLabelFile(x: unknown): LabelFile {
  if (!isObject(x) || !Array.isArray(x.labels) || !Array.isArray(x.outOfScope)) {
    fail("label file must have 'labels' and 'outOfScope' arrays");
  }
  const ids = new Set<string>();
  for (const l of x.labels as unknown[]) {
    if (!isObject(l)) fail("label is not an object");
    const where = `label ${String(l.id)}`;
    for (const k of ["id", "logId", "testName", "headerName", "notes"]) {
      if (typeof l[k] !== "string") fail(`${where}: '${k}' must be a string`);
    }
    if (!FRAMEWORKS.includes(l.framework as Framework)) fail(`${where}: unknown framework '${String(l.framework)}'`);
    if (!isLine(l.startLine) || !isLine(l.endLine) || l.startLine > l.endLine) fail(`${where}: bad line range`);
    if (!Array.isArray(l.evidenceLines) || !l.evidenceLines.every(isLine)) fail(`${where}: bad evidenceLines`);
    if (l.labelStatus !== "certain" && l.labelStatus !== "ambiguous") fail(`${where}: bad labelStatus`);
    if (l.repeatOf !== null && typeof l.repeatOf !== "string") fail(`${where}: bad repeatOf`);
    if (ids.has(l.id as string)) fail(`${where}: duplicate id`);
    ids.add(l.id as string);
  }
  const labels = x.labels as Label[];
  const byId = new Map(labels.map((l) => [l.id, l]));
  for (const l of labels) {
    for (const e of l.evidenceLines) {
      if (e < l.startLine || e > l.endLine) fail(`label ${l.id}: evidence line ${e} outside its range`);
    }
    // Follow repeatOf to the root: it must exist, stay in the same log, and not loop.
    const seen = new Set([l.id]);
    let cur = l;
    while (cur.repeatOf !== null) {
      const next = byId.get(cur.repeatOf);
      if (!next) fail(`label ${cur.id}: repeatOf '${cur.repeatOf}' does not exist`);
      if (next.logId !== l.logId) fail(`label ${cur.id}: repeatOf points into another log`);
      if (seen.has(next.id)) fail(`label ${l.id}: repeatOf loop`);
      seen.add(next.id);
      cur = next;
    }
  }
  for (const o of x.outOfScope as unknown[]) {
    if (!isObject(o) || typeof o.logId !== "string" || typeof o.reason !== "string") fail("bad outOfScope entry");
    if (labels.some((l) => l.logId === o.logId)) fail(`${o.logId} is both labelled and out of scope`);
  }
  return { labels, outOfScope: x.outOfScope as OutOfScopeEntry[] };
}

function validateOutput(logId: string, x: unknown): ToolOutput {
  if (!isObject(x) || !Array.isArray(x.results)) fail(`${logId}: tool output has no 'results' array`);
  const isSpan = (s: unknown) => isObject(s) && isLine(s.startLine) && isLine(s.endLine) && s.startLine <= s.endLine;
  (x.results as unknown[]).forEach((r, i) => {
    const where = `${logId}: result ${i}`;
    if (!isObject(r) || typeof r.testName !== "string" || typeof r.framework !== "string") {
      fail(`${where} has no testName or framework`);
    }
    // Absent is allowed (the unknown-format observation has neither); present but malformed is not.
    if (r.extraction !== undefined && (!isObject(r.extraction) || !isSpan(r.extraction.span))) {
      fail(`${where}: malformed extraction.span`);
    }
    if (r.segments !== undefined && (!Array.isArray(r.segments) || !r.segments.every(isSpan))) {
      fail(`${where}: malformed segments`);
    }
  });
  return x as unknown as ToolOutput;
}

// ---------- report types ----------

export interface Rate {
  num: number;
  den: number;
  /** null when the denominator is 0: reported as n/a, never NaN. */
  value: number | null;
}

function rate(num: number, den: number): Rate {
  return { num, den, value: den === 0 ? null : num / den };
}

export type ObservationOutcome =
  | "matched"
  | "invented"
  | "duplicate"
  | "incorrect-merge"
  | "incorrect-split"
  | "ambiguous-relation"
  | "excluded-ambiguous-label"
  | "unknown-format";

export type LabelOutcome = "matched" | "missed" | "incorrect-merge" | "incorrect-split" | "ambiguous-relation";

export interface ObservationScore {
  logId: string;
  /** Position in that log's `results` array. */
  index: number;
  testName: string;
  framework: string;
  span: LineSpan | null;
  outcome: ObservationOutcome;
  /** Label ids this observation is a candidate for (same framework, name, overlapping lines). */
  candidates: string[];
  verdict?: string;
}

export interface EvidenceCheck {
  labelId: string;
  logId: string;
  correct: boolean;
  /** Empty when correct; otherwise which condition failed and why. */
  reasons: string[];
  /** Extracted minus labelled; null when the tool gave no span. */
  startDiff: number | null;
  endDiff: number | null;
}

export interface LabelScore {
  id: string;
  logId: string;
  framework: Framework;
  testName: string;
  outcome: LabelOutcome;
}

export interface FrameworkScore {
  framework: string;
  labelled: number;
  ambiguousLabels: number;
  repeatLabels: number;
  labelOutcomes: Record<LabelOutcome, number>;
  observationOutcomes: Record<ObservationOutcome, number>;
  /** Observations that count toward precision. */
  scoredObservations: number;
  precision: Rate;
  recall: Rate;
  evidence: Rate;
  verdicts: Record<string, number>;
}

export interface DuplicateScore {
  repeatCases: number;
  repeatsReportedAsFailures: string[];
  lookAlikeCases: number;
  lookAlikesNotMatched: string[];
  rate: Rate;
}

export type ThresholdStatus = "meets" | "below" | "sample too small to decide" | "n/a";

export interface ThresholdCheck {
  name: string;
  threshold: number;
  rate: Rate;
  status: ThresholdStatus;
}

export interface ScoreReport {
  frameworks: FrameworkScore[];
  total: FrameworkScore;
  duplicates: DuplicateScore;
  thresholds: ThresholdCheck[];
  outOfScope: { logs: number; byReason: Record<string, number>; observations: number };
  labels: LabelScore[];
  observations: ObservationScore[];
  evidence: EvidenceCheck[];
}

// ---------- scoring ----------

const norm = (s: string) => s.trim();

function overlaps(a: LineSpan, b: LineSpan): boolean {
  return a.startLine <= b.endLine && b.startLine <= a.endLine;
}

function nameMatches(r: ToolResult, l: Label): boolean {
  const n = norm(r.testName);
  return n === norm(l.testName) || n === norm(l.headerName);
}

function byLogThenLine<T extends { logId: string }>(key: (t: T) => number) {
  return (a: T, b: T) => (a.logId < b.logId ? -1 : a.logId > b.logId ? 1 : key(a) - key(b));
}

function emptyCounts<K extends string>(keys: readonly K[]): Record<K, number> {
  return Object.fromEntries(keys.map((k) => [k, 0])) as Record<K, number>;
}

const LABEL_OUTCOMES = ["matched", "missed", "incorrect-merge", "incorrect-split", "ambiguous-relation"] as const;
const OBS_OUTCOMES = [
  "matched",
  "invented",
  "duplicate",
  "incorrect-merge",
  "incorrect-split",
  "ambiguous-relation",
  "excluded-ambiguous-label",
  "unknown-format",
] as const;
/** Outcomes that are failure claims and so count in the precision denominator (docs/mvp.md). */
const SCORED: ReadonlySet<ObservationOutcome> = new Set([
  "matched",
  "invented",
  "duplicate",
  "incorrect-merge",
  "incorrect-split",
  "ambiguous-relation",
]);

/** Scores one set of tool outputs against the labels. Pure: same input, same report, whatever the input order. */
export function scoreExtraction(input: ScoreInput): ScoreReport {
  const labelFile = validateLabelFile(input.labels);
  const outOfScopeIds = new Set(labelFile.outOfScope.map((o) => o.logId));
  const labelledLogs = [...new Set(labelFile.labels.map((l) => l.logId))].sort();

  for (const logId of Object.keys(input.outputs)) {
    if (!outOfScopeIds.has(logId) && !labelledLogs.includes(logId)) fail(`${logId}: output for a log with no labels`);
  }
  for (const logId of [...labelledLogs, ...outOfScopeIds]) {
    if (!(logId in input.outputs)) fail(`${logId}: no tool output`);
    validateOutput(logId, input.outputs[logId]);
  }
  for (const logId of labelledLogs) {
    if (!Array.isArray(input.logLines[logId])) fail(`${logId}: log lines not given`);
  }

  // Labels sorted so nothing depends on file order.
  const labels = [...labelFile.labels].sort(byLogThenLine((l) => l.startLine * 1e6 + l.endLine));
  const byId = new Map(labels.map((l) => [l.id, l]));
  // A label counts as certain only when every label in its repeatOf chain is certain:
  // a repeat of an ambiguous label is ambiguous too, wherever it sits in the chain.
  const effectivelyCertain = (l: Label): boolean =>
    l.labelStatus === "certain" && (l.repeatOf === null || effectivelyCertain(byId.get(l.repeatOf)!));
  const isPrimary = (l: Label) => l.repeatOf === null && l.labelStatus === "certain";

  const observations: ObservationScore[] = [];
  const labelScores: LabelScore[] = [];
  const evidence: EvidenceCheck[] = [];

  for (const logId of labelledLogs) {
    const logLabels = labels.filter((l) => l.logId === logId);
    const results = input.outputs[logId].results;
    const obs: ObservationScore[] = results.map((r, index) => {
      const span = r.extraction?.span ?? null;
      const unknown = norm(r.testName) === UNKNOWN_FORMAT && r.framework === "generic";
      const candidates =
        unknown || span === null
          ? []
          : logLabels
              .filter((l) => l.framework === r.framework && nameMatches(r, l) && overlaps(span, l))
              .map((l) => l.id);
      return {
        logId,
        index,
        testName: r.testName,
        framework: r.framework,
        span,
        outcome: unknown ? "unknown-format" : "invented",
        candidates,
        verdict: r.verdict,
      };
    });

    // Connected components of the graph observation <-> certain primary label.
    // The component's shape decides the outcome, so input order never matters.
    const primaries = logLabels.filter(isPrimary);
    const edgesOf = (o: ObservationScore) => o.candidates.filter((id) => isPrimary(byId.get(id)!));
    const labelSeen = new Set<string>();
    for (const start of primaries) {
      if (labelSeen.has(start.id)) continue;
      const compLabels = new Set<string>([start.id]);
      const compObs = new Set<ObservationScore>();
      let grew = true;
      while (grew) {
        grew = false;
        for (const o of obs) {
          if (compObs.has(o)) continue;
          if (edgesOf(o).some((id) => compLabels.has(id))) {
            compObs.add(o);
            for (const id of edgesOf(o)) compLabels.add(id);
            grew = true;
          }
        }
      }
      for (const id of compLabels) labelSeen.add(id);
      let labelOutcome: LabelOutcome;
      let obsOutcome: ObservationOutcome;
      if (compObs.size === 0) [labelOutcome, obsOutcome] = ["missed", "invented"];
      else if (compObs.size === 1 && compLabels.size === 1) [labelOutcome, obsOutcome] = ["matched", "matched"];
      else if (compObs.size === 1) [labelOutcome, obsOutcome] = ["incorrect-merge", "incorrect-merge"];
      else if (compLabels.size === 1) [labelOutcome, obsOutcome] = ["incorrect-split", "incorrect-split"];
      else [labelOutcome, obsOutcome] = ["ambiguous-relation", "ambiguous-relation"];
      for (const o of compObs) o.outcome = obsOutcome;
      for (const id of [...compLabels].sort()) {
        const l = byId.get(id)!;
        labelScores.push({ id, logId, framework: l.framework, testName: l.testName, outcome: labelOutcome });
      }
      if (labelOutcome === "matched") {
        const o = [...compObs][0];
        evidence.push(checkEvidence(start, results[o.index], logLabels, input.logLines[logId]));
      }
    }

    // Observations with no certain primary: a repeated report, an ambiguous label, or nothing.
    for (const o of obs) {
      if (o.outcome !== "invented" || edgesOf(o).length > 0) continue;
      const cands = o.candidates.map((id) => byId.get(id)!);
      if (cands.some((l) => l.repeatOf !== null && effectivelyCertain(l))) o.outcome = "duplicate";
      else if (cands.length > 0) o.outcome = "excluded-ambiguous-label";
    }
    observations.push(...obs);
  }

  // Out-of-scope logs: counted on their own, never in precision or recall.
  let outOfScopeObservations = 0;
  const byReason: Record<string, number> = {};
  for (const o of labelFile.outOfScope) {
    byReason[o.reason] = (byReason[o.reason] ?? 0) + 1;
    outOfScopeObservations += input.outputs[o.logId].results.length;
  }

  // Duplicate handling: repeats must not become extra failures, and distinct
  // occurrences that look alike must not be merged away.
  const repeatLabels = labels.filter((l) => l.repeatOf !== null && effectivelyCertain(l));
  const hitRepeats = new Set(
    observations
      .filter((o) => o.outcome !== "matched")
      .flatMap((o) => o.candidates.filter((id) => repeatLabels.some((r) => r.id === id))),
  );
  const nameKey = (l: Label) => `${l.logId}\u0000${l.framework}\u0000${norm(l.testName)}`;
  const primaryCount = new Map<string, number>();
  for (const l of labels.filter(isPrimary)) primaryCount.set(nameKey(l), (primaryCount.get(nameKey(l)) ?? 0) + 1);
  const lookAlikes = labels.filter((l) => isPrimary(l) && primaryCount.get(nameKey(l))! > 1);
  const outcomeOf = new Map(labelScores.map((s) => [s.id, s.outcome]));
  const lookAlikesNotMatched = lookAlikes.filter((l) => outcomeOf.get(l.id) !== "matched").map((l) => l.id);
  const dupCases = repeatLabels.length + lookAlikes.length;
  const duplicates: DuplicateScore = {
    repeatCases: repeatLabels.length,
    repeatsReportedAsFailures: [...hitRepeats].sort(),
    lookAlikeCases: lookAlikes.length,
    lookAlikesNotMatched,
    rate: rate(dupCases - hitRepeats.size - lookAlikesNotMatched.length, dupCases),
  };

  observations.sort(byLogThenLine((o) => (o.span?.startLine ?? 0) * 1e6 + o.index));
  labelScores.sort(byLogThenLine((s) => byId.get(s.id)!.startLine));
  evidence.sort(byLogThenLine((e) => byId.get(e.labelId)!.startLine));

  const obsFrameworks = new Set(observations.filter((o) => SCORED.has(o.outcome)).map((o) => o.framework));
  const frameworkNames = [
    ...FRAMEWORKS,
    ...[...obsFrameworks].filter((f) => !FRAMEWORKS.includes(f as Framework)).sort(),
  ];
  const frameworks = frameworkNames
    .map((f) => summarize(f, labels, labelScores, observations, evidence, (fw) => fw === f))
    .filter((s) => s.labelled > 0 || s.scoredObservations > 0 || s.ambiguousLabels > 0);
  const total = summarize("all", labels, labelScores, observations, evidence, () => true);

  const check = (name: string, threshold: number, r: Rate, enough = true): ThresholdCheck => ({
    name,
    threshold,
    rate: r,
    status: !enough
      ? "sample too small to decide"
      : r.value === null
        ? "n/a"
        : r.value >= threshold
          ? "meets"
          : "below",
  });
  const thresholds = [
    check("Extraction precision", THRESHOLDS.precision, total.precision),
    check("Extraction recall", THRESHOLDS.recall, total.recall),
    check("Evidence attribution", THRESHOLDS.evidence, total.evidence),
    ...frameworks
      .filter((f) => FRAMEWORKS.includes(f.framework as Framework))
      .map((f) => check(`Recall, ${f.framework}`, THRESHOLDS.frameworkRecall, f.recall, f.labelled >= MIN_SAMPLE)),
    check("Duplicate handling", THRESHOLDS.duplicates, duplicates.rate, dupCases >= MIN_SAMPLE),
  ];

  return {
    frameworks,
    total,
    duplicates,
    thresholds,
    outOfScope: { logs: labelFile.outOfScope.length, byReason, observations: outOfScopeObservations },
    labels: labelScores,
    observations,
    evidence,
  };
}

function summarize(
  name: string,
  labels: Label[],
  labelScores: LabelScore[],
  observations: ObservationScore[],
  evidence: EvidenceCheck[],
  inFramework: (fw: string) => boolean,
): FrameworkScore {
  const ls = labelScores.filter((s) => inFramework(s.framework));
  const os = observations.filter((o) => inFramework(o.framework));
  const labelOutcomes = emptyCounts(LABEL_OUTCOMES);
  for (const s of ls) labelOutcomes[s.outcome]++;
  const observationOutcomes = emptyCounts(OBS_OUTCOMES);
  for (const o of os) observationOutcomes[o.outcome]++;
  const scoredObservations = os.filter((o) => SCORED.has(o.outcome)).length;
  const lsIds = new Set(ls.map((s) => s.id));
  const ev = evidence.filter((e) => lsIds.has(e.labelId));
  const verdicts: Record<string, number> = {};
  for (const o of os.filter((x) => x.outcome === "matched")) {
    const v = o.verdict ?? "(none)";
    verdicts[v] = (verdicts[v] ?? 0) + 1;
  }
  const inFw = labels.filter((l) => inFramework(l.framework));
  return {
    framework: name,
    labelled: ls.length,
    ambiguousLabels: inFw.filter((l) => l.repeatOf === null && l.labelStatus === "ambiguous").length,
    repeatLabels: inFw.filter((l) => l.repeatOf !== null).length,
    labelOutcomes,
    observationOutcomes,
    scoredObservations,
    precision: rate(observationOutcomes.matched, scoredObservations),
    recall: rate(labelOutcomes.matched, ls.length),
    evidence: rate(ev.filter((e) => e.correct).length, ev.length),
    verdicts: Object.fromEntries(Object.entries(verdicts).sort()),
  };
}

/** docs/mvp.md "Correct evidence": coverage and no unrelated content, both required. */
function checkEvidence(label: Label, r: ToolResult, logLabels: Label[], lines: string[]): EvidenceCheck {
  const reasons: string[] = [];
  const span = r.extraction?.span ?? null;
  const segments = r.segments ?? [];
  // Primary evidence counts only where it lies inside the extracted span: "lines outside
  // the span do not count" (docs/mvp.md, "Correct evidence").
  const inSpan = (n: number) => span !== null && span.startLine <= n && n <= span.endLine;
  const inSegments = (n: number) => inSpan(n) && segments.some((s) => s.startLine <= n && n <= s.endLine);
  const uncovered = label.evidenceLines.filter((n) => !inSegments(n));
  const strays = segments.filter((s) => !inSpan(s.startLine) || !inSpan(s.endLine));
  if (segments.length === 0) reasons.push("coverage: no primary evidence segments");
  else if (uncovered.length > 0)
    reasons.push(`coverage: evidence line(s) ${uncovered.join(", ")} not in primary evidence inside the span`);
  if (strays.length > 0) {
    const at = strays.map((s) => `${s.startLine}-${s.endLine}`).join(", ");
    reasons.push(`coverage: evidence segment(s) ${at} outside the extracted span`);
  }
  if (span === null) {
    reasons.push("unrelated content: no extracted span");
  } else {
    const isBlank = (n: number) => n <= lines.length && lines[n - 1].trim() === "";
    let outside = 0;
    for (let n = span.startLine; n <= span.endLine; n++) {
      if ((n < label.startLine || n > label.endLine) && !isBlank(n)) outside++;
    }
    if (outside > 2) reasons.push(`unrelated content: ${outside} non-blank lines outside the labelled range (max 2)`);
    const others = logLabels.filter((l) => l.id !== label.id && overlaps(span, l)).map((l) => l.id);
    if (others.length > 0) reasons.push(`unrelated content: span reaches into other label(s) ${others.join(", ")}`);
  }
  return {
    labelId: label.id,
    logId: label.logId,
    correct: reasons.length === 0,
    reasons,
    startDiff: span ? span.startLine - label.startLine : null,
    endDiff: span ? span.endLine - label.endLine : null,
  };
}

// ---------- text report ----------

export function formatRate(r: Rate): string {
  return r.value === null ? `${r.num}/${r.den} (n/a)` : `${r.num}/${r.den} (${(r.value * 100).toFixed(1)}%)`;
}

export function formatReport(rep: ScoreReport): string {
  const out: string[] = [];
  const w = (s = "") => out.push(s);
  w("Extraction score (docs/mvp.md, step 8)");
  w();
  w(
    "| Framework | Labelled | Matched | Missed | Merged | Split | Ambiguous rel. | Invented | Duplicates | Excluded (ambiguous label) | Precision | Recall | Evidence |",
  );
  w("|---|---|---|---|---|---|---|---|---|---|---|---|---|");
  for (const f of [...rep.frameworks, rep.total]) {
    const lo = f.labelOutcomes;
    const oo = f.observationOutcomes;
    w(
      `| ${f.framework} | ${f.labelled} | ${lo.matched} | ${lo.missed} | ${lo["incorrect-merge"]} | ${lo["incorrect-split"]} | ` +
        `${lo["ambiguous-relation"]} | ${oo.invented} | ${oo.duplicate} | ${oo["excluded-ambiguous-label"]} | ` +
        `${formatRate(f.precision)} | ${formatRate(f.recall)} | ${formatRate(f.evidence)} |`,
    );
  }
  w();
  w(
    `Ambiguous labels left out: ${rep.total.ambiguousLabels} failure label(s); repeat labels: ${rep.total.repeatLabels}.`,
  );
  w(`Unknown-format observations (not failure claims): ${rep.total.observationOutcomes["unknown-format"]}.`);
  w();
  w("Thresholds:");
  for (const t of rep.thresholds) {
    w(`- ${t.name}: ${formatRate(t.rate)}, needs >= ${(t.threshold * 100).toFixed(0)}%: ${t.status}`);
  }
  w(`  (A minimum of ${MIN_SAMPLE} cases is a reporting rule, not statistical proof.)`);
  w();
  const d = rep.duplicates;
  w(
    `Duplicate handling: ${formatRate(d.rate)} over ${d.repeatCases} repeat label(s) and ${d.lookAlikeCases} look-alike failure(s).`,
  );
  for (const id of d.repeatsReportedAsFailures) w(`- repeat reported as a failure: ${id}`);
  for (const id of d.lookAlikesNotMatched) w(`- look-alike failure not matched: ${id}`);
  w();
  const o = rep.outOfScope;
  const reasons = Object.entries(o.byReason)
    .sort()
    .map(([k, v]) => `${k} ${v}`)
    .join(", ");
  w(`Out of scope: ${o.logs} log(s) (${reasons}); ${o.observations} observation(s) in them, not scored.`);
  w();
  w("Verdicts on matched failures (secondary, not scored):");
  for (const f of rep.frameworks) {
    const v = Object.entries(f.verdicts)
      .map(([k, n]) => `${k} ${n}`)
      .join(", ");
    w(`- ${f.framework}: ${v || "none"}`);
  }
  const problems = rep.labels.filter((l) => l.outcome !== "matched");
  if (problems.length > 0) {
    w();
    w("Labels not matched:");
    for (const l of problems) w(`- ${l.outcome}: ${l.id} (${l.testName})`);
  }
  const bad = rep.observations.filter((x) =>
    ["invented", "duplicate", "incorrect-merge", "incorrect-split", "ambiguous-relation"].includes(x.outcome),
  );
  if (bad.length > 0) {
    w();
    w("Observations not matched:");
    for (const x of bad) {
      const at = x.span ? `${x.span.startLine}-${x.span.endLine}` : "no span";
      w(`- ${x.outcome}: ${x.logId} ${at} ${x.testName}`);
    }
  }
  w();
  w("Evidence per matched failure (start/end difference = extracted minus labelled):");
  for (const e of rep.evidence) {
    const diff =
      e.startDiff === null
        ? "no span"
        : `start ${e.startDiff >= 0 ? "+" : ""}${e.startDiff}, end ${e.endDiff! >= 0 ? "+" : ""}${e.endDiff}`;
    w(
      `- ${e.correct ? "correct" : "incorrect"}: ${e.labelId} (${diff})${e.reasons.length ? ": " + e.reasons.join("; ") : ""}`,
    );
  }
  return out.join("\n") + "\n";
}

// ---------- command line ----------

const USAGE = `Usage: tsx evaluation/score-extraction.ts --labels <labels.json> --outputs <dir> --logs <dir> [--json]

  --labels   the per-failure label file
  --outputs  folder with one flaky-finder --json output per log, named <log name without .log>.json
  --logs     folder with the raw logs the labels refer to
  --json     print the full report as JSON instead of text

Exit codes: 0 report printed; 1 invalid input.`;

export function runCli(argv: string[]): { code: number; stdout: string; stderr: string } {
  let values;
  try {
    ({ values } = parseArgs({
      args: argv,
      options: {
        labels: { type: "string" },
        outputs: { type: "string" },
        logs: { type: "string" },
        json: { type: "boolean", default: false },
      },
    }));
  } catch (e) {
    return { code: 1, stdout: "", stderr: `${(e as Error).message}\n${USAGE}\n` };
  }
  if (!values.labels || !values.outputs || !values.logs) return { code: 1, stdout: "", stderr: `${USAGE}\n` };
  try {
    const labels = validateLabelFile(JSON.parse(readFileSync(values.labels, "utf8")));
    const known = new Set([...labels.labels.map((l) => l.logId), ...labels.outOfScope.map((o) => o.logId)]);
    const outputs: Record<string, ToolOutput> = {};
    for (const file of readdirSync(values.outputs).filter((f) => f.endsWith(".json"))) {
      const logId = file.replace(/\.json$/, ".log");
      if (!known.has(logId)) fail(`${file}: no label or out-of-scope entry for ${logId}`);
      outputs[logId] = JSON.parse(readFileSync(join(values.outputs, file), "utf8"));
    }
    const logLines: Record<string, string[]> = {};
    for (const logId of new Set(labels.labels.map((l) => l.logId))) {
      logLines[logId] = cleanLog(readFileSync(join(values.logs, logId), "utf8")).split("\n");
    }
    const report = scoreExtraction({ labels, outputs, logLines });
    return { code: 0, stdout: values.json ? JSON.stringify(report, null, 2) + "\n" : formatReport(report), stderr: "" };
  } catch (e) {
    const msg = e instanceof ScoreInputError || e instanceof SyntaxError ? e.message : String(e);
    return { code: 1, stdout: "", stderr: `Invalid input: ${msg}\n` };
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const { code, stdout, stderr } = runCli(process.argv.slice(2));
  process.stdout.write(stdout);
  process.stderr.write(stderr);
  process.exitCode = code;
}
