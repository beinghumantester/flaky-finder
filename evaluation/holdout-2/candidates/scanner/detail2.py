import os, re, sys, yaml
CACHE = os.path.expanduser("~/Downloads/flaky-finder-holdout-2-selection-work/wf")
FILTER = re.compile(r"test|e2e|pytest|jest|playwright|unit|integration|spec", re.I)
REG = {"push", "pull_request", "merge_group"}
PAT = {"pytest": r"pytest|tox|nox|\bmake\b|hatch|unittest|run_tests|test\.sh|scripts?/",
       "jest": r"jest|\btest|npm|yarn|pnpm|nx |turbo|bun",
       "playwright": r"playwright|e2e|\btest|npm|yarn|pnpm|bun"}
SKIP = r"\binstall\b|pip |uv pip|uv sync|uv add|npx playwright install|cache"
def load(d, f):
    try: return yaml.safe_load(open(os.path.join(d, f), encoding="utf-8", errors="replace"))
    except Exception: return None
def trig(y):
    on = y.get("on", y.get(True)); 
    if isinstance(on, str): return {on}
    if isinstance(on, list): return set(on)
    return set(on or {})
def runlines(j, pat):
    out=[]
    for s in j.get("steps") or []:
        if isinstance(s, dict) and s.get("run"):
            for l in str(s["run"]).splitlines():
                if re.search(pat, l, re.I) and not re.search(SKIP, l, re.I): out.append(l.strip()[:140])
    return out
def main():
    repo, fw = sys.argv[1], sys.argv[2]; pat = PAT[fw]
    d = os.path.join(CACHE, repo.replace("/", "__"))
    if os.path.exists(os.path.join(d, ".error")): print("NO WORKFLOWS DIR"); return
    for f in sorted(x for x in os.listdir(d) if not x.startswith(".")):
        y = load(d, f)
        if not isinstance(y, dict): continue
        t = trig(y); reg = bool(t & REG)
        if not reg: continue
        out=[]
        for k, j in (y.get("jobs") or {}).items():
            if not isinstance(j, dict): continue
            nm = str(j.get("name", k))
            if j.get("uses", "").startswith("./.github/workflows/"):
                cf = j["uses"].split("/")[-1].split("@")[0]; cy = load(d, cf) or {}
                for ck, cj in (cy.get("jobs") or {}).items():
                    if not isinstance(cj, dict): continue
                    cn = str(cj.get("name", ck)); L = runlines(cj, pat)
                    if L and (FILTER.search(nm) or FILTER.search(cn)):
                        out.append(f"  job {nm[:45]!r} -> {cf}:{cn[:45]!r}\n" + "\n".join("     $ "+l for l in L[:4]))
            elif FILTER.search(nm):
                L = runlines(j, pat)
                if L: out.append(f"  job {nm[:60]!r}\n" + "\n".join("     $ "+l for l in L[:4]))
        if out: print(f"== {f} on={sorted(map(str,t))}\n" + "\n".join(out))
if __name__ == '__main__':
    main()
