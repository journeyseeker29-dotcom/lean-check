#!/usr/bin/env python3
"""cost - pre-flight cost gate for Lean builds: which modules will be compiled, how long, refuse over the limit.

  python cost.py [--dir DIR] --cache local|present|none|base [--base REV] [--artifacts N]
                 [--kind local|runner] [--rate R] [--limit MIN] [--i-know] [--lint VALUE] [Module...]
      Prints ONE line `preflight: to_build=N closure=C ... estimate_min=X limit_min=45 -> OK|OVERRIDDEN|REFUSED: why`.
      exit 0 = go ahead, 7 = REFUSED. No modules (or a root module such as `TauCeti`) = the whole package.
      --cache  what is assumed to be built already:
               local    .olean in .lake/build that is not older than its source (this PC)
               present  .olean in .lake/build exists (runner after an Actions cache restore; checkout mtimes are new)
               none     nothing (a runner whose cache is not known from here: upper bound)
               base     everything at git revision --base (upstream's published outputs); rebuilt = files changed
                        since then + every module that imports them. Refused if that leaves less than 95 % of the
                        closure covered, or if the base is unknown - a cold build is never the fallback.
      --i-know overrides the time limit only (never the 95 % cover rule, never an unknown size, never a whole-package
               build over the limit with under 95 % of the package built already: cold whole-package = refused).

Used by `lk build` before every local or remote build (so by `precheck --build` too) and, as a copy, by the
lean-check workflow on the runner. tk-doctor FAILS when lean-check main does not hold this very file (and
tk/leancheck/build.yml as .github/workflows/build.yml): after any edit here, deploy both (TOOLS.md, Off-PC Lean
build). Standard library only.
Rate = modules per minute, measured: RATE_FILE holds the last runs (`update_rate` after each build).
"""
import json, math, os, re, subprocess, sys, time
from pathlib import Path

LIMIT_MIN = 45
MIN_COVER = 0.95
RC_REFUSED = 7
DEFAULT_RATE = {"runner": 85.0, "local": 40.0}  # modules/min, measured 12-15 (runner: 1523 in 18 min; local: lk logs)
RATE_FILE = Path(__file__).resolve().parent.parent / "ci-rate.json"
RATE_KEEP = 5            # the rate is modules/time summed over the last RATE_KEEP measured builds
RATE_MIN_MODULES = 30    # smaller builds measure start-up time, not the rate
RATE_MIN_S = 60
IMPORT_RE = re.compile(r"^(?:public\s+|private\s+)?(?:meta\s+)?import\s+(?:all\s+)?([^\s]+)", re.M)
BUILT_RE = re.compile(r"\[\d+/\d+\] Built \S+")


class Unknown(Exception):
    """The size of the build cannot be determined: the gate refuses."""


def canon(m):
    """Module name without «» quotes (lake wants FormalConjectures.OEIS.«350000»; the file is OEIS/350000.lean)."""
    return m.replace("«", "").replace("»", "")


def imports_of(root, m):
    """Imported names of module m, or None if m is not a .lean file of this repo."""
    try:
        with open(source(root, m), "rb") as fh:  # imports come first: the head of the file is enough
            return {canon(i) for i in
                    IMPORT_RE.findall(fh.read(16384).decode("utf-8", errors="replace").replace("\r\n", "\n"))}
    except OSError:
        return None


