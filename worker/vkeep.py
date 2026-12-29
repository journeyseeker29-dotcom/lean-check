# vkeep.py: build outputs kept from one part of a full verification to the next (see the header of
# .github/workflows/tc-verify.yml, "resume"). Two things, both without any login and without a network:
#
#   pack <build folder> <Lake's cache> <new pack> <pull request> <its repository> <head commit> <run id> <seconds>
#       packs the modules of the library that Lake itself has compiled in this build folder (.lake/build of the
#       checkout): every module with a trace file lib/lean/TauCeti/.../<Module>.trace for whose input hash Lake's
#       cache holds no mapping outputs/TauCeti/<input hash>.json. (A module that Lake did not compile was found
#       through exactly that mapping, and its trace names the same hash; so the others are the ones compiled here.)
#       Of each such module its build files (.olean, .olean.server, .olean.private, .ilean, .ir.sig, .ir, and .c, .bc
#       in ir/) go in, then its traces, the module's own trace last. Nothing else goes in: no stored hash, no archive,
#       no link, no file of another library. Any part of such a pack is sound, so a pack that reaches its size or its
#       time simply ends (oldest modules first).
#       Exit 0 = packed, and one line "<modules> <files> <MB unpacked> <MB packed> <modules left out> <modules with a
#       trace>" is printed; 3 = fewer than MIN compiled modules, nothing is written ("<compiled> <with a trace>" is
#       printed); anything else = failed or an unknown state, nothing is left behind.
#   take <pack> <build folder> <pull request> <its repository> <head commit> <run id> <run id of the earlier part>
#       puts the pack of an earlier part into the build folder, but only if its label says: this pull request of this
#       repository, exactly this head commit, packed by the run that was named, less than two days ago, and that run is
#       not this one. The whole pack is read once before a single file is written: regular files only, with exactly the
#       names above, module by module with the module's trace last; anything else refuses the pack. No file of the
#       build folder is ever replaced: a module of which any file is already there is passed over as a whole. Every
#       file appears under its name only when it is complete, and a module gets its trace only when all its files are
#       there.
#       Exit 0 = done, and one line "<modules> <files> <MB> <minutes since the pack> <modules passed over>" is printed;
#       anything else = not used.
#
# Lake decides by the trace: it takes a module as built only if the input hash in the trace is the hash of the module's
# inputs now (its source, the outputs of its imports, the toolchain and the options), and it computes the hashes of the
# files themselves again. This is the rerun on the same machine that the verifier itself recommends at its deadline
# ("Outputs already built are kept: rerun the verify to continue"), carried to a second machine. For every module whose
# hash differs the trace is worth nothing and Lake builds the module again.
import io, json, os, re, stat, subprocess, sys, tarfile, time

MIN = 20                                    # compiled modules below which a pack is not worth its transfer
PACKED, SECONDS = 3500 * 1024 * 1024, 900   # a pack ends at this size or after this time (the caller may give less time)
RAW, ONE, TRACE, MANY = 60 * 1024 ** 3, 2 * 1024 ** 3, 8 * 1024 * 1024, 2_000_000   # take: bytes in all, of one file, of one trace; entries
DAYS = 2 * 86400
LIBRARY = "TauCeti"                         # the library whose modules are kept, and the name of its mappings in Lake's cache
PACKER = ["zstd", "-3", "-T0", "-q", "-c"]
UNPACKER = ["zstd", "-d", "-q", "-c"]
SHA = re.compile(r"[0-9a-f]{40}")
NUMBER = re.compile(r"[0-9]{1,7}")
REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}/[A-Za-z0-9_.-]{1,100}")
RUN = re.compile(r"[1-9][0-9]{0,19}")
HASH = re.compile(r"[0-9a-f]{16}")
PART = re.compile(r"[A-Za-z0-9_]{1,200}")
LIB = ("olean", "olean.server", "olean.private", "ilean", "ir.sig", "ir")      # in lib/lean, beside the traces
IR = ("c", "bc")                                                                # in ir
NEEDED = {"olean", "ilean", "trace"}
MODULE = LIBRARY + r"(?:/[A-Za-z0-9_]{1,200}){0,40}"
MEMBER = re.compile(rf"lib/lean/({MODULE})\.(olean(?:\.server|\.private)?|ilean|ir\.sig|ir|ir\.trace|trace)|ir/({MODULE})\.(c|bc)")


def plain(path, limit):
    """size of a regular file that is no link and not larger than `limit`, else None"""
    try:
        st = os.lstat(path)
    except OSError:
        return None
    return st.st_size if stat.S_ISREG(st.st_mode) and st.st_size <= limit else None


def folder(root, *parts):
    """the folder root/parts if it is a real folder inside root (no link on the way), else None"""
    path = os.path.join(root, *parts)
    return path if os.path.isdir(path) and os.path.realpath(path) == path else None


