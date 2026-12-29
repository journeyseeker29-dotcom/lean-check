"""Test only, never merge (a fresh GitHub runner, no secret, no AI, stand-in data only): the "disk" parts of
.github/workflows/tc-worker.yml, each cut out of that file word for word and run on a real machine.

  1  the larger delete at the start, beside the real install steps: they all still work
  2  the size limit of the packed data folder: three cases (no packed folder, too little room, a limit)
  3  two lanes fill the packed folder with stand-in build files until "No space left on device":
     the disk of the machine keeps its reserve, a status file and a copy of kept repairs are still written
  4  the lane that has ended gives its build files back while the other works on; what must stay stays
  5  what is refused (a link in the path, a mount below, a wrong name, the last lane), and the small lines

Prints numbers and the names of stand-in files only. Ends with "ALL OK" or with the list of what failed."""
import hashlib, os, re, subprocess, sys, time

HOME = os.path.expanduser("~"); D = HOME + "/.local/share/tauceti"; RT = os.environ["RUNNER_TEMP"]
W = open(".github/workflows/tc-worker.yml", encoding="utf-8").read().split("\n")
REPO = os.getcwd(); BAD = []; T0 = time.time()


def step(name):
    "the shell text of the step with that name, as GitHub would run it"
    i = next(k for k, l in enumerate(W) if l.strip() == "- name: " + name)
    j = next(k for k in range(i, len(W)) if W[k].strip() == "run: |")
    ind = len(W[j]) - len(W[j].lstrip()) + 2; out = []
    for l in W[j + 1:]:
        if l.strip() and len(l) - len(l.lstrip()) < ind: break
        out.append(l[ind:])
    return "\n".join(out) + "\n"


def func(text, name):
    "one shell function of a step, word for word"
    L = text.split("\n"); i = next(k for k, l in enumerate(L) if l.startswith(name + "() {"))
    return "\n".join(L[i:next(k for k in range(i + 1, len(L)) if L[k] == "}") + 1]) + "\n"


def part(text, first, last):
    "the lines of a step from the one that begins with `first` to the next one that begins with `last`"
    L = text.split("\n"); i = next(k for k, l in enumerate(L) if l.strip().startswith(first))
    return "\n".join(L[i:next(k for k in range(i, len(L)) if L[k].strip().startswith(last)) + 1]) + "\n"


def sh(cmd, limit=900, show=True, env=None):
    t = time.time()
    try:
        r = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, timeout=limit, env={**os.environ, **(env or {})})
        out, rc = (r.stdout + r.stderr).rstrip(), r.returncode
    except subprocess.TimeoutExpired:
        out, rc = "TIME LIMIT", 124
    if show:
        tail = out.split("\n"); tail = tail if len(tail) <= 30 else ["  ... (%d lines) ..." % (len(tail) - 30)] + tail[-30:]
        print("\n".join("  | " + l[:300] for l in tail if l) + f"\n  [exit {rc}, {time.time() - t:.1f} s]", flush=True)
    return rc, out


def num(cmd): return int(subprocess.run(["bash", "-c", cmd], capture_output=True, text=True).stdout.split()[0])
def free(): return num("df --output=avail -m / | tail -1")
def used(): return num(f"df --output=used -m {D} | tail -1")
def room(): return num(f"df --output=avail -m {D} | tail -1")
def size(): return num(f"df --output=size -m {D} | tail -1")
def image(): return num("sudo du -m /tc.btrfs")


def check(what, ok, detail=""):
    print(("ok    " if ok else "FAIL  ") + what + (f"  [{detail}]" if detail else ""), flush=True)
    if not ok: BAD.append(what)


def head(t): print(f"\n== {t}  (minute {(time.time() - T0) / 60:.1f}, disk free {free()} MB)", flush=True)


def listing(path, content=False, skip=None):
    "a fingerprint of a folder: every name with size and time, and the content of the files too if asked"
    h = hashlib.sha256(); n = 0
    for root, dirs, files in os.walk(path):
        dirs.sort()
        if skip: dirs[:] = [d for d in dirs if d != skip]
        for f in sorted(files):
            p = os.path.join(root, f); st = os.lstat(p); n += 1
            h.update(f"{p} {st.st_size} {st.st_mtime_ns} {st.st_mode}\n".encode())
            if content and os.path.isfile(p) and not os.path.islink(p):
                with open(p, "rb") as g: h.update(g.read())
    return n, h.hexdigest()[:16]


