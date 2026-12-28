# keepfix.py: kept repairs (see the header of .github/workflows/tc-worker.yml). Two things, both without any of the job's secrets:
#
#   pack <worker id> <work folder> <run id> <pull request> <forge> <head the repair began from>
#       packs what one repair lane has changed in its own checkout against the head commit of the pull request that its round
#       began from: only *.lean files and small *.md notes (committed on the branch, uncommitted, untracked). No folder that
#       begins with a dot (.git, .lake), no link, nothing outside the checkout. It reads git without taking its locks and
#       writes only into its work folder. A checkout that does not stand on that head (another pull request, a rebase) packs nothing.
#       Exit 0 = a new archive lies there (new.b64), 3 = nothing to save or nothing changed since the stored copy,
#       4 = larger than the limit, anything else = failed.
#   take <archive> <new folder> <pull request> <forge> <head of the pull request now> <run id>
#       unpacks an archive of an earlier repair, but only if it is for this pull request on this server, was written against
#       exactly this head commit, is younger than 24 hours and comes from another run. Regular files only, with plain relative
#       names (BASE, *.lean, *.md); anything else in the archive refuses the whole archive before a single file is written.
#       Exit 0 = unpacked, and one line "<files> <kB> <minutes since the copy>" is printed; anything else = not to be used.
import base64, glob, gzip, hashlib, io, os, re, stat, subprocess, sys, tarfile, time

LIMIT, NOTE, RAW, MANY = 2 * 1024 * 1024, 200 * 1024, 20 * 1024 * 1024, 300      # packed bytes, bytes of one note, bytes in all, files
DAY = 86400
DATA = os.path.join(os.path.expanduser("~"), ".local", "share", "tauceti")
SHA = re.compile(r"[0-9a-f]{40,64}")


def git(co, *args):
    r = subprocess.run(["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", co, *args], capture_output=True, timeout=60)
    if r.returncode:
        raise RuntimeError(args[0])
    return r.stdout


def work(co, start):
    """(newest change, head, branch, {name: content}) of one checkout that stands on the commit `start`"""
    root = os.path.realpath(co)
    git(co, "merge-base", "--is-ancestor", start, "HEAD")
    spec = ["--", "*.lean", "*.md"]
    names = git(co, "diff", "--name-only", "--no-renames", "-z", start, *spec)
    names += git(co, "ls-files", "--others", "--exclude-standard", "--exclude=.lake", "-z", *spec)
    files, newest = {}, 0
    for raw in sorted(set(names.split(b"\0"))):
        try:
            name = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        parts = name.split("/")
        if not name.endswith((".lean", ".md")) or not re.fullmatch(r"[^\x00-\x1f\\:]+", name):
            continue
        if any(p in ("", "..") or p.startswith(".") for p in parts) or name == "BASE":
            continue
        path = os.path.join(root, *parts)
        try:
            st = os.lstat(path)
            # a regular file, and no folder on the way to it is a link
            if not stat.S_ISREG(st.st_mode) or os.path.normcase(os.path.realpath(path)) != os.path.normcase(path):
                continue
            if name.endswith(".md") and st.st_size > NOTE:
                continue
            with open(path, "rb") as f:
                files[name] = f.read(RAW + 1)
        except OSError:
            continue
        newest = max(newest, st.st_mtime)
    head = git(co, "rev-parse", "HEAD").decode().strip()
    branch = git(co, "rev-parse", "--abbrev-ref", "HEAD").decode().strip()
    return newest, head, branch, files


