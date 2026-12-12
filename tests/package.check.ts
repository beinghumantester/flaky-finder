// Release check for packaging: builds the real npm tarball, checks what is in it,
// installs it into a clean temporary folder, and runs the installed command there.
// Kept out of `npm test` because packing and installing take time; run it with
// `npm run check:package`.
import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

const ROOT = resolve(".");
const PKG = JSON.parse(readFileSync(join(ROOT, "package.json"), "utf8")) as {
  version: string;
  bin: Record<string, string>;
};

/** npm always packs these, whatever `files` says (docs.npmjs.com, package.json "files"). */
const ALWAYS_PACKED = new Set(["package.json", "README.md", "LICENSE"]);

function run(command: string, args: string[], cwd: string, input?: string) {
  const result = spawnSync(command, args, {
    cwd,
    input,
    encoding: "utf8",
    env: { ...process.env, FLAKY_FINDER_API_KEY: "", FLAKY_FINDER_RULES_FILE: "" },
  });
  return { code: result.status, stdout: result.stdout, stderr: result.stderr };
}

test("npm pack builds the CLI, packs only what it needs, and the installed command works", () => {
  const work = mkdtempSync(join(tmpdir(), "flaky-finder-pack-"));
  try {
    // 1. Pack. `npm pack` runs `prepack` first, so this also tests the build step.
    const pack = run("npm", ["pack", "--json", "--pack-destination", work], ROOT);
    assert.equal(pack.code, 0, pack.stderr);
    // Script output can come before the JSON report; the report is the last array.
    const report = JSON.parse(pack.stdout.slice(pack.stdout.lastIndexOf("\n[") + 1)) as {
      filename: string;
      files: { path: string }[];
    }[];
    const paths = report[0].files.map((f) => f.path).sort();

    // 2. Contents: the compiled CLI and the files npm always adds, nothing else.
    const unexpected = paths.filter((p) => !p.startsWith("dist/") && !ALWAYS_PACKED.has(p));
    assert.deepEqual(unexpected, [], "only dist/ and the always-packed files belong in the package");
    for (const name of ALWAYS_PACKED) assert.ok(paths.includes(name), `${name} is packed`);
    const bin = PKG.bin["flaky-finder"].replace(/^\.\//, "");
    assert.ok(paths.includes(bin), `the bin entry ${bin} is in the package`);
    for (const source of readdirSync(join(ROOT, "src")).filter((f) => f.endsWith(".ts"))) {
      const compiled = `dist/${source.replace(/\.ts$/, ".js")}`;
      assert.ok(paths.includes(compiled), `${compiled} is in the package`);
    }

    // 3. Install the tarball into a clean folder, outside the repository.
    const app = join(work, "app");
    mkdirSync(app);
    writeFileSync(join(app, "package.json"), JSON.stringify({ name: "pack-check", private: true }));
    const install = run(
      "npm",
      ["install", "--no-audit", "--no-fund", "--prefer-offline", join(work, report[0].filename)],
      app,
    );
    assert.equal(install.code, 0, install.stderr);
    const installed = join(app, "node_modules", ".bin", "flaky-finder");

    // 4. The installed command runs.
    const version = run(installed, ["--version"], app);
    assert.equal(version.code, 0, version.stderr);
    assert.equal(version.stdout.trim(), PKG.version);

    // 5. It analyzes a log, with the same JSON as the source CLI gives.
    const fixture = join(ROOT, "fixtures", "pytest-sample.log");
    const fromPackage = run(installed, ["analyze", fixture, "--json"], app);
    const fromSource = run(process.execPath, ["--import", "tsx", "src/cli.ts", "analyze", fixture, "--json"], ROOT);
    assert.equal(fromPackage.code, 0, fromPackage.stderr);
    assert.deepEqual(JSON.parse(fromPackage.stdout), JSON.parse(fromSource.stdout));
    assert.equal(JSON.parse(fromPackage.stdout).results.length, 2);

    // 6. Text output and stdin work from the package too.
    const text = run(installed, ["analyze", "-"], app, readFileSync(fixture, "utf8"));
    assert.equal(text.code, 0, text.stderr);
    assert.match(text.stdout, /^Parsed 2 failure\(s\) from -\n/);

    // 7. `history` loads its lazily imported module from the package.
    const history = run(installed, ["history", "--help"], app);
    assert.equal(history.code, 0, history.stderr);
  } finally {
    rmSync(work, { recursive: true, force: true });
  }
});