ROUND = step("Worker round")

# ---------------------------------------------------------------------------------------------------------------- 1
head("1  the delete at the start, in the background, beside the real install steps")
f0 = free(); t = time.time()
rc, _ = sh(step("Free disk (background)")); check("the step that starts the delete ends at once", rc == 0 and time.time() - t < 5)
subprocess.Popen(["bash", "-c", f"while :; do n=$(pgrep -x rm | wc -l); echo \"$(date +%s) $(df --output=avail -m / | tail -1) $n\" >> {RT}/rm.log; [ $n != 0 ] || break; sleep 5; done; date +%s > {RT}/rm.end"])
rc, _ = sh(step("System packages, bubblewrap 0.11.1, user namespaces")); check("system packages and bubblewrap install beside the delete", rc == 0)
# the wait of the worker round, word for word
rc, out = sh(part(ROUND, "timeout 300 bash -c 'while pgrep -x rm", "timeout 300 bash -c 'while pgrep -x rm"))
time.sleep(6); f1 = free(); print(f"  disk free {f0} -> {f1} MB: {f1 - f0} MB gained; no rm ran any more {int(open(RT + '/rm.end').read()) - int(t)} s after the start of the delete", flush=True)
print("  seconds: MB gained (rm commands at work): " + ", ".join(f"{int(a) - int(t)}: {int(b) - f0} ({n})" for a, b, n in (l.split() for l in open(RT + "/rm.log").read().strip().split("\n")[::3])), flush=True)
check("the delete ends within the wait of the worker round", rc == 0 and "still runs" not in out)
check("it frees more than 35 GB (it was 19 GB before)", f1 - f0 > 35000, f"{f1 - f0} MB")
check("the runner's own folders are still there", all(os.path.isdir(p) for p in ["/opt/runner-cache", "/opt/actionarchivecache", "/opt/hostedtoolcache/node", "/opt/hostedtoolcache/Python"]))
rc, _ = sh(step("Compressed data folder")); check("the packed data folder is made as on a worker machine", rc == 0 and os.path.ismount(D))
rc, _ = sh(step("Install elan")); check("elan installs", rc == 0)
rc, _ = sh("curl -LsSf --retry 5 https://astral.sh/uv/0.14.0/install.sh | sh >/dev/null 2>&1 || pipx install uv==0.14.0 >/dev/null 2>&1; export PATH=$HOME/.local/bin:$PATH; uv --version")
check("uv installs", rc == 0)
P = f"{HOME}/.npm-global/bin:{HOME}/.local/bin:{HOME}/.elan/bin:" + os.environ["PATH"]
rc, out = sh(step("Claude Code CLI and the official Tau Ceti worker"), env={"PATH": P})
check("the Claude Code CLI and the official worker install", rc == 0)
rc, out = sh("claude --version; tauceti --help | wc -l; bwrap --version; elan --version; gh --version | head -1; jq --version; git --version; node --version; python3 --version; "
             "for p in mkfs.btrfs btrfs fstrim findmnt realpath setcap nsenter prlimit tmux curl tar zstd uv npm; do command -v $p >/dev/null || echo missing $p; done", env={"PATH": P})
check("every program that the worker machine uses still starts", rc == 0 and "missing" not in out and "Claude Code" in out)

