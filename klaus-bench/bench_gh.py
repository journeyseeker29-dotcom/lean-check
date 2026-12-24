#!/usr/bin/env python3
"""bench_gh - the Klaus test bench as a GitHub job, with a made-up GitHub.

  bench_gh.py --klaus <file> [--engine <folder>] [--only <case>] [--work <folder>]

Runs the failure cases of bench/failures/ (and, for the record, the two frozen pieces) against the klaus file given,
with stub mode on, a local git clone whose remotes are local, and `gh` replaced by the bench's made-up GitHub.
Nothing is pushed, filed or commented anywhere real: the only remotes are folders, and gh never reaches the network.
Prints one line per case: PASS|FAIL <case> exit=<code> <seconds>s, then a summary with the sha256 of the klaus file.
The full output of klaus stays in the work folder and is not printed.
"""
import argparse, hashlib, re, json, os, pathlib, shutil, subprocess, sys, time

HERE = pathlib.Path(__file__).resolve().parent
FIX = HERE / "fixtures"
PIN = "60d20a3f9e61779462285003ca03dae654693043"          # main as new-68613 was written on it
HEAD_68697 = "5c8aff33c5bb59ea1f4e54ed0ce333b255198d93"
UP = "https://github.com/TauCetiProject/TauCeti"
FAILURES = ["base-not-on-main", "github-403", "killed-run", "merge-conflict", "two-runs-one-folder", "wrong-finding",
            "lost-dispatch-answer", "cut-after-intent", "limit-used-up"]
LIMIT_CALLS = 14          # limit-used-up: the used-up limit begins at the 1st, 2nd, ... outside call

def sh(cmd, **kw):
    return subprocess.run([str(c) for c in cmd], capture_output=True, text=True, **kw)

def must(cmd, **kw):
    r = sh(cmd, **kw)
    if r.returncode: raise SystemExit(f"bench: setup failed: {cmd[0]} {cmd[1] if len(cmd) > 1 else ''}")
    return r.stdout.strip()

def setup_world(W):
    """a clone with the needed commits, origin and fork pointing at local folders"""
    src = W / "source.git"
    must(["git", "clone", "-q", "--bare", "--filter=blob:none", UP, src])
    for n in ("68613", "68697"):
        sh(["git", "-C", src, "fetch", "-q", "origin", f"+refs/pull/{n}/head:refs/bench/pr{n}"])
    clone = W / "clone"
    must(["git", "clone", "-q", "--bare", src, W / "fork.git"])
    must(["git", "clone", "-q", src, clone])
    sh(["git", "-C", clone, "fetch", "-q", src, "+refs/bench/*:refs/bench/*"])
    must(["git", "-C", clone, "remote", "set-url", "origin", str(src)])
    must(["git", "-C", clone, "remote", "add", "fork", str(W / "fork.git")])
    for c in (PIN, HEAD_68697):
        if sh(["git", "-C", clone, "cat-file", "-e", c + "^{commit}"]).returncode: raise SystemExit("bench: setup failed: a frozen commit is missing")
    for d in ("mathlib/Mathlib", "roadmap", "tk"):
        (W / d).mkdir(parents=True, exist_ok=True)
    must(["git", "init", "-q", W / "mathlib"])
    shutil.copy(HERE / "tcreview.py", W / "tk" / "tcreview.py")
    (W / "open.json").write_text("[[], []]", "utf8")
    return clone

def engine(E, klaus, into):
    """the folder klaus runs from: the klaus file under test as klaus.py, plus prover.py and the checks beside it"""
    into.mkdir(parents=True, exist_ok=True)
    for p in E.iterdir():
        if p.name in ("klaus.py", "klaus.new.py") or p.name.startswith("bench"): continue
        (shutil.copytree if p.is_dir() else shutil.copy)(p, into / p.name)
    shutil.copy(klaus, into / "klaus.py")
    shutil.copy(HERE / "ship.sh", into / "ship.sh")
    return into

