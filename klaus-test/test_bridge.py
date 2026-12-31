"""Both ends of the bridge against a local repository: a whole job through the adapter, a reader, the self-test, a stop."""
import json, os, signal, subprocess, sys, tempfile, time
top = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
t = tempfile.mkdtemp()
repo = t + "/repo.git"
subprocess.run(["git", "init", "-q", "--bare", repo], check=True)
work = t + "/work"; os.mkdir(work)
env = {**os.environ, "TC_BRIDGE_REPO": repo, "TC_BRIDGE_HOME": t + "/bot", "GITHUB_RUN_ID": "77", "GROK_TEST_HANDOVER_ROUNDS": "2", "KIND": "fix", "TC_BRIDGE_LIFE": "3"}
mach = [sys.executable, "-I", top + "/worker/one.py"]
exe = t + "/cursor-agent"
with open(top + "/worker/bot-bridge.py") as f, open(exe, "w") as g:
    g.write(f.read())
os.chmod(exe, 0o755)
key = t + "/key"
with open(key, "w") as f:
    f.write("bridge-no-key\n")
os.chmod(key, 0o600)


def bot(*a, text=""):
    p = subprocess.run([*mach, *a], input=text, capture_output=True, text=True, env=env, timeout=300)
    print("BOT", a, p.returncode, p.stdout[-300:], p.stderr[-300:], flush=True)
    return p


p = subprocess.run([exe, "-p", "--mode", "ask", "--trust", "--api-key-file", key],
                   input="Reply with the single word READY and nothing else.\n", capture_output=True, text=True, env=env, cwd=work)
assert json.loads(p.stdout.splitlines()[-1])["result"] == "READY", (p.stdout, p.stderr)

seed = t + "/seed"; os.mkdir(seed)
with open(seed + "/scripts.jsonl", "w") as f:
    f.write(json.dumps({"number": 1, "script": "echo from the lost machine"}) + "\n")
for c in (["init", "-q"], ["add", "."], ["-c", "user.name=a", "-c", "user.email=a@b", "commit", "-qm", "lost"],
          ["push", "-q", repo, "HEAD:refs/heads/lost/fix1"]):
    subprocess.run(["git", "-C", seed, *c], check=True)

for c in (["init", "-q"], ["-c", "user.name=a", "-c", "user.email=a@b", "commit", "-q", "--allow-empty", "-m", "x"]):
    subprocess.run(["git", "-C", work, *c], check=True)
prompt = "Task: fix pull request #1.\n" + "x" * 70000 + "\nEND"
a = subprocess.Popen([sys.executable, "-I", top + "/worker/grok-adapter.py", "--cursor-agent", exe, "--no-handover", "--api-key-file", key,
                      "-p", prompt, "-m", "grok-4.7", "--output-format", "streaming-json", "--permission-mode",
                      "bypassPermissions", "--sandbox", "off", "--no-memory", "--verbatim"],
                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, cwd=work)
assert bot("fix2", "run", text="true").returncode == 2          # another lane has nothing here
os.makedirs(t + "/bot", exist_ok=True)
for name, text in (("GUIDE.md", "## Money\nguide of LANE\n## A proof, step by step\nPROOFPART\n## A repair, step by step\nREPAIRPART\n"), ("fix1.md", "SHEET")):
    with open(t + "/bot/" + name, "w") as f:
        f.write(text)
short = bot("fix1", "take").stdout
path = short.split("not with the shell: ")[1].split("]")[0]
told = open(path, encoding="utf-8").read()
assert len(short) < 4500 and "guide of fix1" in told and "REPAIRPART" in told and "PROOFPART" not in told and "SHEET" in told, short
long = bot("fix1", "run", "-n", "12000", text="seq 1 9000").stdout
assert len(long) < 4500 and len(open(long.split("not with the shell: ")[1].split("]")[0]).read()) > 9000, long
real = open(t + "/bot/lanes/fix1").read()
assert "-repair-fix1-" in real
job = "fix1"
assert prompt in told and "earlier.jsonl" in told
assert "from the lost machine" in bot(job, "run", text="cat /tmp/tc-bridge/" + real + "/earlier.jsonl").stdout
r = bot(job, "run", text="pwd; echo hello > a.txt; seq 1 5000; exit 3").stdout
assert work in r and "characters cut" in r and "[exit 3" in r and "of 1.0 million tokens" in r and len(r) < 4450, r
assert "hello" in bot(job, "run", text="cat a.txt; echo x > New.lean; sleep 30 &\necho 'q\"uote $HOME'").stdout
s = subprocess.Popen([*mach, job, "run"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env)
s.stdin.write("sleep 12; echo slept"); s.stdin.close()
time.sleep(8)
show = lambda f: subprocess.run(["git", "--git-dir", repo, "show", "solo/" + real + "/out:" + f], capture_output=True, text=True).stdout
assert json.loads(show("msg.json"))["kind"] == "busy", show("msg.json")
assert "slept" in s.stdout.read() and s.wait() == 0
kept = [json.loads(x) for x in show("scripts.jsonl").splitlines()]
assert [k["number"] for k in kept] == [1, 2, 3, 4, 5] and kept[4]["script"].startswith("sleep 12"), kept
r = bot(job, "run", text="echo fresh-check.sh").stdout
assert "before you file" in r and "before you file" not in bot(job, "run", text="true").stdout
bot(job, "done", text="All done, pushed.")
out, err = a.communicate(timeout=120)
print(out[-1500:], err[-800:])
kinds = [json.loads(x)["type"] for x in out.splitlines() if x.startswith("{")]
assert a.returncode == 0 and kinds.count("tool_call") == 7 and kinds[-1] == "end" and "All done, pushed." in out, kinds
left = subprocess.run(["git", "--git-dir", repo, "branch"], capture_output=True, text=True).stdout.split()
assert left == ["lost/fix1"], left      # the unpushed New.lean: earlier commands and the new ones are kept
kept = subprocess.run(["git", "--git-dir", repo, "show", "lost/fix1:scripts.jsonl"], capture_output=True, text=True).stdout
assert "from the lost machine" in kept and "New.lean" in kept and len(kept.splitlines()) == 8, kept
os.remove(work + "/New.lean")

home = t + "/state/worker54/repo"; os.makedirs(home)
sys.path.insert(0, top + "/worker"); import one
ids = ["5-proof-any54-aa", "5-proof-any5-ab", "5-reader-any54-ac", "6-reader-any54-ad", "5-reader-check-ae", "5-repair-fix54-af"]
assert one.mine("any54", ids) == ["5-proof-any54-aa"] and one.mine("any5", ids) == ["5-proof-any5-ab"]
assert one.fixed_target("a\nChoose the target like this and in no other way: x\nb").count("fixed by the operator") == 1
b = subprocess.Popen([exe, "-p", "--mode", "ask"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env, cwd=home)
b.stdin.write("Read this."); b.stdin.close()
job = "any54-reader"
assert "Read this." in bot(job, "take").stdout and "-reader-any54-" in open(t + "/bot/lanes/" + job).read()
assert "call 1 of 10" in bot(job, "run", text="true").stdout
bot(job, "run", text="true")
w = subprocess.Popen([*mach, job, "run"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env)
w.stdin.write("sleep 600"); w.stdin.close()
time.sleep(15); b.send_signal(signal.SIGTERM)
assert b.wait(timeout=60) == 143
said = w.stdout.read(); print(said)
assert w.wait() == 4 and "CLOSED" in said
print("ALL GOOD")