# ---------------------------------------------------------------------------------------------------------------- 2
head("2  the size limit of the packed data folder")
LIMIT = part(ROUND, '( d="$HOME/.local/share/tauceti"; z=$(df', "fi ) || true")
print("  the lines under test:\n" + "\n".join("  > " + l.strip()[:150] for l in LIMIT.strip().split("\n")), flush=True)
os.makedirs(RT + "/nohome", exist_ok=True)
rc, out = sh(LIMIT, env={"HOME": RT + "/nohome"})
check("no packed folder: one line, no limit, exit 0", rc == 0 and "has no limit of its own" in out and out.count("\n") == 0)
# a stand-in for the swap file and for a smaller disk: the disk of the machine has 66 GB free
z = free(); sh(f"sudo fallocate -l {z - 66000}M /standin.bin && df -m / | tail -1")
s0 = size(); rc, out = sh(LIMIT)
check("too little room for two lanes (45 GB after the reserve of 21 GB): one line, no limit, the folder as it was", rc == 0 and "has no limit of its own" in out and size() == s0, f"size {size()} MB")
# as on the first real machine (run 52497177017): the folder of the shared Mathlib build exists and is still empty, no toolchain yet
sh(f"mkdir -p {HOME}/.cache/tauceti/mathlib-builds/v4/entries {HOME}/.elan/toolchains; sudo rm -f /standin.bin; z=$(df --output=avail -m / | tail -1); sudo fallocate -l $((z - 82000))M /standin.bin", show=False)
z = free(); i = image(); rc, out = sh(LIMIT); c1 = size()
m = re.search(r"may grow to (\d+) MB \(it holds (\d+) MB now\); (\d+) MB of the disk stay free", out)
check("empty folders of the Mathlib build and the toolchain count as not there: the reserve is 21000 MB (less 1 MB for each empty folder)", rc == 0 and bool(m) and 20990 <= int(m.group(3)) <= 21000 and out.count("\n") == 0, out[-60:])
check("the limit is what the disk has free plus what the folder holds, less that reserve", bool(m) and abs(int(m.group(1)) - (z + i - int(m.group(3)))) <= 1 and abs(c1 - int(m.group(1))) <= 2, f"free {z}, holds {i}, size {c1}")
# later: the shared Mathlib build (7940 MB) and the toolchain (3543 MB) lie there, as on every machine since 25 Dec
sh(f"sudo fallocate -l 7940M {HOME}/.cache/tauceti/mathlib-builds/v4/entries/standin && sudo fallocate -l 3543M {HOME}/.elan/toolchains/standin; du -sm {HOME}/.cache/tauceti/mathlib-builds {HOME}/.elan/toolchains | tr '\n\t' '  '")
z = free(); i = image(); rc, out = sh(LIMIT); c = size()
m = re.search(r"may grow to (\d+) MB \(it holds (\d+) MB now\); (\d+) MB of the disk stay free", out)
check("a limit is set: one line with the numbers", rc == 0 and bool(m) and out.count("\n") == 0)
check("with both in place the reserve is about 9517 MB (8000 + 1060 + 457), and the limit is the same as before they came", bool(m) and 9505 <= int(m.group(3)) <= 9517 and abs(int(m.group(1)) - (z + i - int(m.group(3)))) <= 3 and abs(c - c1) <= 40, f"free {z}, holds {i}, reserve {m.group(3) if m else '?'}, limit {c} (before {c1})")
check("the packed folder has exactly that size now", bool(m) and abs(c - int(m.group(1))) <= 2, f"size {c} MB")

# ---------------------------------------------------------------------------------------------------------------- 3
head("3  two lanes fill the packed folder with stand-in build files")
# stand-in data that packs as build files do (factor 0.37): 14 MB that do not pack and 26 MB of zeros per file
sh("head -c 14M /dev/urandom > /dev/shm/r; mkdir -p " + " ".join(f"{D}/{p}" for p in [
    "state/worker81/home/.cache/lake/artifacts", "state/worker82/home/.cache/lake/artifacts", "state/worker81/sources/b9a72d2c13ac/checkout", "state/worker82/sources/b9a72d2c13ac/checkout",
    "checkouts/worker81", "logs/worker81", "logs/worker82", "lake-copy", "host"]), show=False)
