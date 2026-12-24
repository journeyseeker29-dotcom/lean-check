#!/usr/bin/env python3
"""landed.py - landed.json for the selftest of the checks of Klaus: ten pull requests of ours that landed upstream.

  python3 landed.py [OUT [INDEX [ACCOUNT]]]    ACCOUNT = the GitHub account (or LANDED_AUTHOR); OUT = where landed.json is written (default: $RUNNER_TEMP/landed-out/landed.json, or ./landed.json);
                                     INDEX = where the list of the ten (number, commit, files) goes (default: beside OUT, landed-index.json)
  LANDED_PRINT=1                     also print both files in the log, gzip and base64 (a job that cannot upload an artifact)

What "landed" means here: a pull request of TauCetiProject/TauCeti by the given account whose title begins with
"[Merged by Bors]" (bors closes the pull request instead of marking it merged). The same filters as klaus.py selftest:
1 to 4 files TauCeti/**.lean, "Quality pass" in the description, no "redteam" in the description. Newest first, until ten.
Unlike klaus.py, which reads each file at the newest commit of main that touched it, a file is read at the commit on main whose
subject ends with "(#N)": the pull request as it landed.

landed.json: a JSON list of ten items [files, description, files_before]
  files        {path: text}  the TauCeti/**.lean files of the pull request, as they are at the landed commit
  description  text          the description of the pull request, line ends \n
  files_before {path: text}  the same paths at the parent of the landed commit; a file that is new there is left out
This is the form klaus.py writes (lessons.test: "landed = [(files, body, files before)]"). A reader of the older form
[(files, body)] can take the first two parts of each item.

Needs only the standard library and the public GitHub API. The token is taken from GH_TOKEN or GITHUB_TOKEN when there is one
(the job's own token); without one it still works, more slowly. It writes only OUT and INDEX. Exit: 0 ten written | 1 fewer than
eight found or something could not be read.
"""
import base64, gzip, hashlib, json, os, pathlib, re, sys, time, urllib.error, urllib.parse, urllib.request

UP = "TauCetiProject/TauCeti"; API = "https://api.github.com"
# The GitHub account whose landed pull requests are taken: an input, LANDED_AUTHOR (or the third argument). Not written in this file.
AUTHOR = os.environ.get("LANDED_AUTHOR", "").strip()
TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
LEAN = re.compile(r"TauCeti/[\w/]+\.lean")


