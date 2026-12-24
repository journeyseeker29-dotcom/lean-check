#!/usr/bin/env python3
"""Test of piece/learnrun.py with made-up data only. Builds a small repository (the real lessons.py of this branch, three made-up
checks, a guide, a made-up landed.json), plays job 1 by editing the work tree, packs, and lets judge decide. Prints pass/fail lines."""
import json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

BR = Path(__file__).resolve().parent.parent
if not shutil.which("bwrap"):
    subprocess.run("sudo apt-get update -q && sudo apt-get install -y -q bubblewrap", shell=True, capture_output=True)
    subprocess.run(["sudo", "sysctl", "-q", "-w", "kernel.apparmor_restrict_unprivileged_userns=0"], capture_output=True)
T = Path(tempfile.mkdtemp(prefix="learn-test-"))
res = []


def sh(*a, cwd=None, env=None):
    r = subprocess.run([str(x) for x in a], cwd=cwd, capture_output=True, text=True, env=env)
    if r.returncode: raise RuntimeError(f"{a[0]} failed: {r.stderr[-400:]}")
    return r.stdout.strip()


def check(name, got, want):
    ok = got == want
    res.append(ok); print(f"{'pass' if ok else 'FAIL'}  {name}: got {got!r}, want {want!r}", flush=True)


CHECK_A = '''"""made-up: `foo`"""
covers = ["reuse"]
fires_on = [("theorem a : True := foo\\n", "")]


def find(files, body):
    return [(n, i, "foo") for n, t in files.items() for i, l in enumerate(t.split("\\n"), 1) if "foo" in l]
'''
CHECK_B = '''"""made-up: `bar` in the description"""
covers = ["documentation"]
fires_on = [("", "bar")]
silent_on = [("", "baz")]
ask = "bar?"


def find(files, body):
    return [("body", 0, "bar")] if "bar" in body else []
'''
LANDED = [[{f"TauCeti/L{i}.lean": "theorem t : True := trivial\n"}, "Roadmap: X\n", {}] for i in range(10)]
MISTAKE = ["theorem m : True := foo bar\n", ""]

repo = T / "repo"; (repo / "piece" / "checks").mkdir(parents=True)
shutil.copy(BR / "piece" / "lessons.py", repo / "piece" / "lessons.py")
shutil.copy(BR / "piece" / "learnrun.py", repo / "piece" / "learnrun.py")
(repo / "piece" / "checks" / "aaa.py").write_text(CHECK_A)
(repo / "piece" / "checks" / "bbb.py").write_text(CHECK_B)
(repo / "piece" / "guide.md").write_text("Guide:\n- old line\n")
(repo / "piece" / "landed.json").write_text(json.dumps(LANDED))
sh("git", "init", "-q", repo); sh("git", "-C", repo, "add", "-A")
sh("git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base")
BASE = sh("git", "-C", repo, "rev-parse", "HEAD")
(repo / ".learn").mkdir(); (repo / ".learn" / "case.json").write_text(json.dumps(
    {"kind": "fix", "findings": [{"rubric": "reuse", "text": "made-up finding"}], "mistake": [MISTAKE]}))
