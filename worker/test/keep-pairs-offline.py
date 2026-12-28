"""keep-pairs-offline.py <tc-worker.yml> [<empty work folder>]: offline test of kept work (input keep) for several workers of one
machine. Stand-in folders and made-up files only: two stand-in workers with a checkout and an agent log each, packed by the
workflow's own keep.py and unpacked by its own unpack.py (both taken out of the workflow file by keep-steps.py). No network,
no login, no AI, no Lean. Prints one line per check and ends with 1 when one fails."""
import base64, gzip, importlib.util, io, os, shutil, subprocess, sys, tarfile, tempfile

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("keep_steps", os.path.join(HERE, "keep-steps.py"))
steps = importlib.util.module_from_spec(spec)
spec.loader.exec_module(steps)

FLOW = sys.argv[1]
ROOT = os.path.realpath(sys.argv[2] if len(sys.argv) > 2 else tempfile.mkdtemp(prefix="keep-pairs-"))
HOME = os.path.join(ROOT, "home")
DATA = os.path.join(HOME, ".local", "share", "tauceti")
ENV = {k: v for k, v in os.environ.items() if k.upper() in ("PATH", "SYSTEMROOT", "TEMP", "TMP", "PATHEXT")}
ENV.update(HOME=HOME, USERPROFILE=HOME, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
FAKE = "sk-ant-" + "stand-in-not-a-key-0123456789"      # looks like a key, is none
bad = []


def check(what, ok):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        bad.append(what)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def git(co, *args):
    r = subprocess.run(["git", "-C", co, "-c", "user.name=stand-in", "-c", "user.email=stand-in@example.invalid", "-c", "core.autocrlf=false",
                        "-c", "commit.gpgsign=false", *args], capture_output=True, env=ENV, timeout=120)
    assert r.returncode == 0, (args, r.stderr.decode("utf-8", "replace")[:300])
    return r.stdout.decode().strip()


def checkout(wid):
    """a stand-in checkout of one worker: one base commit that is also origin/main"""
    co = os.path.join(DATA, "checkouts", wid, "TauCeti")
    os.makedirs(co)
    git(co, "init", "-q")
    write(os.path.join(co, "TauCeti", "Basic.lean"), "-- stand-in base file\n")
    write(os.path.join(co, "README.md"), "stand-in\n")
    git(co, "add", "-A")
    git(co, "commit", "-q", "-m", "base")
    git(co, "update-ref", "refs/remotes/origin/main", "HEAD")
    return co, git(co, "rev-parse", "HEAD")


def agent_log(wid, name, text):
    write(os.path.join(DATA, "logs", wid, name), text)


def keep(*args):
    return subprocess.run([sys.executable, "-I", os.path.join(ROOT, "keep.py"), *args], capture_output=True, env=ENV, timeout=200).returncode


def unpack(archive, dest):
    return subprocess.run([sys.executable, "-I", os.path.join(ROOT, "unpack.py"), archive, dest], capture_output=True, env=ENV, timeout=200).returncode


def archive(out):
    """(members {name: bytes}, raw tar bytes) of the new archive in a work folder; then mark it as stored, as the workflow does"""
    with open(os.path.join(out, "new.b64"), encoding="ascii") as f:
        raw = gzip.decompress(base64.b64decode(f.read()))
    with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
        got = {m.name: tar.extractfile(m).read() for m in tar}
    os.replace(os.path.join(out, "new.sum"), os.path.join(out, "sum"))
    with open(os.path.join(out, "stored.tar.gz"), "wb") as f:
        f.write(gzip.compress(raw))
    return got, raw


def base_lines(got):
    return got["BASE"].decode().split("\n")


os.makedirs(HOME)
with open(FLOW, encoding="utf-8") as f:
    flow = f.read()
write(os.path.join(ROOT, "keep.py"), steps.embedded(steps.step(flow, "Worker round"), "keep.py"))
write(os.path.join(ROOT, "unpack.py"), steps.embedded(steps.step(flow, "Earlier work"), "unpack.py"))

# ---- two workers of one machine write different files
a, base_a = checkout("worker31")
git(a, "checkout", "-q", "-b", "roadmap/alpha-stub-worker31")
write(os.path.join(a, "TauCeti", "Stub", "Alpha.lean"), "theorem alpha_stub : True := trivial\n")
git(a, "add", "-A")
git(a, "commit", "-q", "-m", "alpha")                                             # committed on the branch
write(os.path.join(a, "TauCeti", "Basic.lean"), "-- stand-in base file\n-- changed by worker31\n")      # changed, not committed
write(os.path.join(a, "notes-alpha.md"), "plan of worker31\n")                    # new, untracked
write(os.path.join(a, "big.md"), "x" * 300000)                                    # a note over 200 kB: not kept
write(os.path.join(a, ".lake", "Hidden.lean"), "-- build folder\n")               # hidden folder: not kept
write(os.path.join(a, ".secret", "key.md"), FAKE + "\n")                          # hidden folder: not kept
write(os.path.join(a, "token.txt"), FAKE + "\n")                                  # neither Lean nor note: not kept
agent_log("worker31", "agent-1.log", '{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Bash","input":{"command":'
          '"\\"/x/bin/claim.sh\\" acquire \\"author/StubArea/first-try\\""}}]}}\n' + "x" * 2000000 + "\n"
          '{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Bash","input":{"command":'
          '"\\"/x/bin/claim.sh\\" acquire \\"author/StubArea/alpha-stub\\""}}]}}\n'
          '{"type":"assistant","message":{"content":[{"type":"text","text":"TOKEN=' + FAKE + '"}]}}\n')
b, base_b = checkout("worker32")
git(b, "checkout", "-q", "-b", "roadmap/beta-stub-worker32")
write(os.path.join(b, "TauCeti", "Stub", "Beta.lean"), "theorem beta_stub : True := trivial\n")
agent_log("worker32", "agent-1.log", '[tool Bash]\n"/x/bin/claim.sh" acquire "author/StubArea/beta-stub"\n')

oa, ob = os.path.join(ROOT, "keep", "777-any31"), os.path.join(ROOT, "keep", "777-any32")
check("worker31: keep.py makes an archive", keep("worker31", oa, "777", "any31", "1") == 0)
check("worker32: keep.py makes an archive", keep("worker32", ob, "777", "any32", "1") == 0)
ga, raw_a = archive(oa)
gb, raw_b = archive(ob)
check("worker31: its changed, new and note files, and only those",
      sorted(ga) == ["BASE", "TauCeti/Basic.lean", "TauCeti/Stub/Alpha.lean", "notes-alpha.md"])
check("worker32: its own file, nothing of worker31", sorted(gb) == ["BASE", "TauCeti/Stub/Beta.lean"])
check("worker31: content is the checkout's", ga["TauCeti/Stub/Alpha.lean"] == b"theorem alpha_stub : True := trivial\n"
      and ga["TauCeti/Basic.lean"].endswith(b"-- changed by worker31\n"))
la, lb = base_lines(ga), base_lines(gb)
check("worker31: BASE names base commit, branch, worker, round and the LAST claim",
      la[0] == base_a and "branch roadmap/alpha-stub-worker31" in la and "run 777" in la and "worker any31" in la and "round 1" in la
      and "target author/StubArea/alpha-stub" in la)
check("worker32: BASE names its own target (claim in plain text)", lb[0] == base_b and "worker any32" in lb and "target author/StubArea/beta-stub" in lb)
check("nothing that looks like a key in either archive", FAKE.encode() not in raw_a and FAKE.encode() not in raw_b)
check("unchanged work is not stored again (exit 3)", keep("worker31", oa, "777", "any31", "1") == 3)
write(os.path.join(a, "TauCeti", "Stub", "Alpha.lean"), "theorem alpha_stub : True := trivial\n-- more\n")
check("changed work is stored again", keep("worker31", oa, "777", "any31", "1") == 0)
ga, _ = archive(oa)
check("the new copy holds the new content", ga["TauCeti/Stub/Alpha.lean"].endswith(b"-- more\n"))

# ---- a second round of worker32 (again_min): its own archive, the first stays
with open(os.path.join(ob, "stored.tar.gz"), "rb") as f:
    first = f.read()
git(b, "add", "-A")
git(b, "commit", "-q", "-m", "beta")
git(b, "checkout", "-q", "-B", "roadmap/gamma-stub-worker32", "refs/remotes/origin/main")
write(os.path.join(b, "TauCeti", "Stub", "Gamma.lean"), "theorem gamma_stub : True := trivial\n")
agent_log("worker32", "agent-2.log", '[tool Bash]\n{"command": "\\"/x/bin/claim.sh\\" acquire \\"author/StubArea/gamma-stub\\""}\n')
os.utime(os.path.join(DATA, "logs", "worker32", "agent-1.log"), (1, 1))
ob2 = os.path.join(ROOT, "keep", "777-any32-r2")
check("worker32, round 2: keep.py makes an archive", keep("worker32", ob2, "777", "any32", "2") == 0)
gb2, _ = archive(ob2)
with open(os.path.join(ob, "stored.tar.gz"), "rb") as f:
    still = f.read()
check("round 2 has its own archive with its own file and target", sorted(gb2) == ["BASE", "TauCeti/Stub/Gamma.lean"]
      and "round 2" in base_lines(gb2) and "target author/StubArea/gamma-stub" in base_lines(gb2))
check("the archive of round 1 is untouched", still == first)

# ---- resume: the workflow's own unpacker reads the new archives, and one made the old way
da = os.path.join(ROOT, "earlier-a")
check("unpack: the archive of worker31", unpack(os.path.join(oa, "stored.tar.gz"), da) == 0)
with open(os.path.join(da, "TauCeti", "Stub", "Alpha.lean"), "rb") as f:
    check("unpack: the file is the worker's last content", f.read().endswith(b"-- more\n"))
with open(os.path.join(da, "BASE"), encoding="ascii") as f:
    check("unpack: BASE with the target lies in the folder", "target author/StubArea/alpha-stub" in f.read())
oo = os.path.join(ROOT, "keep-old")
check("keep.py called the old way (three arguments) still packs", keep("worker31", oo, "777") == 0)
go, _ = archive(oo)
check("the old way: BASE as before, without worker and target", not any(l.startswith(("worker ", "round ", "target ")) for l in base_lines(go))
      and base_lines(go)[0] == base_a)
check("unpack: an archive made the old way", unpack(os.path.join(oo, "stored.tar.gz"), os.path.join(ROOT, "earlier-old")) == 0)

# ---- an archive that is not safe is refused whole
evil = io.BytesIO()
with tarfile.open(fileobj=evil, mode="w") as tar:
    for name, data in (("BASE", (base_a + "\n").encode()), ("../out.lean", b"x\n")):
        info = tarfile.TarInfo(name)
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
with open(os.path.join(ROOT, "evil.tar.gz"), "wb") as f:
    f.write(gzip.compress(evil.getvalue()))
check("unpack: an entry that leaves the folder refuses the archive", unpack(os.path.join(ROOT, "evil.tar.gz"), os.path.join(ROOT, "earlier-evil")) == 1
      and not os.path.exists(os.path.join(ROOT, "earlier-evil")) and not os.path.exists(os.path.join(ROOT, "out.lean")))

# ---- a worker without a checkout stores nothing
check("a worker without work stores nothing (exit 3)", keep("worker33", os.path.join(ROOT, "keep", "777-any33"), "777", "any33", "1") == 3)

if len(sys.argv) <= 2:
    shutil.rmtree(ROOT, ignore_errors=True)
print(f"keep-pairs-offline: {'FAILED: ' + '; '.join(bad) if bad else 'all checks passed'}")
sys.exit(1 if bad else 0)
