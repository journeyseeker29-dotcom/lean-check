#!/usr/bin/env python3
"""The bot's side of the bridge to the GitHub machines.

mach.py next                    waits (up to 12 min) for new jobs, takes them, prints their ids; exit 3: none yet
mach.py JOB task                prints the task
mach.py JOB run [-n CHARS]      runs the shell script on standard input on JOB's machine, waits for its end
mach.py JOB wait                goes on waiting for the command that still runs
mach.py JOB done                standard input = the final answer; ends the job
"""
import json
import os
import subprocess
import sys
import tempfile
import time

REPO = os.environ.get("TC_BRIDGE_REPO") or "https://github.com/journeyseeker29-dotcom/tc-run-reports"
HOME = os.environ.get("TC_BRIDGE_HOME") or "/workspace/bridge"
BLOCK = 12 * 60
AUTH = ["-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential",
        "-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=60"]


BEFORE_FILING = """
[before you file: the reviewers' usual findings; put all answers into one script of searches and one of edits]
1. Every lemma you added: does Mathlib or Tau Ceti have it already, or does `simp`/one `rw` give it? Then use that and delete yours.
2. Every general helper (it does not mention your main object): not private in your file, but public beside its topic's API, in full generality: any point t and not only 0, the weakest typeclass (RankFinite, not Finite; Semiring, not Field) that compiles.
3. Q3, hypothesis by hypothesis AND instance by instance, for EACH public theorem: one concrete counterexample to THAT theorem without it, checked by hand, or "needed to state it". One example for several theorems must break every one of them.
4. Names follow the conclusion, left to right, like the neighbours in the same file; the namespace is the main argument's type.
5. No theorem with "and" as its conclusion, no `let` that only restates the goal, no argument done twice: make it a lemma or use one that exists.
Then build and verify once more, and file."""


def git(folder, *args, data=None, limit=90):
    p = subprocess.run(["git", *AUTH, "--git-dir", folder, *args], input=data, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, timeout=limit, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if p.returncode:
        raise OSError("git %s failed" % args[0])
    return p.stdout.decode("utf-8", "replace").strip()


def again(what, tries=7):
    for n in range(tries):
        try:
            return what()
        except (OSError, subprocess.TimeoutExpired):
            if n == tries - 1:
                raise
            time.sleep(min(40, 2 * 2 ** n))


def folder(job):
    d = os.path.join(HOME, "jobs", job, "line")
    if not os.path.isdir(d):
        os.makedirs(os.path.dirname(d), exist_ok=True)
        subprocess.run(["git", "init", "-q", "--bare", d], check=True)
    return d


def send(job, message):
    d = folder(job)
    blob = git(d, "hash-object", "-w", "--stdin", data=json.dumps(message, ensure_ascii=False).encode())
    tree = git(d, "mktree", data=("100644 blob %s\tmsg.json\n" % blob).encode())
    commit = git(d, "-c", "user.name=bot", "-c", "user.email=bot@localhost", "commit-tree", tree, "-m", message["kind"])
    again(lambda: git(d, "push", "-q", "--force", REPO, commit + ":refs/heads/job/" + job + "/in"))


def get(job):
    d, ref = folder(job), "refs/heads/job/" + job + "/out"
    git(d, "fetch", "-q", "--depth=1", "--no-write-fetch-head", REPO, "+" + ref + ":refs/heads/out")
    return json.loads(git(d, "show", "refs/heads/out:msg.json"))


def state(job, new=None):
    path = os.path.join(HOME, "jobs", job, "state.json")
    if new is not None:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(new, f)
        return new
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"seq": 0, "sent": 0}


def remote(pattern):
    with tempfile.TemporaryDirectory() as d:
        subprocess.run(["git", "init", "-q", "--bare", d], check=True)
        out = again(lambda: git(d, "ls-remote", REPO, pattern))
    return {line.split("\t")[1]: line.split("\t")[0] for line in out.splitlines() if "\t" in line}


