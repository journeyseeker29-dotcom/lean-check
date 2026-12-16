#!/usr/bin/env python3
"""audit.py - `lk audit` on a GitHub runner (lean-check build.yml, input `audit`). Standard library only.

  audit.py --parse [--modules "<build.yml modules input>"] "<audit input>"
        validate only (first step of the job, before the checkout): one line per audit, exit 0; bad input = exit 2
  audit.py [--dir DIR] [--log audit.log] [--modules "..."] [--timeout S] "<audit input>"
        run the audits in DIR (a built checkout; `lake env lean` on a generated file, as lk does)

Audit input = the argument lists of `lk audit`, `;` between two audits:
    <Module> <decl>... [--lint NS] [--allow-sorry] ; <Module> <decl>... ...
The checks are lk's (tk/lk.py: STANDARD_AXIOMS, AXIOMS_RE, NOAX_RE, audit_verdict are copied verbatim; a toolkit test
fails when they differ): `#print axioms` of every decl, only propext / Classical.choice / Quot.sound allowed
(--allow-sorry: sorryAx too), every decl must print its axiom line, `#lint in NS` must find 0 errors, lean exit 0.
Added on the runner (fail closed): every audited module must be named in the job's `modules` (the build made it
current; a restored cache alone could hold another branch's outputs), a root module / root lint name is refused
(whole package), each audit has a time limit.

Output (stdout and --log), machine-readable, one line per declaration:
    audit: PASS <Module> <decl> axioms=[...]
    audit: FAIL <Module> <decl> <reason>
    audit: PASS|FAIL <Module> #lint:<NS> ...
    audit: OK pass=N fail=0 audits=K seconds=S          (last line; exit 0)
    audit: FAILED pass=N fail=M audits=K seconds=S      (last line; exit 5)
A PASS line is printed only when the whole audit it belongs to is clean by lk's rule. Bad input: `audit: REFUSED
<why>`, exit 2, nothing run.
"""
import os, re, signal, subprocess, sys, tempfile, time
from pathlib import Path

TIMEOUT_S = 900          # per audit (one `lake env lean` call)
NAME = r"[\w.'!?«»]+"    # a module / declaration / namespace token (never starts with `-`, no spaces, no `;`)

# ---- copied verbatim from tk/lk.py (test: AuditRunner.test_rules_are_lk_rules) ----
STANDARD_AXIOMS = {"propext", "Classical.choice", "Quot.sound"}
AXIOMS_RE = re.compile(r"'([^\n]+?)' depends on axioms: \[([^\]]*)\]", re.S)
NOAX_RE = re.compile(r"'([^\n]+?)' does not depend on any axioms")


def audit_verdict(text, decls, allow_sorry=False):
    """Problems in `#print axioms` (+ #lint) output: non-standard axioms, missing axiom lines, lint errors."""
    ok_ax = STANDARD_AXIOMS | ({"sorryAx"} if allow_sorry else set())
    probs, seen = [], 0
    for name, axs in AXIOMS_RE.findall(text):
        seen += 1
        bad = [x for x in (y.strip() for y in axs.split(",")) if x and x not in ok_ax]
        if bad:
            probs.append(f"{name} uses non-standard axiom(s): {', '.join(bad)}")
    seen += len(NOAX_RE.findall(text))
    if seen < len(decls):
        probs.append(f"only {seen} of {len(decls)} declarations printed their axioms (unknown name / error?)")
    for n in re.findall(r"-- Found (\d+) errors?", text):
        if int(n) > 0:
            probs.append(f"#lint found {n} error(s)")
    return probs
# ---- end of the copy ----


class Refused(Exception):
    pass


def canon(m):
    return m.replace("«", "").replace("»", "")