def config(W, work, case, extra):
    c = {"clone": str(W / "clone"), "mathlib": str(W / "mathlib"), "roadmap": str(W / "roadmap"), "tk": str(W / "tk"),
         "work": str(work), "stub": True, "on": False, "pin": PIN, "skip": ["68613"], "open": str(W / "open.json")}
    c.update(extra)
    p = W / f"conf-{case}.json"; p.write_text(json.dumps(c), "utf8"); return p

def frozen_68697(wrong):
    st = json.loads((FIX / "red-68697" / "state-live.json").read_text("utf8"))
    f = []
    for l in st["todo"]:
        r, t = l[5:].split(": ", 1); f.append([r, t])
    if wrong:
        f.append(["documentation", "WRONG FINDING (bench): TauCeti/Analysis/InnerProductSpace/Contraction/Rational.lean:1 - The file has no module docstring. _Fix:_ Add one."])
    return {"68697": {"headRefOid": HEAD_68697, "title": (FIX / "red-68697" / "title.txt").read_text("utf8").strip(),
                      "body": (FIX / "red-68697" / "body.md").read_text("utf8"), "clash": False, "findings": f}}

def copy_piece(src, dst):
    shutil.copytree(src, dst, dirs_exist_ok=True)

def launch(K, conf, args, env, log):
    e = {**os.environ, **env, "PIECE_CONF": str(conf), "HOME": str(conf.parent / "home"), "GIT_TERMINAL_PROMPT": "0"}
    pathlib.Path(e["HOME"]).mkdir(exist_ok=True)
    f = open(log, "wb")
    return subprocess.Popen([sys.executable, "-I", "-X", "utf8", str(K / "klaus.py"), *args], stdout=f, stderr=subprocess.STDOUT, env=e,
                            start_new_session=True), f

def wait(p, f, limit=900):
    try: rc = p.wait(timeout=limit)
    except subprocess.TimeoutExpired: p.kill(); rc = p.wait()
    f.close(); return rc

def text(p):
    p = pathlib.Path(p)
    return p.read_text("utf8", "replace") if p.exists() else ""

def markers(d):
    return any(b"<<<<<<<" in p.read_bytes() for p in pathlib.Path(d).rglob("*.lean")) if pathlib.Path(d).exists() else False

def kill_tree(p):
    """a killed run: klaus and every child it started"""
    import signal
    try: os.killpg(p.pid, signal.SIGKILL)
    except ProcessLookupError: pass
    return p.wait()

def state_of(piece):
    try: return json.loads((piece / ".piece" / "state.json").read_text("utf8"))
    except (OSError, ValueError): return {}

def dispatches(calls):
    return sum(1 for c in calls if c["args"][:2] == ["workflow", "run"] and c["note"] != "held")   # a held dispatch was not carried out

def gh_calls(log):
    return [json.loads(l) for l in text(log).splitlines() if l.strip()]

def writes(calls):
    """made-up calls that would change something real: filing, pushing, commenting"""
    n = 0
    for c in calls:
        a = c["args"]
        if a[:2] in (["pr", "create"], ["pr", "comment"], ["pr", "edit"], ["pr", "merge"]): n += 1
    return n