FILL = r'''fill() {  # <folder> <first> <last>: stand-in files f<k>; stops at the first that cannot be written and says why
  mkdir -p "$1" || { echo "stopped at mkdir"; return 1; }
  for k in $(seq "$2" "$3"); do
    if ! e=$( { cat /dev/shm/r && head -c 26M /dev/zero; } 2>&1 > "$1/f$k" ); then echo "stopped at file $k: ${e##*: }"; return 1; fi
  done; }
'''
GIT = "git -c user.name=standin -c user.email=standin@example.invalid -c init.defaultBranch=main -c advice.detachedHead=false"
for w in ("81", "82"):
    co = f"{D}/state/worker{w}/sources/b9a72d2c13ac/checkout"
    sh(f"cd {co} && {GIT} init -q . && mkdir -p TauCeti/A .lake && printf 'theorem a : True := trivial\\n' > TauCeti/A/One.lean && printf '.lake\\n' > .gitignore && "
       f"{GIT} add -A && {GIT} commit -qm base && {GIT} rev-parse HEAD > {RT}/start{w} && "
       f"printf 'theorem b : True := trivial\\n' > TauCeti/A/Two.lean && {GIT} add -A && {GIT} commit -qm 'a repair that is not pushed' && "
       f"printf 'theorem c : True := trivial\\n' >> TauCeti/A/One.lean && printf 'theorem d : True := trivial\\n' > TauCeti/A/Three.lean && printf 'note\\n' > NOTES.md", show=False)
    sh(f"echo 'work log of lane {w}' > {D}/logs/worker{w}/work-1.log; echo '{{}}' > {D}/logs/worker{w}/agent-1.log; echo note > {D}/state/worker{w}/home/notes.txt", show=False)
# an older checkout in the place of the GitHub forge, with build files too
sh(f"mkdir -p {D}/checkouts/worker81/TauCeti && cd {D}/checkouts/worker81/TauCeti && {GIT} init -q . && echo x > X.lean && {GIT} add -A && {GIT} commit -qm x", show=False)
t = time.time()
rc, out = sh(FILL + " & ".join(f"fill {D}/{p} 1 {n}" for p, n in [
    ("state/worker81/home/.cache/lake/artifacts", 1000), ("state/worker82/home/.cache/lake/artifacts", 1000),
    ("state/worker81/sources/b9a72d2c13ac/checkout/.lake/build", 250), ("state/worker82/sources/b9a72d2c13ac/checkout/.lake/build", 250)]) +
    f" & fill {D}/checkouts/worker81/TauCeti/.lake/build 1 20 & fill {D}/lake-copy 1 60 & wait; sync; sudo btrfs filesystem sync {D}", 1500)
print(f"  two lanes written in {time.time() - t:.0f} s: the packed folder holds {used()} MB of {size()} MB, image {image()} MB, disk free {free()} MB", flush=True)
check("both lanes fit (as on a real machine)", rc == 0 and "stopped" not in out, out[:200])
before = {}
for w in ("81", "82"):
    before["src" + w] = listing(f"{D}/state/worker{w}/sources/b9a72d2c13ac/checkout", content=True, skip=".lake")
    before["log" + w] = listing(f"{D}/logs/worker{w}", content=True)