def traced(text):
    """the input hash of a trace file that a build wrote (not one written for a file fetched from a cache), else None"""
    try:
        whole = json.loads(text)
    except ValueError:
        return None
    if not isinstance(whole, dict) or whole.get("synthetic") is not False:
        return None
    dep = whole.get("depHash")
    return dep if isinstance(dep, str) and HASH.fullmatch(dep) else None


def read(path, limit):
    if plain(path, limit) is None:
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return f.read(limit + 1)
    except (OSError, UnicodeDecodeError):
        return None


def compiled(build, store):
    """([(time, module, [(name in the pack, path), ...])] oldest first, modules with a trace), or None in an unknown state"""
    lib, maps = folder(build, "lib", "lean"), folder(store, "outputs", LIBRARY)
    if not lib or not maps:
        return None
    found, seen = [], 0

    def module(name, trace):
        text = read(trace, TRACE)
        dep = traced(text) if text is not None else None
        if dep is None or os.path.lexists(os.path.join(maps, dep + ".json")):
            return                          # no trace of a build, or a module that Lake found through its cache
        if os.path.lexists(os.path.join(build, "ir", *name.split("/")) + ".ltar"):
            return
        files, has = [], {"trace"}
        for top, exts in (("lib/lean", LIB), ("ir", IR), ("lib/lean", ("ir.trace",))):
            for ext in exts:
                path = os.path.join(build, *top.split("/"), *name.split("/")) + "." + ext
                if os.path.lexists(path):
                    if plain(path, TRACE if ext == "ir.trace" else ONE) is None:
                        return
                    files.append((f"{top}/{name}.{ext}", path))
                    has.add(ext)
        if NEEDED <= has:
            found.append((os.lstat(trace).st_mtime, name, files + [(f"lib/lean/{name}.trace", trace)]))

    def scan(path, name):
        nonlocal seen
        with os.scandir(path) as entries:
            for entry in sorted(entries, key=lambda e: e.name):
                if entry.is_dir(follow_symlinks=False) and PART.fullmatch(entry.name):
                    scan(entry.path, f"{name}/{entry.name}")
                elif entry.name.endswith(".trace") and not entry.name.endswith(".ir.trace") and PART.fullmatch(entry.name[:-6]):
                    seen += 1
                    module(f"{name}/{entry.name[:-6]}", entry.path)

    if os.path.lexists(os.path.join(lib, LIBRARY + ".trace")):
        seen += 1
        module(LIBRARY, os.path.join(lib, LIBRARY + ".trace"))
    if folder(lib, LIBRARY):
        scan(os.path.join(lib, LIBRARY), LIBRARY)
    found.sort()
    return found, seen


def said_ok(pr, repo, head, *runs):
    return bool(NUMBER.fullmatch(pr) and REPO.fullmatch(repo) and SHA.fullmatch(head) and all(RUN.fullmatch(r) for r in runs))


def pack(build, store, out, pr, repo, head, run, seconds):
    build, store = os.path.realpath(build), os.path.realpath(store)
    if not said_ok(pr, repo, head, run) or not re.fullmatch(r"[0-9]{1,4}", seconds):
        return 1
    limit = min(int(seconds), SECONDS)
    state = compiled(build, store)
    if state is None:
        return 1
    found, seen = state
    if len(found) < MIN:
        print(f"{len(found)} {seen}")
        return 3
    part, began, files, raw, left = out + ".part", time.time(), 0, 0, 0
    label = f"kept 2\nhead {head}\npr {pr}\nrepo {repo}\nrun {run}\ntime {int(began)}\n".encode()
    try:
        with open(part, "wb") as target:
            proc = subprocess.Popen(PACKER, stdin=subprocess.PIPE, stdout=target)
            modules = 0
            try:
                with tarfile.open(fileobj=proc.stdin, mode="w|", format=tarfile.PAX_FORMAT) as tar:
                    def add(name, size, source):
                        info = tarfile.TarInfo(name)
                        info.size, info.mode = size, 0o644
                        tar.addfile(info, source)
                    add("KEPT", len(label), io.BytesIO(label))
                    for i, (_, _, members) in enumerate(found):
                        if i % 50 == 0 and (time.time() - began > limit or os.path.getsize(part) > PACKED):
                            left = len(found) - i
                            break
                        for name, path in members:
                            with open(path, "rb") as f:
                                size = os.fstat(f.fileno()).st_size
                                add(name, size, f)
                            files += 1
                            raw += size
                        modules += 1
            finally:
                proc.stdin.close()
                code = proc.wait()
        if code or modules < MIN:
            os.remove(part)
            return 1
        os.replace(part, out)
    except Exception:
        try:
            os.remove(part)
        except OSError:
            pass
        raise
    print(f"{modules} {files} {raw // 1048576 + 1} {os.path.getsize(out) // 1048576 + 1} {left} {seen}")
    return 0


def members(src):
    """the entries of a pack, one after the other, with the stream that holds them"""
    proc = subprocess.Popen([*UNPACKER, src], stdout=subprocess.PIPE)
    whole = False
    try:
        with tarfile.open(fileobj=proc.stdout, mode="r|") as tar:
            for member in tar:
                yield tar, member
        whole = True
    finally:
        proc.stdout.close()
        code = proc.wait()
    if whole and code:
        raise RuntimeError("the pack does not unpack")


