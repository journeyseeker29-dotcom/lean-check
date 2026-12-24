#!/usr/bin/env python3
"""open_prs.py - the new statements of every open pull request, on GitHub and on the Tau Ceti forge.

Kept per head commit in one file, so a second call reads only what is new. Git for GitHub's side, plain .diff pages for the forge.
  rows(clone, main) -> [(where, name, signature)]      where = "#<number> <author>" or "forge <number> <author>"
  open_prs.py <clone> <main>                           refresh and print the counts; exit 2 when the list is incomplete
An incomplete list (a pull request missing from the list, or one whose statements could not be read) is never a result:
rows() raises Incomplete, so the caller cannot take it as "no duplicate".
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
    if len(rows) != n or any(len(r) != 3 for r in rows): raise Incomplete(f"open list incomplete: {len(rows)} of {n}")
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


class Incomplete(RuntimeError):
    """the open pull requests are not all known: nothing may be concluded from the list (exit 2)"""


LOCK_WAIT = 2400          # a live holder may read for this long (a first reading takes about 13 min); then the waiter gives up
NO_OWNER = 60             # a lock without a readable owner (the old form, or a holder killed before it wrote one) is stale after this


def _started(pid):
    """when process pid started (Linux: field 22 of /proc/<pid>/stat), None when there is no such process, "?" when unknown"""
    if os.name != "posix" or not pathlib.Path("/proc/self/stat").exists(): return "?"
    try: t = pathlib.Path(f"/proc/{pid}/stat").read_text()
    except FileNotFoundError: return None
    except OSError: return "?"
    return t[t.rfind(")") + 2:].split()[19]


def _boot():
    try: return pathlib.Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError: return "?"


def _owner():
    return f"{os.getpid()} {_started(os.getpid())} {_boot()} {time.time():.0f}\n"


def _alive(text):
    """is the holder named in the lock's owner line still the process that made it? None = the line cannot be read"""
    try: pid, start, boot = text.split()[:3]; pid = int(pid)
    except ValueError: return None
    if boot != "?" and _boot() != "?" and boot != _boot(): return False          # from before a restart of the machine
    now = _started(pid)
    if now == "?":
        try: os.kill(pid, 0); return True
        except ProcessLookupError: return False
        except OSError: return True
    return now is not None and now == start                                       # gone, or the number belongs to a newer process


def _stale(lock):
    try: text = (lock / "owner").read_text("utf8")
    except OSError: text = ""
    try: age = time.time() - lock.stat().st_mtime
    except FileNotFoundError: return False
    live = _alive(text) if text.strip() else None
    return live is False or (live is None and age > NO_OWNER)


def _drop(lock):
    """remove a stale lock; one waiter at a time does it, so nobody removes a new lock that another waiter just made"""
    guard = lock.with_name(lock.name + ".drop")
    try: guard.mkdir()
    except FileExistsError:
        try:
            if time.time() - guard.stat().st_mtime > NO_OWNER: guard.rmdir()
        except (FileNotFoundError, OSError): pass
        return
    try:
        if _stale(lock):
            try: (lock / "owner").unlink()
            except OSError: pass
            try: lock.rmdir()
            except OSError: pass
    finally:
        try: guard.rmdir()
        except OSError: pass


def rows(c, main):
    """one reader at a time: the others wait and take its result. A lock whose holder is gone is taken over at once"""
    lock = KEEP.with_suffix(".lock"); t0 = time.time(); me = _owner()
    while True:
        try: lock.mkdir()
        except FileExistsError:
            if _stale(lock):
                _drop(lock)
                if _stale(lock): time.sleep(0.5)                                  # another waiter is removing it
                continue
            if time.time() - t0 > LOCK_WAIT: raise RuntimeError("another reading of the open pull requests does not end")
            time.sleep(2); continue
        try: (lock / "owner").write_text(me, "utf8"); break
        except OSError:
            try: lock.rmdir()
            except OSError: pass
            raise
    try: return _rows(c, main)
    finally:                                                                      # only our own lock: a later holder keeps its
        try:
            if (lock / "owner").read_text("utf8") == me:
                (lock / "owner").unlink(); lock.rmdir()
        except OSError: pass


def _rows(c, main):
    try: k = json.loads(KEEP.read_text("utf8"))
    except (OSError, ValueError): k = {"time": 0, "decl": {}, "list": []}
    lost = lambda: [h for _, h, _ in k["list"] if h not in k["decl"]]
    for again in (False, True):                                                   # a kept list with unreadable pull requests is read once more
        if time.time() - k["time"] > FRESH or (again and lost()):
            with cf.ThreadPoolExecutor() as ex: a, b = ex.submit(github_list), ex.submit(forge_list); g, f = a.result(), b.result()
            k["decl"] |= from_git(c, main, [r for r in g if r[1] not in k["decl"]])
            new = [r for r in f if r[1] not in k["decl"]]
            with cf.ThreadPoolExecutor(4) as ex:
                for r, d in zip(new, ex.map(lambda r: from_diff(web(f"https://git.taucetiproject.org/{UP}/pulls/{r[0]}.diff").decode("utf8", "replace")), new)): k["decl"][r[1]] = d
            k["list"] = [("#" + n, h, w) for n, h, w in g] + [("forge " + n, h, w) for n, h, w in f]
            live = {h for _, h, _ in k["list"]}; k["decl"] = {h: d for h, d in k["decl"].items() if h in live}; k["time"] = time.time()
            t = KEEP.with_suffix(f".{os.getpid()}"); t.write_text(json.dumps(k, ensure_ascii=False), "utf8"); os.replace(t, KEEP)
    bad = [f"{n} {w}" for n, h, w in k["list"] if h not in k["decl"]]
    if bad: raise Incomplete(f"{len(bad)} open pull requests could not be read: {' '.join(x.split()[0] if not x.startswith('forge') else ' '.join(x.split()[:2]) for x in bad[:8])}")
    return [(f"{n} {w}", name, sig) for n, h, w in k["list"] for name, sig in k["decl"].get(h, [])], bad


if __name__ == "__main__":
    t = time.time()
    try: r, bad = rows(*sys.argv[1:3])
    except Incomplete as e: print(f"open list incomplete, could not decide: {e}"); sys.exit(2)
    print(f"{len(r)} new statements in {len({x[0] for x in r})} open pull requests, {len(bad)} unreadable {bad[:8]}, {time.time() - t:.0f} s")