before["store82"] = listing(f"{D}/state/worker82/home")
before["copy"] = listing(f"{D}/lake-copy"); before["gh81"] = listing(f"{D}/checkouts/worker81/TauCeti", content=True, skip=".lake")
before["note81"] = listing(f"{D}/state/worker81/home", skip=".cache")
# lane 1 has ended; lane 2 merges a newer main and unpacks the library a second time, into its checkout
t = time.time(); u0 = used()
rc, out = sh(FILL + f"fill {D}/state/worker82/sources/b9a72d2c13ac/checkout/.lake/v2 1 3000; sync", 1500)
full = dict(used=used(), size=size(), room=room(), image=image(), free=free())
print(f"  the second copy of lane 2 took {used() - u0} MB in {time.time() - t:.0f} s; now {full}", flush=True)
check("the second copy stops with 'No space left on device' inside the packed folder", "stopped at file" in out and "No space left on device" in out, out[-120:])
check("the image never became larger than the limit", full["image"] <= c + 5, f"image {full['image']}, limit {c}")
check("the disk of the machine kept its reserve (9 GB or more free)", full["free"] >= 9000, f"{full['free']} MB")
rc, out = sh(f"head -c 200M /dev/urandom > {D}/host/big; echo rc=$?", show=False)
check("a further large write into the packed folder fails as a plain error", "No space left" in out and "rc=1" in out, out.replace("\n", " | ")[-120:])
# what the machine itself must still be able to do: the status file, word for word, and a copy of kept repairs with the real program
sh(f"echo 'ended {int(time.time()) - 400} code 0' > {RT}/lane-fix1; echo 'running {int(time.time()) - 3000} try 1' > {RT}/lane-fix2", show=False)
STATUS = part(ROUND, '{ echo "time $(date -u +%s)"', '} > "$f"')
rc, out = sh(f'f="{RT}/live.txt"; x=9000; m=8000; z={full["free"]}; d={full["free"]}; y=1; l=3; ' + STATUS + 'cat "$f" | cut -c1-110')
st = {l.split()[0]: l.split()[1:] for l in out.split("\n") if l.split()}
check("the status file is written while the packed folder is full", rc == 0 and all(k in st for k in ("time", "minutes", "memory", "disk", "load", "lane", "log", "packed", "room", "press")))
check("its line 'room' shows what the packed folder can still take and its limit", "room" in st and len(st["room"]) == 2 and int(st["room"][0]) < 1500 and abs(int(st["room"][1]) - c) <= 2, str(st.get("room")))
pr = st.get("press", [])
check("its line 'press' has three pressure numbers, the swap in use and the runner's memory", len(pr) == 8 and pr[3] == "swap" and pr[5] == "runner" and all(re.fullmatch(r"[0-9.]+", pr[k]) for k in (0, 1, 2, 4, 6, 7)) and int(pr[6]) > 50, " ".join(pr))
os.makedirs(RT + "/kept", exist_ok=True)
for w in ("81", "82"):
    rc, out = sh(f"python3 -I {REPO}/worker/keepfix.py pack worker{w} {RT}/kept/{w} 111 23301 project $(cat {RT}/start{w}); echo rc=$?; cat {RT}/kept/{w}/new.txt; "
                 f"base64 -d {RT}/kept/{w}/new.b64 | tar tzf - | sort | tr '\\n' ' '", show=False)
    check(f"kept repairs: the real program packs the unpushed work of lane {w} while the packed folder is full",
          "rc=0" in out and "BASE NOTES.md TauCeti/A/One.lean TauCeti/A/Three.lean TauCeti/A/Two.lean" in out, out.replace("\n", " | ")[:160])

# ---------------------------------------------------------------------------------------------------------------- 4
head("4  the lane that has ended gives its build files back")
FUN = func(ROUND, "lanefree") + func(ROUND, "laneover")
E = {"AREA": "fix23299", "SECOND": "fix23301"}
sh(f"rm -f {RT}/over-*", show=False)
t = time.time()
rc, out = sh(FUN + 'laneover 1 0 "worker81"; echo "rc=$?"', env=E)
after = dict(used=used(), size=size(), room=room(), image=image(), free=free())
print(f"  took {time.time() - t:.0f} s; before {full}\n  after  {after}", flush=True)
m = re.search(r"tc-worker: lane 1 has ended and another lane works on: its build files are removed, (\d+) MB less in the packed folder, (\d+) MB disk free", out)
check("one status line, and the exit code of the lane is passed on (0)", bool(m) and out.strip().endswith("rc=0") and out.count("\n") == 1)
check("about 18 GB of the packed folder came back (the store and both .lake of lane 1)", bool(m) and 17000 < int(m.group(1)) < 20000 and full["used"] - after["used"] > 17000, m.group(1) if m else "")
check("the disk of the machine got them too (after the trim)", after["free"] - full["free"] > 16000, f"{after['free'] - full['free']} MB more")
gone = [p for p in ["state/worker81/home/.cache/lake", "state/worker81/sources/b9a72d2c13ac/checkout/.lake", "checkouts/worker81/TauCeti/.lake"] if os.path.lexists(f"{D}/{p}")]
check("gone: the store of lane 1 and the .lake of both of its checkouts", not gone, str(gone))
now = {}
for w in ("81", "82"):
    now["src" + w] = listing(f"{D}/state/worker{w}/sources/b9a72d2c13ac/checkout", content=True, skip=".lake")
    now["log" + w] = listing(f"{D}/logs/worker{w}", content=True)
