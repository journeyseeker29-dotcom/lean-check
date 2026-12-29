"""Tests of worker/vkeep.py without Lake and without zstd: made-up caches in temporary folders (after klaus-test/test_warm.py
of the branch bigbuild-test). Run: python3 -I klaus-test/test_vkeep.py"""
import importlib.util, io, json, os, sys, tarfile, tempfile, time

sys.dont_write_bytecode = True

here = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("vkeep", os.path.join(here, "..", "worker", "vkeep.py"))
vkeep = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vkeep)
vkeep.PACKER = [sys.executable, "-I", "-c", "import sys,shutil; shutil.copyfileobj(sys.stdin.buffer, sys.stdout.buffer)"]
vkeep.UNPACKER = [sys.executable, "-I", "-c", "import sys,shutil; shutil.copyfileobj(open(sys.argv[1],'rb'), sys.stdout.buffer)"]
vkeep.MIN = 3
HEAD, OTHER, REPO = "a" * 40, "b" * 40, "someone/TauCeti"
ok = 0


def check(what, cond):
    global ok
    if not cond:
        print("FAIL", what)
        sys.exit(1)
    ok += 1


def hexname(i):
    return f"{i:016x}"


def store(root, compiled=5, restored=4):
    os.makedirs(os.path.join(root, "outputs", "TauCeti"))
    os.makedirs(os.path.join(root, "artifacts"))
    def art(name, data):
        with open(os.path.join(root, "artifacts", name), "wb") as f:
            f.write(data)
    def mapping(i, obj):
        with open(os.path.join(root, "outputs", "TauCeti", hexname(i) + ".json"), "w") as f:
            json.dump(obj, f)
    for i in range(compiled):          # compiled here: no archive
        a, b = hexname(1000 + i) + ".olean", hexname(2000 + i) + ".ilean"
        art(a, b"olean %d" % i * 50)
        art(b, b"ilean %d" % i)
        mapping(i, {"data": {"o": a, "i": b}, "schemaVersion": "x"})
    for i in range(restored):          # unpacked from the project's files: an archive is named
        a = hexname(3000 + i) + ".olean"
        art(a, b"restored")
        art(hexname(4000 + i) + ".ltar", b"archive")
        mapping(100 + i, {"data": {"l": hexname(4000 + i) + ".ltar", "o": a}})
    mapping(200, {"data": hexname(4000) + ".ltar"})                      # a raw mapping of the project
    mapping(201, {"data": {"o": hexname(9999) + ".olean"}})              # its file is not there
    with open(os.path.join(root, "outputs", "TauCeti", "notes.json"), "w") as f:
        f.write("{}")
    with open(os.path.join(root, "outputs", "TauCeti", hexname(202) + ".json"), "w") as f:
        f.write('{"data": {"o": "' + hexname(1000) + '.olean"')        # a mapping cut off while it was written
    return root


def run(f, *a):
    out, sys.stdout = sys.stdout, io.StringIO()
    try:
        code = f(*a)
        return code, sys.stdout.getvalue().split()
    finally:
        sys.stdout = out


def tree(root):
    return sorted(os.path.relpath(os.path.join(d, f), root).replace("\\", "/") for d, _, fs in os.walk(root) for f in fs)


