# warm.py: kept build outputs (see the header of .github/workflows/tc-worker.yml). Two things, both without any of the job's secrets:
#
#   pack <store> <new pack> <pull request> <forge> <head the repair began from> <run id>
#       packs what Lake itself has compiled in one repair lane's own store of build files: every mapping
#       outputs/TauCeti/<input hash>.json that names build files and no archive (.ltar) among them (a module compiled on
#       this machine, not one unpacked from the project's published files) together with the files in artifacts/ that it
#       names, and only if all of them are there. Each mapping stands in the pack behind its files. Nothing else goes in: no archive, no file of
#       another package, no link. Any part of such a pack is sound, so a pack that reaches its size or its time simply ends.
#       Exit 0 = packed, and one line "<modules> <files> <MB unpacked> <MB packed> <modules left out>" is printed;
#       3 = fewer than MIN compiled modules, nothing is written; anything else = failed, nothing is left behind.
#   take <pack> <store> <pull request> <forge> <head of the pull request now> <run id>
#       puts a pack of an earlier repair into a store, but only if it is for this pull request on this server, was made
#       against exactly this head commit, is younger than 24 hours and comes from another run. The whole pack is read once
#       before a single file is written: regular files only, with exactly the two kinds of names above; anything else
#       refuses the pack. No file of the store is ever replaced, every file appears under its name only when it is
#       complete, and a mapping is written only when every file it names is in the store.
#       Exit 0 = done, and one line "<modules> <files> <MB> <minutes since the pack> <mappings passed over>" is printed;
#       anything else = not used.
#
# Lake finds a module's outputs by the hash of its inputs (its source, the outputs of its imports, the toolchain and the
# options). A mapping from another machine is therefore used only for a module whose inputs are the same to the byte, and
# for every other module it is never looked at.
import io, json, os, re, stat, subprocess, sys, tarfile, time

MIN = 200                                   # compiled modules below which a pack is not worth its transfer
PACKED, SECONDS = 1800 * 1024 * 1024, 240   # a pack ends at this size (one file of a release: under 2 GB) or after this time
RAW, ONE, MAP, MANY = 60 * 1024 ** 3, 2 * 1024 ** 3, 64 * 1024, 2_000_000    # take: bytes in all, of one file, of one mapping; entries
DAY = 86400
PACKAGE = "TauCeti"
PACKER = ["zstd", "-3", "-T0", "-q", "-c"]
UNPACKER = ["zstd", "-d", "-q", "-c"]
SHA = re.compile(r"[0-9a-f]{40,64}")
KEY = re.compile(r"[0-9a-f]{16}\.json")
FILE = re.compile(r"[0-9a-f]{16}\.(?:olean(?:\.server|\.private)?|ilean|ir(?:\.sig)?|c|bc|o)")
# any name of a build file that a mapping mentions, whatever key holds it (as the official worker's lake_prune.py reads them)
NAMES = re.compile(r"[0-9a-f]{16}\.(?:ltar|olean(?:\.server|\.private)?|ilean|ir(?:\.sig)?|c|bc|o)\b")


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


def local(text):
    """the build files a mapping names if Lake compiled them here (it names no archive), else None"""
    try:
        whole = json.loads(text)
    except ValueError:
        return None
    if not isinstance(whole, dict):
        return None
    data = whole.get("data", whole)
    if isinstance(data, dict) and "l" in data:      # the archive that a restore from the project's files records
        return None
    names = set(NAMES.findall(text))
    if not names or not all(FILE.fullmatch(name) for name in names):
        return None
    return sorted(names)


def compiled(store):
    """[(time, mapping name, text, [build file, ...])] of the modules compiled in this store, oldest first"""
    outputs, artifacts = folder(store, "outputs", PACKAGE), folder(store, "artifacts")
    found = []
    if not outputs or not artifacts:
        return found
    with os.scandir(outputs) as entries:
        for entry in entries:
            if not KEY.fullmatch(entry.name) or plain(entry.path, MAP) is None:
                continue
            try:
                with open(entry.path, encoding="utf-8") as f:
                    text = f.read(MAP + 1)
                when = os.lstat(entry.path).st_mtime
            except (OSError, UnicodeDecodeError):
                continue
            names = local(text)
            if names and all(plain(os.path.join(artifacts, name), ONE) is not None for name in names):
                found.append((when, entry.name, text, names))
    found.sort()
    return found


