#!/usr/bin/env python3
"""One bot, one job: the bot's side of the line to its GitHub machine. LANE is anyN (a proof) or fixNNNNN (a repair).

one.py LANE take                waits (up to 12 min) for LANE's job, takes it, prints the official task; exit 3: not there yet
one.py LANE run [-n CHARS]      runs the shell script on standard input on the machine, waits for its end, prints its output
one.py LANE wait                goes on waiting for the command that still runs
one.py LANE done                standard input = the final report; ends the job
one.py LANE-reader take|run|done    the same for the second reader of LANE's proof
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time

REPO = os.environ.get("TC_BRIDGE_REPO") or "https://github.com/journeyseeker29-dotcom/tc-run-reports"
HOME = os.environ.get("TC_BRIDGE_HOME") or os.path.dirname(os.path.abspath(__file__))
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
    again(lambda: git(d, "push", "-q", "--force", REPO, commit + ":refs/heads/solo/" + job + "/in"))


def get(job):
    d, ref = folder(job), "refs/heads/solo/" + job + "/out"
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


def job_of(lane):
    """The job this lane has taken, or ''."""
    try:
        with open(os.path.join(HOME, "lanes", lane), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def mine(lane, ids):
    """Of the jobs on the line the newest one of this lane; a reader's job belongs to the machine of its author's job."""
    if lane.endswith("-reader"):
        author = lane[:-len("-reader")]
        run = job_of(author).split("-")[0]
        want = re.compile(r"%s-reader-(%s|check)-[0-9a-f]+(-again\d)?" % (run or r"\d+", re.escape(author)))
    else:
        want = re.compile(r"\d+-(proof|repair)-%s-[0-9a-f]+(-again\d)?" % re.escape(lane))
    return sorted(j for j in ids if want.fullmatch(j))[-1:]


def show(name, text):
    """The bot's shell shows about 5000 characters; a longer text goes into a file that its Read tool shows in one piece."""
    if len(text) <= 4500:
        print(text)
        return
    os.makedirs(os.path.join(HOME, "out"), exist_ok=True)
    path = os.path.join(HOME, "out", name + ".txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    print("%s\n[...]\n[%d characters. Read the file ONCE, whole, with your Read tool, not with the shell: %s]" % (text[:300], len(text), path))


def whole(lane, text):
    """One text for one job: the operator's guide without the part for the other kind of job, the job sheet, the official task."""
    def read(name):
        try:
            with open(os.path.join(HOME, name), encoding="utf-8") as f:
                return f.read()
        except OSError:
            return ""
    guide = read("GUIDE.md").replace("LANE", lane)
    other = "## A repair, step by step" if lane.startswith("any") else "## A proof, step by step"
    guide = "".join(p for p in re.split(r"(?m)^(?=## )", guide) if not p.startswith(other))
    return "\n\n".join([guide, "======== JOB SHEET ========\n" + read(lane + ".md"), "======== OFFICIAL TASK ========\n" + text])


def take(lane):
    end = time.monotonic() + BLOCK
    while True:
        refs = remote("refs/heads/solo/*")
        ids = [r[len("refs/heads/solo/"):-4] for r in refs if r.endswith("/out")]
        for job in mine(lane, [j for j in ids if "refs/heads/solo/" + j + "/in" not in refs]):
            text = again(lambda: get(job)).get("prompt") or ""
            send(job, {"kind": "claim", "seq": 0})
            os.makedirs(os.path.join(HOME, "lanes"), exist_ok=True)
            with open(os.path.join(HOME, "lanes", lane), "w", encoding="utf-8") as f:
                f.write(job)
            text = fixed_target(text) if "-proof-" in job else text
            show(lane, text if lane.endswith("-reader") else whole(lane, text))
            print("[you have the job; every further call: one.py %s run, one.py %s done]" % (lane, lane))
            return 0
        if time.monotonic() > end:
            print("not there yet: call the same command once more")
            return 3
        time.sleep(8)


def fixed_target(text):
    """The paragraph of the task about finding a target is not for a bot whose target is given; everything else stays word for word."""
    out = [("The target of this round is fixed by the operator: it is the one named in your instructions. Do not look for another one and "
            "do not run targets.py." if x.startswith("Choose the target like this and in no other way") else x) for x in text.split("\n")]
    return "\n".join(out)


WAIT_ONCE = ("[this call answers by itself when the command ends, at the latest after 12 minutes. EVERY one.py call needs"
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
            show("%s-%s" % (job, m["seq"]), m.get("output") or "(no output)")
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
    print("[still running; call again: one.py LANE wait]")
    return 0


def main(a):
    if len(a) < 2 or not re.fullmatch(r"(any|fix)\d{1,7}(-reader)?", a[0]):
        print(__doc__)
        return 2
    lane, what = a[0], a[1]
    if what == "take":
        return take(lane)
    job = job_of(lane)
    if not job:
        print("this lane has no job yet: one.py %s take" % lane)
        return 2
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