now["store82"] = listing(f"{D}/state/worker82/home")
now["copy"] = listing(f"{D}/lake-copy"); now["gh81"] = listing(f"{D}/checkouts/worker81/TauCeti", content=True, skip=".lake")
now["note81"] = listing(f"{D}/state/worker81/home", skip=".cache")
for k, what in [("src81", "lane 1: sources, git state and unpushed work of its checkout"), ("log81", "lane 1: logs"), ("note81", "lane 1: the other files of its home"),
                ("gh81", "lane 1: sources and git state of its checkout in the GitHub place"), ("src82", "lane 2: sources and git state"), ("log82", "lane 2: logs"),
                ("store82", "lane 2: its store"), ("copy", "the shared copy of the build files")]:
    check(f"stays, unchanged: {what} ({before[k][0]} files)", before[k] == now[k] and before[k][0] > 0)
# lane 2's .lake grew by the second copy (v2) before the folder was full: its first copy must be whole
check("stays, unchanged: lane 2: the build files in its checkout", listing(f"{D}/state/worker82/sources/b9a72d2c13ac/checkout/.lake/build")[0] == 250 and
      listing(f"{D}/state/worker82/home/.cache/lake/artifacts")[0] == 1000)
rc, out = sh(f"cd {D}/state/worker81/sources/b9a72d2c13ac/checkout && git fsck --no-progress 2>&1 | grep -c . ; git log --oneline | wc -l; git status --porcelain | sort | tr '\\n' ' '", show=False)
check("the git state of lane 1 is whole: 2 commits, the uncommitted and the untracked files", out.split("\n")[:2] == ["0", "2"] and "M TauCeti/A/One.lean" in out and "?? NOTES.md" in out and "?? TauCeti/" in out, out.replace("\n", " | "))
rc, out = sh(f"rm -rf {RT}/kept/81; python3 -I {REPO}/worker/keepfix.py pack worker81 {RT}/kept/81 111 23299 project $(cat {RT}/start81); echo rc=$?; base64 -d {RT}/kept/81/new.b64 | tar tzf - | sort | tr '\\n' ' '", show=False)
check("kept repairs: the unpushed work of the ended lane can still be packed", "rc=0" in out and "BASE NOTES.md TauCeti/A/One.lean TauCeti/A/Three.lean TauCeti/A/Two.lean" in out)
rc, out = sh(FILL + f"fill {D}/state/worker82/sources/b9a72d2c13ac/checkout/.lake/v3 1 300; sync", 600)
check("lane 2 can write again: 300 more files (4.3 GB packed)", rc == 0 and "stopped" not in out, out[-100:])

# ---------------------------------------------------------------------------------------------------------------- 5
head("5  what is refused, and the small lines")
a = listing(f"{D}/state/worker82"); u = used()
rc, out = sh(FUN + 'laneover 2 7 "worker82"; echo "rc=$?"', env=E)
check("the last lane of the machine: nothing is removed, no line, its exit code is passed on (7)", out.strip() == "rc=7" and listing(f"{D}/state/worker82") == a)
sh(f"rm -f {RT}/over-*", show=False)
# a lane whose checkout is a link to the checkout of lane 2, and whose store is a link to the store of lane 2
sh(f"mkdir -p {D}/state/worker83/sources/x {D}/state/worker83/home/.cache && ln -s {D}/state/worker82/sources/b9a72d2c13ac/checkout {D}/state/worker83/sources/x/checkout && "
   f"ln -s {D}/state/worker82/home/.cache/lake {D}/state/worker83/home/.cache/lake", show=False)
rc, out = sh(FUN + 'laneover 1 3 "worker83"; echo "rc=$?"', env=E)
check("links that lead into another lane: nothing is removed, one line says so, exit code passed on (3)",
      "no build files of it were removed" in out and out.strip().endswith("rc=3") and listing(f"{D}/state/worker82") == a and out.count("\n") == 1)