def pack(store, out, pr, forge, head, run):
    store = os.path.realpath(store)
    if not SHA.fullmatch(head) or not re.fullmatch(r"[0-9]{1,7}", pr) or forge not in ("github", "project"):
        return 1
    found = compiled(store)
    if len(found) < MIN:
        return 3
    part, began, done, raw, left = out + ".part", time.time(), set(), 0, 0
    label = f"warm 1\nhead {head}\npr {pr}\nforge {forge}\nrun {run}\ntime {int(began)}\n".encode()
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
                    add("WARM", len(label), io.BytesIO(label))
                    for i, (_, key, text, names) in enumerate(found):
                        if i % 100 == 0 and (time.time() - began > SECONDS or os.path.getsize(part) > PACKED):
                            left = len(found) - i
                            break
                        for name in names:
                            if name in done:
                                continue
                            with open(os.path.join(store, "artifacts", name), "rb") as f:
                                size = os.fstat(f.fileno()).st_size
                                add("artifacts/" + name, size, f)
                            done.add(name)
                            raw += size
                        data = text.encode("utf-8")
                        add(f"outputs/{PACKAGE}/{key}", len(data), io.BytesIO(data))
                        modules += 1
            finally:
                proc.stdin.close()
                code = proc.wait()
        if code or modules < MIN:
            os.remove(part)
            return 1 if code else 3
        os.replace(part, out)
    except Exception:
        try:
            os.remove(part)
        except OSError:
            pass
        raise
    print(f"{modules} {len(done)} {raw // 1048576 + 1} {os.path.getsize(out) // 1048576 + 1} {left}")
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


def take(src, store, pr, forge, head, run):
    if not SHA.fullmatch(head) or plain(src, PACKED + 256 * 1024 * 1024) is None:
        return 1
    store = os.path.realpath(store)
    # first reading: every entry is one of the two kinds, and the label is for this repair
    seen, total, age = set(), 0, None
    for tar, member in members(src):
        name = member.name
        if member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE) or member.size < 0 or name in seen:
            return 1
        if not seen:
            if name != "WARM" or member.size > 2000:
                return 1
            lines = tar.extractfile(member).read(2000).decode("ascii", "replace").split("\n")
            said = dict(line.split(" ", 1) for line in lines[1:] if " " in line)
            if lines[0] != "warm 1" or not re.fullmatch(r"[0-9]{9,11}", said.get("time", "")):
                return 1
            age = time.time() - int(said["time"])
            # for this pull request on this server, against exactly the head of now, younger than a day, from another run
            if said.get("head") != head or said.get("pr") != pr or said.get("forge") != forge or not -300 <= age < DAY or said.get("run") == run:
                return 1
        elif name.startswith("artifacts/") and FILE.fullmatch(name[10:]):
            if member.size > ONE:
                return 1
        elif name.startswith(f"outputs/{PACKAGE}/") and KEY.fullmatch(name[len(PACKAGE) + 9:]):
            if member.size > MAP:
                return 1
        else:
            return 1
        seen.add(name)
        total += member.size
        if total > RAW or len(seen) > MANY:
            return 1
    if age is None or len(seen) < 2:
        return 1
    # second reading: the files, then each mapping whose files are all there
    for parts in (("artifacts",), ("outputs",), ("outputs", PACKAGE)):
        path = os.path.join(store, *parts)
        if not os.path.exists(path):
            os.mkdir(path)
        if not folder(store, *parts):
            return 1
    artifacts, outputs = os.path.join(store, "artifacts"), os.path.join(store, "outputs", PACKAGE)
    modules = files = size = passed = 0

    def put(tar, member, path):
        temp = os.path.join(os.path.dirname(path), f".warm-{os.getpid()}.tmp")
        source = tar.extractfile(member)
        with open(temp, "wb") as out:
            while True:
                block = source.read(1 << 20)
                if not block:
                    break
                out.write(block)
        if os.path.lexists(path):       # never a file of the store replaced
            os.remove(temp)
            return False
        os.rename(temp, path)
        return True

    for tar, member in members(src):
        name = member.name
        if name not in seen:
            return 1                    # not the pack that was read first
        if name.startswith("artifacts/"):
            path = os.path.join(artifacts, name[10:])
            if not os.path.lexists(path) and put(tar, member, path):
                files += 1
                size += member.size
        elif name.startswith("outputs/"):
            path = os.path.join(outputs, name[len(PACKAGE) + 9:])
            if os.path.lexists(path):
                continue
            text = tar.extractfile(member).read(MAP + 1).decode("utf-8", "replace")
            names = local(text)
            if not names or any(plain(os.path.join(artifacts, n), ONE) is None for n in names):
                passed += 1
                continue
            temp = os.path.join(outputs, f".warm-{os.getpid()}.tmp")
            with open(temp, "w", encoding="utf-8") as out:
                out.write(text)
            os.rename(temp, path)
            modules += 1
    print(f"{modules} {files} {size // 1048576 + 1} {int(max(age, 0)) // 60} {passed}")
    return 0


if __name__ == "__main__":
    try:
        if sys.argv[1] == "pack" and len(sys.argv) == 8:
            code = pack(*sys.argv[2:8])
        elif sys.argv[1] == "take" and len(sys.argv) == 8:
            code = take(*sys.argv[2:8])
        else:
            code = 2
    except Exception:      # an odd pack, an unreadable store: nothing is stored or used, and nobody is told more
        code = 1
    sys.exit(code)