sh("git", "-C", repo, "add", "-A"); sh("git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "case")
CASE = sh("git", "-C", repo, "rev-parse", "HEAD")


def env(n):
    d = T / n; st = d / "state"; st.mkdir(parents=True)
    root = d / "root"; sh("git", "clone", "-q", repo, root); sh("git", "-C", root, "checkout", "-q", "--detach", CASE)
    src = d / "src"; sh("git", "clone", "-q", repo, src); sh("git", "-C", src, "checkout", "-q", "--detach", BASE)
    return dict(os.environ, SRC=str(src), ROOT=str(root), BASE=BASE, CASE=CASE, STATE=str(st), OUT=str(d / "out"),
                ART=str(d / "out"), TREE=str(d / "tree"), ID=n, KIND="fix", LANDED=str(src / "piece" / "landed.json")), d


def run(e, what):
    r = subprocess.run([sys.executable, "-I", "-X", "utf8", str(BR / "piece" / "learnrun.py"), what], env=e, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def word(out):
    for l in out.split("\n"):
        if l.startswith("learn: "): return l.split()[1]
    return out.strip()[-200:]


def scenario(n, edit, tamper=None):
    e, d = env(n); root = Path(e["ROOT"])
    edit(root)
    run(e, "pack")
    if tamper: tamper(Path(e["OUT"]))
    rc, out = run(e, "judge")
    return word(out), d


def widened(root, extra_old=None):
    p = root / "piece" / "checks" / "aaa.py"; s = p.read_text()
    s = s.replace('fires_on = [("theorem a : True := foo\\n", "")]',
                  'fires_on = [' + (extra_old or '("theorem a : True := foo\\n", "")') + ', ' + json.dumps(MISTAKE) + ']')
    s = s.replace('if "foo" in l]', 'if "foo" in l or "foo bar" in l]')
    p.write_text(s)


# the box holds
e, d = env("box")
sys.path.insert(0, str(BR / "piece")); os.environ.update({k: e[k] for k in ("SRC", "STATE", "BASE", "CASE")})
import learnrun
ok, why = learnrun.box_tight()
check("box holds (no write outside, no network, no token, no other process)", ok, True)
if not ok: print(why)
ok, rep, lines = learnrun.selftest(Path(e["SRC"]))
check("selftest of the base in the box is ok", ok, True)
if not ok: print(lines)

check("widen, mistake added", scenario("widen", widened)[0], "commit")
check("nothing changed = ledger", scenario("none", lambda r: None)[0], "ledger")


def removed(root):
    widened(root); p = root / "piece" / "checks" / "aaa.py"
    p.write_text(p.read_text().replace('("theorem a : True := foo\\n", ""), ', ''))
check("old example removed", scenario("removed", removed)[0], "refused")


def changed_old(root):
    widened(root, '("theorem a : True := fooo\\n", "")')
check("old example changed", scenario("changed", changed_old)[0], "refused")


def silent_removed(root):
    p = root / "piece" / "checks" / "bbb.py"; p.write_text(p.read_text().replace('silent_on = [("", "baz")]\n', ''))
check("silent_on removed", scenario("silent", silent_removed)[0], "refused")


def no_mistake(root):
    p = root / "piece" / "checks" / "aaa.py"
    p.write_text(p.read_text().replace(')]\n', '), ("theorem z : True := foo\\n", "")]\n', 1))
check("check changed, mistake not among added examples", scenario("nomistake", no_mistake)[0], "refused")


def other(root):
    widened(root); (root / "piece" / "lessons.py").write_text((root / "piece" / "lessons.py").read_text() + "\n# x\n")
check("another file changed in job 1", scenario("other", other)[0], "refused")


def link(root):
    widened(root); (root / "piece" / "checks" / "ccc.py").symlink_to("aaa.py")
check("a link as a new check", scenario("link", link)[0], "refused")


def folder(root):
    widened(root); (root / "piece" / "checks" / "sub").mkdir(); (root / "piece" / "checks" / "sub" / "ddd.py").write_text(CHECK_A)
check("a new folder", scenario("folder", folder)[0], "refused")


def deleted(root):
    widened(root); (root / "piece" / "checks" / "bbb.py").unlink()
check("a check deleted", scenario("deleted", deleted)[0], "refused")


def guide(root):
    (root / "piece" / "guide.md").write_text("Guide:\n- old line\n- new sentence\n")
check("guide gets a sentence", scenario("guide", guide)[0], "commit")


def guide_lost(root):
    (root / "piece" / "guide.md").write_text("Guide:\n- new sentence\n")
check("guide loses an old line", scenario("guidelost", guide_lost)[0], "refused")


def new_check(root):
    (root / "piece" / "checks" / "ccc.py").write_text(CHECK_A.replace('("theorem a : True := foo\\n", "")', json.dumps(MISTAKE)))
check("new check with the mistake", scenario("new", new_check)[0], "commit")


def red(root):
    widened(root); p = root / "piece" / "checks" / "aaa.py"
    p.write_text(p.read_text().replace('if "foo" in l or "foo bar" in l]', 'if False]'))
check("selftest red (silent on its examples)", scenario("red", red)[0], "refused")


def broken(root):
    widened(root); p = root / "piece" / "checks" / "aaa.py"; p.write_text(p.read_text() + "\nthis is not python (\n")
check("a check that does not parse", scenario("broken", broken)[0], "refused")


def sneak(out):
    (out / "files" / "piece" / "runner.py").write_text("x = 1\n")
check("artifact sneaks in another path", scenario("sneak", widened, sneak)[0], "refused")


def sneak_link(out):
    (out / "files" / "piece" / "checks" / "eee.py").symlink_to("/etc/hostname")
check("artifact sneaks in a link", scenario("sneaklink", widened, sneak_link)[0], "refused")


def sneak_folder(out):
    q = out / "files" / "piece" / "checks" / "deep"; q.mkdir(); (q / "f.py").write_text(CHECK_A)
check("artifact sneaks in a new folder", scenario("sneakfolder", widened, sneak_folder)[0], "refused")


def not_literal(root):
    widened(root); p = root / "piece" / "checks" / "aaa.py"
    p.write_text(p.read_text().replace("fires_on = [", "fires_on = list([", 1).replace(")]\n", ")])\n", 1))
check("examples computed, not a literal", scenario("literal", not_literal)[0], "refused")

print(f"{sum(res)} of {len(res)} pass")
shutil.rmtree(T, ignore_errors=True)
sys.exit(0 if all(res) else 1)
