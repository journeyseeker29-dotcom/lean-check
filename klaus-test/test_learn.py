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
    ok = got.startswith(want) if want == "refused:" else got == want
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
shutil.copy(BR / "piece" / "box.py", repo / "piece" / "box.py")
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
check("old example removed", scenario("removed", removed)[0], "refused:")


def changed_old(root):
    widened(root, '("theorem a : True := fooo\\n", "")')
check("old example changed", scenario("changed", changed_old)[0], "refused:")


def silent_removed(root):
    p = root / "piece" / "checks" / "bbb.py"; p.write_text(p.read_text().replace('silent_on = [("", "baz")]\n', ''))
check("silent_on removed", scenario("silent", silent_removed)[0], "refused:")


def no_mistake(root):
    p = root / "piece" / "checks" / "aaa.py"
    p.write_text(p.read_text().replace(')]\n', '), ("theorem z : True := foo\\n", "")]\n', 1))
check("check changed, mistake not among added examples", scenario("nomistake", no_mistake)[0], "refused:")


def other(root):
    widened(root); (root / "piece" / "lessons.py").write_text((root / "piece" / "lessons.py").read_text() + "\n# x\n")
check("another file changed in job 1", scenario("other", other)[0], "refused:")


def link(root):
    widened(root); (root / "piece" / "checks" / "ccc.py").symlink_to("aaa.py")
check("a link as a new check", scenario("link", link)[0], "refused:")


def folder(root):
    widened(root); (root / "piece" / "checks" / "sub").mkdir(); (root / "piece" / "checks" / "sub" / "ddd.py").write_text(CHECK_A)
check("a new folder", scenario("folder", folder)[0], "refused:")


def deleted(root):
    widened(root); (root / "piece" / "checks" / "bbb.py").unlink()
check("a check deleted", scenario("deleted", deleted)[0], "refused:")


def guide(root):
    (root / "piece" / "guide.md").write_text("Guide:\n- old line\n- new sentence\n")
check("guide gets a sentence", scenario("guide", guide)[0], "commit")


def guide_lost(root):
    (root / "piece" / "guide.md").write_text("Guide:\n- new sentence\n")
check("guide loses an old line", scenario("guidelost", guide_lost)[0], "refused:")


def new_check(root):
    (root / "piece" / "checks" / "ccc.py").write_text(CHECK_A.replace('("theorem a : True := foo\\n", "")', json.dumps(MISTAKE)))
check("new check with the mistake", scenario("new", new_check)[0], "commit")


def red(root):
    widened(root); p = root / "piece" / "checks" / "aaa.py"
    p.write_text(p.read_text().replace('if "foo" in l or "foo bar" in l]', 'if False]'))
check("selftest red (silent on its examples)", scenario("red", red)[0], "refused:")


def broken(root):
    widened(root); p = root / "piece" / "checks" / "aaa.py"; p.write_text(p.read_text() + "\nthis is not python (\n")
check("a check that does not parse", scenario("broken", broken)[0], "refused:")


def sneak(out):
    (out / "files" / "piece" / "runner.py").write_text("x = 1\n")
check("artifact sneaks in another path", scenario("sneak", widened, sneak)[0], "refused:")


def sneak_link(out):
    (out / "files" / "piece" / "checks" / "eee.py").symlink_to("/etc/hostname")
check("artifact sneaks in a link", scenario("sneaklink", widened, sneak_link)[0], "refused:")


def sneak_folder(out):
    q = out / "files" / "piece" / "checks" / "deep"; q.mkdir(); (q / "f.py").write_text(CHECK_A)
check("artifact sneaks in a new folder", scenario("sneakfolder", widened, sneak_folder)[0], "refused:")


def not_literal(root):
    widened(root); p = root / "piece" / "checks" / "aaa.py"
    p.write_text(p.read_text().replace("fires_on = [", "fires_on = list([", 1).replace(")]\n", ")])\n", 1))
check("examples computed, not a literal", scenario("literal", not_literal)[0], "refused:")



# ======================= added 2026-12-24: word filter, reason codes, code rule, landing on main
import hashlib
MADEUP = "zzmadeupname"
os.environ["LEARN_TEST_HASHES"] = hashlib.sha256(MADEUP.encode()).hexdigest()


def scenario2(n, edit, tamper=None):
    e, d = env(n); root = Path(e["ROOT"])
    e["LEARN_TEST_HASHES"] = os.environ["LEARN_TEST_HASHES"]
    edit(root)
    run(e, "pack")
    if tamper: tamper(Path(e["OUT"]))
    rc, out = run(e, "judge")
    lines = [l for l in out.split("\n") if l.startswith("learn: ")]
    return (lines[-1][7:] if lines else out[-200:]), out, e, d


def guide_add(text):
    def f(root): (root / "piece" / "guide.md").write_text("Guide:\n- old line\n- " + text + "\n")
    return f


def check_add(extra):
    def f(root):
        widened(root); p = root / "piece" / "checks" / "aaa.py"; p.write_text(p.read_text() + extra)
    return f


