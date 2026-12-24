"""test_open_prs: the lock and the incomplete list of piece/open_prs.py. Made-up data only, no network."""
import json, os, pathlib, shutil, subprocess, sys, tempfile, time

SRC = pathlib.Path(os.environ.get("OPEN_PRS_DIR") or pathlib.Path(__file__).resolve().parent.parent / "piece")
tmp = pathlib.Path(tempfile.mkdtemp())
shutil.copy(SRC / "open_prs.py", tmp); (tmp / "near.py").write_text("def signatures(t): return []\n")
sys.path.insert(0, str(tmp)); os.environ["TMPDIR"] = str(tmp); tempfile.tempdir = str(tmp)
import open_prs as O
LOCK = O.KEEP.with_suffix(".lock"); REAL_ROWS = O._rows
fails = []
def check(name, ok, info=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  ({info})" if info else ""), flush=True)
    if not ok: fails.append(name)

def clean():
    for p in tmp.glob("piece-open-prs*"):
        if p.is_dir(): shutil.rmtree(p)
        else: p.unlink()

def hold(seconds):
    """a child that takes the lock and keeps it"""
    code = f"import sys, time; sys.path.insert(0, {str(tmp)!r}); import open_prs as O; O._rows = lambda c, m: (time.sleep({seconds}), ([], []))[1]; O.rows('x', 'y')"
    p = subprocess.Popen([sys.executable, "-c", code])
    for _ in range(100):
        if (LOCK / "owner").exists(): return p
        time.sleep(0.1)
    raise SystemExit("holder did not take the lock")

# 1. a holder that is killed: its lock is stale at once
clean(); h = hold(600); owner = (LOCK / "owner").read_text(); h.kill(); h.wait()
t = time.time(); check("killed holder is seen as gone", O._stale(LOCK), owner.strip())
O._rows = lambda c, m: (["r"], [])
r = O.rows("x", "y"); dt = time.time() - t
check("next reader takes the lock of a killed holder quickly", r == (["r"], []) and dt < 10 and not LOCK.exists(), f"{dt:.1f} s")

# 2. a live holder keeps its lock
clean(); h = hold(4)
t = time.time(); check("live holder is not stale", not O._stale(LOCK))
O.rows("x", "y"); dt = time.time() - t; h.wait()
check("waiter waits for a live holder", dt >= 2.5, f"{dt:.1f} s")

# 3. the number of a killed holder now belongs to another process (start time differs)
clean(); LOCK.mkdir(); (LOCK / "owner").write_text(f"{os.getpid()} 1 {O._boot()} 0\n")
check("reused process number is stale", O._stale(LOCK))
t = time.time(); O.rows("x", "y"); check("and is taken over", time.time() - t < 5 and not LOCK.exists())

# 4. old form: an empty lock directory (no owner). Young = wait, older than 60 s = stale
clean(); LOCK.mkdir()
check("young lock without owner is not stale", not O._stale(LOCK))
os.utime(LOCK, (time.time() - 120, time.time() - 120))
check("old lock without owner is stale", O._stale(LOCK))
O.rows("x", "y"); check("old empty lock taken over", not LOCK.exists())

# 5. lock from before a restart of the machine
clean(); LOCK.mkdir(); (LOCK / "owner").write_text(f"{os.getpid()} {O._started(os.getpid())} 0000-other-boot 0\n")
check("lock of an earlier boot is stale", O._stale(LOCK))

# 6. a holder removes only its own lock
clean()
def swap(c, m):
    (LOCK / "owner").write_text("someone else\n"); return [], []
O._rows = swap; O.rows("x", "y")
check("lock taken over meanwhile is left to its new holder", LOCK.exists())

# 7. the open list: one missing pull request is incomplete
def fake(lines):
    O._github_list.cache_clear(); O.gh = lambda *a, **k: "\n".join(lines)
H = "a" * 40
fake(["n 3", f"1 {H} u", f"2 {H} v", f"3 {H} w"])
check("complete list is read", len(O.github_list()) == 3)
for miss in (1, 5, 20):
    fake([f"n {3 + miss}", f"1 {H} u", f"2 {H} v", f"3 {H} w"])
    try: O.github_list(); ok = False
    except O.Incomplete: ok = True
    except Exception as e: ok = False
    check(f"{miss} missing of {3 + miss} = incomplete", ok)
fake(["n 3", f"1 {H} u", f"2 {H}", f"3 {H} w"])
try: O.github_list(); ok = False
except O.Incomplete: ok = True
check("a line that cannot be read = incomplete", ok)

# 8. a pull request whose statements could not be read: read once more, then Incomplete
clean(); O._rows = REAL_ROWS; calls = []
O.github_list = lambda: [("1", "h1", "u"), ("2", "h2", "v")]
O.forge_list = lambda: []
def fg(c, main, todo): calls.append(len(todo)); return {h: [] for _, h, _ in todo if h != "h2"}
O.from_git = fg
try: O.rows("x", "y"); ok = False
except O.Incomplete as e: ok = True; msg = str(e)
check("unreadable pull request = Incomplete, not a list", ok, msg if ok else "")
check("it was tried a second time", len(calls) == 2, str(calls))
O.from_git = lambda c, main, todo: {h: [] for _, h, _ in todo}
check("readable again = a result", O.rows("x", "y") == ([], []))

# 9. command line: exit 2
clean(); shutil.copy(SRC / "open_prs.py", tmp)
src = (tmp / "open_prs.py").read_text().replace("def github_list():", "def github_list():\n    raise Incomplete('open list incomplete: 3 of 4')\ndef _unused():")
(tmp / "open_prs.py").write_text(src)
p = subprocess.run([sys.executable, str(tmp / "open_prs.py"), "x", "y"], capture_output=True, text=True)
check("command line exits 2 on an incomplete list", p.returncode == 2 and "could not decide" in p.stdout, p.stdout.strip() + p.stderr.strip()[-200:])

print(f"{len(fails)} failed" + (": " + ", ".join(fails) if fails else ""))
sys.exit(1 if fails else 0)
