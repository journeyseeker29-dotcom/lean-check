"""setup.sh with a good earlier clone, with none, with one whose history has a hole, with one whose packs are gone: always complete at the end."""
import os, pathlib, shutil, subprocess, time

HERE = pathlib.Path(__file__).resolve().parent; T = pathlib.Path(os.environ["RUNNER_TEMP"]); UP = "https://github.com/TauCetiProject/TauCeti"
sh = lambda *a, **k: subprocess.run([str(x) for x in a], capture_output=True, text=True, timeout=900, **k)


def case(name, prepare):
    top = T / name; top.mkdir(); prepare(top / "TauCeti"); t = time.time()
    p = sh("bash", HERE.parent / "piece/setup.sh", top / "clones", env={**os.environ, "RUNNER_TEMP": str(top)}); s = time.time() - t
    print(f"--- {name}: exit {p.returncode}, {s:.0f} s\n{p.stdout}{p.stderr[-1500:]}", flush=True); assert p.returncode == 0, name
    env = dict(l.split("=", 1) for l in (top / "clones/env").read_text().splitlines()); R = env["DUPCHECK_REPO"]; M = "refs/remotes/origin/main"
    n = int(sh("git", "-C", R, "rev-list", "--count", M, env={**os.environ, "GIT_NO_LAZY_FETCH": "1"}).stdout or 0)
    ids = sorted({l.split()[2] for l in sh("git", "-C", R, "ls-tree", "-r", M).stdout.splitlines() if l.split()[1] == "blob"})
    said = sh("git", "-C", R, "cat-file", "--batch-check=%(objecttype)", input="\n".join(ids), env={**os.environ, "GIT_NO_LAZY_FETCH": "1"}).stdout.split("\n")
    lost = sum(l != "blob" for l in said if l); atomic = len(sh("git", "-C", R, "for-each-ref", "refs/remotes/fork/atomic").stdout.splitlines()); tags = pathlib.Path(env["BODYNAMES_TAGS"]).read_text().count(":")
    lean = pathlib.Path.home() / ".elan/toolchains/source/src/lean/Init/Prelude.lean"
    print(f"    {n} commits of main, {len(ids)} files, {lost} missing, {tags} work names, {atomic} atomic branches, roadmap {len(list(pathlib.Path(env['BODYNAMES_ROADMAP']).iterdir()))} areas", flush=True)
    assert n > 1000 and len(ids) > 1000 and not lost and tags > 10 and atomic > 10 and lean.is_file(), name
    shutil.rmtree(top)


def none(d): pass
def hole(d): assert sh("git", "clone", "-q", "--no-checkout", "--depth", "3", "--filter=blob:none", UP, d).returncode == 0; (d / ".git/shallow").unlink(missing_ok=True)
def empty(d): hole(d); [f.unlink() for f in (d / ".git/objects/pack").iterdir()]
def rubbish(d): (d / ".git/refs/remotes/origin").mkdir(parents=True); (d / ".git/objects/pack").mkdir(parents=True); (d / ".git/refs/remotes/origin/main").write_text("not a commit\n")


good = T / "TauCeti"
if (good / ".git").is_dir(): case("cached", lambda d: shutil.move(good, d))
else: print("no cached clone in this run: that case is not tested")
for f in (none, hole, empty, rubbish): case(f.__name__, f)
print("OK")
