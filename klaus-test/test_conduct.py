"""piece/conduct.py with made-up tools: a private repository in a folder, a klaus.py that does what a plan says, a store in a folder, a gh that only
writes down who asked. Looked at: exit codes, waits, restarts, what the public log says, where the login goes. Nothing is asked of GitHub."""
import json, os, pathlib, shutil, subprocess, sys, tempfile, textwrap, time

ROOT = pathlib.Path(__file__).resolve().parent.parent; T = pathlib.Path(tempfile.mkdtemp()); LOGIN, READ, SECRET = "login-4711", "read-0815", "theorem secret_text"
RUN = "https://github.com/some-owner/some-ci/actions/runs/"
sh = lambda *a, **k: subprocess.run([str(x) for x in a], capture_output=True, text=True, check=True, **k)

# the private repository and the program beside it
P = T / "seed"; (P / "piece/tk").mkdir(parents=True); (P / "piece/checks").mkdir()
(P / "piece/checks/old_copy.py").write_text("raise SystemExit('the private copy of a check was used')")
SAY = ["python3", "-I", "{private}/say.py", "{subject}", "{text}"]
(P / "piece/klaus.json").write_text(json.dumps({"on": False, "stub": True, "person": SAY}))
(P / "say.py").write_text(f"import sys, pathlib\npathlib.Path({str(T / 'board')!r}).open('a').write(repr(sys.argv[1:]) + '\\n')\n")
(P / "piece/klaus.py").write_text(textwrap.dedent(f"""
    import json, os, pathlib, subprocess, sys, time
    T = pathlib.Path({str(T)!r}); plan = json.loads((T / "plan").read_text()); what = plan.pop(0); (T / "plan").write_text(json.dumps(plan))
    c = json.loads(pathlib.Path(os.environ["PIECE_CONF"]).read_text()); here = pathlib.Path(__file__).parent
    with (T / "calls").open("a") as f: f.write(json.dumps([sys.argv[1:], float(os.environ["KLAUS_MINUTES"])]) + "\\n")
    d = pathlib.Path(c["work"]) / os.environ["PIECE"]; (d / ".piece").mkdir(parents=True, exist_ok=True)
    print("{SECRET} : 1 = 1"); print("Claude writes: {RUN}123"); print("again {RUN}123 and https://github.com/some-owner/private/actions/runs/9"); print("my login is", os.environ["GH_TOKEN"], flush=True)
    assert c["stub"] is True and c["on"] is False and not (here / "checks/old_copy.py").exists() and (here / "checks").is_dir() and (here.parent / "gate-rules.json").is_file() and (here / "s0.sh").is_file()
    said = subprocess.run(["git", "credential", "fill"], input="protocol=https\\nhost=github.com\\n\\n", capture_output=True, text=True).stdout; assert "password={LOGIN}" in said, said
    said = subprocess.run(["git", "credential", "fill"], input="protocol=https\\nhost=example.org\\n\\n", capture_output=True, text=True); assert "{LOGIN}" not in said.stdout, "another host gets the login"
    for a in (["run", "view", "5", "-R", os.environ["GITHUB_REPOSITORY"], "--log"], ["run", "list", "-R", os.environ["GITHUB_REPOSITORY"]], ["api", "repos/some-owner/some-ci/actions/runs/7", "--jq", ".status"], ["api", "-i", "repos/some-owner/some-ci/actions/workflows/klaus.yml/runs?per_page=100"],
              ["run", "view", "404", "-R", os.environ["GITHUB_REPOSITORY"]], ["pr", "create", "--title", "a b"], ["api", "repos/some-owner/other/pulls/1"], ["workflow", "run", "piece.yml", "-R", os.environ["GITHUB_REPOSITORY"]]):
        subprocess.run(["gh", *a], check=True, capture_output=True)
    if what == "sleep": time.sleep(300)
    if what == "switch":                                                                                                              # turned on while it runs
        (T / "turn").touch()
        for i in range(60):
            if json.loads(pathlib.Path(os.environ["PIECE_CONF"]).read_text())["on"] is True: print("the switch is seen"); what = 0; break
            time.sleep(0.5)
        else: what = 1
    if what == "crash": raise KeyError("{SECRET}")
    code, words = what if isinstance(what, list) else [what, ""]
    (d / "note.txt").write_text((d / "note.txt").read_text() + "x" if (d / "note.txt").exists() else "x"); print(words or "the end"); sys.exit(code)
    """))
(P / "piece/klaus_store.py").write_text(textwrap.dedent(f"""
    import json, os, pathlib, shutil, sys
    T = pathlib.Path({str(T)!r}); w = pathlib.Path(json.loads(pathlib.Path(os.environ["PIECE_CONF"]).read_text())["work"]); how, n = sys.argv[1:]; b = T / "branches" / n
    if (T / "store-broken").exists(): print("no store"); sys.exit(7)
    if how == "load":
        if not b.exists(): sys.exit(4)
        assert not (w / n).exists(); shutil.copytree(b, w / n)
    else: shutil.rmtree(b, ignore_errors=True); shutil.copytree(w / n, b)
    """))