# old cases now carry a code
for nm, ed, want in [("widen", widened, "commit"), ("nothing", lambda r: None, "ledger"), ("old example removed", removed, "refused:examples"),
                     ("guide loses a line", guide_lost, "refused:guide"), ("another file", other, "refused:outside"),
                     ("mistake not added", no_mistake, "refused:mistake"), ("does not parse", broken, "refused:code")]:
    check("code: " + nm, scenario2("c-" + nm.replace(" ", "-"), ed)[0], want)

# 1. word filter (made-up names only)
check("guide adds a C:/ path", scenario2("w1", guide_add("see C:/Users/x"))[0], "refused:words")
check("guide adds a /home/ path", scenario2("w2", guide_add("see /home/runner/x"))[0], "refused:words")
check("guide adds a PR number", scenario2("w3", guide_add("as in #12345"))[0], "refused:words")
check("guide adds webhook", scenario2("w4", guide_add("the WebHook"))[0], "refused:words")
w, out, _, _ = scenario2("w5", guide_add("name " + MADEUP.upper()))
check("guide adds a filtered name (hash)", w, "refused:words")
check("refusal names the file, not the text", "piece/guide.md" in out and MADEUP.upper() not in out, True)
check("guide adds a short number #123", scenario2("w6", guide_add("item #123"))[0], "commit")
check("check holds a filtered name", scenario2("w7", check_add('\nNOTE = "' + MADEUP + '"\n'))[0], "refused:words")
check("check holds /home/", scenario2("w8", check_add('\nNOTE = "/home/x"\n'))[0], "refused:words")
def hyphen(root): guide_add("x-" + MADEUP + "-y")(root)
check("filtered name inside a hyphenated word", scenario2("w9", hyphen)[0], "refused:words")

# 3. refused keeps the lesson: fixed codes; the answer line
w, out, _, _ = scenario2("r1", removed)
check("refusal is a short code", w, "refused:examples")

# 6. code rule
for f in sorted((BR / "piece" / "checks").glob("[a-z]*.py")):
    check("code rule passes current " + f.name, learnrun.plain_code(f.read_text()), True)
check("made-up check passes", learnrun.plain_code(CHECK_A), True)
for nm, extra in [("re.enum.sys", "\nX = re.enum.sys\n"), ("r = re", "\nr = re\n"), ("import re as x", "\nimport re as x\n"),
                  ("bare compile", "\nY = compile\n"), ("open", "\ndef g():\n    return open('x')\n"),
                  ("dunder", "\ndef h(f):\n    return f.__class__\n"), ("import os", "\nimport os\n"),
                  ("module level call", "\nprint(1)\n"), ("getattr", "\ndef k(o):\n    return getattr(o, 'x')\n")]:
    check("code rule refuses " + nm, scenario2("k-" + nm.replace(" ", "-").replace("=", "").replace(".", ""), check_add(extra))[0], "refused:code")
check("code rule allows re.VERBOSE and re.fullmatch", learnrun.plain_code(CHECK_A + "\nF = re.VERBOSE\ndef q(s):\n    return re.fullmatch('a', s)\n"), True)

# 2. read deny in the settings of job 1
src = (BR / "piece" / "learnrun.py").read_text()
check("settings deny ~/.claude/**", '"Read(~/.claude/**)"' in src, True)
check("settings deny $STATE/**", 'STATE.resolve()' in src and '/**)"' in src, True)

# 5. landing on main, with a made-up bare remote
def commit(repo, msg):
    sh("git", "-C", repo, "add", "-A"); sh("git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", msg)
    return sh("git", "-C", repo, "rev-parse", "HEAD")


remote = T / "remote.git"; sh("git", "init", "-q", "--bare", remote)
sh("git", "-C", repo, "push", "-q", remote, f"{BASE}:refs/heads/main")


def land_case(n, edit, before=None, hook=None):
    """before(work) adds commits on main before landing; hook is a pre-receive hook body for the remote"""
    sh("git", "-C", repo, "push", "-q", "-f", remote, f"{BASE}:refs/heads/main")
    hp = remote / "hooks" / "pre-receive"
    if hook: hp.write_text(hook); hp.chmod(0o755)
    elif hp.exists(): hp.unlink()
    if before:
        wk = T / (n + "-main"); shutil.rmtree(wk, ignore_errors=True)
        sh("git", "clone", "-q", "--branch", "main", remote, wk); before(wk)
        sh("git", "-C", wk, "push", "-q", "origin", "HEAD:main")
    e, d = env(n); e["LEARN_TEST_HASHES"] = os.environ["LEARN_TEST_HASHES"]
    e.update(REMOTE=str(remote), BRANCH="main", ID=n)
    edit(Path(e["ROOT"])); run(e, "pack")
    rc, out = run(e, "land")
    lines = [l for l in out.split("\n") if l.startswith("learn: ")]
    head = sh("git", "-C", remote, "rev-parse", "main")
    return (lines[-1] if lines else ""), head, out, rc


def main_files():
    wk = T / "read"; shutil.rmtree(wk, ignore_errors=True); sh("git", "clone", "-q", "--branch", "main", remote, wk); return wk


