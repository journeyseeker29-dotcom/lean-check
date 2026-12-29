"""Helpers of the bigbuild test (test branch only). stamp: prefix each line of stdin with the seconds since the start.
summary <log> <out>: Lake's job lines by kind. pick <checkout>: one module whose change makes Lake compile a moderate
number of modules again (the count of tc-verify.yml). common <a> <b>: modules named in both lists."""
import collections
import re
import subprocess
import sys
import time

JOB = re.compile(r"^\s*([\d.]+) \S+ \[(\d+)/(\d+)\] (\w+) (\S+)")


def stamp():
    t = time.monotonic()
    out = sys.stdout.buffer
    for line in sys.stdin.buffer:
        out.write(b"%8.1f " % (time.monotonic() - t) + line)
        out.flush()


def summary(log, out):
    kinds, first, last, built, tail, errors = collections.Counter(), {}, {}, [], "", []
    for line in open(log, encoding="utf-8", errors="replace"):
        m = JOB.match(line)
        if not m:
            if re.search(r"error", line) and len(errors) < 12:
                errors.append(line.rstrip()[:300])
            continue
        sec, n, total, kind, name = m.groups()
        kinds[kind] += 1
        first.setdefault(kind, sec)
        last[kind] = sec
        tail = f"[{n}/{total}] at {sec} s"
        if kind == "Built":
            built.append(name)
    for kind in sorted(kinds):
        print(f"bigbuild:   {kind}: {kinds[kind]} lines, first at {first[kind]} s, last at {last[kind]} s")
    print(f"bigbuild:   last job line {tail or 'none'}")
    for e in errors:
        print("bigbuild:   | " + e)
    open(out, "w").write("\n".join(sorted(set(built))) + "\n")


def pick(root):
    def git(*a):
        return subprocess.run(["git", "-C", root, *a], capture_output=True, text=True, check=True).stdout
    pub, every = collections.defaultdict(set), collections.defaultdict(set)
    files = {}
    for l in git("grep", "-E", r"^(public )?(meta )?import (all )?TauCeti", "HEAD", "--", "TauCeti").splitlines():
        _, f, x = l.split(":", 2)
        m, x = f[:-5].replace("/", "."), re.sub(r"\s*--.*", "", x)
        files[m] = f
        every[x.split()[-1]].add(m)
        if x.startswith("public"):
            pub[x.split()[-1]].add(m)

    def count(mod):
        seen, todo = {mod}, [mod]
        while todo:
            for y in pub[todo.pop()] - seen:
                seen.add(y)
                todo.append(y)
        return len(seen.union(*(every[y] for y in seen)))
    best = None
    for mod in sorted(files):
        if not (mod.startswith("TauCeti.Algebra.") or mod.startswith("TauCeti.Data.") or mod.startswith("TauCeti.Order.")):
            continue
        n = count(mod)
        if 150 <= n <= 400:
            text = open(f"{root}/{files[mod]}", encoding="utf-8").read()
            if re.search(r"^module\s*$", text, re.M) and (best is None or n > best[0]):
                best = (n, mod, files[mod])
                if n >= 300:
                    break
    if best is None:
        sys.exit("no module with 150-400 modules to compile again")
    print(f"{best[2]} {best[1]} {best[0]}")


def targets(root, mod, n):
    """the first n modules to compile again after a change of `mod`: `mod`, then its importers level by level"""
    every = collections.defaultdict(set)
    out = subprocess.run(["git", "-C", root, "grep", "-E", r"^(public )?(meta )?import (all )?TauCeti", "HEAD", "--", "TauCeti"],
                         capture_output=True, text=True, check=True).stdout
    for l in out.splitlines():
        _, f, x = l.split(":", 2)
        every[re.sub(r"\s*--.*", "", x).split()[-1]].add(f[:-5].replace("/", "."))
    seen, level = [mod], [mod]
    while level and len(seen) < int(n):
        level = sorted({y for x in level for y in every[x]} - set(seen))
        seen += level
    print("\n".join(seen[:int(n)]))


def common(a, b):
    x = set(open(a).read().split())
    y = set(open(b).read().split())
    print(f"bigbuild:   compiled in the first build {len(x)}, in the second {len(y)}, in both {len(x & y)}")
    for name in sorted(x & y)[:8]:
        print("bigbuild:   | compiled twice: " + name)


if __name__ == "__main__":
    dict(stamp=stamp, summary=summary, pick=pick, common=common, targets=targets)[sys.argv[1]](*sys.argv[2:])