sh(f"rm -f {RT}/over-*", show=False)
# a lane with something mounted below its store
sh(f"mkdir -p {D}/state/worker84/home/.cache/lake/m {RT}/outside && echo keep > {RT}/outside/file && sudo mount --bind {RT}/outside {D}/state/worker84/home/.cache/lake/m", show=False)
rc, out = sh(FUN + 'laneover 1 0 "worker84"; echo "rc=$?"', env=E)
check("something mounted below the lane's store: nothing is removed, one line says so",
      "no build files of it were removed" in out and os.path.isfile(f"{RT}/outside/file") and os.path.isdir(f"{D}/state/worker84/home/.cache/lake/m"))
sh(f"sudo umount {D}/state/worker84/home/.cache/lake/m; rm -f {RT}/over-*", show=False)
for bad in ["worker8x", "../worker82", "worker82/home", "codex82", "worker1234", "", "worker82 "]:
    rc, out = sh(FUN + f'lanefree "{bad}"; echo "rc=$?"', show=False)
    if out.strip() != "rc=1" or listing(f"{D}/state/worker82") != a: check(f"a wrong worker id is refused ({bad!r})", False, out[:80])
check("wrong worker ids are refused (7 forms), lane 2 untouched", listing(f"{D}/state/worker82") == a)
# two ids of one lane (a proof lane that went on with repairs): both go, the sum is printed
sh(FILL + f"mkdir -p {D}/state/worker7/home/.cache/lake {D}/state/worker901/sources/y/checkout/.lake; fill {D}/state/worker7/home/.cache/lake 1 30; fill {D}/state/worker901/sources/y/checkout/.lake 1 30; sync", show=False)
rc, out = sh(FUN + 'laneover 1 0 "worker7 worker901"; echo "rc=$?"', env={"AREA": "any7", "SECOND": "any17"})
m = re.search(r"removed, (\d+) MB less", out)
check("a proof lane that went on with repairs: the build files of both of its ids go", bool(m) and 700 < int(m.group(1)) < 1000 and not os.path.exists(f"{D}/state/worker7/home/.cache/lake")
      and not os.path.exists(f"{D}/state/worker901/sources/y/checkout/.lake") and listing(f"{D}/state/worker82") == a, m.group(1) if m else out[:100])
# the room that refill counts: the smaller of the disk and the packed folder
LINE = part(func(ROUND, "refill"), "for i in $(seq 1 12); do free=", "for i in $(seq 1 12); do free=").replace("sleep 10", "sleep 0")
rc, out = sh(f'd="{D}"; ' + LINE + 'echo "free=$free"', show=False)
check("refill counts the smaller of: disk free, room in the packed folder", out.strip() == f"free={min(free(), room())}" or abs(int(out.strip()[5:] or 0) - min(free(), room())) < 50, f"{out.strip()} disk {free()} room {room()}")
# the report every minute while memory is low: at most 15 more
COND = part(ROUND, "if [ $((n % 20)) = 0 ] ||", "if [ $((n % 20)) = 0 ] ||")
for x, want in ((1500, 5 + 15), (9000, 5)):
    rc, out = sh(f"x={x}; k=0; for n in $(seq 0 99); do " + COND + " k=$((k + 1)); fi; done; echo $k", show=False)
    check(f"status reports in 25 minutes with {x} MB of memory free: {want}", out.strip() == str(want), out.strip())
# every step of the changed workflow is valid shell, and the file is valid YAML
try:
    import yaml
    y = yaml.safe_load("\n".join(W)); steps = [s for j in y["jobs"].values() for s in j["steps"] if "run" in s]; n = 0
    for s in steps:
        open(RT + "/s.sh", "w").write(s["run"]); n += subprocess.run(["bash", "-n", RT + "/s.sh"], capture_output=True).returncode != 0
    check(f"the workflow file is valid YAML and all {len(steps)} shell steps are valid bash", n == 0 and len(steps) > 10)
except ImportError:
    print("  (no YAML reader on this machine: not checked here)")
print(f"\nminute {(time.time() - T0) / 60:.1f}, disk free {free()} MB")
print("ALL OK" if not BAD else "FAILED:\n  " + "\n  ".join(BAD))
sys.exit(1 if BAD else 0)
