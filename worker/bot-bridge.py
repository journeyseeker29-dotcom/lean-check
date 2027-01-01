#!/usr/bin/env python3
"""Stands where cursor-agent stands: hands the prompt to the Grok bot and runs the bot's commands on this machine.

No AI and no login of an AI is in here. The two sides talk through the private report repository, by git only:
branch solo/<id>/out is written by this machine, branch solo/<id>/in by the bot, each is always one commit with the
file msg.json, and the two sides take turns. Beside it the machine keeps scripts.jsonl, every command so far: if the
machine is lost, the branch stays and nothing has to be thought out again. The events this program prints are those of cursor-agent.
"""
import json
import os
import pwd
import re
import secrets
import shutil
import signal
import subprocess
import sys
import time

REPO = os.environ.get("TC_BRIDGE_REPO") or "https://github.com/journeyseeker29-dotcom/tc-run-reports"
CLAIM_WAIT = 25 * 60     # until a helper of the bot has taken the job
IDLE_WAIT = 30 * 60      # until the next command of a helper that has taken it
COMMAND_LIMIT = 90 * 60
ATTEMPTS = 3
LIFE = int(os.environ.get("TC_BRIDGE_LIFE") or 240)   # a sign of life this often while a command runs
CUT = 4000
HARD_CUT = 120000   # a repair reads the whole pull request once before its push
BUDGET = {"proof": 60, "repair": 25, "reader": 10}
# owner, 31 Dec: a proof at most 6 million tokens and 60 steps. Counted is the visible text, four characters a token, the whole
# conversation again at every step; the model's own thinking cannot be seen from here.
TOKENS = {"proof": 6000000, "repair": 1000000, "reader": 700000}
SELFTEST = "Reply with the single word READY and nothing else."
SELF = {"stop": None, "proc": None}


def options(argv):
    o = {"mode": "", "resume": "", "prompt": None}
    i = 0
    while i < len(argv):
        a = argv[i]
        i += 1
        if a == "--":
            o["prompt"] = " ".join(argv[i:])
            break
        if a in ("--mode", "--model", "--output-format", "--api-key-file"):
            if a == "--mode" and i < len(argv):
                o["mode"] = argv[i]
            i += 1
        elif a.startswith("--resume="):
            o["resume"] = a.split("=", 1)[1]
    if o["prompt"] is None:
        o["prompt"] = sys.stdin.read()
    return o


def emit(event):
    print(json.dumps(event, ensure_ascii=False), flush=True)