def pack(wid, out, run, pr, forge, start):
    def saved(name):
        try:
            with open(os.path.join(out, name), encoding="ascii") as f:
                return f.read().strip()
        except (OSError, ValueError):
            return ""

    def save(name, text):
        with open(os.path.join(out, name), "w", encoding="ascii", newline="\n") as f:
            f.write(text)

    if not (re.fullmatch(r"worker[0-9]{1,3}", wid) and re.fullmatch(r"[0-9]{1,7}", pr) and forge in ("github", "project")
            and SHA.fullmatch(start) and re.fullmatch(r"[0-9]{1,20}", run)):
        return 2
    # the worker's checkout, and its checkouts for other servers (the project's own server): the one changed last
    best = None
    for co in sorted(glob.glob(os.path.join(DATA, "checkouts", wid, "*"))) + sorted(glob.glob(os.path.join(DATA, "state", wid, "sources", "*", "checkout"))):
        if os.path.islink(co) or not os.path.isdir(co) or not os.path.lexists(os.path.join(co, ".git")):
            continue
        try:
            got = work(co, start)
        except (RuntimeError, OSError, subprocess.SubprocessError):
            continue
        if got[3] and (best is None or got[0] > best[0]):
            best = got
    if best is None:
        return 3
    _, head, branch, files = best
    os.makedirs(out, exist_ok=True)
    if len(files) > MANY or sum(len(data) for data in files.values()) > RAW:
        digest = hashlib.sha256(repr(sorted((name, len(data)) for name, data in files.items())).encode()).hexdigest()
        if saved("big") == digest:
            return 3
        save("big", digest)
        return 4
    # what the stored copy holds, without the time: an unchanged checkout is not stored again
    label = f"{start}\nhead {head}\nbranch {branch}\nrun {run}\nfiles {len(files)}\npr {pr}\nforge {forge}\nlane {wid}\n"
    digest = hashlib.sha256(repr((label, sorted((name, hashlib.sha256(data).hexdigest()) for name, data in files.items()))).encode()).hexdigest()
    if digest in (saved("sum"), saved("big")):
        return 3
    note = (label + f"time {int(time.time())}\n").encode()
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for name, data in [("BASE", note), *sorted(files.items())]:
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o644
            tar.addfile(info, io.BytesIO(data))
    packed = gzip.compress(buffer.getvalue(), 6, mtime=0)
    if len(packed) > LIMIT:
        save("big", digest)
        return 4
    save("new.b64", base64.b64encode(packed).decode("ascii"))
    save("new.sum", digest)
    save("new.txt", f"{len(files)} files, {len(packed) // 1024 + 1} kB")
    return 0


def take(src, dest, pr, forge, head, run):
    if os.path.getsize(src) > LIMIT + 1024 * 1024 or not SHA.fullmatch(head):
        return 1
    names, total = [], 0
    with tarfile.open(src, "r:gz") as tar:
        for member in tar:
            name = member.name
            if member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE):
                return 1      # an entry that is not a regular file
            if not re.fullmatch(r"[^\x00-\x1f\\:]+", name) or name.startswith("/") or os.path.isabs(name):
                return 1      # an absolute or malformed name
            if any(part in ("", ".", "..") or part.startswith(".") for part in name.split("/")):
                return 1      # an entry that leaves the folder or lies in a hidden folder
            if name != "BASE" and not name.endswith((".lean", ".md")):
                return 1      # neither a Lean file nor a note
            if name in names or any(other.startswith(name + "/") or name.startswith(other + "/") for other in names):
                return 1      # a name twice
            names.append(name)
            total += member.size
            if member.size < 0 or total > RAW or len(names) > MANY + 1:
                return 1
        if "BASE" not in names or len(names) < 2:
            return 1
        lines = tar.extractfile(tar.getmember("BASE")).read(2000).decode("ascii", "replace").split("\n")
        said = dict(line.split(" ", 1) for line in lines[1:] if " " in line)
        if not re.fullmatch(r"[0-9]{9,11}", said.get("time", "")):
            return 1      # no time of the copy
        age = time.time() - int(said["time"])
        # for this pull request on this server, against exactly the head of now, younger than a day, from another run
        if lines[0].strip() != head or said.get("pr") != pr or said.get("forge") != forge or not -300 <= age < DAY or said.get("run") == run:
            return 1
        root = os.path.realpath(dest)
        os.makedirs(root)
        for name in names:
            path = os.path.join(root, *name.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            if os.path.normcase(os.path.realpath(path)) != os.path.normcase(path):
                return 1
            data = tar.extractfile(tar.getmember(name)).read(RAW + 1)
            with open(path, "xb") as out:
                out.write(data)
    print(f"{len(names) - 1} {total // 1024 + 1} {int(max(age, 0)) // 60}")
    return 0


if __name__ == "__main__":
    try:
        if sys.argv[1] == "pack" and len(sys.argv) == 8:
            code = pack(*sys.argv[2:8])
        elif sys.argv[1] == "take" and len(sys.argv) == 8:
            code = take(*sys.argv[2:8])
        else:
            code = 2
    except Exception:      # an odd archive, an unreadable checkout: nothing is stored or handed over, and nobody is told more
        code = 1
    sys.exit(code)