(P / "piece/klaus_start.py").write_text(textwrap.dedent(f"""
    import json, pathlib, sys
    T = pathlib.Path({str(T)!r}); f = T / "restarts"; n = int(f.read_text() or 0) if f.exists() else 0; print("{SECRET}")
    with (T / "starts").open("a") as g: g.write(json.dumps(sys.argv[1:]) + "\\n")
    if n >= 3: sys.exit(1)
    f.write_text(str(n + 1))
    """))
sh("git", "init", "-q", "-b", "main", P); sh("git", "-C", P, "add", "-A"); sh("git", "-C", P, "-c", "user.name=t", "-c", "user.email=t@localhost", "commit", "-q", "-m", "x"); sh("git", "clone", "-q", "--bare", P, T / "store.git")
(T / "gitconfig").write_text(f'[url "file://{T}/store.git"]\n\tinsteadOf = https://github.com/some-owner/private\n[url "file:///nowhere/"]\n\tinsteadOf = https://github.com/some-owner/nothing\n')
(T / "bin").mkdir(); (T / "bin/gh").write_text(f'#!/bin/bash\necho "$GH_TOKEN $*" >> {T}/gh.log\n[[ "$GH_TOKEN $*" != "{READ} run view 404"* ]]\n'); (T / "bin/gh").chmod(0o755)
(T / "drive.py").write_text(textwrap.dedent(f"""
    import json, os, sys, threading, time
    sys.path.insert(0, {str(ROOT / 'piece')!r}); import conduct
    slept, main = [], threading.current_thread(); wait = lambda s: slept.append(round(s)) if threading.current_thread() is main else time.sleep(s / 300)      # the switch is read every second
    conduct.time = type("Time", (), dict(time=time.time, strftime=time.strftime, gmtime=time.gmtime, sleep=staticmethod(wait)))
    if os.environ.get("SHORT"): conduct.threading.Timer = lambda s, f, real=conduct.threading.Timer: real(3, f)
    try: code = {{"run": conduct.run, "again": conduct.again}}[sys.argv[1]]()
    except conduct.Stop as e: conduct.say(f"stopped: {{e}}"); code = 1 if e.final else ""
    open({str(T / 'result')!r}, "w").write(json.dumps([code, slept]))
    """))


def turn(on):
    (P / "piece/klaus.json").write_text(json.dumps({"on": on, "stub": True, "person": SAY})); sh("git", "-C", P, "-c", "user.name=t", "-c", "user.email=t@localhost", "commit", "-q", "-a", "-m", "x"); sh("git", "-C", P, "push", "-q", T / "store.git", "main")