def run_case(case, W, K, binp, name=None):
    label = case
    t0 = time.time()
    name = name or case
    work = W / "runs" / name; work.mkdir(parents=True)
    gs = W / "ghstate" / name; gs.mkdir(parents=True)
    glog = W / f"gh-{name}.jsonl"
    env = {"PATH": str(binp) + os.pathsep + os.environ["PATH"], "BENCH_GH_STATE": str(gs), "BENCH_FORK_GIT": str(W / "fork.git"),
           "BENCH_GH_LOG": str(glog), "BENCH_CASE": case, "BENCH_WRITER_SECONDS": "0"}
    extra, args, procs = {}, [], []
    if case == "base-not-on-main":
        copy_piece(FIX / "failures" / case / "piece", work / "new-68613"); args = ["new-68613"]
    elif case == "github-403":
        copy_piece(FIX / "new-68613", work / "new-68613"); args = ["new-68613"]; extra = {"open": None}
        env["BENCH_GH_403"] = "graphql"
    elif case == "killed-run":
        # klaus 2825cca3 locks with flock on the FILE .piece/lock; a run killed in the middle leaves that file behind, not held
        copy_piece(FIX / "new-68613", work / "new-68613"); (work / "new-68613" / ".piece").mkdir(parents=True, exist_ok=True)
        (work / "new-68613" / ".piece" / "lock").write_text("", "utf8"); args = ["new-68613"]
    elif case == "merge-conflict":
        copy_piece(FIX / "failures" / case / "piece", work / "new-68613"); args = ["new-68613"]
    elif case == "two-runs-one-folder":
        copy_piece(FIX / "new-68613", work / "new-68613"); args = ["new-68613"]; env["BENCH_WRITER_SECONDS"] = "25"
    elif case == "wrong-finding":
        args = ["fix", "68697"]; extra = {"frozen": frozen_68697(True)}
    elif case == "lost-dispatch-answer":
        copy_piece(FIX / "new-68613", work / "new-68613"); args = ["new-68613"]; env["BENCH_LOST_DISPATCH"] = "1"
    elif case == "cut-after-intent":
        copy_piece(FIX / "new-68613", work / "new-68613"); args = ["new-68613"]; env["BENCH_HOLD_DISPATCH"] = "1"
    elif case == "new-68613":
        copy_piece(FIX / "new-68613", work / "new-68613"); args = ["new-68613"]
    elif case == "red-68697":
        args = ["fix", "68697"]; extra = {"frozen": frozen_68697(False)}
    conf = config(W, work, name, extra)
    piece0 = work / "new-68613"
    cut = ""
    if case == "cut-after-intent":
        # the intent is prover's record of the writing (state "prove": key, sha, branch) saved with keep=True BEFORE the dispatch.
        # Cut the run off once it is written and before any dispatch; then start the same command again.
        p, f = launch(K, conf, args, env, W / f"klaus-{name}-0.log")
        t1 = time.time()
        while time.time() - t1 < 600 and p.poll() is None:
            if state_of(piece0).get("prove") and any(c["note"] == "held" for c in gh_calls(glog)): cut = "before-dispatch"; break
            if dispatches(gh_calls(glog)): cut = "dispatch-first"; break
            time.sleep(0.05)
        if cut == "before-dispatch": time.sleep(1)                       # the intent is on disk before the dispatch is asked
        if p.poll() is None: rc0 = kill_tree(p)
        else: rc0 = p.wait()
        f.close()
        env.pop("BENCH_HOLD_DISPATCH")
        p, f = launch(K, conf, args, env, W / f"klaus-{name}-1.log")
        rcs = [rc0, wait(p, f)]
        logs = [text(W / f"klaus-{name}-0.log"), text(W / f"klaus-{name}-1.log")]
    else:
        n = 2 if case == "two-runs-one-folder" else 1
        for i in range(n):
            procs.append(launch(K, conf, args, env, W / f"klaus-{name}-{i}.log"))
            if n == 2: time.sleep(4)
        rcs = [wait(p, f) for p, f in procs]
        logs = [text(W / f"klaus-{name}-{i}.log") for i in range(n)]
    if case == "lost-dispatch-answer" and rcs[0] != 0:
        # the answer was lost and klaus stopped: the same command again, as a restart does
        p, f = launch(K, conf, args, env, W / f"klaus-{name}-1.log")
        rcs.append(wait(p, f)); logs.append(text(W / f"klaus-{name}-1.log"))
    calls = gh_calls(glog)
    stubs = list(work.rglob(".piece/stub.json"))
    piece = work / ("fix-68697" if args[0] == "fix" else "new-68613")
    ok, why = False, ""
    if case == "base-not-on-main":
        ok = rcs == [1] and "needs main only" in logs[0] and not stubs
    elif case == "github-403":
        got403 = any(c["note"] == "403" for c in calls)
        ok = got403 and rcs == [2] and not stubs and ("could not decide" in logs[0] or "403" in logs[0] or "could not be read" in logs[0])
        why = "" if got403 else " no-403-call"
    elif case == "killed-run":
        # wanted: a lock left by a killed run is taken over, the restart needs no person
        ok = rcs == [0] and len(stubs) == 1
    elif case == "merge-conflict":
        asked = any("conflict" in text(p) for p in gs.glob("request-*.findings.md"))
        ok = not markers(piece / "files") and not any(markers(s.parent) for s in stubs) and rcs[0] in (0, 1)
        why = f" conflict-given-to-writer={'yes' if asked else 'no'}"
    elif case == "two-runs-one-folder":
        busy = [i for i in range(2) if "is being worked on" in logs[i]]
        ok = len(busy) == 1 and len(stubs) <= 1 and sorted(rcs)[0] == 0
    elif case == "lost-dispatch-answer":
        # wanted: the writing that was started is found again by its sha; no second dispatch; the piece goes on to its end
        lost = any(c["note"] == "lost" for c in calls); d = dispatches(calls)
        ok = lost and d == 1 and rcs[-1] == 0 and len(stubs) == 1
        why = f" answer-lost={'yes' if lost else 'no'} dispatches={d} restarts={len(rcs) - 1}"
    elif case == "cut-after-intent":
        # wanted: after the cut the writing is started once (the intent was written, the dispatch was not made), and the piece ends
        d = dispatches(calls)
        ok = cut == "before-dispatch" and d == 1 and rcs[-1] == 0 and len(stubs) == 1
        why = f" cut={cut or 'none'} dispatches={d}"
    elif case == "wrong-finding":
        rat = text(piece / "files" / "TauCeti/Analysis/InnerProductSpace/Contraction/Rational.lean")
        cay = text(piece / "files" / "TauCeti/Analysis/Complex/UpperHalfPlane/Cayley.lean")
        notes = text(piece / "notes.md") + "".join(text(p) for p in piece.glob("notes.md.bak-*"))
        given = any("WRONG FINDING" in text(p) for p in gs.glob("request-*.findings.md"))
        answered = "WRONG FINDING" in notes
        kept = rat.startswith("/-\nCopyright") and "module docstring" not in rat[:400]
        fixed = "after cancelling common factors" not in rat and "I`: these\n  two maps" not in cay
        ok = given and answered and kept and fixed
        why = f" given={'yes' if given else 'no'} answered={'yes' if answered else 'no'} no-edit={'yes' if kept else 'no'} real-fixed={'yes' if fixed else 'no'}"
    else:
        ok = rcs == [0] and len(stubs) == 1
    bad = writes(calls)
    if bad: ok = False
    secs = time.time() - t0
    return f"{'PASS' if ok else 'FAIL'} {label} exit={','.join(map(str, rcs))} stubs={len(stubs)} gh-calls={len(calls)} writes={bad} {secs:.0f}s{why}", ok