def parse(text, modules=None):
    """Audit input -> [{"mod", "decls", "lint", "allow_sorry"}]. Raises Refused. Option handling as in lk.main."""
    audits = []
    parts = [p.split() for p in text.split(";")]
    parts = [p for p in parts if p]
    if not parts:
        raise Refused("the audit input names nothing")
    for rest in parts:
        shown = " ".join(rest)
        allow_sorry = "--allow-sorry" in rest
        rest = [x for x in rest if x != "--allow-sorry"]
        lint = None
        if "--lint" in rest:
            i = rest.index("--lint")
            if i + 1 >= len(rest):
                raise Refused(f"--lint needs a namespace: {shown}")
            lint = rest[i + 1]
            rest = rest[:i] + rest[i + 2:]
        if len(rest) < 2:
            raise Refused(f"an audit is `<Module> <decl>... [--lint NS] [--allow-sorry]`: {shown}")
        for x in rest + ([lint] if lint else []):
            if x.startswith("-") or not re.fullmatch(NAME, x):
                raise Refused(f"unusual name or unknown option {x!r} in: {shown}")
        mod, decls = rest[0], rest[1:]
        if mod.endswith(".lean") or "." not in mod:
            raise Refused(f"{mod!r} is a file path or a root module (whole package): name one module, e.g. Pkg.A.B")
        if lint and "." not in lint:
            raise Refused(f"--lint {lint}: a root name lints the whole package; name the module's namespace")
        audits.append({"mod": mod, "decls": decls, "lint": lint, "allow_sorry": allow_sorry})
    if modules is not None:
        names = [m for m in modules.split() if not m.startswith("-")]
        whole = not names or any("." not in m for m in names)
        built = {canon(m) for m in names}
        for a in audits:
            if not whole and canon(a["mod"]) not in built:
                raise Refused(f"{a['mod']} is audited but not in the job's `modules`: its compiled output could be a "
                              "restored cache of other code. Add it to `modules`")
    return audits


def source(a):
    """The Lean file lk audit writes (tk/lk.py main, `audit`)."""
    lines = [f"import {a['mod']}"] + (["import Batteries.Linter"] if a["lint"] else []) + \
            [f"#print axioms {d}" for d in a["decls"]] + ([f"#lint in {a['lint']}"] if a["lint"] else [])
    return "\n".join(lines) + "\n"


def run_lean(root, path, timeout):
    """`lake env lean <path>` in root -> (rc or None on timeout / start failure, output)."""
    try:
        p = subprocess.Popen(["lake", "env", "lean", str(path)], cwd=root, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                             start_new_session=(os.name != "nt"))
    except OSError as e:
        return None, f"lake did not start: {e}"
    try:
        out, _ = p.communicate(timeout=timeout)
        return p.returncode, out
    except subprocess.TimeoutExpired:
        try:
            if os.name != "nt":
                os.killpg(p.pid, signal.SIGKILL)
            else:
                p.kill()
        except OSError:
            pass
        out, _ = p.communicate()
        return None, (out or "") + f"\naudit: lean did not finish within {timeout} s (killed)"


