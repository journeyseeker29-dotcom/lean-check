"""Tests of worker/vkeep.py (pack, take) on stand-in build folders; zstd is replaced by a plain copy. No network, no Lean.
Run: python -I -X utf8 klaus-test/test_vkeep.py"""
import importlib.util, io, json, os, shutil, sys, tarfile, tempfile, time, contextlib
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


vk = load("vkeep", os.path.join(HERE, "..", "worker", "vkeep.py"))
fix = load("fix", os.path.join(HERE, "fix.py"))
vk.PACKER = [sys.executable, "-I", "-c", "import sys,shutil; shutil.copyfileobj(sys.stdin.buffer, sys.stdout.buffer)"]
vk.UNPACKER = [sys.executable, "-I", "-c", "import os,sys,shutil\ntry:\n shutil.copyfileobj(open(sys.argv[1],'rb'), sys.stdout.buffer)\n sys.stdout.buffer.flush()\nexcept OSError:\n os._exit(0)"]
H, H2, PR, REPO = "a" * 40, "b" * 40, "5", "me/TauCeti"
count = 0


def check(what, ok):
    global count
    if not ok:
        print("FAIL", what)
        sys.exit(1)
    count += 1


def run(*argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = vk.main(["vkeep.py", *argv])
    return rc, out.getvalue().strip()


def names(pack):
    with tarfile.open(pack) as tar:
        return [m.name for m in tar]


def craft(path, entries, label=None, when=None):
    """a pack made by hand: entries = [(name, bytes or None for the default, kind)]"""
    text = label if label is not None else f"kept 2\nhead {H}\npr {PR}\nrepo {REPO}\nrun 800\ntime {int(when or time.time())}\n"
    with tarfile.open(path, "w", format=tarfile.PAX_FORMAT) as tar:
        for name, data, kind in ([("KEPT", text.encode(), "file")] if label != "" else []) + entries:
            info = tarfile.TarInfo(name)
            if kind == "link":
                info.type, info.linkname = tarfile.SYMTYPE, "/etc/passwd"
                tar.addfile(info)
            elif kind == "dir":
                info.type = tarfile.DIRTYPE
                tar.addfile(info)
            else:
                data = fix.trace("00000000000000aa").encode() if data is None and name.endswith(".trace") else (data or b"x")
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))


def mod(name, exts=("olean", "ilean", "trace")):
    return [(f"lib/lean/{name}.{e}" if e not in ("c", "bc") else f"ir/{name}.{e}", None, "file") for e in exts]