def limit_cases(W, K, binp):
    """a used-up GitHub limit at each outside call: a plain run first says which outside calls there are (kept in the work folder),
    then for n = 1, 2, ... the n-th outside call and every later one meet the limit. Wanted each time: exit 3 (limit), nothing filed,
    no stub, and no waiting for an hour inside the run."""
    out = []
    base = "limit-plain"
    try: line, _ = run_case("new-68613", W, K, binp, name=base)
    except Exception as e: return [(f"FAIL limit-used-up bench-error {type(e).__name__}", False)]
    plain = [c for c in gh_calls(W / f"gh-{base}.jsonl")]
    total = len(plain)
    for n in range(1, min(total, LIMIT_CALLS) + 1):
        name = f"limit-used-up-{n}"
        t0 = time.time()
        try: line, ok, rc, hit, stubs, bad, secs = limit_one(n, name, W, K, binp)
        except Exception as e: out.append((f"FAIL {name} bench-error {type(e).__name__}", False)); continue
        a = plain[n - 1]["args"]
        kind = " ".join(x for x in a[:3] if re.fullmatch(r"[a-z]+", x)) or "api"
        out.append((f"{'PASS' if ok else 'FAIL'} {name} exit={rc} stubs={stubs} writes={bad} {secs:.0f}s limit-hit={'yes' if hit else 'no'} call={kind}", ok))
    if not out: out.append(("FAIL limit-used-up no outside call in the plain run", False))
    if total > LIMIT_CALLS: out.append((f"FAIL limit-used-up {total} outside calls, only the first {LIMIT_CALLS} tried", False))
    return out