class Line:
    """One job's two branches."""

    def __init__(self, job, folder):
        self.job, self.dir, self.scripts = job, os.path.join(folder, "line"), os.path.join(folder, "scripts.jsonl")
        self.env = {k: v for k, v in os.environ.items()
                    if k not in ("GH_TOKEN", "GITHUB_TOKEN", "GH_HOST", "GH_CONFIG_DIR") and not k.startswith("GIT_")}
        self.env["HOME"] = pwd.getpwuid(os.getuid()).pw_dir
        self.env["GIT_TERMINAL_PROMPT"] = "0"
        gh = next((p for p in ("/usr/bin/gh", "/usr/local/bin/gh") if os.path.exists(p)), "gh")
        self.auth = ["-c", "credential.helper=", "-c", "credential.helper=!" + gh + " auth git-credential",
                     "-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=60"]
        self.seen = ""
        self.git("init", "-q", "--bare", self.dir, plain=True)

    def git(self, *args, data=None, plain=False, limit=120):
        head = ["git"] if plain else ["git", *self.auth, "--git-dir", self.dir]
        p = subprocess.run([*head, *args], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=self.env, timeout=limit)
        if p.returncode:
            raise OSError("git %s failed" % args[0])
        return p.stdout.decode("utf-8", "replace").strip()

    def again(self, what, tries=8):
        for n in range(tries):
            try:
                return what()
            except (OSError, subprocess.TimeoutExpired):
                if n == tries - 1:
                    raise
                time.sleep(min(60, 3 * 2 ** n))

    def say(self, message, tries=8):
        blob = self.git("hash-object", "-w", "--stdin", data=json.dumps(message, ensure_ascii=False).encode())
        entries = "100644 blob %s\tmsg.json\n" % blob
        if os.path.exists(self.scripts):
            entries += "100644 blob %s\tscripts.jsonl\n" % self.git("hash-object", "-w", self.scripts)
        tree = self.git("mktree", data=entries.encode())
        commit = self.git("-c", "user.name=bridge", "-c", "user.email=bridge@localhost",
                          "commit-tree", tree, "-m", message["kind"])
        self.again(lambda: self.git("push", "-q", "--force", REPO, commit + ":refs/heads/solo/" + self.job + "/out"), tries)

    def heard(self):
        """The bot's next message, or None."""
        ref = "refs/heads/solo/" + self.job + "/in"
        try:
            now = self.git("ls-remote", REPO, ref, limit=40).split("\t")[0]
            if not now or now == self.seen:
                return None
            self.git("fetch", "-q", "--depth=1", "--no-write-fetch-head", REPO, "+" + ref + ":refs/heads/in")
            sha = self.git("rev-parse", "refs/heads/in")
            message = json.loads(self.git("show", "refs/heads/in:msg.json"))
        except (OSError, subprocess.TimeoutExpired, ValueError):
            return None
        self.seen = sha
        return message if isinstance(message, dict) else None

    def lost(self, name, path):
        """The commands of a machine that was lost on the same piece (branch lost/<name>), written to path; True if there are any."""
        ref = "refs/heads/lost/" + name
        try:
            if not name or not self.again(lambda: self.git("ls-remote", REPO, ref, limit=40), 4):
                return False
            self.again(lambda: self.git("fetch", "-q", "--depth=1", "--no-write-fetch-head", REPO, "+" + ref + ":refs/heads/lost"), 4)
            text = self.git("show", "refs/heads/lost:scripts.jsonl")
        except (OSError, subprocess.TimeoutExpired):
            return False
        with open(path, "w", encoding="utf-8") as f:
            f.write(text + "\n")
        return True

    def forget(self, name):
        try:
            self.git("push", "-q", REPO, "--delete", "refs/heads/lost/" + name, limit=60)
        except (OSError, subprocess.TimeoutExpired):
            pass

    def keep(self, name, before):
        """Keep the commands of a job that ended with unpushed changes for the next machine on the same piece."""
        try:
            text = ""
            for path in (before, self.scripts):
                if path and os.path.exists(path):
                    with open(path, encoding="utf-8") as f:
                        text += f.read().strip() + "\n"
            blob = self.git("hash-object", "-w", "--stdin", data=text.encode())
            tree = self.git("mktree", data=("100644 blob %s\tscripts.jsonl\n" % blob).encode())
            commit = self.git("-c", "user.name=bridge", "-c", "user.email=bridge@localhost", "commit-tree", tree, "-m", "lost")
            self.again(lambda: self.git("push", "-q", "--force", REPO, commit + ":refs/heads/lost/" + name), 4)
            print("bot-bridge: unpushed changes; the commands are kept as lost/" + name, file=sys.stderr, flush=True)
        except (OSError, subprocess.TimeoutExpired, ValueError):
            pass

    def close(self):
        try:
            self.git("push", "-q", REPO, "--delete", "refs/heads/solo/" + self.job + "/out",
                     "refs/heads/solo/" + self.job + "/in", limit=60)
        except (OSError, subprocess.TimeoutExpired):
            pass