def renew():
    """The newest HELPER.md, BRIDGE.md and mach.py of our private repository; a failure changes nothing."""
    if os.environ.get("TC_BRIDGE_REPO"):
        return          # a test
    for name in ("HELPER.md", "BRIDGE.md", "mach.py"):
        try:
            p = subprocess.run(["gh", "api", "-H", "Accept: application/vnd.github.raw",
                                "repos/journeyseeker29-dotcom/bot-comms/contents/grok/bridge/" + name],
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=40)
            path = os.path.join(HOME, name)
            old = open(path, "rb").read() if os.path.exists(path) else b""
            if p.returncode or len(p.stdout) < 800 or p.stdout == old:
                continue
            if name == "mach.py":
                compile(p.stdout, name, "exec")
            with open(path + ".new", "wb") as f:
                f.write(p.stdout)
            os.replace(path + ".new", path)
        except (OSError, subprocess.TimeoutExpired, SyntaxError, ValueError):
            pass


def next_jobs():
    renew()
    end = time.monotonic() + BLOCK
    while True:
        refs = remote("refs/heads/job/*")
        ids = sorted(r[len("refs/heads/job/"):-4] for r in refs if r.endswith("/out"))
        new = [j for j in ids if "refs/heads/job/" + j + "/in" not in refs and "-selftest-" not in j]
        if new:
            for job in new:
                send(job, {"kind": "claim", "seq": 0})
                print(job)
            return 0
        if time.monotonic() > end:
            return 3
        time.sleep(8)


WAIT_ONCE = ("[this call answers by itself when the command ends, at the latest after 12 minutes. EVERY mach.py call needs"
             " block_until_ms: 780000. If it is in the background already: ONE waiting call of 780000 ms, no short looks,"
             " no reading of the terminal file; every look sends the whole conversation again]")


def result(job):
    s, end = state(job), time.monotonic() + BLOCK
    print(WAIT_ONCE, flush=True)
    started, lost = time.monotonic(), 0
    while time.monotonic() < end:
        try:
            m = get(job)
            lost = 0
        except (OSError, subprocess.TimeoutExpired, ValueError):
            m = {}
            lost += 1
            if lost >= 12:
                print("THE JOB IS CLOSED: its machine has ended or given it to another helper. Stop here.")
                return 4
        if m.get("kind") == "result" and m.get("seq") == s["sent"]:
            state(job, {"seq": m["seq"], "sent": m["seq"]})
            print(m.get("output") or "(no output)")
            spent, most = int(m.get("tokens") or 0), int(m.get("token_limit") or 0)
            over = int(m.get("calls") or 0) >= int(m.get("budget") or 0) or (most and spent >= most)
            print("[exit %s, %s s, call %s of %s%s%s]" % (
                m.get("rc"), m.get("seconds"), m.get("calls"), m.get("budget"),
                ", %.1f of %.1f million tokens" % (spent / 1e6, most / 1e6) if most else "",
                "; OVER THE LIMIT, SO FINISH: no new searches, no polishing; correct only what still stands between you and the"
                " push or the filing (a build error, a style error, the text), check, push or file. Ending the job with nothing"
                " pushed wastes all of it: do that only when an error has beaten you three times. Never file anything unchecked"
                if over else ""))
            if s.get("reader"):
                print(BEFORE_FILING)
            return 0
        time.sleep(3 if time.monotonic() - started < 60 else 8)
    print("[still running; call again: mach.py %s wait]" % job)
    return 0


def main(a):
    if a == ["next"]:
        return next_jobs()
    if len(a) < 2:
        print(__doc__)
        return 2
    job, what = a[0], a[1]
    if what == "task":
        m = again(lambda: get(job))
        print(m.get("prompt") or "this job has begun already; its task is no longer on the line")
        return 0
    if what == "run":
        s = state(job)
        if s["sent"] != s["seq"]:
            print("the command before this one still runs; its result first:")
            return result(job)
        cut = int(a[a.index("-n") + 1]) if "-n" in a else 4000
        script = sys.stdin.read()
        send(job, {"kind": "run", "seq": s["seq"] + 1, "script": script, "cut": cut})
        state(job, {"seq": s["seq"], "sent": s["seq"] + 1, "reader": "fresh-check.sh" in script})
        return result(job)
    if what == "wait":
        return result(job)
    if what == "done":
        send(job, {"kind": "done", "seq": state(job)["seq"] + 1, "text": sys.stdin.read()})
        print("ended")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
