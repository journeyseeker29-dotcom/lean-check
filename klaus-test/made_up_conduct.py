"""stands in for the private conduct.py in a try of klaus.yml on a runner: is everything there that the shell promises, does the box work in this step,
and the exit code that the name of the piece asks for"""
import os, pathlib, subprocess, sys, time
how, e = sys.argv[1], os.environ; say = lambda t: print("klaus: " + t, flush=True); K = pathlib.Path(e["K"])
want = ["GH_TOKEN", "KLAUS_STORE", "READ_TOKEN", "PIECE", "COMMAND", "GITHUB_OUTPUT", "GITHUB_REPOSITORY", "GITHUB_REPOSITORY_OWNER", "GITHUB_RUN_ID"] + (["ID", "START", "SRC", "TMPDIR", "DUPCHECK_REPO", "BODYNAMES_MATHLIB", "BODYNAMES_ROADMAP"] if how == "run" else [])
say(f"{how}: missing: {[k for k in want if k not in e]}; the login is {'there' if e.get('GH_TOKEN') == 'made-up-login-4711' else 'NOT there'}, the job's own token {'there' if len(e.get('READ_TOKEN', '')) > 20 else 'NOT there'}, in my folder {K / 'private/piece' == pathlib.Path(__file__).resolve().parent}")
say("a login in the settings of git or at home: " + (subprocess.run(["grep", "-rl", "made-up-login-4711", str(K / "private/.git"), e.get("SRC", "/nowhere") + "/.git", "/etc/gitconfig", *map(str, pathlib.Path.home().glob(".git*")), str(pathlib.Path.home() / ".config")], capture_output=True, text=True).stdout.strip() or "none"))
if how == "again": say("the next run is started"); sys.exit()
sys.path.insert(0, e["SRC"] + "/piece"); import box
t, files = time.time(), {"TauCeti/Example.lean": "theorem two_eq_two : 2 = 2 := by\n  rfl\n"}; got = box.call("hits", files=files, body="Roadmap: Example", steps="", old={}, memory={}); say(f"checks in the box: {len(got[0])} line(s), {len(got[1])} broken, {time.time() - t:.1f} s")
t = time.time(); main = subprocess.run(["git", "-C", e["DUPCHECK_REPO"], "rev-parse", "refs/remotes/origin/main"], capture_output=True, text=True).stdout.strip(); box.fill(e["DUPCHECK_REPO"], main)
got = box.call("near", clone=e["DUPCHECK_REPO"], mathlib=e["BODYNAMES_MATHLIB"], commit=main, files=files, old={}, answered=[], theirs=[]); say(f"search in the box: {len(got)} line(s), {time.time() - t:.0f} s")
code = {"try-late": 5, "try-none": 1}.get(e["PIECE"], 0); open(e["GITHUB_OUTPUT"], "a").write(f"code={code}\n"); say(f"exit {code}, minute {(time.time() - float(e['START'])) / 60:.1f}"); sys.exit(0 if code == 5 else code)
