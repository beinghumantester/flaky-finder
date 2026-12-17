"""Fixed search procedure for JS repos. From each regular-CI workflow (lexical order) and each job whose
name (or, for a local called workflow, the caller's or callee's name) matches the filter, follow:
run lines -> package-manager script names in package.json (root, or the folder named by cd / --dir / -C /
--prefix / --cwd / working-directory, or for --filter/-F/--workspace/-w the package.json whose "name"
equals the given name, found through the repo tree) -> scripts called by name, 4 levels; and script files
run directly (node/tsx/bash/sh/./x.sh), whose text is searched. Prints the first chain reaching
`jest` or `playwright test` per framework, per workflow."""
import json, os, re, sys, functools, subprocess
from detail2 import load, trig, REG, FILTER
from fetchwf import file, api
D = os.path.expanduser("~/Downloads/flaky-finder-holdout-2-selection-work/wf")
JEST = re.compile(r"(?<![\w@-])jest(?![\w-])(?!\.config)"); PW = re.compile(r"playwright\s+test\b")
SKIPLINE = re.compile(r"^\s*(#|echo\b)|playwright install|\b(npm ci|pnpm install|yarn install|bun install|npm install)\b")
RUN = re.compile(r"(?:npm(?: run| run-script)?|pnpm(?: run)?|yarn(?: run)?|bun run)\s+((?:-[\w-]+(?:[ =][^\s]+)?\s+)*)([\w:.\-/@]+)")
FILE = re.compile(r"(?:\bnode|\btsx|\bbash|\bsh|\bnpx tsx|\bts-node)\s+(?:--[\w-]+(?:[ =]\S+)?\s+)*([\w./-]+\.(?:m?js|cjs|ts|mts|sh))|(?:^|\s)(\./[\w./-]+\.sh)")
FC = os.path.expanduser("~/Downloads/flaky-finder-holdout-2-selection-work/files")
class FetchError(Exception): pass
@functools.lru_cache(None)
def text(repo, path):
    import hashlib, base64, time
    fp = os.path.join(FC, repo.replace("/", "__"), hashlib.sha1(path.encode()).hexdigest())
    if os.path.exists(fp):
        t = open(fp, encoding="utf-8").read(); return None if t == "\0MISSING" else t
    for attempt in range(3):
        c, e = api(f"repos/{repo}/contents/{path}")
        if c is not None or (e and "HTTP 404" in e): break
        time.sleep(5)
    else:
        raise FetchError(f"{repo}:{path}: {e}")
    if c is None or isinstance(c, list) or not c.get("content"):
        if c is not None and not isinstance(c, list) and c.get("size", 0) > 0 and not c.get("content"):
            r = subprocess.run(["gh", "api", "-H", "Accept: application/vnd.github.raw", f"repos/{repo}/contents/{path}"], capture_output=True)
            if r.returncode != 0: raise FetchError(f"{repo}:{path}: raw fetch failed")
            t = r.stdout.decode("utf-8", "replace")
        else:
            t = None
    else:
        t = base64.b64decode(c["content"]).decode("utf-8", "replace")
    os.makedirs(os.path.dirname(fp), exist_ok=True)
    open(fp, "w", encoding="utf-8").write("\0MISSING" if t is None else t); return t
@functools.lru_cache(None)
def tree(repo):
    for attempt in range(3):
        t, e = api(f"repos/{repo}/git/trees/HEAD?recursive=1")
        if t is not None: break
    else:
        raise FetchError(f"{repo}: tree: {e}")
    return [x["path"] for x in (t or {}).get("tree", []) if x["path"].endswith("package.json") and "node_modules" not in x["path"]]
@functools.lru_cache(None)
def pj(repo, path):
    t = text(repo, path)
    try: return json.loads(t) if t else None
    except Exception: return None
@functools.lru_cache(None)
def workspace_globs(repo):
    g = []
    w = (pj(repo, "package.json") or {}).get("workspaces")
    if isinstance(w, dict): w = w.get("packages")
    if isinstance(w, list): g += [x for x in w if isinstance(x, str)]
    t = text(repo, "pnpm-workspace.yaml") or ""
    g += re.findall(r"^\s*-\s*['\"]?([^'\"\n#]+?)['\"]?\s*$", t, re.M)
    return tuple(x.strip() for x in g if not x.strip().startswith("!"))
def dir_for_name(repo, name):
    import fnmatch
    globs = workspace_globs(repo)
    for p in tree(repo):
        d = os.path.dirname(p)
        if not any(fnmatch.fnmatch(d, gl.rstrip("/")) for gl in globs): continue
        j = pj(repo, p)
        if j and j.get("name") == name: return d
    return None
def base_of(repo, line, base):
    m = re.search(r"(?:^|&&|;)\s*cd\s+([\w./-]+)", line) or re.search(r"--(?:dir|prefix|cwd)[ =]([\w./-]+)|\s-C\s+([\w./-]+)", line)
    if m: return next(g for g in m.groups() if g)
    m = re.search(r"(?:--filter|-F|--workspace|-w)[ =]['\"]?([@\w./-]+)", line)
    if m:
        n = m.group(1); return dir_for_name(repo, n) if not n.startswith("./") else n[2:]
    return base
