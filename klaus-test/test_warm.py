"""Tests of worker/warm.py without Lake and without zstd: made-up stores in temporary folders. Run: python3 -I klaus-test/test_warm.py"""
import importlib.util, io, json, os, sys, tarfile, tempfile, time

here = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("warm", os.path.join(here, "..", "worker", "warm.py"))
warm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(warm)
warm.PACKER = [sys.executable, "-I", "-c", "import sys,shutil; shutil.copyfileobj(sys.stdin.buffer, sys.stdout.buffer)"]
warm.UNPACKER = [sys.executable, "-I", "-c", "import sys,shutil; shutil.copyfileobj(open(sys.argv[1],'rb'), sys.stdout.buffer)"]
warm.MIN = 3
HEAD, OTHER = "a" * 40, "b" * 40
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
    code, said = run(warm.pack, a, p, "123", "project", HEAD, "77")
    check("pack ends with 0", code == 0 and said[:2] == ["5", "10"] and said[4] == "0")
    with tarfile.open(p) as tar:
        names = tar.getnames()
    check("the label comes first", names[0] == "WARM")
    check("only compiled modules are packed", len(names) == 16 and not any(".ltar" in n for n in names) and "outputs/TauCeti/%s.json" % hexname(201) not in names)
    check("each mapping stands behind its files", all(names.index("artifacts/" + hexname(1000 + i) + ".olean") < names.index("outputs/TauCeti/%s.json" % hexname(i)) for i in range(5)))
    check("no leftover beside the pack", sorted(os.listdir(t)) == ["a", "p.tar.zst"])
    # too few compiled modules: nothing is written
    warm.MIN = 6
    check("fewer than MIN modules: exit 3, no file", run(warm.pack, a, os.path.join(t, "q"), "123", "project", HEAD, "77")[0] == 3 and not os.path.exists(os.path.join(t, "q")))
    warm.MIN = 3
    check("a malformed head is refused", run(warm.pack, a, os.path.join(t, "q"), "123", "project", "zz", "77")[0] == 1)

    # a fresh store with one file of the same name already there
    b = os.path.join(t, "b")
    os.makedirs(os.path.join(b, "artifacts"))
    with open(os.path.join(b, "artifacts", hexname(1000) + ".olean"), "wb") as f:
        f.write(b"mine")
    for bad in (("124", "project", HEAD, "78"), ("123", "github", HEAD, "78"), ("123", "project", OTHER, "78"), ("123", "project", HEAD, "77")):
        check("refused for %s" % (bad,), run(warm.take, p, b, *bad)[0] == 1 and tree(b) == ["artifacts/" + hexname(1000) + ".olean"])
    code, said = run(warm.take, p, b, "123", "project", HEAD, "78")
    check("take ends with 0", code == 0 and said[0] == "5" and said[1] == "9" and said[4] == "0")
    check("a file of the store is never replaced", open(os.path.join(b, "artifacts", hexname(1000) + ".olean"), "rb").read() == b"mine")
    check("the other files are the packed ones", open(os.path.join(b, "artifacts", hexname(1001) + ".olean"), "rb").read() == b"olean 1" * 50)
    check("mappings as packed", json.load(open(os.path.join(b, "outputs", "TauCeti", hexname(3) + ".json")))["data"]["o"] == hexname(1003) + ".olean")
    check("no temporary file is left", not any(".warm-" in n for n in tree(b)) and len(tree(b)) == 15)
    code, said = run(warm.take, p, b, "123", "project", HEAD, "78")
    check("a second take changes nothing", code == 0 and said[:2] == ["0", "0"] and len(tree(b)) == 15)
    # what take has put into a store is packed again by the next repair
    code, said = run(warm.pack, b, os.path.join(t, "p2"), "123", "project", HEAD, "78")
    check("a store that took a pack packs it again", code == 0 and said[0] == "5")

    def craft(name, members, label=None):
        path = os.path.join(t, name)
        label = label or f"warm 1\nhead {HEAD}\npr 123\nforge project\nrun 77\ntime {int(time.time())}\n"
        with tarfile.open(path, "w") as tar:
            for n, data, kind in [("WARM", label.encode(), tarfile.REGTYPE), *members]:
                info = tarfile.TarInfo(n)
                info.type, info.size = kind, len(data) if kind == tarfile.REGTYPE else 0
                if kind == tarfile.SYMTYPE:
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
        [good, ("/abs.olean", b"x", tarfile.REGTYPE)],
        [good, good],
    ]
    for i, members in enumerate(odd):
        c = os.path.join(t, "c%d" % i)
        os.makedirs(c)
        check("odd pack %d is refused before any file is written" % i, run(warm.take, craft("odd%d" % i, members), c, "123", "project", HEAD, "78")[0] == 1 and tree(c) == [])
    c = os.path.join(t, "old")
    os.makedirs(c)
    old = f"warm 1\nhead {HEAD}\npr 123\nforge project\nrun 77\ntime {int(time.time()) - 90000}\n"
    check("a pack older than a day is refused", run(warm.take, craft("oldp", [good], old), c, "123", "project", HEAD, "78")[0] == 1 and tree(c) == [])
    check("a pack without a label is refused", run(warm.take, craft("nolabel", [good], "hello\n"), c, "123", "project", HEAD, "78")[0] == 1 and tree(c) == [])
    # a mapping whose file is not in the pack, and one that names an archive, are passed over
    m1 = ("outputs/TauCeti/" + hexname(5) + ".json", json.dumps({"data": {"o": hexname(77) + ".olean"}}).encode(), tarfile.REGTYPE)
    m2 = ("outputs/TauCeti/" + hexname(6) + ".json", json.dumps({"data": {"l": hexname(1) + ".ltar", "o": hexname(1) + ".olean"}}).encode(), tarfile.REGTYPE)
    m3 = ("outputs/TauCeti/" + hexname(7) + ".json", json.dumps({"data": {"o": hexname(1) + ".olean"}}).encode(), tarfile.REGTYPE)
    c = os.path.join(t, "m")
    os.makedirs(c)
    code, said = run(warm.take, craft("maps", [good, m1, m2, m3]), c, "123", "project", HEAD, "78")
    check("mappings without their files are passed over", code == 0 and said[0] == "1" and said[4] == "2" and tree(c) == ["artifacts/" + hexname(1) + ".olean", "outputs/TauCeti/" + hexname(7) + ".json"])
    check("a broken pack is not used", run(warm.take, a, c, "123", "project", HEAD, "78")[0] == 1)
print("test_warm: %d checks passed" % ok)