def shorten(text, limit, path):
    if len(text) <= limit:
        return text
    head, tail = text[:limit // 3], text[-(limit - limit // 3):]
    return "%s\n... [%d characters cut; the whole output: %s] ...\n%s" % (head, len(text) - limit, path, tail)


def run(script, folder, number, env, alive):
    """One command, waited for to its end. Its output goes to a file, so nothing it leaves behind can hold us."""
    path = os.path.join(folder, "%03d.txt" % number)
    with open(path, "wb") as out:
        SELF["proc"] = subprocess.Popen(["timeout", "--kill-after=30", str(COMMAND_LIMIT), "bash", "-c", script],
                                        stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, env=env)
        while True:
            try:
                rc = SELF["proc"].wait(timeout=LIFE)
                break
            except subprocess.TimeoutExpired:
                alive()
        SELF["proc"] = None
    with open(path, encoding="utf-8", errors="replace") as f:
        return rc, f.read(), path


def stopped(sig, _frame):
    SELF["stop"] = sig
    if SELF["proc"] is not None:
        try:
            SELF["proc"].terminate()
        except OSError:
            pass


def role_of(o):
    if o["mode"] == "ask":
        return "reader"
    return "repair" if os.environ.get("KIND") == "fix" or "pull request #" in o["prompt"][:400] else "proof"


def piece_of(o, role):
    """The name under which the work of a lost machine is kept: fixNNNNN or anyN; none for a reader."""
    if role == "reader":
        return ""
    found = re.search(r"pull request #(\d{1,7})", o["prompt"][:3000])
    area = os.environ.get("AREA", "")
    return "fix" + found.group(1) if role == "repair" and found else area if re.fullmatch(r"(any|fix)\d{1,7}", area) else ""


def lane_of(o, role):
    """The name in the job's id by which one bot takes only its own job: fixNNNNN or anyN, also for the second worker of a machine."""
    if role == "reader":       # it runs in the author's checkout, whose folder names the worker
        found = re.search(r"worker(\d{1,7})\b", os.getcwd())
        return "any" + found.group(1) if found else "check"
    mine = re.search(r"-worker(\d{1,7})\b", o["prompt"])
    if role == "proof" and mine and os.environ.get("AREA", "").startswith("any"):
        return "any" + mine.group(1)
    return piece_of(o, role) or "other"


def unpushed():
    """True if the working copy still has changes in tracked files or new Lean files: a pushed repair leaves none."""
    try:
        p = subprocess.run(["git", "status", "--porcelain"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return any(x[:2] != "??" or x.endswith(".lean") for x in p.stdout.decode("utf-8", "replace").splitlines())


def wait(line, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end and SELF["stop"] is None:
        message = line.heard()
        if message:
            return message
        time.sleep(4)
    return None


def session(o, role, folder, line, number):
    """Returns (final text or None, number of commands so far)."""
    line.say({"kind": "job", "seq": 0, "role": role, "prompt": o["prompt"], "budget": BUDGET[role],
              "files": folder, "cwd": os.getcwd(), "done_before": number})
    seq, limit = 0, CLAIM_WAIT
    env = dict(os.environ)
    calls = 0
    talk = len(o["prompt"])
    spent = talk
    while True:
        message = wait(line, limit)
        if message is None:
            return None, number
        if message.get("kind") == "claim":
            limit = IDLE_WAIT
            continue
        if message.get("kind") == "done":
            return str(message.get("text") or ""), number
        if message.get("kind") != "run" or message.get("seq") != seq + 1:
            continue
        seq += 1
        calls += 1
        number += 1
        limit = IDLE_WAIT
        script = str(message.get("script") or "")
        call = {"type": "tool_call", "call_id": "%s-%d" % (line.job, seq), "session_id": o["session"]}
        emit({**call, "subtype": "started", "tool_call": {"shellToolCall": {"args": {"command": script}}}})
        started = time.monotonic()
        with open(line.scripts, "a", encoding="utf-8") as f:
            f.write(json.dumps({"number": number, "script": script}, ensure_ascii=False) + "\n")

        def alive(seq=seq, started=started):
            try:
                line.say({"kind": "busy", "seq": seq, "seconds": int(time.monotonic() - started), "time": int(time.time())}, 1)
            except (OSError, subprocess.TimeoutExpired):
                pass

        rc, text, path = run(script, folder, number, env, alive)
        if SELF["stop"] is not None:
            return None, number
        try:
            cut = max(500, min(HARD_CUT, int(message.get("cut") or CUT)))
        except (TypeError, ValueError):
            cut = CUT
        text = shorten(text, cut, path)
        talk += len(script) + len(text)
        spent += talk
        emit({**call, "subtype": "completed", "tool_call": {"shellToolCall": {
            "args": {"command": script}, "result": {"success": {"exitCode": rc, "stdout": text}}}}})
        line.say({"kind": "result", "seq": seq, "rc": rc, "seconds": int(time.monotonic() - started),
                  "output": text, "calls": calls, "budget": BUDGET[role], "tokens": spent // 4, "token_limit": TOKENS[role]})


def main(argv):
    if "--version" in argv:
        print("bot-bridge 1 (no AI on this machine)")
        return 0
    if "--help" in argv:
        print("bot-bridge: -p [--mode ask] [--trust] [--api-key-file FILE] [--resume=ID]; the Grok bot answers")
        return 0
    o = options(argv)
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGQUIT):
        signal.signal(sig, stopped)
    role = role_of(o)
    job = "%s-%s-%s-%s" % (re.sub(r"\D", "", os.environ.get("GITHUB_RUN_ID", "")) or "0", role, lane_of(o, role), secrets.token_hex(3))
    o["session"] = o["resume"] or job
    folder = os.path.join("/tmp/tc-bridge", o["session"] if re.fullmatch(r"[\w-]{3,80}", o["session"]) else job)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    emit({"type": "system", "subtype": "init", "session_id": o["session"], "model": "grok-bot"})

    def result(text, error=False):
        emit({"type": "result", "subtype": "error" if error else "success", "is_error": error,
              "result": text, "session_id": o["session"]})
        return 1 if error else 0

    number = len([n for n in os.listdir(folder) if re.fullmatch(r"\d{3}\.txt", n)])
    if number:
        o["prompt"] += ("\n\nAn earlier helper has worked on this same task on this machine: its commands' outputs are the "
                        "files %s/NNN.txt, the last ones first. The files in the working copy are yours." % folder)
    first = o["prompt"]
    if role == "reader" and first.strip() == SELFTEST:
        # The self-test of the machine asks whether the line to the bot works; that needs no AI.
        try:
            line = Line(job.replace("-reader-", "-selftest-"), folder)
            line.say({"kind": "selftest", "seq": 0})
            line.git("ls-remote", "--exit-code", REPO, "refs/heads/solo/" + line.job + "/out")
            line.close()
        except (OSError, subprocess.TimeoutExpired):
            return result("the line to the bot does not work", True)
        return result("READY")
    piece, earlier = piece_of(o, role), False
    for attempt in range(1, ATTEMPTS + 1):
        line = None
        shutil.rmtree(os.path.join(folder, "line"), ignore_errors=True)
        try:
            line = Line(job if attempt == 1 else "%s-again%d" % (job, attempt), folder)
            if attempt == 1 and not number and line.lost(piece, os.path.join(folder, "earlier.jsonl")):
                earlier = True
                o["prompt"] = first = first + (
                    "\n\nAn earlier machine ended while it worked on this same task; nothing of it was pushed. Its commands "
                    "are in %s/earlier.jsonl (one JSON object per line: number, script, sometimes rc). Read them in ONE call, "
                    "make its edits again with one script, leaving out its dead ends, check that they build, and go on where "
                    "it stopped. Do not investigate again what it had settled." % folder)
            text, number = session(o, role, folder, line, number)
        except (OSError, subprocess.TimeoutExpired):
            text = None
        if line is not None:
            if earlier and text is not None:
                line.forget(piece)
            if role == "repair" and piece and text is not None and unpushed():
                line.keep(piece, os.path.join(folder, "earlier.jsonl") if earlier else "")
            line.close()
        if SELF["stop"] is not None:
            return 128 + SELF["stop"]
        if text is not None:
            if text.strip():
                emit({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]},
                      "session_id": o["session"]})
            return result(text or "done")
        o["prompt"] = first + ("\n\nAn earlier helper took this task on this machine and stopped answering. The files in "
                               "the working copy are yours, its claim too; the outputs of its commands are %s/NNN.txt. "
                               "Look at them first and go on from there; do not start again." % folder)
    return result("no helper of the bot answered", True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
