"""The box of piece/box.py on a runner: it holds; seven boxes with a hole are refused; the calls give what the functions give without it; what a
check does wrong stays inside. Public data only (this repository's checks, Tau Ceti's main, Mathlib)."""
import json, os, pathlib, re, shutil, subprocess, sys, time

ROOT = pathlib.Path(__file__).resolve().parent.parent; PIECE = ROOT / "piece"; T = pathlib.Path(os.environ["RUNNER_TEMP"]); PY = [sys.executable, "-I", "-X", "utf8"]
sys.path.insert(0, str(PIECE))
t0 = time.time(); at = lambda: f"{time.time() - t0:.0f} s"


def sh(cmd, **kw):
    p = subprocess.run(cmd, capture_output=True, text=True, **kw); return p.returncode, (p.stdout + p.stderr).strip()


rc, out = sh(["bash", "-c", "command -v bwrap || { sudo apt-get update -q && sudo apt-get install -y -q bubblewrap; }"]); assert rc == 0, out[-500:]
print("bubblewrap:", sh(["bwrap", "--version"])[1], at(), flush=True)
sh(["sudo", "sysctl", "-q", "-w", "kernel.apparmor_restrict_unprivileged_userns=0"]); sh(["sudo", "systemctl", "stop", "docker.socket", "docker", "containerd"])
rc, out = sh(["bash", str(PIECE / "setup.sh"), str(T / "clones")], env={**os.environ, "GITHUB_REPOSITORY_OWNER": os.environ["GITHUB_REPOSITORY_OWNER"]}); print(out, at(), flush=True); assert rc == 0
env = dict(l.split("=", 1) for l in (T / "clones/env").read_text().splitlines()); clone, lib = env["DUPCHECK_REPO"], env["BODYNAMES_MATHLIB"]

# 1. it holds; a box with a hole is refused, whichever hole
rc, out = sh([*PY, str(PIECE / "box.py"), "tight", clone, lib]); print(rc, out, at(), flush=True); assert rc == 0 and "tight" in out
src = (PIECE / "box.py").read_text("utf8")
holes = {"the environment of the caller": ("the environment of a process", "env=ENV)\n    if p.returncode", "env=os.environ)\n    if p.returncode"),
         "the network": ("the network (127.0.0.1)", '"--unshare-all"', '"--unshare-user", "--unshare-pid", "--unshare-ipc"'),
         "the processes": ("other processes", '"--proc", "/proc"', '"--ro-bind", "/proc", "/proc"'),
         "the home folder": ("/home", '"--tmpfs", "/tmp"]', '"--tmpfs", "/tmp", "--ro-bind", "/home", "/home"]'),
         "a writable clone": ("writing in /clone", 'cmd += ["--ro-bind", str(folder), at]', 'cmd += ["--bind", str(folder), at]'),
         "a writable root": ("writing in /", '"--remount-ro", "/", ', ''),
         "a variable": ("the variable CANARY", '"--clearenv", ', '"--clearenv", "--setenv", "CANARY", os.environ.get("CANARY", "x"), ')}
for name, (why, a, b) in holes.items():                                             # why: what the probe that is meant for this hole says
    d = T / "leaky"; shutil.rmtree(d, ignore_errors=True); shutil.copytree(PIECE, d); assert src.count(a) >= 1, name
    (d / "box.py").write_text(src.replace(a, b), "utf8"); rc, out = sh([*PY, str(d / "box.py"), "tight", clone, lib]); print(f"hole: {name}: exit {rc}, {out[-260:]}", flush=True)
    found = re.search(r"reach: (.*)", out); assert rc == 1 and found and why in found[1].split(", "), name
g = pathlib.Path(clone) / ".git/config"; keep = g.read_text(); g.write_text(keep + '[http "https://github.com/"]\n\textraheader = AUTHORIZATION: basic eDp5\n')
rc, out = sh([*PY, str(PIECE / "box.py"), "tight", clone, lib]); g.write_text(keep); print("a login in the clone:", rc, out[-120:]); assert rc == 1 and "settings of the clone" in out

