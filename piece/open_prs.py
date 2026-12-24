#!/usr/bin/env python3
"""open_prs.py - the new statements of every open pull request, on GitHub and on the Tau Ceti forge.

Kept per head commit in one file, so a second call reads only what is new. Git for GitHub's side, plain .diff pages for the forge.
  rows(clone, main) -> [(where, name, signature)]      where = "#<number> <author>" or "forge <number> <author>"
  open_prs.py <clone> <main>                           refresh and print the counts
"""
import concurrent.futures as cf, functools, json, os, pathlib, re, subprocess, sys, tempfile, threading, time, urllib.request
import near

UP = "TauCetiProject/TauCeti"; FORGE = f"https://git.taucetiproject.org/api/v1/repos/{UP}"
KEEP = pathlib.Path(tempfile.gettempdir()) / "piece-open-prs.json"; FRESH = 1200         # one reading of the lists serves 20 minutes; plain data, no pickle: a cache may bring it
Q = ('query($endCursor:String){repository(owner:"TauCetiProject",name:"TauCeta"){pullRequests(states:OPEN,first:100,after:$endCursor)'
     '{totalCount pageInfo{hasNextPage endCursor} nodes{number headRefOid author{login}}}}}').replace("TauCeta", "TauCeti")


ONCE = threading.Lock()


def git(c, *a, data=None, check=True):
    p = subprocess.run(["git", "-C", c, *a], input=data, capture_output=True, timeout=600)
    if check and p.returncode: raise RuntimeError(f"git {a[0]}: {p.stderr.decode('utf8', 'replace')[-300:]}")
    return p.stdout


def web(u):
    for i in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "python"}), timeout=60) as r: return r.read()
        except OSError:
            if i == 2: raise
            time.sleep(3 * (i + 1))


def gh(*a, most=3900):
    """what gh prints. A used-up request limit is waited out (at most `most` seconds), any other failure is tried three times"""
    t0, bad = time.time(), 0
    while True:
        p = subprocess.run(["gh", *a], capture_output=True, timeout=600)
        if not p.returncode: return p.stdout.decode("utf8")
        e = p.stderr.decode("utf8", "replace").strip()
        if re.search(r"rate limit|HTTP 429", e, re.I) and time.time() - t0 < most: print("GitHub's request limit is used up, waiting", flush=True); time.sleep(120); continue
        bad += 1
        if bad == 3 or "HTTP 404" in e: raise RuntimeError(e[-300:])
        time.sleep(5 * bad)


def github_list():
    """[(number, head, author)] of every open pull request, read once per process"""
    with ONCE: return _github_list()


@functools.lru_cache(None)
def _github_list():
    L = gh("api", "graphql", "--paginate", "-f", "query=" + Q, "--jq", ".data.repository.pullRequests | "
           r'"n \(.totalCount)", (.nodes[] | "\(.number) \(.headRefOid) \(.author.login // "ghost")")').splitlines()
    rows = {tuple(l.split()) for l in L if not l.startswith("n ")}; n = int(L[0].split()[1])
    if abs(len(rows) - n) > 20: raise RuntimeError(f"open list incomplete: {len(rows)} of {n}")
    return sorted(rows)


def forge_list():
    out = []
    for page in range(1, 100):
        d = json.loads(web(f"{FORGE}/pulls?state=open&limit=50&page={page}"))
        if not d: return out
        out += [(str(x["number"]), x["head"]["sha"], x["user"]["login"]) for x in d]
    raise RuntimeError("forge list does not end")


def from_diff(text):
    """the declarations added by a unified diff: from the + lines, each hunk by itself"""
    out = []
    for part in re.split(r"(?m)^diff --git ", text)[1:]:
        if not re.search(r"(?m)^\+\+\+ b/.*\.lean", part): continue
        gone = {n for _, n, _ in near.signatures("\n".join(l[1:] for l in part.split("\n") if l.startswith("-") and not l.startswith("---")))}
        new = "\n".join(l[1:] if l[:1] in "+ " else "" for l in part.split("\n") if not l.startswith(("-", "+++")))
        plus = {l[1:].strip() for l in part.split("\n") if l.startswith("+")}
        for i, n, s in near.signatures(new):
            if n not in gone and any(re.search(r"\b(theorem|lemma|def|abbrev|structure|class)\s+" + re.escape(n) + r"(?![\w.'])", l) for l in plus):
                out.append((n, s[:400]))
    return out


