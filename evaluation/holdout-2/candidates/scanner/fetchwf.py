"""Fetch a repo's .github/workflows/* files (contents API only; never runs, jobs or logs)."""
import json, subprocess, sys, os, base64, datetime
from concurrent.futures import ThreadPoolExecutor
CACHE = os.path.expanduser("~/Downloads/flaky-finder-holdout-2-selection-work/wf")
def api(path):
    r = subprocess.run(["gh", "api", path], capture_output=True, text=True)
    return (json.loads(r.stdout), None) if r.returncode == 0 else (None, r.stderr.strip())
def fetch(repo):
    d = os.path.join(CACHE, repo.replace("/", "__"))
    if os.path.exists(os.path.join(d, ".done")): return d
    os.makedirs(d, exist_ok=True)
    lst, err = api(f"repos/{repo}/contents/.github/workflows")
    if lst is None: open(os.path.join(d, ".error"), "w").write(err or "")
    else:
        for f in lst:
            if f["type"] == "file" and f["name"].endswith((".yml", ".yaml")):
                c, e = api(f"repos/{repo}/contents/.github/workflows/{f['name']}")
                if c: open(os.path.join(d, f["name"]), "wb").write(base64.b64decode(c["content"]))
    open(os.path.join(d, ".done"), "w").write(datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    return d
def file(repo, path):
    c, e = api(f"repos/{repo}/contents/{path}")
    return None if not c or isinstance(c, list) else base64.b64decode(c["content"]).decode("utf-8", "replace")
if __name__ == "__main__":
    if sys.argv[1] == "list":
        lst = json.load(open(sys.argv[2])); n = int(sys.argv[3])
        cands = [c["full_name"] for c in lst if not c["excluded"]][:n]
        with ThreadPoolExecutor(4) as ex: list(ex.map(fetch, cands))
        print("done", len(cands))
    elif sys.argv[1] == "file": print(file(sys.argv[2], sys.argv[3]))