def case(name, plan, command="", stored=True, how="run", piece="a-piece", started=0, start="", **env):
    for f in ("calls", "starts", "restarts", "board", "gh.log", "result", "turn"): (T / f).unlink(missing_ok=True)
    shutil.rmtree(T / "branches", ignore_errors=True); shutil.rmtree(T / "k", ignore_errors=True)
    if stored: (T / "branches" / piece / "files").mkdir(parents=True); (T / "branches" / piece / "note.txt").write_text("")
    if start: (T / "branches" / piece / ".piece").mkdir(); (T / "branches" / piece / ".piece/start.json").write_text(json.dumps({"id": start, "n": 0}))
    (T / "plan").write_text(json.dumps(plan)); (T / "restarts").write_text(str(started))
    e = {"PATH": f"{T}/bin:/usr/bin:/bin", "HOME": "/nowhere", "GIT_CONFIG_SYSTEM": str(T / "gitconfig"), "GH_TOKEN": LOGIN, "READ_TOKEN": READ, "KLAUS_STORE": "some-owner/private", "K": str(T / "k"), "PIECE": piece, "COMMAND": command,
         "GITHUB_REPOSITORY": "some-owner/some-ci", "GITHUB_REPOSITORY_OWNER": "some-owner", "GITHUB_STEP_SUMMARY": str(T / "summary"), "START": str(time.time() - 60 * float(env.pop("AGO", 0)))} | env
    p = subprocess.Popen([sys.executable, "-X", "utf8", str(T / "drive.py"), how], env=e, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if plan == ["switch"]:
        while not (T / "turn").exists(): time.sleep(0.2)
        turn(True)
    out = p.communicate(timeout=200)[0]
    code, slept = json.loads((T / "result").read_text()) if (T / "result").exists() else ("no result", [])
    calls = [json.loads(l) for l in (T / "calls").read_text().splitlines()] if (T / "calls").exists() else []
    starts = [json.loads(l) for l in (T / "starts").read_text().splitlines()] if (T / "starts").exists() else []
    print(f"--- {name}: code {code}, waits {slept}, calls {[c[0] for c in calls]}, starts {starts}\n" + textwrap.indent(out, "    "), end="", flush=True)
    for bad in (SECRET, LOGIN, READ, "private", "Traceback", str(T)): assert bad not in out.replace("the private tools could not be read", ""), f"{bad!r} in the public log"
    for l in out.splitlines(): assert l.startswith("klaus: "), l
    for f in (T / "k").rglob("*"):
        if f.is_file() and ".git/" not in str(f): b = f.read_bytes(); assert LOGIN.encode() not in b, f"the login is in {f}"
    log = T / "branches" / piece / ".piece/klaus.log"; return code, slept, calls, starts, log.read_text() if log.exists() else "", (T / "board").read_text() if (T / "board").exists() else ""


code, slept, calls, starts, log, board = case("all in one go", [0]); assert (code, slept, starts, board) == (0, [], [], "") and calls[0][0] == ["a-piece"] and 325 < calls[0][1] <= 330 and SECRET in log
who = [l.split()[0] for l in (T / "gh.log").read_text().splitlines()]; print("    asked with:", who); assert who == [READ] * 5 + [LOGIN] * 4 and "my login is ***" in log and LOGIN not in log
code, slept, calls, *_ = case("a person has looked", [2, 0], "looked"); assert code == 0 and slept == [180] and [c[0] for c in calls] == [["a-piece", "looked"], ["a-piece"]]
code, slept, calls, starts, log, board = case("never a verdict", [2] * 9); assert code == 2 and slept == [180, 540, 1620] and len(calls) == 4 and not starts and "a person must look" in board
soon = time.strftime("%H:%M:%SZ", time.gmtime(time.time() + 900)); code, slept, *_ = case("GitHub's limit", [[3, f"limit used up, run the same command again after {soon}"], 0]); assert code == 0 and 880 < slept[0] <= 900
code, slept, *_ = case("Claude's limit", [3, 3, 0]); assert code == 0 and slept == [1800, 1800]
code, slept, calls, starts, log, board = case("time is over", [5]); assert code == 5 and not starts and not board
code, slept, calls, starts, *_ = case("a limit near the end", [3], AGO=280); assert code == 5 and slept == [] and calls[0][1] <= 50
code, slept, calls, starts, log, board = case("a person must look", [1]); assert code == 1 and SECRET in board and "exit 1" in board and "my login is ***" in board and LOGIN not in board
code, slept, calls, starts, log, board = case("only a look", [1], "check"); assert code == 1 and not board
code, *_ = case("only a look, time is over", [5], "check"); assert code == 2
code, slept, calls, *_ = case("a fix, never stored", [0], "fix 12", stored=False, piece="fix-12"); assert code == 0 and calls[0][0] == ["fix", "12"] and (T / "branches/fix-12/.piece/klaus.log").exists()
code, slept, calls, *_ = case("nothing stored", [0], stored=False); assert code == 1 and not calls
code, slept, calls, starts, log, board = case("klaus crashes", ["crash"]); assert code == 1 and "KeyError" in log and board
code, slept, calls, *_ = case("klaus does not end", ["sleep"], SHORT="1"); assert code == 5
(T / "store-broken").touch(); code, *_ = case("the store is broken", [0]); assert code == ""; (T / "store-broken").unlink()
code, *_ = case("no private repository", [0], KLAUS_STORE="some-owner/nothing"); assert code == ""
code, slept, calls, *_ = case("this start", [0], start="abc", ID="abc"); assert code == 0 and calls
code, slept, calls, *_ = case("a late double start", [0], start="abc", ID="def"); assert code == 0 and not calls
code, slept, calls, starts, log, *_ = case("the switch is turned meanwhile", ["switch"]); assert code == 0 and "the switch is seen" in log; turn(False)
code, slept, calls, starts, log, board = case("the next run", [], "looked", how="again"); assert code == 0 and starts == [["again", "a-piece"]] and not calls and not board
code, slept, calls, starts, *_ = case("the next run of a fix", [], "fix 12 looked", piece="fix-12", how="again"); assert code == 0 and starts == [["again", "fix-12", "fix", "12"]]
code, slept, calls, starts, log, board = case("the fourth time", [], how="again", started=3); assert code == 1 and "a person must look" in board

# the workflow: who sees a secret
w = json.loads(sh("ruby", "-ryaml", "-rjson", "-e", "puts YAML.load_file(ARGV[0]).to_json", ROOT / ".github/workflows/klaus.yml").stdout); text = json.dumps(w)
assert list(w.get("true") or w["on"]) == ["workflow_dispatch"] and w["permissions"] == {"contents": "read", "actions": "read"} and w["concurrency"]["cancel-in-progress"] is False
for n, j in w["jobs"].items():
    assert "github.actor == github.repository_owner" in j["if"] and "github.triggering_actor == github.repository_owner" in j["if"] and "secrets." not in json.dumps({k: v for k, v in j.items() if k != "steps"})
    held = [s["name"] for s in j["steps"] if any(str(v).startswith("${{ secrets.") and "!= ''" not in str(v) for v in s.get("env", {}).values())]; print(n, "- steps with a secret:", held); assert len(held) == 1
    for s in j["steps"]: assert "${{" not in s.get("run", ""), "an input inside a script"
assert "set -x" not in text and "secrets.CLAUDE" not in text
print("OK")