def place(name):
    """(module, kind of file, path below the build folder) of a name in the pack, else None"""
    m = MEMBER.fullmatch(name)
    if not m:
        return None
    return (m.group(1) or m.group(3)), (m.group(2) or m.group(4)), name.split("/")


def take(src, build, pr, repo, head, run, earlier):
    if not said_ok(pr, repo, head, run, earlier) or run == earlier or plain(src, PACKED + 256 * 1024 * 1024) is None:
        return 1
    build = os.path.realpath(build)
    if not os.path.isdir(build):
        return 1
    # first reading: the label is for this verification, and every entry is a build file or a trace of a module of the
    # library, module by module, the module's own trace last
    seen, total, age, order, now = set(), 0, None, {}, None
    for tar, member in members(src):
        name = member.name
        if member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE) or member.size < 0 or name in seen:
            return 1
        if not seen:
            if name != "KEPT" or member.size > 2000:
                return 1
            lines = tar.extractfile(member).read(2000).decode("ascii", "replace").split("\n")
            said = dict(line.split(" ", 1) for line in lines[1:] if " " in line)
            if lines[0] != "kept 2" or not re.fullmatch(r"[0-9]{9,11}", said.get("time", "")):
                return 1
            age = time.time() - int(said["time"])
            # this pull request of this repository, exactly this head commit, packed by the run that was named, under two days ago
            if said.get("head") != head or said.get("pr") != pr or said.get("repo") != repo or said.get("run") != earlier or not -300 <= age < DAYS:
                return 1
        else:
            where = place(name)
            if not where:
                return 1
            module, kind, _ = where
            if member.size > (TRACE if kind.endswith("trace") else ONE):
                return 1
            if module != now:
                if module in order or (now is not None and order[now][-1] != "trace"):
                    return 1
                now, order[module] = module, []
            if order[module] and order[module][-1].endswith("trace") and not (order[module][-1] == "ir.trace" and kind == "trace"):
                return 1                    # nothing of a module comes after its traces
            order[module].append(kind)
        seen.add(name)
        total += member.size
        if total > RAW or len(seen) > MANY:
            return 1
    if age is None or not order or any(not NEEDED <= set(kinds) or kinds[-1] != "trace" for kinds in order.values()):
        return 1
    # second reading: module by module, the files and then the traces; a module of which anything is there already is passed over
    modules = files = size = passed = 0
    state = {}                              # module -> True while all its files have been written

    def target(parts, make=False):
        path = os.path.join(build, *parts)
        if make:                            # its folder, and no link on the way to it
            parent = os.path.dirname(path)
            os.makedirs(parent, exist_ok=True)
            if os.path.realpath(parent) != parent:
                return None
        return path

    def put(source, path, limit):
        temp = os.path.join(os.path.dirname(path), f".kept-{os.getpid()}.tmp")
        try:
            with open(temp, "wb") as out:
                left = limit
                while True:
                    block = source.read(min(1 << 20, left + 1))
                    if not block:
                        break
                    left -= len(block)
                    if left < 0:
                        return False
                    out.write(block)
            try:
                os.link(temp, path)         # never a file of the build folder replaced
            except FileExistsError:
                return False
            return True
        finally:
            try:
                os.remove(temp)
            except OSError:
                pass

    for tar, member in members(src):
        name = member.name
        if name not in seen:
            return 1                        # not the pack that was read first
        if name == "KEPT":
            continue
        module, kind, parts = place(name)
        if module not in state:
            names = [f"ir/{module}.{k}" if k in IR else f"lib/lean/{module}.{k}" for k in order[module]]
            state[module] = not any(os.path.lexists(target(n.split("/"))) for n in names)
            if not state[module]:
                passed += 1
        if not state[module]:
            continue
        path = target(parts, make=True)
        if path is None:
            ok = False
        elif kind.endswith("trace"):
            text = tar.extractfile(member).read(TRACE + 1)
            ok = len(text) <= TRACE and (kind != "trace" or traced(text.decode("utf-8", "replace")) is not None)
            ok = ok and put(io.BytesIO(text), path, TRACE)
        else:
            ok = put(tar.extractfile(member), path, ONE)
            if ok:
                files += 1
                size += member.size
        if not ok:
            state[module] = False           # the module stays without its trace: Lake builds it
            passed += 1
        elif kind == "trace":
            modules += 1
    print(f"{modules} {files} {size // 1048576 + 1} {int(max(age, 0)) // 60} {passed}")
    return 0


def main(argv):
    try:
        if argv[1] == "pack" and len(argv) == 10:
            return pack(*argv[2:10])
        if argv[1] == "take" and len(argv) == 9:
            return take(*argv[2:9])
        return 2
    except Exception:      # an odd pack, an unreadable folder: nothing is stored or used, and nobody is told more
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
