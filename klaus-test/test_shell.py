"""klaus.yml, the shell of Klaus: who sees a secret, what is refused, when the next run is started, how the private tools are fetched. The scripts of its
steps are run as they stand there, with made-up values; the private repository is a folder. Nothing is asked of GitHub."""
import json, os, pathlib, re, shutil, subprocess, tempfile, time

ROOT = pathlib.Path(__file__).resolve().parent.parent; T = pathlib.Path(tempfile.mkdtemp()); LOGIN = "made-up-login-4711"
W = json.loads(subprocess.run(["ruby", "-ryaml", "-rjson", "-e", "puts YAML.load_file(ARGV[0]).to_json", ROOT / ".github/workflows/klaus.yml"], capture_output=True, text=True, check=True).stdout)
STEP = {(j, s["name"]): s["run"] for j, job in W["jobs"].items() for s in job["steps"] if "run" in s}

# --- who may start it, who sees a secret
assert list(W.get("true") or W["on"]) == ["workflow_dispatch"] and W["permissions"] == {"contents": "read", "actions": "read"} and W["concurrency"] == {"group": "klaus-${{ inputs.piece }}", "cancel-in-progress": False}
assert "secrets." not in json.dumps(W["env"]) and list(W["jobs"]) == ["klaus", "again"]
for n, j in W["jobs"].items():
    assert "github.actor == github.repository_owner" in j["if"] and "github.triggering_actor == github.repository_owner" in j["if"] and "permissions" not in j and "secrets" not in json.dumps({k: v for k, v in j.items() if k != "steps"})
    held = [s["name"] for s in j["steps"] if any("secrets." in str(v) and "!= ''" not in str(v) for v in s.get("env", {}).values())]; print(n, "- steps with a secret:", held); assert held == {"klaus": ["Klaus"], "again": ["Start the next run"]}[n]
    for s in j["steps"]:
        assert "${{" not in s.get("run", "") and "set -x" not in s.get("run", "") and "secrets" not in json.dumps(s.get("with", {})), "an input or a secret inside a script"
        assert not s.get("uses") or re.fullmatch(r"actions/cache/(restore|save)@v4", s["uses"]), s.get("uses")
assert "secrets.CLAUDE" not in json.dumps(W)


# --- what is refused
def script(job, name, **env):
    """a step as GitHub runs it -> (exit code, what it printed, its outputs, what it leaves for later steps)"""
    out, later = T / "out", T / "env"; out.write_text(""); later.write_text("")
    p = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", STEP[job, name]], env={"PATH": f"{T}/bin:/usr/bin:/bin", "HOME": "/nowhere", "RUNNER_TEMP": str(T / "r"), "GITHUB_OUTPUT": str(out), "GITHUB_ENV": str(later)} | env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
    pairs = lambda f: dict(l.split("=", 1) for l in f.read_text().splitlines()); return p.returncode, p.stdout, pairs(out), pairs(later)


def asked(piece, command="", again="", mark="", login="true", store="true"): return script("klaus", "What is asked", PIECE=piece, COMMAND=command, AGAIN=again, ID=mark, HAVE_LOGIN=login, HAVE_STORE=store)


for a in (("a-piece",), ("a-piece", "check"), ("t1", "looked"), ("fix-12", "fix 12"), ("fix-12", "fix 12 check"), ("fix-12", "fix 12 looked"), ("a" * 60,), ("fix-me",), ("a-piece", "", "3", "0f" * 8)):
    rc, said, out, later = asked(*a); assert rc == 0 and "refused" not in out and re.fullmatch(r"\d{4}-\d\d-\d\d", out["day"]) and set(later) == {"START", "TMPDIR", "SRC", "K"} and abs(int(later["START"]) - time.time()) < 60, (a, said)