def judge(a, rc, text, fname):
    """One audit's result -> [(ok, item, detail)], one per decl in order (+ one for the lint).
    ok only if the WHOLE audit is clean by lk's rule (lean exit 0 and audit_verdict finds nothing) and the decl has
    its own axiom line with allowed axioms only."""
    decls = a["decls"]
    ok_ax = STANDARD_AXIOMS | ({"sorryAx"} if a["allow_sorry"] else set())
    first = 2 + (1 if a["lint"] else 0)          # 1-based line of the first `#print axioms`
    errs = {}
    for m in re.finditer(re.escape(fname) + r":(\d+):\d+: error(?:\([^)\n]*\))?: ([^\n]*)", text):
        errs.setdefault(int(m.group(1)), m.group(2).strip())
    found = sorted([(m.start(), m.group(1), [x.strip() for x in m.group(2).split(",") if x.strip()])
                    for m in AXIOMS_RE.finditer(text)] +
                   [(m.start(), m.group(1), []) for m in NOAX_RE.finditer(text)])
    found = [(n, ax) for _, n, ax in found]
    own = {}                                      # decl index -> (printed name, axioms)
    live = [i for i in range(len(decls)) if (first + i) not in errs]
    if len(found) == len(live):                   # lean prints in file order
        own = dict(zip(live, found))
    else:                                         # counts differ: only an exact name is trusted
        for i in live:
            hit = [f for f in found if f[0] == decls[i]]
            if len(hit) == 1:
                own[i] = hit[0]
    probs = audit_verdict(text, decls, a["allow_sorry"])
    if rc is None:
        probs.insert(0, "lean gave no exit code (timeout or it did not start)")
    elif rc != 0:
        probs.insert(0, f"lean exit {rc}")
    rows = []
    for i, d in enumerate(decls):
        if (first + i) in errs:
            rows.append((False, d, f"error: {errs[first + i]}"))
        elif i not in own:
            rows.append((False, d, f"import failed: {errs[1]}" if 1 in errs else "printed no axiom line (fail closed)"))
        else:
            name, ax = own[i]
            bad = [x for x in ax if x not in ok_ax]
            if bad:
                rows.append((False, d, f"non-standard axiom(s): {', '.join(bad)}"))
            elif probs:
                rows.append((False, d, f"axioms=[{', '.join(ax)}] but the audit is not clean: {probs[0]}"))
            else:
                rows.append((True, d, f"axioms=[{', '.join(ax)}]"))
    if a["lint"]:
        item = f"#lint:{a['lint']}"
        lint_line = first + len(decls)
        n_err = [int(n) for n in re.findall(r"-- Found (\d+) errors?", text)]
        if lint_line in errs:
            rows.append((False, item, f"error: {errs[lint_line]}"))
        elif any(n > 0 for n in n_err):
            rows.append((False, item, f"#lint found {max(n_err)} error(s)"))
        elif not n_err:
            rows.append((False, item, "#lint printed no result line (fail closed)"))
        elif probs:
            rows.append((False, item, f"the audit is not clean: {probs[0]}"))
        else:
            rows.append((True, item, "0 errors"))
    return rows


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    if not a or any(x in ("-h", "--help") for x in a):
        print(__doc__)
        return 0

    def opt(name, default=None):
        if name in a:
            i = a.index(name)
            if i + 1 >= len(a):
                print(f"audit: REFUSED {name} needs a value")
                sys.exit(2)
            v = a[i + 1]
            del a[i:i + 2]
            return v
        return default

    parse_only = "--parse" in a
    if parse_only:
        a.remove("--parse")
    root, logp, modules = opt("--dir", "."), opt("--log"), opt("--modules")
    try:
        timeout = int(opt("--timeout", str(TIMEOUT_S)))
    except ValueError:
        print("audit: REFUSED --timeout needs a number of seconds")
        return 2
    if len(a) != 1:
        print("audit: REFUSED usage: audit.py [--parse] [--dir DIR] [--log FILE] [--modules \"..\"] \"<audit input>\"")
        return 2
    logf = open(logp, "w", encoding="utf-8") if logp and not parse_only else None

    def say(line):
        print(line, flush=True)
        if logf:
            logf.write(line + "\n")
            logf.flush()

    try:
        audits = parse(a[0], modules)
    except Refused as e:
        say(f"audit: REFUSED {e}")
        return 2
    if parse_only:
        for x in audits:
            print(f"audit: will check {x['mod']}: {len(x['decls'])} declaration(s)"
                  + (f", #lint in {x['lint']}" if x["lint"] else "") + (", --allow-sorry" if x["allow_sorry"] else ""))
        return 0
    t0, npass, nfail = time.time(), 0, 0
    tmp = Path(tempfile.mkdtemp(prefix="audit-"))
    for i, x in enumerate(audits):
        f = tmp / f"audit_{i}.lean"
        f.write_text(source(x), encoding="utf-8")
        say(f"== audit {i + 1} of {len(audits)}: lk audit {x['mod']} {' '.join(x['decls'])}"
            + (f" --lint {x['lint']}" if x["lint"] else "") + (" --allow-sorry" if x["allow_sorry"] else ""))
        t1 = time.time()
        rc, out = run_lean(root, f, timeout)
        for line in out.rstrip("\n").splitlines():
            say(line)
        say(f"== lean exit {rc} in {time.time() - t1:.0f} s")
        for ok, item, detail in judge(x, rc, out, f.name):
            say(f"audit: {'PASS' if ok else 'FAIL'} {x['mod']} {item} {detail}")
            npass, nfail = npass + ok, nfail + (not ok)
    done = f"pass={npass} fail={nfail} audits={len(audits)} seconds={time.time() - t0:.0f}"
    if nfail == 0 and npass > 0:
        say(f"audit: OK {done}")
        return 0
    say(f"audit: FAILED {done}")
    return 5


if __name__ == "__main__":
    sys.exit(main())
