"""fix.py: a stand-in build folder and Lake cache for the tests of worker/vkeep.py and worker/vkeep.sh.
  fix.py build <root> <compiled> [<published>]   root/build (.lake/build) and root/store (Lake's cache)
  fix.py tree <folder>                           the number of files below it
  fix.py zip <pack> <zip> [<member name>]        the artifact as GitHub hands it out"""
import json, os, sys, zipfile


def hexname(i):
    return f"{int(i):016x}"


def trace(dep, synthetic=False):
    return json.dumps({"schemaVersion": "2025-09-10", "depHash": dep, "inputs": [], "outputs": None, "log": [], "synthetic": synthetic})


def module(build, name, dep, exts=("olean", "olean.server", "olean.private", "ilean", "ir.sig", "ir", "c"), synthetic=False, extra=True):
    for ext in exts:
        top = ("ir",) if ext in ("c", "bc") else ("lib", "lean")
        path = os.path.join(build, *top, *name.split("/")) + "." + ext
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(f"{name} {ext} {dep}".encode())
        if extra:
            with open(path + ".hash", "w") as f:        # Lake's stored hash of the file: never packed
                f.write("0123456789abcdef")
    if extra:
        with open(os.path.join(build, "ir", *name.split("/")) + ".setup.json", "w") as f:
            f.write("{}")
    with open(os.path.join(build, "lib", "lean", *name.split("/")) + ".trace", "w") as f:
        f.write(trace(dep, synthetic))


def build(root, compiled, published=4):
    b, maps = os.path.join(root, "build"), os.path.join(root, "store", "outputs", "TauCeti")
    os.makedirs(maps)
    os.makedirs(os.path.join(root, "store", "artifacts"))
    for i in range(int(compiled)):                      # compiled here: no mapping in Lake's cache
        module(b, f"TauCeti/A/M{i}", hexname(i))
        if i % 5 == 0:
            with open(os.path.join(b, "lib", "lean", "TauCeti", "A", f"M{i}.ir.trace"), "w") as f:
                f.write(trace(hexname(5000 + i)))
    for i in range(int(published)):                     # unpacked from the project's files: Lake found them by a mapping
        module(b, f"TauCeti/B/P{i}", hexname(1000 + i))
        with open(os.path.join(maps, hexname(1000 + i) + ".json"), "w") as f:
            json.dump({"data": {"l": hexname(4000 + i) + ".ltar"}}, f)
    module(b, "TauCeti/B/Fetched", hexname(2000), synthetic=True)       # a trace written for a file from a cache
    module(b, "TauCeti/B/Archived", hexname(2001))                      # has an archive of its own
    with open(os.path.join(b, "ir", "TauCeti", "B", "Archived.ltar"), "w") as f:
        f.write("archive")
    module(b, "TauCeti/B/NoIlean", hexname(2002), exts=("olean", "c"))  # not complete
    module(b, "Mathlib/X", hexname(2003))                               # another library
    module(b, "TauCeti/B/Odd-name", hexname(2004))                      # a name the pack does not carry


def tree(folder):
    return sum(len(files) for _, _, files in os.walk(folder))


def zipit(pack, out, member="kept.tar.zst"):
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        z.write(pack, member)


if __name__ == "__main__":
    if sys.argv[1] == "build":
        build(*sys.argv[2:])
    elif sys.argv[1] == "tree":
        print(tree(sys.argv[2]))
    elif sys.argv[1] == "zip":
        zipit(*sys.argv[2:])