bad = [("",), ("A-piece",), ("-a",), ("a" * 61,), ("a/b",), ("a b",), ("a\nb",), ("a.b",), ("$(id)",), ("a-piece", "rm"), ("a-piece", "check; ls"), ("a-piece", "check\nls"), ("a-piece", "fix 12"), ("fix-12",), ("fix-12", "check"), ("fix-12", "fix 13"), ("fix-012", "fix 012"),
       ("fix-12", "fix 12 rm"), ("a-piece", "", "x"), ("a-piece", "", "", "xyz"), ("a-piece", "", "", "a" * 33), ("a-piece", "", "", "", "false"), ("a-piece", "", "", "", "true", "false")]
for a in bad: rc, said, out, later = asked(*a); assert rc == 1 and out == {"refused": "1"} and "REFUSED" in said and not later, (a, said)
print(len(bad), "malformed starts are refused")


# --- when the next run is started
rule = W["jobs"]["again"]["if"].strip("${} ").replace("&&", " and ").replace("||", " or ").replace("always()", "True")
for a, b in (("needs.klaus.outputs.code", "code"), ("needs.klaus.outputs.refused", "refused"), ("needs.klaus.result", "result"), ("github.actor", "actor"), ("github.triggering_actor", "actor"), ("github.repository_owner", "'me'")): rule = rule.replace(a, b)
def next_run(result, code="", refused="", actor="me"): return bool(eval(rule, {"__builtins__": {}}, {"result": result, "code": code, "refused": refused, "actor": actor}))
assert next_run("success", "5") and next_run("failure"), rule                       # the time is over; the machine died, or the way to Klaus broke off
assert not any((next_run("success", "0"), next_run("failure", "1"), next_run("failure", "2"), next_run("failure", "", "1"), next_run("cancelled"), next_run("success", "5", actor="other"), next_run("failure", actor="other")))

# --- the private tools: fetched with the login in the environment only, three tries, no word about the address
P = T / "seed"; (P / "piece").mkdir(parents=True); (P / "piece/conduct.py").write_text("import os, sys\nprint('conduct', sys.argv[1:], os.environ['K'] in __file__, os.environ['GH_TOKEN'][::-1] == '" + LOGIN[::-1] + "')\n")
g = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@localhost", *map(str, a)], capture_output=True, text=True, check=True)
g("init", "-q", "-b", "main", P); g("-C", P, "add", "-A"); g("-C", P, "commit", "-q", "-m", "x"); g("clone", "-q", "--bare", P, T / "store.git")
(T / "gitconfig").write_text(f'[url "file://{T}/store.git"]\n\tinsteadOf = https://github.com/made/up\n[url "file:///nowhere/"]\n\tinsteadOf = https://github.com/made/nothing\n')
(T / "bin").mkdir(); (T / "bin/sleep").write_text(f'#!/bin/bash\necho "$1" >> {T}/slept\n'); (T / "bin/sleep").chmod(0o755)
for job, name, how in (("klaus", "Klaus", "run"), ("again", "Start the next run", "again")):
    for store, rc_, want in (("made/up", 0, f"conduct ['{how}'] True True\n"), ("made/nothing", 2, "::error::klaus: the private tools could not be read\n")):
        shutil.rmtree(T / "r", ignore_errors=True); (T / "slept").unlink(missing_ok=True); k = {"K": str(T / "r/klaus")} if how == "run" else {}
        rc, said, *_ = script(job, name, GH_TOKEN=LOGIN, KLAUS_STORE=store, READ_TOKEN="x", GIT_CONFIG_SYSTEM=str(T / "gitconfig"), **k); print(f"{name}, {'there' if not rc_ else 'not there'}: exit {rc}, {said.strip()}"); assert (rc, said) == (rc_, want), said
        assert ((T / "slept").read_text().split() if (T / "slept").exists() else []) == (["20", "60"] if rc_ else []) and not (rc_ and (T / "r/klaus/private").exists())
        for f in (T / "r").rglob("*"): assert not f.is_file() or LOGIN.encode() not in f.read_bytes(), f"the login is in {f}"
shutil.rmtree(T, ignore_errors=True); print("OK")