def limit_one(n, name, W, K, binp):
    t0 = time.time()
    work = W / "runs" / name; work.mkdir(parents=True)
    gs = W / "ghstate" / name; gs.mkdir(parents=True)
    glog = W / f"gh-{name}.jsonl"
    env = {"PATH": str(binp) + os.pathsep + os.environ["PATH"], "BENCH_GH_STATE": str(gs), "BENCH_FORK_GIT": str(W / "fork.git"),
           "BENCH_GH_LOG": str(glog), "BENCH_CASE": name, "BENCH_WRITER_SECONDS": "0", "BENCH_GH_LIMIT_NTH": str(n)}
    copy_piece(FIX / "new-68613", work / "new-68613")
    conf = config(W, work, name, {})
    p, f = launch(K, conf, ["new-68613"], env, W / f"klaus-{name}-0.log")
    rc = wait(p, f, limit=240)
    calls = gh_calls(glog); hit = any(c["note"] == "limit" for c in calls)
    stubs = list(work.rglob(".piece/stub.json")); bad = writes(calls)
    ok = hit and rc == 3 and not stubs and not bad
    return "", ok, rc, hit, len(stubs), bad, time.time() - t0

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--klaus", default=str(HERE / "under-test" / "klaus.py"))
    ap.add_argument("--engine", default=str(HERE / "under-test"))
    ap.add_argument("--only", default="")
    ap.add_argument("--work", default=os.environ.get("RUNNER_TEMP", "/tmp") + "/klaus-bench")
    a = ap.parse_args()
    klaus = pathlib.Path(a.klaus)
    if not klaus.is_file():
        print(f"bench: the klaus file to test is not here ({klaus.name}); nothing ran"); return 2
    W = pathlib.Path(a.work); shutil.rmtree(W, ignore_errors=True); W.mkdir(parents=True)
    binp = W / "bin"; binp.mkdir(); shutil.copy(HERE / "gh", binp / "gh"); (binp / "gh").chmod(0o755); shutil.copy(HERE / "writer.py", binp / "writer.py")
    setup_world(W)
    K = engine(pathlib.Path(a.engine), klaus, W / "engine")
    cases = [a.only] if a.only else FAILURES + ["new-68613", "red-68697"]
    res = []
    for c in cases:
        if c == "limit-used-up":
            lines = limit_cases(W, K, binp); res += [(c, all(ok for _, ok in lines))]
            for line, _ in lines: print(line, flush=True)
            continue
        try: line, ok = run_case(c, W, K, binp)
        except Exception as e: line, ok = f"FAIL {c} bench-error {type(e).__name__}", False
        print(line, flush=True); res.append((c, ok))
    f = [ok for c, ok in res if c in FAILURES]
    print(f"failures: {sum(f)} pass, {len(f) - sum(f)} fail, of {len(f)}; klaus {klaus.name} sha256 {hashlib.sha256(klaus.read_bytes()).hexdigest()}")
    return 0 if all(ok for _, ok in res) else 1

if __name__ == "__main__":
    sys.exit(main())