def get(path, raw=False, ok404=False):
    url = path if path.startswith("http") else API + path
    for attempt in range(6):
        req = urllib.request.Request(url, headers={"Accept": "application/vnd.github.raw" if raw else "application/vnd.github+json",
                                                   "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "klaus-landed"})
        if TOKEN: req.add_header("Authorization", "Bearer " + TOKEN)
        try:
            with urllib.request.urlopen(req, timeout=60) as r: data = r.read()
            return data.decode("utf8") if raw else json.loads(data)
        except urllib.error.HTTPError as e:
            if e.code == 404 and ok404: return None
            wait = 0
            if e.code in (403, 429):
                reset = e.headers.get("X-RateLimit-Reset")
                wait = min(900, max(5, int(reset) - int(time.time()) + 2)) if reset and e.headers.get("X-RateLimit-Remaining") == "0" else 60
            elif e.code >= 500: wait = 10 * (attempt + 1)
            if not wait or attempt == 5: raise SystemExit(f"landed: GET {urllib.parse.urlsplit(url).path} failed: HTTP {e.code}")
            print(f"landed: HTTP {e.code}, wait {wait} s", flush=True); time.sleep(wait)
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt == 5: raise SystemExit(f"landed: GET {urllib.parse.urlsplit(url).path} failed: {e}")
            time.sleep(10 * (attempt + 1))


def candidates():
    """closed pull requests of ours whose title says that bors merged them, newest first"""
    q = urllib.parse.quote(f'repo:{UP} is:pr is:closed author:{AUTHOR} "Merged by Bors" in:title')
    items = []
    for page in (1, 2, 3):
        got = get(f"/search/issues?q={q}&sort=updated&order=desc&per_page=100&page={page}")["items"]
        items += got
        if len(got) < 100: break
    seen, out = set(), []
    for d in items:
        if d["number"] in seen or not d["title"].startswith("[Merged by Bors]"): continue
        seen.add(d["number"]); out.append(d)
    return sorted(out, key=lambda d: d.get("closed_at") or "", reverse=True)


def pr_files(n):
    out, page = [], 1
    while True:
        got = get(f"/repos/{UP}/pulls/{n}/files?per_page=100&page={page}"); out += got
        if len(got) < 100: return out
        page += 1


def landed_commit(n):
    """the commit on main whose subject ends with (#N)"""
    got = get("/search/commits?q=" + urllib.parse.quote(f"repo:{UP} \"(#{n})\"") + "&per_page=20")["items"]
    hits = [c["sha"] for c in got if c["commit"]["message"].split("\n")[0].rstrip().endswith(f"(#{n})")]
    for sha in hits:
        cmp = get(f"/repos/{UP}/compare/main...{sha}")
        if cmp["status"] in ("behind", "identical"): return sha
    return None


def text_at(sha, path):
    t = get(f"/repos/{UP}/contents/{urllib.parse.quote(path)}?ref={sha}", raw=True, ok404=True)
    return None if t is None else t.replace("\r\n", "\n")


def main():
    job = pathlib.Path(os.environ["RUNNER_TEMP"]) / "landed-out" if os.environ.get("RUNNER_TEMP") else pathlib.Path(".")
    out = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else job / "landed.json"
    index = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else out.with_name("landed-index.json")
    global AUTHOR
    if len(sys.argv) > 3 and sys.argv[3].strip(): AUTHOR = sys.argv[3].strip()
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})", AUTHOR):
        raise SystemExit("landed: give the GitHub account as LANDED_AUTHOR or as the third argument")
    main_sha = get(f"/repos/{UP}/commits/main")["sha"]
    print(f"landed: token {'yes' if TOKEN else 'no'}; {UP} main {main_sha[:10]}", flush=True)
    L, idx, looked = [], [], 0
    for d in candidates():
        n = d["number"]; looked += 1
        fs = [x["filename"] for x in pr_files(n) if LEAN.fullmatch(x["filename"])]
        body = get(f"/repos/{UP}/pulls/{n}")["body"] or ""
        if not fs or len(fs) > 4 or "Quality pass" not in body or "redteam" in body:
            print(f"landed: #{n} skipped ({len(fs)} Lean files{'' if 'Quality pass' in body else ', no Quality pass'}{', redteam' if 'redteam' in body else ''})"); continue
        sha = landed_commit(n)
        if not sha: print(f"landed: #{n} skipped (no commit on main ends with (#{n}))"); continue
        c = get(f"/repos/{UP}/commits/{sha}")
        if len(c["parents"]) != 1: print(f"landed: #{n} skipped (landed commit has {len(c['parents'])} parents)"); continue
        before = c["parents"][0]["sha"]
        new = {f: t for f in fs if (t := text_at(sha, f)) is not None}
        old = {f: t for f in fs if (t := text_at(before, f)) is not None}
        if not new: print(f"landed: #{n} skipped (no file at the landed commit)"); continue
        L.append([new, body.replace("\r\n", "\n"), old])
        idx.append({"n": len(L), "pr": n, "title": d["title"], "closed_at": d.get("closed_at"), "commit": sha, "parent": before,
                    "files": sorted(new), "files_before": sorted(old)})
        print(f"landed: {len(L)}: #{n} at {sha[:10]}, {len(new)} files, {len(old)} before", flush=True)
        if len(L) == 10: break
    data = json.dumps(L, ensure_ascii=False).encode("utf8")
    out.parent.mkdir(parents=True, exist_ok=True); out.write_bytes(data)
    index.write_text(json.dumps({"main": main_sha, "looked_at": looked, "prs": idx}, indent=1, ensure_ascii=False), "utf8")
    print(f"landed: {len(L)} pull requests written, {len(data)} bytes, sha256 {hashlib.sha256(data).hexdigest()}")
    print("landed: " + ", ".join(f"#{x['pr']}" for x in idx))
    if os.environ.get("LANDED_PRINT") == "1":       # for a job that cannot upload an artifact: the file in the log, gzip and base64
        b = base64.b64encode(gzip.compress(data, 9)).decode()
        print("LANDED-B64-BEGIN"); [print(b[i:i + 120]) for i in range(0, len(b), 120)]; print("LANDED-B64-END")
        b = base64.b64encode(index.read_bytes()).decode()
        print("INDEX-B64-BEGIN"); [print(b[i:i + 120]) for i in range(0, len(b), 120)]; print("INDEX-B64-END")
    return 0 if len(L) >= 8 else 1


if __name__ == "__main__":
    sys.exit(main())