def graph(root):
    """{module: set(imported names)} for every .lean file of the repo: one `git grep` over the import lines
    (9 s for 65,000 files; opening each file from Python takes minutes on this PC), a file walk outside git."""
    root = Path(root)
    g = {}
    try:
        r = subprocess.run(["git", "-C", str(root), "grep", "-I", "--untracked", "-E",
                            r"^(public +|private +)?(meta +)?import ", "--", "*.lean"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
        names = subprocess.run(["git", "-C", str(root), "ls-files", "--cached", "--others", "--exclude-standard",
                                "--", "*.lean"], capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=600)
        ok = r.returncode in (0, 1) and names.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        ok = False
    if ok:
        for n in names.stdout.splitlines():
            if n.endswith(".lean"):
                g[n[:-5].replace("/", ".")] = set()
        for line in r.stdout.splitlines():
            f, _, text = line.partition(".lean:")
            m = IMPORT_RE.match(text)
            if m and f.replace("/", ".") in g:
                g[f.replace("/", ".")].add(canon(m.group(1)))
        return g
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if not x.startswith(".") and x not in ("lake-packages", "build")]
        for f in files:
            if f.endswith(".lean"):
                m = ".".join(Path(d, f).relative_to(root).with_suffix("").parts)
                g[m] = imports_of(root, m) or set()
    return g


def closure(root, mods):
    """{module: imports} for mods and everything of this repo they import, transitively. Reads only those files."""
    sub, todo = {}, list(mods)
    while todo:
        m = todo.pop()
        if m in sub:
            continue
        imps = imports_of(root, m)
        if imps is None:
            continue
        sub[m] = imps
        todo.extend(i for i in imps if i not in sub)
    return sub


def dependants(g, mods):
    """mods (those in g) and every module of this repo that imports them, transitively."""
    rev = {}
    for m, imps in g.items():
        for i in imps:
            rev.setdefault(i, []).append(m)
    seen, todo = set(), [m for m in mods if m in g]
    while todo:
        m = todo.pop()
        if m in seen:
            continue
        seen.add(m)
        todo.extend(rev.get(m, ()))
    return seen


def olean(root, m):
    return Path(root, ".lake", "build", "lib", "lean", *canon(m).split(".")).with_suffix(".olean")


def source(root, m):
    return Path(root, *canon(m).split(".")).with_suffix(".lean")


def changed_since(root, base):
    """Modules whose .lean file differs from revision `base` (committed, uncommitted or untracked)."""
    def g(*a):
        r = subprocess.run(["git", "-C", str(root), *a], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=300)
        if r.returncode != 0:
            raise Unknown(f"git {' '.join(a[:3])} failed: {(r.stderr.strip().splitlines() or ['?'])[-1][:200]}")
        return r.stdout
    if not base or not re.fullmatch(r"[0-9a-f]{7,40}", base):
        raise Unknown("the revision that the published outputs belong to is unknown")
    names = g("diff", "--name-only", base, "--", "*.lean").splitlines()
    names += g("ls-files", "--others", "--exclude-standard", "--", "*.lean").splitlines()
    return {n.strip()[:-5].replace("/", ".") for n in names if n.strip().endswith(".lean")}


def plan(root, mods, cache, base=None, g=None):
    """-> dict(closure=int, to_build=int, cover=float, cache=str, total=int or None). Raises Unknown.
    g: the full graph, if the caller has it; else the whole tree is scanned only when it is needed."""
    mods = [canon(m) for m in mods]
    whole = not mods
    if whole or cache == "base":
        g = graph(root) if g is None else g
        if not g:
            raise Unknown(f"no .lean files under {root}")
    missing = [m for m in mods if (m not in g if g is not None else not source(root, m).is_file())]
    if missing:
        raise Unknown(f"not a module of this repo: {' '.join(missing[:5])}")
    if whole:
        sub = g
    elif g is not None:
        sub, todo = {}, list(mods)
        while todo:
            m = todo.pop()
            if m in g and m not in sub:
                sub[m] = g[m]
                todo.extend(g[m])
    else:
        sub = closure(root, mods)
    c = set(sub)
    if cache == "none":
        todo = set(c)
    elif cache == "present":
        todo = {m for m in c if not olean(root, m).exists()}
    elif cache == "local":
        todo = set()
        for m in c:
            try:
                if olean(root, m).stat().st_mtime < source(root, m).stat().st_mtime:
                    todo.add(m)
            except OSError:
                todo.add(m)
    elif cache == "base":
        todo = changed_since(root, base)
    else:
        raise Unknown(f"unknown cache mode {cache!r}")
    todo = dependants(g if cache == "base" else sub, todo) & c   # whatever imports a rebuilt module is rebuilt too
    return {"closure": len(c), "to_build": len(todo), "cover": 1 - len(todo) / len(c) if c else 1.0,
            "cache": cache + (f"@{base[:10]}" if cache == "base" and base else ""),
            "total": len(g) if g is not None else None}


def load_rate(kind, path=None):
    """-> (modules per minute, where the number comes from)."""
    try:
        runs = json.loads(Path(path or RATE_FILE).read_text(encoding="utf-8"))[kind][-RATE_KEEP:]
        mods, secs = sum(r[0] for r in runs), sum(r[1] for r in runs)
        if mods > 0 and secs > 0:
            return mods / secs * 60, f"measured, last {len(runs)} build(s)"
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        pass
    return DEFAULT_RATE[kind], "default, measured 12-15"


def update_rate(kind, modules, seconds, path=None, note=""):
    """Record one measured build. -> the new rate, or None if the build is too small to measure a rate."""
    if kind not in DEFAULT_RATE or modules < RATE_MIN_MODULES or seconds < RATE_MIN_S:
        return None
    path = Path(path or RATE_FILE)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    runs = data.get(kind) if isinstance(data.get(kind), list) else []
    runs.append([int(modules), round(float(seconds)), time.strftime("%Y-%m-%d %H:%M"), note])
    data[kind] = runs[-RATE_KEEP:]
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return load_rate(kind, path)[0]


def count_built(text):
    return len(BUILT_RE.findall(text))


def sample_built(text):
    """Built count of a build log if it can serve as a rate sample, else 0: compiling must dominate. A warm
    whole-package build spends its minutes unpacking/replaying cached modules (60 Built among 70,155 Unpacked took
    372 s, run 49490326491); taken as a rate it would inflate every later estimate."""
    built = count_built(text)
    return built if built * 2 >= len(re.findall(r"\[\d+/\d+\] [A-Z][a-z]+ \S+", text)) else 0


def gate(root, mods, cache, kind="runner", base=None, rate=None, limit=LIMIT_MIN, i_know=False, artifacts=None,
         g=None, rate_path=None):
    """-> (ok, one line, info dict). Never raises: an unknown size is a refusal."""
    src = "given"
    if rate is None:
        rate, src = load_rate(kind, rate_path)
    try:
        if not rate > 0 or not math.isfinite(rate):  # also catches NaN
            raise Unknown(f"rate {rate!r} is not a positive number")
        p = plan(root, mods, cache, base, g)
    except Unknown as e:
        return False, f"preflight: size unknown -> REFUSED: {e}", {}
    est = p["to_build"] / rate
    line = (f"preflight: to_build={p['to_build']} closure={p['closure']} cache={p['cache']} "
            f"cover={p['cover'] * 100:.1f}% rate={rate:.3g}/min ({kind}, {src}) estimate_min={est:.1f} "
            f"limit_min={limit:g}")
    info = dict(p, est_min=est, rate=rate)
    if cache == "base":
        if artifacts is not None and artifacts < MIN_COVER * p["total"]:
            return False, (f"{line} -> REFUSED: the published outputs hold {artifacts} artifacts for {p['total']} modules "
                           f"(under {MIN_COVER:.0%}); a cold build is never the fallback"), info
        if p["cover"] < MIN_COVER:
            return False, (f"{line} -> REFUSED: the published outputs cover under {MIN_COVER:.0%} of the tree "
                           "(a widely imported file changed, or the branch is far from the published revision); "
                           "build the changed modules and their direct importers instead"), info
    if est > limit:
        if not mods and p["cover"] < MIN_COVER:   # 12-15, run 49471989439: 2 h cold whole-package build, infeasible
            return False, (f"{line} -> REFUSED: cold whole-package build (only {p['cover'] * 100:.1f}% of the package "
                           "is built or published already). Never run, here or on GitHub; --i-know does not apply. "
                           "Build the changed modules and their direct importers instead"), info
        if i_know:
            return True, f"{line} -> OVERRIDDEN (--i-know)", info
        return False, (f"{line} -> REFUSED: estimate over {limit:g} min. Narrow the build (fewer modules; "
                       "precheck --direct-importers / --no-importers) or pass --i-know"), info
    return True, f"{line} -> OK", info


def lint_gate(lint):
    """Workflow input `lint` -> (ok, line). Whole-package lint is refused up front; --i-know does not apply.
    Measured, run 49490326491 (2026-12-15): 10 min fetch + 6 min build, then the docstring scan over all
    ~70,000 modules failed at once (cannot allocate memory for an .olean; memory-mapping limit of the runner)."""
    names = [n for n in re.split(r"[\s,]+", (lint or "").strip()) if n]
    whole = [n for n in names if n.lower() == "all" or "." not in n]
    if whole:
        return False, (f"preflight: lint={' '.join(names)[:80]} -> REFUSED: whole-package lint ({whole[0]}) does not fit "
                       "on a standard GitHub runner: after a 16 min fetch and build the docstring scan could not load all "
                       "~70,000 modules (cannot allocate memory, memory-mapping limit; run 49490326491). Lint named modules instead (the changed modules and their "
                       "importers: lint='A.B C.D'); the full lint is the project's own CI. No override")
    return True, f"preflight: lint={len(names)} named module(s) -> OK"


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    if not a or a[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if a else 2

    def opt(name, default=None):
        if name in a:
            i = a.index(name)
            if i + 1 >= len(a):
                print(f"preflight: size unknown -> REFUSED: {name} needs a value")
                sys.exit(RC_REFUSED)
            v = a[i + 1]
            del a[i:i + 2]
            return v
        return default

    lint = opt("--lint")
    if lint is not None:
        ok, line = lint_gate(lint)
        if not ok or "--cache" not in a:   # `cost.py --lint VALUE` alone = the lint rule only
            print(line)
            return 0 if ok else RC_REFUSED
    root, cache, base, kind = opt("--dir", "."), opt("--cache"), opt("--base"), opt("--kind", "runner")
    try:
        rate = opt("--rate")
        rate = float(rate) if rate not in (None, "") else None
        limit = float(opt("--limit", LIMIT_MIN))
        artifacts = opt("--artifacts")
        artifacts = int(artifacts) if artifacts not in (None, "") else None
    except ValueError:
        print("preflight: size unknown -> REFUSED: --rate/--limit/--artifacts need numbers")
        return RC_REFUSED
    i_know = "--i-know" in a
    mods = [m for m in a if m != "--i-know"]
    if kind not in DEFAULT_RATE or any(m.startswith("-") for m in mods):
        print(f"preflight: size unknown -> REFUSED: bad arguments {mods!r} / --kind {kind!r}")
        return RC_REFUSED
    if any("." not in m for m in mods):
        mods = []  # a root module imports everything: the whole package
    ok, line, _ = gate(root, mods, cache, kind, base, rate, limit, i_know, artifacts)
    print(line)
    return 0 if ok else RC_REFUSED


if __name__ == "__main__":
    sys.exit(main())