W = tempfile.mkdtemp(prefix="vkeep-test-")
try:
    first, p1 = os.path.join(W, "first"), os.path.join(W, "p1")
    fix.build(first, 25)
    b1, s1 = os.path.join(first, "build"), os.path.join(first, "store")
    before = fix.tree(first)
    # ---- pack
    rc, out = run("pack", b1, s1, p1, PR, REPO, H, "800", "600")
    got = out.split()
    check("pack: 25 compiled modules of the 34 with a trace, none left out", rc == 0 and got[0] == "25" and got[4] == "0" and got[5] == "32" and len(got) == 6)
    n = names(p1)
    check("pack: 7 files and a trace of each module, 5 second traces", got[1] == str(25 * 8 + 5) and len(n) == 1 + 25 * 8 + 5)
    with tarfile.open(p1) as tar:
        label = tar.extractfile("KEPT").read().decode().split("\n")
    check("pack: the label names head, pull request, repository and run", n[0] == "KEPT" and label[:5] == ["kept 2", f"head {H}", f"pr {PR}", f"repo {REPO}", "run 800"] and label[5].startswith("time "))
    check("pack: only modules A/M*", all(x.startswith(("lib/lean/TauCeti/A/M", "ir/TauCeti/A/M")) for x in n[1:]))
    check("pack: no stored hash, no setup file, no archive", not any(x.endswith((".hash", ".json", ".ltar")) for x in n))
    check("pack: every name is one that take lets through", all(vk.MEMBER.fullmatch(x) for x in n[1:]))
    order = {}
    for x in n[1:]:
        order.setdefault(vk.place(x)[0], []).append(vk.place(x)[1])
    check("pack: the module's trace is the last of its files", all(k[-1] == "trace" and "trace" not in k[:-1] for k in order.values()))
    check("pack: a second trace stands just before it", order["TauCeti/A/M0"][-2] == "ir.trace" and "ir.trace" not in order["TauCeti/A/M1"])
    check("pack: the build folder and the cache are untouched", fix.tree(first) == before and not os.path.exists(p1 + ".part"))
    few = os.path.join(W, "few")
    fix.build(few, 10)
    rc, out = run("pack", os.path.join(few, "build"), os.path.join(few, "store"), os.path.join(W, "pf"), PR, REPO, H, "800", "600")
    check("pack: fewer than 20 compiled modules: exit 3, the numbers, no pack", rc == 3 and out == "10 17" and not os.path.exists(os.path.join(W, "pf")))
    rc, out = run("pack", b1, os.path.join(W, "nowhere"), os.path.join(W, "px"), PR, REPO, H, "800", "600")
    check("pack: no mappings of published modules: refused (unknown state)", rc == 1 and out == "" and not os.path.exists(os.path.join(W, "px")))
    rc, out = run("pack", os.path.join(W, "nowhere"), s1, os.path.join(W, "px"), PR, REPO, H, "800", "600")
    check("pack: no build folder: refused", rc == 1 and not os.path.exists(os.path.join(W, "px")))
    rc, out = run("pack", b1, s1, os.path.join(W, "px"), PR, REPO, H, "800", "0")
    check("pack: no time: nothing is left behind", rc == 1 and not os.path.exists(os.path.join(W, "px")) and not os.path.exists(os.path.join(W, "px.part")))
    for bad in (("x", REPO, H, "800", "600"), (PR, "norepo", H, "800", "600"), (PR, REPO, "abc", "800", "600"), (PR, REPO, H, "0", "600"), (PR, REPO, H, "800", "x")):
        rc, out = run("pack", b1, s1, os.path.join(W, "px"), *bad)
        check(f"pack: odd argument {bad} refused", rc == 1 and not os.path.exists(os.path.join(W, "px")))
    check("an unknown action or a wrong number of arguments: exit 2", run("pack", b1)[0] == 2 and run("other")[0] == 2 and run()[0] == 1)
    # ---- take
    def fresh(name):
        path = os.path.join(W, name)
        shutil.rmtree(path, ignore_errors=True)
        os.makedirs(path)
        return path
    b2 = fresh("b2")
    rc, out = run("take", p1, b2, PR, REPO, H, "900", "800")
    got = out.split()
    check("take: 25 modules, 175 files, none passed over", rc == 0 and got[0] == "25" and got[1] == "175" and got[4] == "0" and len(got) == 5)
    check("take: every file of the pack is in the build folder, and nothing else", fix.tree(b2) == 25 * 8 + 5)
    same = all(open(os.path.join(b1, *x.split("/")), "rb").read() == open(os.path.join(b2, *x.split("/")), "rb").read() for x in n[1:])
    check("take: the files are the same to the byte", same)
    for what, args in (("another pull request", (PR + "1", REPO, H, "900", "800")), ("another repository", (PR, "you/TauCeti", H, "900", "800")),
                       ("another head commit", (PR, REPO, H2, "900", "800")), ("another earlier run", (PR, REPO, H, "900", "801")),
                       ("its own run", (PR, REPO, H, "800", "800")), ("an odd run id", (PR, REPO, H, "900", "x"))):
        b = fresh("b3")
        rc, out = run("take", p1, b, *args)
        check(f"take: refused, {what}: nothing is written", rc == 1 and out == "" and fix.tree(b) == 0)
    odd = os.path.join(W, "odd")
    good = mod("TauCeti/A/X") + mod("TauCeti/Y", ("olean", "ilean", "c", "ir.trace", "trace"))
    cases = [("a pack of the old kind (label kept 1)", good, dict(label=f"kept 1\nhead {H}\npr {PR}\nrepo {REPO}\nrun 800\ntime {int(time.time())}\n")),
             ("no label", good, dict(label="")), ("three days old", good, dict(when=time.time() - 3 * 86400)), ("from the future", good, dict(when=time.time() + 3600)),
             ("only a label", [], {}),
             ("a link", good + [("lib/lean/TauCeti/Z.olean", None, "link")], {}), ("a folder", good + [("lib/lean/TauCeti/Z", None, "dir")], {}),
             ("a way out of the folder", good + mod("TauCeti/../../Z"), {}), ("a full path", good + [("/tmp/x.olean", None, "file")], {}),
             ("another library", good + mod("Mathlib/Z"), {}), ("a stored hash", mod("TauCeti/Z", ("olean", "olean.hash", "ilean", "trace")), {}),
             ("an archive", good + [("ir/TauCeti/Z.ltar", None, "file")], {}), ("a file of Lake's cache", good + [("artifacts/00000000000000aa.olean", None, "file")], {}),
             ("a workflow file", good + [(".github/workflows/x.yml", None, "file")], {}),
             ("a module without its trace", good + mod("TauCeti/Z", ("olean", "ilean")), {}), ("a module without its .olean", good + mod("TauCeti/Z", ("ilean", "trace")), {}),
             ("a file after the trace", mod("TauCeti/Z", ("olean", "trace", "ilean")) + good, {}), ("a trace before the second trace", mod("TauCeti/Z", ("olean", "ilean", "trace", "ir.trace")), {}),
             ("a module in two places", mod("TauCeti/Z") + good + mod("TauCeti/Z", ("c", "trace")), {}),
             ("the same name twice", good + mod("TauCeti/Z", ("olean", "olean", "ilean", "trace")), {}),
             ("a trace that is too large", mod("TauCeti/Z", ("olean", "ilean")) + [("lib/lean/TauCeti/Z.trace", b" " * (vk.TRACE + 1), "file")], {})]
    for what, entries, more in cases:
        craft(odd, entries, **more)
        b = fresh("b3")
        rc, out = run("take", odd, b, PR, REPO, H, "900", "800")
        check(f"take: refused, {what}: nothing is written", rc == 1 and out == "" and fix.tree(b) == 0)
    craft(odd, good)
    b = fresh("b3")
    rc, out = run("take", odd, b, PR, REPO, H, "900", "800")
    check("take: the same pack without the odd entry is taken", rc == 0 and out.split()[0] == "2" and fix.tree(b) == 8)
    with open(odd, "ab") as f:
        f.write(b"not a pack")
    open(os.path.join(W, "junk"), "wb").write(b"junk" * 1000)
    b = fresh("b3")
    check("take: refused, a file that is no pack", run("take", os.path.join(W, "junk"), b, PR, REPO, H, "900", "800")[0] == 1 and fix.tree(b) == 0)
    check("take: refused, no build folder", run("take", p1, os.path.join(W, "nowhere"), PR, REPO, H, "900", "800")[0] == 1)
    # never a file replaced: a module of which anything is there is passed over as a whole
    b = fresh("b3")
    mine = os.path.join(b, "lib", "lean", "TauCeti", "A", "M3.ilean")
    os.makedirs(os.path.dirname(mine))
    open(mine, "w").write("mine")
    open(os.path.join(b, "lib", "lean", "TauCeti", "A", "M4.trace"), "w").write("mine too")
    rc, out = run("take", p1, b, PR, REPO, H, "900", "800")
    check("take: two modules that have a file there are passed over", rc == 0 and out.split()[0] == "23" and out.split()[4] == "2")
    check("take: their files are not replaced and nothing of them is added", open(mine).read() == "mine" and fix.tree(b) == 23 * 8 + 5 + 2
          and not os.path.exists(os.path.join(b, "lib", "lean", "TauCeti", "A", "M3.trace")) and not os.path.exists(os.path.join(b, "lib", "lean", "TauCeti", "A", "M4.olean")))
    rc, out = run("take", p1, b, PR, REPO, H, "900", "800")
    check("take: a second time everything is passed over", rc == 0 and out.split()[0] == "0" and out.split()[4] == "25" and open(mine).read() == "mine")
    check("take: no temporary file is left", not any(f.startswith(".kept-") for _, _, fs in os.walk(b) for f in fs))
    for what, data in (("is no JSON", b"{"), ("is one of a fetch", fix.trace("00000000000000aa", True).encode()), ("has no input hash", b'{"synthetic": false}')):
        craft(odd, mod("TauCeti/A/X") + [("lib/lean/TauCeti/Z.olean", None, "file"), ("lib/lean/TauCeti/Z.ilean", None, "file"), ("lib/lean/TauCeti/Z.trace", data, "file")])
        b = fresh("b3")
        rc, out = run("take", odd, b, PR, REPO, H, "900", "800")
        check(f"take: a module whose trace {what} gets no trace (Lake builds it)", rc == 0 and out.split()[0] == "1" and out.split()[4] == "1"
              and not os.path.exists(os.path.join(b, "lib", "lean", "TauCeti", "Z.trace")) and os.path.exists(os.path.join(b, "lib", "lean", "TauCeti", "A", "X.trace")))
    try:
        b, away = fresh("b3"), fresh("away")
        os.makedirs(os.path.join(b, "lib", "lean", "TauCeti"))
        os.symlink(away, os.path.join(b, "lib", "lean", "TauCeti", "A"), target_is_directory=True)
        linked = True
    except (OSError, NotImplementedError):
        linked = False
    if linked:
        rc, out = run("take", p1, b, PR, REPO, H, "900", "800")
        check("take: nothing is written through a link in the build folder", rc == 0 and out.split()[0] == "0" and fix.tree(away) == 0)
    else:
        print("note: links cannot be made on this machine, one check skipped")
    # a second part packs what it took and what it compiled; a third part takes that
    s2 = os.path.join(fresh("second"), "store")
    os.makedirs(os.path.join(s2, "outputs", "TauCeti"))
    fix.module(b2, "TauCeti/C/New", fix.hexname(77))
    p2 = os.path.join(W, "p2")
    rc, out = run("pack", b2, s2, p2, PR, REPO, H, "900", "600")
    check("a second part packs what it took and what it compiled itself", rc == 0 and out.split()[0] == "26" and out.split()[5] == "26")
    b = fresh("b3")
    rc, out = run("take", p2, b, PR, REPO, H, "950", "900")
    check("a third part takes the pack of the second", rc == 0 and out.split()[0] == "26" and fix.tree(b) == 26 * 8 + 5)
    check("the pack of the first part is not taken as that of the second", run("take", p1, fresh("b3"), PR, REPO, H, "950", "900")[0] == 1)
finally:
    shutil.rmtree(W, ignore_errors=True)
print(f"test_vkeep: {count} checks passed")