with tempfile.TemporaryDirectory() as t:
    a = store(os.path.join(t, "a"))
    p = os.path.join(t, "p.tar.zst")
    code, said = run(vkeep.pack, a, p, "123", REPO, HEAD, "77", "600")
    check("pack ends with 0", code == 0 and said[:2] == ["5", "10"] and said[4] == "0")
    with tarfile.open(p) as tar:
        names = tar.getnames()
        label = tar.extractfile("KEPT").read().decode()
    check("the label comes first", names[0] == "KEPT")
    check("the label names head, pull request, repository and run", label.startswith(f"kept 1\nhead {HEAD}\npr 123\nrepo {REPO}\nrun 77\ntime "))
    check("only compiled modules are packed", len(names) == 16 and not any(".ltar" in n for n in names) and "outputs/TauCeti/%s.json" % hexname(201) not in names and "outputs/TauCeti/%s.json" % hexname(202) not in names)
    check("each mapping stands behind its files", all(names.index("artifacts/" + hexname(1000 + i) + ".olean") < names.index("outputs/TauCeti/%s.json" % hexname(i)) for i in range(5)))
    check("no leftover beside the pack", sorted(os.listdir(t)) == ["a", "p.tar.zst"])
    # too few compiled modules: nothing is written
    vkeep.MIN = 6
    check("fewer than MIN modules: exit 3, no file", run(vkeep.pack, a, os.path.join(t, "q"), "123", REPO, HEAD, "77", "600")[0] == 3 and not os.path.exists(os.path.join(t, "q")))
    vkeep.MIN = 3
    for bad in (("123", REPO, "zz", "77", "600"), ("12x", REPO, HEAD, "77", "600"), ("123", "no repo", HEAD, "77", "600"), ("123", REPO, HEAD, "0", "600"), ("123", REPO, HEAD, "77", "soon")):
        check("pack refuses %s" % (bad,), run(vkeep.pack, a, os.path.join(t, "q"), *bad)[0] == 1 and not os.path.exists(os.path.join(t, "q")))
    # no time at all: the pack ends before its first module, and nothing is left behind
    check("a pack without time is no pack", run(vkeep.pack, a, os.path.join(t, "q"), "123", REPO, HEAD, "77", "0")[0] in (0, 3))
    vkeep.SECONDS = -1
    check("a pack whose time is over: exit 3, no file", run(vkeep.pack, a, os.path.join(t, "q0"), "123", REPO, HEAD, "77", "600")[0] == 3 and not os.path.exists(os.path.join(t, "q0")) and not os.path.exists(os.path.join(t, "q0.part")))
    vkeep.SECONDS = 900
    for leftover in ("q", "q.part"):
        if os.path.exists(os.path.join(t, leftover)):
            os.remove(os.path.join(t, leftover))

    # a fresh cache with one file of the same name already there
    b = os.path.join(t, "b")
    os.makedirs(os.path.join(b, "artifacts"))
    with open(os.path.join(b, "artifacts", hexname(1000) + ".olean"), "wb") as f:
        f.write(b"mine")
    one = ["artifacts/" + hexname(1000) + ".olean"]
    refusals = {
        "another pull request": ("124", REPO, HEAD, "78", "77"),
        "the same number in another repository": ("123", "TauCetiProject/TauCeti", HEAD, "78", "77"),
        "another head commit": ("123", REPO, OTHER, "78", "77"),
        "packed by another run than the one named": ("123", REPO, HEAD, "78", "76"),
        "this run itself": ("123", REPO, HEAD, "77", "77"),
        "a malformed head": ("123", REPO, HEAD[:39], "78", "77"),
        "a malformed run": ("123", REPO, HEAD, "78", "x"),
    }
    for why, bad in refusals.items():
        check("refused: " + why, run(vkeep.take, p, b, *bad)[0] == 1 and tree(b) == one)
    check("refused: a cache folder that is not there", run(vkeep.take, p, os.path.join(t, "nowhere"), "123", REPO, HEAD, "78", "77")[0] == 1 and not os.path.exists(os.path.join(t, "nowhere")))
    code, said = run(vkeep.take, p, b, "123", REPO, HEAD, "78", "77")
    check("take ends with 0", code == 0 and said[0] == "5" and said[1] == "9" and said[4] == "0")
    check("a file of the cache is never replaced", open(os.path.join(b, "artifacts", hexname(1000) + ".olean"), "rb").read() == b"mine")
    check("the other files are the packed ones", open(os.path.join(b, "artifacts", hexname(1001) + ".olean"), "rb").read() == b"olean 1" * 50)
    check("mappings as packed", json.load(open(os.path.join(b, "outputs", "TauCeti", hexname(3) + ".json")))["data"]["o"] == hexname(1003) + ".olean")
    check("no temporary file is left", not any(".kept-" in n for n in tree(b)) and len(tree(b)) == 15)
    code, said = run(vkeep.take, p, b, "123", REPO, HEAD, "78", "77")
    check("a second take changes nothing", code == 0 and said[:2] == ["0", "0"] and len(tree(b)) == 15)
    # what take has put into a cache is packed again by that part, for a third one
    code, said = run(vkeep.pack, b, os.path.join(t, "p2"), "123", REPO, HEAD, "78", "600")
    check("a cache that took a pack packs it again", code == 0 and said[0] == "5")

    def craft(name, members, label=None):
        path = os.path.join(t, name)
        label = label or f"kept 1\nhead {HEAD}\npr 123\nrepo {REPO}\nrun 77\ntime {int(time.time())}\n"
        with tarfile.open(path, "w") as tar:
            for n, data, kind in [("KEPT", label.encode(), tarfile.REGTYPE), *members]:
                info = tarfile.TarInfo(n)
                info.type, info.size = kind, len(data) if kind == tarfile.REGTYPE else 0
                if kind in (tarfile.SYMTYPE, tarfile.LNKTYPE):
                    info.linkname = "/etc/passwd"
                tar.addfile(info, io.BytesIO(data) if kind == tarfile.REGTYPE else None)
        return path
    good = ("artifacts/" + hexname(1) + ".olean", b"x", tarfile.REGTYPE)
    odd = [
        [good, ("artifacts/../evil", b"x", tarfile.REGTYPE)],
        [good, ("artifacts/" + hexname(2) + ".sh", b"x", tarfile.REGTYPE)],
        [good, ("artifacts/" + hexname(2) + ".ltar", b"x", tarfile.REGTYPE)],
        [good, ("outputs/Mathlib/" + hexname(2) + ".json", b"{}", tarfile.REGTYPE)],
        [good, ("revisions/TauCeti/" + "c" * 40 + ".jsonl", b"{}", tarfile.REGTYPE)],
        [good, ("artifacts/" + hexname(2) + ".olean", b"", tarfile.SYMTYPE)],
        [good, ("artifacts/" + hexname(2) + ".olean", b"", tarfile.LNKTYPE)],
        [good, ("artifacts/" + hexname(2) + ".olean", b"", tarfile.DIRTYPE)],
        [good, ("/abs.olean", b"x", tarfile.REGTYPE)],
        [good, ("outputs/TauCeti/../../" + hexname(2) + ".json", b"{}", tarfile.REGTYPE)],
        [good, good],
        [],
    ]
    for i, members in enumerate(odd):
        c = os.path.join(t, "c%d" % i)
        os.makedirs(c)
        check("odd pack %d is refused before any file is written" % i, run(vkeep.take, craft("odd%d" % i, members), c, "123", REPO, HEAD, "78", "77")[0] == 1 and tree(c) == [])
    c = os.path.join(t, "old")
    os.makedirs(c)
    old = f"kept 1\nhead {HEAD}\npr 123\nrepo {REPO}\nrun 77\ntime {int(time.time()) - 2 * 86400 - 60}\n"
    check("a pack older than two days is refused", run(vkeep.take, craft("oldp", [good], old), c, "123", REPO, HEAD, "78", "77")[0] == 1 and tree(c) == [])
    young = f"kept 1\nhead {HEAD}\npr 123\nrepo {REPO}\nrun 77\ntime {int(time.time()) + 4000}\n"
    check("a pack from the future is refused", run(vkeep.take, craft("youngp", [good], young), c, "123", REPO, HEAD, "78", "77")[0] == 1 and tree(c) == [])
    check("a pack without a label is refused", run(vkeep.take, craft("nolabel", [good], "hello\n"), c, "123", REPO, HEAD, "78", "77")[0] == 1 and tree(c) == [])
    warm = f"warm 1\nhead {HEAD}\npr 123\nforge github\nrun 77\ntime {int(time.time())}\n"
    check("a pack of a repair lane (worker/warm.py) is refused", run(vkeep.take, craft("warmp", [good], warm), c, "123", REPO, HEAD, "78", "77")[0] == 1 and tree(c) == [])
    # a mapping whose file is not in the pack, and one that names an archive, are passed over
    m1 = ("outputs/TauCeti/" + hexname(5) + ".json", json.dumps({"data": {"o": hexname(77) + ".olean"}}).encode(), tarfile.REGTYPE)
    m2 = ("outputs/TauCeti/" + hexname(6) + ".json", json.dumps({"data": {"l": hexname(1) + ".ltar", "o": hexname(1) + ".olean"}}).encode(), tarfile.REGTYPE)
    m3 = ("outputs/TauCeti/" + hexname(7) + ".json", json.dumps({"data": {"o": hexname(1) + ".olean"}}).encode(), tarfile.REGTYPE)
    c = os.path.join(t, "m")
    os.makedirs(c)
    code, said = run(vkeep.take, craft("maps", [good, m1, m2, m3]), c, "123", REPO, HEAD, "78", "77")
    check("mappings without their files are passed over", code == 0 and said[0] == "1" and said[4] == "2" and tree(c) == ["artifacts/" + hexname(1) + ".olean", "outputs/TauCeti/" + hexname(7) + ".json"])
    check("a broken pack is not used", run(vkeep.take, a, c, "123", REPO, HEAD, "78", "77")[0] == 1)
print("test_vkeep: %d checks passed" % ok)
