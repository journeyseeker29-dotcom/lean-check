"""Offline test of worker/keepfix.py with stand-in folders (no network, no worker, no AI).
usage: python -I -X utf8 keep-fix-offline.py <keepfix.py> <empty work folder>"""
import base64, gzip, io, os, subprocess, sys, tarfile, time
sys.dont_write_bytecode = True
PROG, ROOT = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
HOME = os.path.join(ROOT, "home"); DATA = os.path.join(HOME, ".local", "share", "tauceti")
ENV = {**os.environ, "HOME": HOME, "USERPROFILE": HOME, "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
bad = []
def check(what, ok):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok: bad.append(what)
def git(co, *a):
    return subprocess.run(["git", "-C", co, *a], capture_output=True, env=ENV, timeout=120, check=True).stdout.decode().strip()
def write(co, name, text):
    path = os.path.join(co, *name.split("/")); os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf8", newline="\n") as f: f.write(text)
def run(*a):
    r = subprocess.run([sys.executable, "-I", PROG, *a], capture_output=True, env=ENV, timeout=300)
    return r.returncode, r.stdout.decode().strip()
def archive(folder):
    with open(os.path.join(folder, "new.b64")) as f: data = base64.b64decode(f.read())
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        return data, {m.name: tar.extractfile(m).read().decode() for m in tar}
def make(wid, kind):
    co = os.path.join(DATA, "state", wid, "sources", "x", "checkout") if kind == "project" else os.path.join(DATA, "checkouts", wid, "TauCeti")
    os.makedirs(co); git(co, "init", "-q", "-b", "main"); git(co, "config", "core.autocrlf", "false")
    write(co, "TauCeti/A.lean", "theorem a : True := trivial\n"); write(co, "TauCeti/B.lean", "theorem b : True := trivial\n"); write(co, "README.md", "readme\n")
    git(co, "add", "-A"); git(co, "commit", "-q", "-m", "main"); git(co, "checkout", "-q", "-b", "roadmap/thing-worker7")
    write(co, "TauCeti/A.lean", "theorem a : True := trivial\n-- the pull request\n"); git(co, "commit", "-q", "-am", "pr")
    return co, git(co, "rev-parse", "HEAD")
os.makedirs(HOME)
co, head = make("worker81", "project"); out = os.path.join(ROOT, "out81")
write(co, "TauCeti/A.lean", "theorem a : True := trivial\n-- the pull request\n-- repaired, not committed\n")
write(co, "TauCeti/New.lean", "theorem n : True := trivial\n"); git(co, "add", "TauCeti/New.lean"); git(co, "commit", "-q", "-m", "repair step")
write(co, "notes/plan.md", "the plan of the repair\n"); write(co, "scratch.txt", "not a Lean file\n"); write(co, ".hidden/X.lean", "hidden\n")
write(co, "big.md", "x" * 300000)
rc, _ = run("pack", "worker81", out, "777", "9999901", "project", head)
check("pack: a repair lane's checkout makes an archive", rc == 0 and os.path.exists(os.path.join(out, "new.b64")))
data, files = archive(out)
check("pack: the changed, the committed and the note file, and only those", sorted(files) == ["BASE", "TauCeti/A.lean", "TauCeti/New.lean", "notes/plan.md"])
check("pack: the content is the checkout's, uncommitted lines included", files["TauCeti/A.lean"].endswith("-- repaired, not committed\n"))
base = files["BASE"].split("\n")
check("pack: BASE names the head it began from, pull request, server, run, lane and time",
      base[0] == head and "pr 9999901" in base and "forge project" in base and "run 777" in base and "lane worker81" in base and "branch roadmap/thing-worker7" in base
      and "files 3" in base and any(l.startswith("time ") and abs(int(l[5:]) - time.time()) < 100 for l in base))
os.replace(os.path.join(out, "new.sum"), os.path.join(out, "sum"))
check("pack: unchanged work is not stored again (exit 3)", run("pack", "worker81", out, "777", "9999901", "project", head)[0] == 3)
write(co, "TauCeti/New.lean", "theorem n : True := trivial\n-- one more line\n")
rc, _ = run("pack", "worker81", out, "777", "9999901", "project", head)
check("pack: changed work is stored again, with the new content", rc == 0 and archive(out)[1]["TauCeti/New.lean"].endswith("-- one more line\n"))
check("pack: a head the checkout does not stand on packs nothing (exit 3)", run("pack", "worker81", os.path.join(ROOT, "o2"), "777", "9999901", "project", "0" * 40)[0] == 3)
co2, head2 = make("worker1", "github"); write(co2, "TauCeti/B.lean", "theorem b : True := trivial\n-- other repair\n")
rc, _ = run("pack", "worker1", os.path.join(ROOT, "out1"), "777", "9999902", "github", head2)
check("pack: a single repair on GitHub (worker1), only its own file", rc == 0 and sorted(archive(os.path.join(ROOT, "out1"))[1]) == ["BASE", "TauCeti/B.lean"])
git(co2, "checkout", "-q", "main")
check("pack: a checkout that has left the pull request's branch packs nothing", run("pack", "worker1", os.path.join(ROOT, "o3"), "777", "9999902", "github", head2)[0] == 3)
check("pack: a worker without a checkout stores nothing (exit 3)", run("pack", "worker55", os.path.join(ROOT, "o4"), "777", "1", "github", head)[0] == 3)
check("pack: malformed arguments are refused (exit 2)", run("pack", "worker81", os.path.join(ROOT, "o5"), "777", "12x", "project", head)[0] == 2 and run("pack", "../x", ROOT, "1", "1", "project", head)[0] == 2)
for i in range(301): write(co, f"Many/F{i}.lean", "x\n")
check("pack: more than 300 files are not stored (exit 4)", run("pack", "worker81", os.path.join(ROOT, "o6"), "777", "9999901", "project", head)[0] == 4)
# take
arc = os.path.join(ROOT, "a.tar.gz"); open(arc, "wb").write(data)
dest = os.path.join(ROOT, "t1"); rc, said = run("take", arc, dest, "9999901", "project", head, "888")
check("take: the archive of the same pull request and head is unpacked for another run", rc == 0 and said.split()[:2] == ["3", "1"] and said.split()[2] in ("0", "1"))
check("take: the files lie there with the worker's last content", open(os.path.join(dest, "TauCeti", "A.lean"), encoding="utf8").read().endswith("-- repaired, not committed\n")
      and os.path.exists(os.path.join(dest, "notes", "plan.md")) and os.path.exists(os.path.join(dest, "BASE")))
for what, a in (("another head commit (the pull request was pushed to)", ("9999901", "project", "1" * 40, "888")), ("another pull request", ("9999902", "project", head, "888")),
                ("the other server", ("9999901", "github", head, "888")), ("the same run", ("9999901", "project", head, "777")), ("a malformed head", ("9999901", "project", "HEAD", "888"))):
    dest = os.path.join(ROOT, "t-" + what[:9].replace(" ", "")); rc, said = run("take", arc, dest, *a)
    check(f"take: {what}: not used, nothing unpacked, nothing said", rc == 1 and not os.path.exists(dest) and said == "")
def craft(name, entries):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for n, d in entries:
            info = tarfile.TarInfo(n); info.size = len(d); tar.addfile(info, io.BytesIO(d))
    path = os.path.join(ROOT, name); open(path, "wb").write(gzip.compress(buf.getvalue())); return path
label = lambda t: f"{head}\nhead {head}\nbranch b\nrun 777\nfiles 1\npr 9999901\nforge project\nlane worker81\ntime {int(t)}\n".encode()
for what, entries in (("older than 24 hours", [("BASE", label(time.time() - 86500)), ("A.lean", b"x")]), ("without a time", [("BASE", label(0).replace(b"time 0\n", b"")), ("A.lean", b"x")]),
                      ("an entry that leaves the folder", [("BASE", label(time.time())), ("../A.lean", b"x")]), ("a file that is neither Lean nor a note", [("BASE", label(time.time())), ("run.sh", b"x")]),
                      ("no files", [("BASE", label(time.time()))])):
    dest = os.path.join(ROOT, "c-" + what[:8].replace(" ", "")); rc, said = run("take", craft(what[:8].replace(" ", "") + ".tgz", entries), dest, "9999901", "project", head, "888")
    check(f"take: an archive {what}: not used, nothing unpacked", rc == 1 and not os.path.exists(dest) and said == "")
dest = os.path.join(ROOT, "c-ok"); rc, said = run("take", craft("ok.tgz", [("BASE", label(time.time() - 80000)), ("A.lean", b"x")]), dest, "9999901", "project", head, "888")
check("take: 22 hours old is still used, and the age is said in minutes", rc == 0 and said == "1 1 1333")
open(os.path.join(ROOT, "junk.tgz"), "wb").write(b"not an archive")
check("take: a file that is no archive: not used", run("take", os.path.join(ROOT, "junk.tgz"), os.path.join(ROOT, "c-j"), "9999901", "project", head, "888")[0] == 1)
print("keep-fix-offline:", "FAILED" if bad else "all checks passed"); sys.exit(1 if bad else 0)