def follow(repo, cmd, base, chain, depth, seen, hits):
    if depth > 4: return
    for fw, rx in (("jest", JEST), ("playwright", PW)):
        if rx.search(cmd) and fw not in hits: hits[fw] = chain + [cmd.strip()[:160]]
    b = base_of(repo, cmd, base)
    for flags, name in RUN.findall(cmd):
        if name in ("install", "ci", "i", "exec", "dlx", "add", "x", "--"): continue
        p = f"{b.strip('/')}/package.json" if b else "package.json"
        j = pj(repo, p); sc = (j or {}).get("scripts", {})
        if name in sc and (p, name) not in seen:
            seen.add((p, name)); follow(repo, sc[name], b, chain + [f"[{p}] {name}: {sc[name][:140]}"], depth + 1, seen, hits)
    for m in FILE.finditer(cmd):
        f = next(g for g in m.groups() if g); fp = os.path.normpath(os.path.join(b, f)) if b else os.path.normpath(f)
        if ("FILE", fp) in seen: continue
        seen.add(("FILE", fp)); t = text(repo, fp) or ""
        for fw, rx in (("jest", re.compile(r"(?<![\w@-])jest(?![\w-])")), ("playwright", re.compile(r"playwright[\s\S]{0,200}?\btest\b"))):
            if rx.search(t) and fw not in hits: hits[fw] = chain + [cmd.strip()[:120], f"(file {fp} contains {rx.search(t).group(0)!r})"]
def jobs_of(d, f):
    y = load(d, f); res = []
    for k, j in (y.get("jobs") or {}).items():
        if not isinstance(j, dict): continue
        nm = str(j.get("name", k))
        if str(j.get("uses", "")).startswith("./.github/workflows/"):
            cf = j["uses"].split("/")[-1].split("@")[0]; cy = load(d, cf) or {}
            for ck, cj in (cy.get("jobs") or {}).items():
                cn = str(cj.get("name", ck)) if isinstance(cj, dict) else ""
                if isinstance(cj, dict) and (FILTER.search(nm) or FILTER.search(cn)):
                    res.append((f"{nm} -> {cf}:{cn}", dict(cj, _inputs=dict(j.get("with") or {}))))
        elif FILTER.search(nm): res.append((nm, j))
    return res
def scan(repo):
    d = os.path.join(D, repo.replace("/", "__"))
    if not os.path.exists(os.path.join(d, ".done")): return None, "not fetched"
    if os.path.exists(os.path.join(d, ".error")): return {}, "no .github/workflows directory"
    found = {}; nreg = 0
    for f in sorted(x for x in os.listdir(d) if not x.startswith(".")):
        y = load(d, f)
        if not isinstance(y, dict) or not (trig(y) & REG): continue
        for nm, j in jobs_of(d, f):
            nreg += 1
            wd = ((j.get("defaults") or {}).get("run") or {}).get("working-directory", "") if isinstance(j.get("defaults"), dict) else ""
            hits = {}
            for s in j.get("steps") or []:
                if not isinstance(s, dict) or not s.get("run"): continue
                base = s.get("working-directory", wd) or ""
                if "${{" in base: base = ""
                inputs = j.get("_inputs", {})
                for l in str(s["run"]).splitlines():
                    pre = []
                    m = re.search(r"\$\{\{\s*inputs\.([\w-]+)\s*\}\}", l)
                    if m and m.group(1) in inputs:
                        v = str(inputs[m.group(1)])
                        for vl in v.splitlines():
                            if vl.strip() and not SKIPLINE.search(vl):
                                follow(repo, vl, base, [f"(input {m.group(1)} used in run line: {l.strip()[:60]})"], 0, set(), hits)
                    if SKIPLINE.search(l) or not l.strip(): continue
                    follow(repo, l, base, [], 0, set(), hits)
            for fw, ch in hits.items():
                found.setdefault(fw, []).append((f, nm, ch))
    return found, f"{nreg} filter-matching regular-CI jobs"
def line_for(c):
    r = c["full_name"]
    if c["excluded"]: return [f"{c['position']:4} {r}: EXCLUDED{' as '+c['excluded_as'] if c.get('excluded_as') else ''}"]
    try:
        found, note = scan(r)
    except FetchError as e:
        return [f"{c['position']:4} {r}: ERROR, rescan needed ({e})"]
    if not found: return [f"{c['position']:4} {r}: none ({note})"]
    out = []
    for fw in ("jest", "playwright"):
        if fw in found:
            f, nm, ch = found[fw][0]
            others = sorted({x[0] for x in found[fw]} - {f})
            out.append(f"{c['position']:4} {r}: {fw.upper()} first={f} job={str(nm)[:50]!r} chain={' => '.join(ch)[:330]} others={others[:4]}")
    return out
def verbose(repo):
    found, note = scan(repo)
    for fw in ("jest", "playwright"):
        for f, nm, ch in (found or {}).get(fw, []):
            print(f"{fw.upper():10} {f} :: {str(nm)[:70]}\n      " + "\n      => ".join(x[:220] for x in ch))
if __name__ == "__main__" and sys.argv[1] == "-v":
    verbose(sys.argv[2]); sys.exit()
if __name__ == "__main__":
    from concurrent.futures import ThreadPoolExecutor
    lst = json.load(open(sys.argv[1])); a, b = int(sys.argv[2]), int(sys.argv[3])
    with ThreadPoolExecutor(6) as ex:
        for lines in ex.map(line_for, lst[a-1:b]):
            for l in lines: print(l, flush=True)