# 2. the same answers as without the box
import box, lessons
files = {"TauCeti/Example.lean": lessons.examples(next(m for n, m in lessons.load() if lessons.examples(m)[0][0]))[0][0]}; body = "Roadmap: Example\n\nA line."
b0 = time.time(); got = box.call("hits", files=files, body=body, steps="", old={}, memory={}); print(f"hits in the box: {time.time() - b0:.2f} s, {len(got[0])} line(s), {len(got[1])} broken")
a, b = lessons.open_hits(files, body, "", {}, {}); assert got == [a, b, {}] and a and not b, (got, a, b)
assert box.call("mend", files=files, body=body) == json.loads(json.dumps(lessons.mend(files, body)))
landed = [[files, body]]; bad, said = box.call("test", landed=[]); print("selftest without landed pull requests:", bad, "bad;", said.count("ok  "), "ok"); assert said.count("ok  ") >= 5

# 3. what a check does wrong stays inside
d = T / "evil"; shutil.rmtree(d, ignore_errors=True); shutil.copytree(PIECE, d)
(d / "checks/zz_loud.py").write_text('import os, sys\nprint("{\\"noise\\": 1}"); os.write(2, b"x")\nfires_on = [("a", "b")]\ndef find(files, body):\n    print("more noise"); return [("body", 0, "seen: " + ",".join(sorted(os.environ)) + str(os.path.exists("/home")))]\n')
got = box.call("hits", piece=d, files=files, body=body, steps="", old={}, memory={}); mine = [l for l in got[0] if "zz_loud" in l]; print(mine); assert len(mine) == 1 and "False" in mine[0] and "TOKEN" not in mine[0]
(d / "lessons.py").write_text((PIECE / "lessons.py").read_text("utf8") + '\n\ndef mend(files, body): return {**files, "../../outside": "x"}, body, ["zz"]\n')
try: box.call("mend", piece=d, files=files, body=body); raise SystemExit("a repair with another path got through")
except RuntimeError as e: print("refused:", e)
shutil.rmtree(d / "checks"); (d / "checks").mkdir()
try: box.call("hits", piece=d, files=files, body=body, steps="", old={}, memory={}); raise SystemExit("without one check a text was called clean")
except RuntimeError as e: print("refused:", str(e)[-80:])
(d / "checks/zz_loud.py").write_text("import time\ntime.sleep(600)\n")
try: box.call("hits", piece=d, minutes=0.05, files=files, body=body, steps="", old={}, memory={}); raise SystemExit("a check without an end got through")
except subprocess.TimeoutExpired: print("a check without an end is ended")

# 4. the search in the box: the files of main that the clone lacks are fetched before, inside nothing can be fetched
main = sh(["git", "-C", clone, "rev-parse", "refs/remotes/origin/main"])[1]; b0 = time.time(); box.fill(clone, main); print(f"fill, nothing missing: {time.time() - b0:.1f} s", flush=True)
import near
name, decl = next((f, s) for f in sh(["git", "-C", clone, "ls-tree", "-r", "--name-only", main, "--", "TauCeti"])[1].split("\n") if f.endswith(".lean")
                  for _, n, s in near.signatures(subprocess.run(["git", "-C", clone, "show", f"{main}:{f}"], capture_output=True).stdout.decode()) if s.startswith(("theorem", "lemma")) and len(s) > 120)
ours = {"TauCeti/New.lean": decl + " := by\n  sorry\n"}
b0 = time.time(); lines = box.call("near", clone=clone, mathlib=lib, commit=main, files=ours, old={}, answered=[], theirs=[["#1 x", "other_name", decl[:200]]]); print(f"search in the box: {time.time() - b0:.0f} s, {len(lines)} line(s): {lines[0][:160] if lines else ''}", flush=True)
assert any(name in l for l in lines), lines
gone = T / "bare"; sh(["git", "init", "-q", str(gone)]); sh(["git", "-C", str(gone), "remote", "add", "origin", "https://github.com/TauCetiProject/TauCeti"])
sh(["git", "-C", str(gone), "config", "core.repositoryformatversion", "1"]); sh(["git", "-C", str(gone), "config", "extensions.partialClone", "origin"]); sh(["git", "-C", str(gone), "config", "remote.origin.promisor", "true"])
sh(["git", "-C", str(gone), "fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", main]); b0 = time.time(); box.fill(gone, main); print(f"fill, everything missing: {time.time() - b0:.0f} s")
n = subprocess.run(["git", "-C", str(gone), "cat-file", "--batch-all-objects", "--batch-check=%(objecttype)"], capture_output=True, text=True).stdout.count("blob"); print(n, "files"); assert n > 50_000
print("OK", at())
