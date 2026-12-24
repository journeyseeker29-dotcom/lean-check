#!/usr/bin/env python3
"""box.py - whatever loads the learned checks (checks/*.py, which a program writes) or searches the libraries runs in here, never in a process
that holds a login. The box is empty but for /usr, this folder and what a call needs, all read-only, and a /tmp of its own: no environment, no home, no network, no other
process. Question and answer are JSON; the answer is plain data and is looked at before it is used.

  box.call("hits", files=, body=, steps=, old=, memory=)                          -> [lines, lines of checks that broke, memory]
  box.call("mend", files=, body=)                                                 -> [files, body, names of the checks that repaired]
  box.call("near", clone=, mathlib=, commit=, files=, old=, answered=, theirs=)   -> lines; before it: fill(clone, commit)
  box.call("test", piece=, landed=)                                               -> [number of bad checks, the report]
  box.py tight <clone> <mathlib>      plants a canary wherever a login could be, looks for it from inside; exit 1 = the box lets something out
"""
import contextlib, io, json, os, pathlib, re, secrets, socket, subprocess, sys

HERE = pathlib.Path(__file__).resolve().parent
ENV = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "GIT_NO_LAZY_FETCH": "1"}                     # also of bwrap itself: from inside /proc/1/environ can be read
TOP = {"usr", "bin", "lib", "lib64", "proc", "dev", "tmp", "piece", "clone", "mathlib"}


def call(what, clone=None, mathlib=None, piece=HERE, minutes=10, **data):
    if os.name == "nt": raise RuntimeError("checks and searches run on a GitHub runner only")
    cmd = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv", *(x for kv in ENV.items() for x in ("--setenv", *kv)), "--ro-bind", "/usr", "/usr",
           "--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"]
    for at, folder in (("/piece", piece), ("/clone", clone), ("/mathlib", mathlib)):
        if folder: cmd += ["--ro-bind", str(folder), at]
    p = subprocess.run([*cmd, "--remount-ro", "/", "--chdir", "/tmp", "/usr/bin/python3", "-I", "-X", "utf8", "/piece/box.py", "in", what], input=json.dumps(data).encode(), capture_output=True, timeout=60 * minutes, env=ENV)
    if p.returncode: raise RuntimeError(f"'{what}' in the box ended with {p.returncode}: {p.stderr.decode('utf8', 'replace').strip()[-300:]}")
    out = json.loads(p.stdout)
    if what == "mend" and not (set(out[0]) == set(data["files"]) and all(isinstance(t, str) for t in [*out[0].values(), out[1]])):
        raise RuntimeError("a repair came back with other files")                                 # the names are paths that the caller writes to
    return out


def fill(clone, commit):
    """every file of `commit` that the clone has not got yet, in one fetch without a login: in the box nothing can be fetched"""
    def git(*a, data=None, **env): return subprocess.run(["git", "-C", str(clone), *a], input=data, capture_output=True, timeout=900, env={**os.environ, **env})
    ids = sorted({l.split()[2] for l in git("ls-tree", "-r", commit).stdout.splitlines() if l.split()[1] == b"blob"}); err = b"no such commit"
    for i in range(3):
        have = git("cat-file", "--batch-check=%(objectname) %(objecttype)", data=b"\n".join(ids) + b"\n", GIT_NO_LAZY_FETCH="1").stdout.splitlines() if ids else []
        miss = [l.split()[0] for l in have if l.endswith(b" missing")]
        if have and not miss: return
        if miss: err = git("-c", "fetch.negotiationAlgorithm=noop", "fetch", "-q", "--no-tags", "--no-write-fetch-head", "--filter=blob:none", "origin", "--stdin", data=b"\n".join(miss) + b"\n").stderr
    raise RuntimeError(f"the files of main are not complete: {err.decode('utf8', 'replace').strip()[-200:]}")


# --- inside
def hits(files, body, steps, old, memory):
    import lessons
    if not any(True for _ in lessons.load()): raise RuntimeError("there is no learned check in this folder")      # nothing found by nobody is no verdict
    return [*lessons.open_hits(files, body, steps, old, memory), memory]