def from_git(c, main, todo):
    """{head: declarations}; two fetches in all: the commits, then every changed file at once"""
    def missing(ids):
        """one pass over what is here: asking for each missing object makes git search all its packs again, thousands of times"""
        want = {i.encode() for i in ids}
        if want:
            p = subprocess.Popen(["git", "-C", c, "cat-file", "--batch-all-objects", "--unordered", "--batch-check=%(objectname)"], stdout=subprocess.PIPE)
            for l in p.stdout: want.discard(l[:40])
            p.wait()
        return sorted(i.decode() for i in want)
    def fetch(ids):
        for i in range(0, len(ids), 400):
            subprocess.run(["git", "-C", c, "-c", "fetch.negotiationAlgorithm=skipping", "fetch", "-q", "origin", "--no-tags", "--no-write-fetch-head",
                            "--no-auto-gc", "--filter=blob:none", "--stdin"], input="\n".join(ids[i:i + 400]).encode(), capture_output=True, timeout=900)
    heads = [h for _, h, _ in todo]; fetch(missing(heads)); gone = set(missing(heads)); heads = [h for h in heads if h not in gone]
    def changed(h):
        b = git(c, "merge-base", main, h, check=False).decode().strip()
        if not b: return h, []
        L = git(c, "diff-tree", "-r", "--raw", "--no-renames", "--abbrev=40", "--diff-filter=AM", b, h, "--", "TauCeti", check=False).decode().splitlines()
        return h, [tuple(l.split()[2:4]) for l in L if l.endswith(".lean")]
    with cf.ThreadPoolExecutor(8) as ex: pairs = dict(ex.map(changed, heads))
    ids = sorted({b for v in pairs.values() for p in v for b in p if set(b) != {"0"}}); fetch_b = missing(ids)
    for i in range(0, len(fetch_b), 2000):
        subprocess.run(["git", "-C", c, "-c", "fetch.negotiationAlgorithm=noop", "fetch", "-q", "origin", "--no-tags", "--no-write-fetch-head",
                        "--no-auto-gc", "--filter=blob:none", "--stdin"], input="\n".join(fetch_b[i:i + 2000]).encode(), capture_output=True, timeout=900)
    lost = set(missing(ids)); ids = [i for i in ids if i not in lost]; text = {}
    p = subprocess.run(["git", "-C", c, "cat-file", "--batch"], input="\n".join(ids).encode(), capture_output=True, timeout=600).stdout; at = 0
    for i in ids:
        e = p.index(b"\n", at); n = int(p[at:e].split()[2]); text[i] = [(a, s[:400]) for _, a, s in near.signatures(p[e + 1:e + 1 + n].decode("utf8", "replace"))]; at = e + 2 + n
    out = {}
    for h, v in pairs.items():
        if any(b in lost for p in v for b in p): continue
        out[h] = [r for a, b in v for r in text.get(b, []) if r[0] not in {x[0] for x in text.get(a, [])}]
    return out


def rows(c, main):
    """one reader at a time: the others wait and take its result"""
    lock = KEEP.with_suffix(".lock"); t0 = time.time()
    while True:
        try: lock.mkdir(); break
        except FileExistsError:
            try: old = time.time() - lock.stat().st_mtime > 2400                    # its owner was killed
            except FileNotFoundError: continue
            if old: lock.rmdir()
            elif time.time() - t0 > 2400: raise RuntimeError("another reading of the open pull requests does not end")
            else: time.sleep(5)
    try: return _rows(c, main)
    finally: lock.rmdir()


def _rows(c, main):
    try: k = json.loads(KEEP.read_text("utf8"))
    except (OSError, ValueError): k = {"time": 0, "decl": {}, "list": []}
    if time.time() - k["time"] > FRESH:
        with cf.ThreadPoolExecutor() as ex: a, b = ex.submit(github_list), ex.submit(forge_list); g, f = a.result(), b.result()
        k["decl"] |= from_git(c, main, [r for r in g if r[1] not in k["decl"]])
        new = [r for r in f if r[1] not in k["decl"]]
        with cf.ThreadPoolExecutor(4) as ex:
            for r, d in zip(new, ex.map(lambda r: from_diff(web(f"https://git.taucetiproject.org/{UP}/pulls/{r[0]}.diff").decode("utf8", "replace")), new)): k["decl"][r[1]] = d
        k["list"] = [("#" + n, h, w) for n, h, w in g] + [("forge " + n, h, w) for n, h, w in f]
        live = {h for _, h, _ in k["list"]}; k["decl"] = {h: d for h, d in k["decl"].items() if h in live}; k["time"] = time.time()
        t = KEEP.with_suffix(f".{os.getpid()}"); t.write_text(json.dumps(k, ensure_ascii=False), "utf8"); os.replace(t, KEEP)
    return [(f"{n} {w}", name, sig) for n, h, w in k["list"] for name, sig in k["decl"].get(h, [])], [f"{n} {w}" for n, h, w in k["list"] if h not in k["decl"]]


if __name__ == "__main__":
    t = time.time(); r, bad = rows(*sys.argv[1:3])
    print(f"{len(r)} new statements in {len({x[0] for x in r})} open pull requests, {len(bad)} unreadable {bad[:8]}, {time.time() - t:.0f} s")
