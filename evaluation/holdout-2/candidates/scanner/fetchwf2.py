"""Strict workflow fetch: retries, 404 = no directory, anything else stops; verifies every listed file is cached."""
import json, sys, os, base64, datetime, time
from concurrent.futures import ThreadPoolExecutor
from fetchwf import api, CACHE
def call(path):
    for i in range(4):
        c, e = api(path)
        if c is not None: return c, None
        if e and "HTTP 404" in e: return None, "404"
        if e and "rate limit" in e.lower(): raise SystemExit(f"STOP rate limit: {path}")
        time.sleep(5 * (i + 1))
    raise SystemExit(f"STOP after retries: {path}: {e}")
def ensure(repo):
    d = os.path.join(CACHE, repo.replace("/", "__")); os.makedirs(d, exist_ok=True)
    if os.path.exists(os.path.join(d, ".listing")) and os.path.exists(os.path.join(d, ".done")):
        return repo, "ok-cached"
    lst, e = call(f"repos/{repo}/contents/.github/workflows")
    if lst is None:
        open(os.path.join(d, ".error"), "w").write("gh: Not Found (HTTP 404)")
        open(os.path.join(d, ".listing"), "w").write("[]")
        open(os.path.join(d, ".done"), "w").write(datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        return repo, "404"
    names = [f["name"] for f in lst if f["type"] == "file" and f["name"].endswith((".yml", ".yaml"))]
    fetched = 0
    for n in names:
        fp = os.path.join(d, n)
        if os.path.exists(fp): continue
        c, e = call(f"repos/{repo}/contents/.github/workflows/{n}")
        if c is None or not c.get("content"): raise SystemExit(f"STOP no content: {repo}/{n}")
        open(fp, "wb").write(base64.b64decode(c["content"])); fetched += 1
    open(os.path.join(d, ".listing"), "w").write(json.dumps(names))
    open(os.path.join(d, ".done"), "w").write(datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    return repo, f"{len(names)} files, {fetched} newly fetched"
if __name__ == "__main__":
    lst = json.load(open(sys.argv[1])); n = int(sys.argv[2])
    cands = [c["full_name"] for c in lst if not c["excluded"]][:n]
    with ThreadPoolExecutor(4) as ex:
        res = list(ex.map(ensure, cands))
    new = [r for r in res if "newly fetched" in r[1] and not r[1].endswith(" 0 newly fetched")]
    print("checked", len(res), "| repos missing files before:", len(new), new[:10])