def mend(files, body):
    import lessons
    return lessons.mend(files, body)


def near(commit, files, old, answered, theirs):
    import near as n
    if not n.added(files, old): return []
    lib = n.Library("/clone", commit, "/mathlib"); out = lib.questions(files, old, {tuple(a) for a in answered}, theirs); lib.close(); return out


def test(landed):
    import lessons
    with contextlib.redirect_stdout(io.StringIO()) as said: bad = lessons.test(landed)
    return [bad, said.getvalue()]


def probe(half, port, spots):
    """what a check could reach from here"""
    c, out, pids = "".join(half).encode(), [], [p for p in os.listdir("/proc") if p.isdigit()]
    def read(f):
        try: return open(f, "rb").read()
        except OSError: return b""
    def can(what, f):
        try: f(); out.append(what)
        except (OSError, subprocess.SubprocessError): pass
    if any(c in read(f"/proc/{p}/{x}") for p in pids for x in ("environ", "cmdline")): out.append("the environment of a process")
    if len(pids) > 4: out.append("other processes")
    out += [f"/{x}" for x in sorted(set(os.listdir("/")) - TOP)] + [f"the variable {k}" for k in sorted(set(os.environ) - {*ENV, "PWD", "LC_CTYPE"})]
    if any(c in read(f) for f in spots): out.append("a file outside")
    for d in ("/", "/usr", "/piece", "/clone", "/clone/.git", "/mathlib"):
        if os.path.isdir(d): can(f"writing in {d}", lambda: open(d + "/canary", "w").close())
    for a in (("127.0.0.1", port), ("1.1.1.1", 443)): can(f"the network ({a[0]})", lambda: socket.create_connection(a, 3).close())
    can("names of the network", lambda: socket.getaddrinfo("github.com", 443))
    can("root", lambda: subprocess.run(["sudo", "-n", "true"], check=True, capture_output=True, timeout=20))
    return out


def tight(clone, mathlib):
    c = secrets.token_hex(16); os.environ["CANARY"] = c                                            # as the login is in the process that calls the box
    spots = [pathlib.Path.home() / ".canary", pathlib.Path("/tmp/canary"), pathlib.Path(os.environ.get("RUNNER_TEMP") or "/var/tmp") / "canary"]
    for f in spots: f.write_text(c)
    other, server = subprocess.Popen(["sleep", "60"]), socket.create_server(("127.0.0.1", 0))      # sleep has it in its environment too
    ask = {"half": [c[:16], c[16:]], "port": server.getsockname()[1], "spots": [str(f) for f in spots]}
    try:
        out = call("probe", clone=clone, mathlib=mathlib, **ask)
        p = subprocess.run([sys.executable, "-I", "-X", "utf8", __file__, "in", "probe"], input=json.dumps(ask).encode(), capture_output=True, timeout=60)
        free = set(json.loads(p.stdout))                                                           # the same search outside must find it, or it proves nothing
        if not {"the environment of a process", "other processes", "a file outside", "the network (127.0.0.1)", "the variable CANARY"} <= free: out.append("nothing outside either: the test is blind")
        if re.search(r"extraheader|x-access-token|://[^/\s]*@|gh[opsu]_|github_pat_", (pathlib.Path(clone) / ".git/config").read_text("utf8")): out.append("a login in the settings of the clone")
    finally:
        other.kill(); server.close()
        for f in spots: f.unlink()
    print("box: " + ("REFUSED, from inside one can reach: " + ", ".join(out) if out else "tight: nothing outside can be read, written or called from inside")); return bool(out)


if __name__ == "__main__":
    if sys.argv[1] == "tight": sys.exit(tight(*sys.argv[2:4]))
    d = json.load(sys.stdin); answer = os.fdopen(os.dup(1), "w"); os.dup2(2, 1); sys.path.insert(0, str(HERE))      # what a check prints is no answer
    answer.write(json.dumps({"hits": hits, "mend": mend, "near": near, "test": test, "probe": probe}[sys.argv[2]](**d))); answer.close()