last, head, out, rc = land_case("l1", widened)
check("land: fast-forward on unchanged main", last, f"learn: landed {head}")
wk = main_files()
check("land: main holds the widened check", "foo bar" in (wk / "piece" / "checks" / "aaa.py").read_text(), True)
check("land: commit has Learn-Id", "Learn-Id: l1" in sh("git", "-C", wk, "log", "-1", "--format=%B"), True)
check("land: parent is base", sh("git", "-C", wk, "rev-parse", "HEAD~1"), BASE)
check("land: job 2 prints its minutes", "learn: job 2 took" in out, True)
# retry after a crash: same id again does not land twice
e, d = env("l1-retry"); e.update(REMOTE=str(remote), BRANCH="main", ID="l1"); widened(Path(e["ROOT"])); run(e, "pack")
rc, out = run(e, "land")
check("land: retry of a landed id returns the same commit", [l for l in out.split("\n") if l.startswith("learn: ")][-1], f"learn: landed {head}")
check("land: retry did not move main", sh("git", "-C", remote, "rev-parse", "main"), head)


def outside(wk):
    (wk / "README.txt").write_text("other\n"); commit(wk, "outside piece")
last, head, out, rc = land_case("l2", widened, outside)
wk = main_files()
check("land: main moved outside piece = rebase", last, f"learn: landed {head}")
check("land: rebase keeps the other change", (wk / "README.txt").exists() and "foo bar" in (wk / "piece" / "checks" / "aaa.py").read_text(), True)


def other_piece(wk):
    (wk / "piece" / "look.py").write_text("x = 1\n"); commit(wk, "piece moved elsewhere")
last, head, out, rc = land_case("l3", widened, other_piece)
check("land: main moved in piece/ = judge again, land", last, f"learn: landed {head}")


def same_file_ok(wk):
    p = wk / "piece" / "checks" / "aaa.py"; p.write_text("# top comment from main\n" + p.read_text()); commit(wk, "same file, other place")
last, head, out, rc = land_case("l4", widened, same_file_ok)
wk = main_files()
txt = (wk / "piece" / "checks" / "aaa.py").read_text()
check("land: same file moved = three-way merge", last, f"learn: landed {head}")
check("land: merge keeps both changes", "top comment from main" in txt and "foo bar" in txt, True)


def same_file_conflict(wk):
    p = wk / "piece" / "checks" / "aaa.py"; p.write_text(p.read_text().replace('if "foo" in l]', 'if "foo" in l and l]')); commit(wk, "same line")
last, head, out, rc = land_case("l5", widened, same_file_conflict)
check("land: merge conflict = refused:moved", last, "learn: refused:moved")
check("land: conflict leaves main alone", head, sh("git", "-C", remote, "rev-parse", "main"))


def lessons_broken(wk):
    (wk / "piece" / "lessons.py").write_text("raise RuntimeError('x')\n"); commit(wk, "lessons broken")
last, head, out, rc = land_case("l6", widened, lessons_broken)
check("land: lessons.py moved, selftest red on rejudge = refused", last.startswith("learn: refused:"), True)

last, head, out, rc = land_case("l7", removed)
check("land: refused keeps its code", last, "learn: refused:examples")
last, head, out, rc = land_case("l8", lambda r: None)
check("land: nothing changed = ledger", last, "learn: ledger")

# push rejected once because main moved between fetch and push: a git wrapper in front of PATH moves main on the first push,
# then lets the real push run, which is rejected because it is no longer a fast-forward
real_git = shutil.which("git")
wrap = T / "wrap"; wrap.mkdir()
race_hook = """#!/bin/bash
if { [ "$3" = push ] || [ "$4" = push ]; } && ! printf '%s\n' "$@" | grep -qx -- -f; then
  if [ ! -f "{remote}/moved-once" ]; then
    touch "{remote}/moved-once"
    cd "{remote}"
    old=$({real} rev-parse main)
    blob=$(echo x | {real} hash-object -w --stdin)
    idx=$(mktemp); rm -f "$idx"
    export GIT_INDEX_FILE=$idx
    {real} read-tree "$old"
    {real} update-index --add --cacheinfo "100644,$blob,raced.txt"
    tree=$({real} write-tree)
    unset GIT_INDEX_FILE
    new=$({real} -c user.name=t -c user.email=t@t commit-tree "$tree" -p "$old" -m race)
    {real} update-ref refs/heads/main "$new" "$old"
    cd - > /dev/null
  fi
fi
exec {real} "$@"
""".replace("{remote}", str(remote)).replace("{real}", real_git)
(wrap / "git").write_text(race_hook); (wrap / "git").chmod(0o755)
_env_saved = dict(os.environ)
os.environ["PATH"] = str(wrap) + os.pathsep + os.environ["PATH"]
last, head, out, rc = land_case("l9", widened)
os.environ.clear(); os.environ.update(_env_saved)
wk = main_files()
check("land: rejected push, main moved, repeated once = landed", last, f"learn: landed {head}")
check("land: the racing commit stays", (wk / "raced.txt").exists(), True)

print(f"{sum(res)} of {len(res)} pass")
shutil.rmtree(T, ignore_errors=True)
sys.exit(0 if all(res) else 1)
