#!/usr/bin/env python3
"""Memory guard of a worker machine (tc-worker.yml, step "Memory guard").

Why: 28 Dec 2026, five machines were ended by GitHub from outside; the one measured closely fell from more than 11 GB of
free memory to 1.6 GB within 20 seconds during the official full local verification, then the whole machine was lost
(both lanes, no summary, no report). The kernel's own handling came too late.

What it does, as root, in its own session, beside the round (it never touches the official worker or what it checks):
  every second   reads MemAvailable. Nothing else while there is room.
  under 4000 MB  notes the ten biggest processes (name, memory, lane, for Lean the file) and sends them at once to
                 killed/<run>.txt on branch live of the private report repository (at most once in 5 minutes).
  under 1500 MB  ends (SIGKILL) the biggest process of the Lean family (lean, lake, the toolchain's programs, the
                 verifier's native checkers) that holds at least 500 MB, at most one every 3 seconds, and sends the
                 note again with what it ended. No such process: it ends nothing and says so in the note.
  always         the runner's own programs are made the last choice of the kernel (oom_score_adj -900), Lean
                 processes seen in a scan the first (800).
An ended process is a failed check, never a pass: lake reports the module as failed, and the verifier's stages take
any exit other than 0 (a signal gives a negative one) as failure. The guard changes no file of a lane.
Its state is one line in /run/tc-memguard/state, which the 5-minute status report copies:
  guard on <lowest free MB seen> <processes ended> <time of the last one or 0> swap <MB>
Security: the token of the report repository comes on stdin and stays in this root process (never in arguments, the
environment or a file). Sent are names, numbers and for Lean-family processes the .lean file or the first words of the
command line, with long random-looking strings cut; nothing is printed into the public log.

usage: memguard.py --selftest
       <token on stdin> | sudo python3 -I memguard.py start <run id> <owner/report-repo>
"""
import base64, json, os, re, signal, sys, threading, time

NOTE_MB, KILL_MB, MIN_VICTIM_MB, KILL_GAP_S, NOTE_GAP_S, MAX_SENDS = 4000, 1500, 500, 3, 300, 12
STATE_DIR = "/run/tc-memguard"
PROTECT = ("Runner.Listener", "Runner.Worker", "provjobd", "hosted-compute-agent")
LANE = re.compile(r"\b(worker\d+|any\d+|fix\d+)\b")
CHECKER = re.compile(r"[0-9a-f]{64}")
SECRET = re.compile(r"gh[opsu]_\w+|github_pat_\w+|sk-ant-[\w-]+|[A-Za-z0-9_\-+=%]{24,}")


def family(name, exe, argv0=""):
    "is this a process of the Lean family (pure)? name = file name of the program"
    # the verifier's native checkers (lint, axioms) are files named by 64 hex digits: ~/.cache/tauceti/local-lint/<key>,
    # inside the official worker's sandbox /opt/local-lint-cache/<key> and /opt/local-axioms-cache/<key>
    return (name in ("lean", "lake", "leanc") or "/.elan/toolchains/" in exe or CHECKER.fullmatch(name) is not None
            or "/.cache/tauceti/local-" in exe or "/.cache/tauceti/local-" in argv0)


def clean(text, limit=110):
    "what may be sent of a command line: long random-looking strings and tokens cut, short"
    return SECRET.sub("[cut]", text)[-limit:]


def describe(name, exe, args, cwd):
    "(lane, what) of one process (pure). Arguments are shown for the Lean family only."
    found = LANE.search(cwd + " " + " ".join(args)[:4000])
    what = ""
    if family(name, exe, args[0] if args else ""):
        what = next((a for a in args[1:] if a.endswith(".lean")), "") or " ".join(a[:40] for a in args[1:4])
    return (found.group(1) if found else "-", clean(what))


def pick(procs):
    "the process to end: the biggest of the Lean family with at least MIN_VICTIM_MB, or None (pure)"
    lean = [p for p in procs if p["family"] and p["rss"] >= MIN_VICTIM_MB and p["pid"] > 1]
    return max(lean, key=lambda p: p["rss"]) if lean else None


def table(procs, n=10):
    return [f"  {p['rss']:.0f} MB {p['name']} pid {p['pid']} lane {p['lane']}{' | ' + p['what'] if p['what'] else ''}"
            for p in sorted(procs, key=lambda p: -p["rss"])[:n]]


def meminfo():
    "(MemAvailable MB, SwapTotal MB, SwapFree MB); None where unreadable"
    got = {}
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                k, _, v = line.partition(":")
                if k in ("MemAvailable", "SwapTotal", "SwapFree"): got[k] = int(v.split()[0]) // 1024
    except (OSError, ValueError, IndexError):
        pass
    return got.get("MemAvailable"), got.get("SwapTotal"), got.get("SwapFree")


def scan(least=100):
    "every process with at least `least` MB: pid, rss, name, family, lane, what"
    page = os.sysconf("SC_PAGE_SIZE") / 1048576
    out = []
    for p in os.listdir("/proc"):
        if not p.isdigit(): continue
        d = "/proc/" + p
        try:
            with open(d + "/statm") as f: rss = int(f.read().split()[1]) * page
            if rss < least: continue
            try: exe = os.readlink(d + "/exe")
            except OSError: exe = ""
            with open(d + "/cmdline", "rb") as f: args = f.read(8000).decode("utf8", "replace").split("\0")
            try: cwd = os.readlink(d + "/cwd")
            except OSError: cwd = ""
            with open(d + "/comm") as f: comm = f.read().strip()
            name = os.path.basename(exe.replace(" (deleted)", "")) or comm
            lane, what = describe(name, exe, args, cwd)
            out.append({"pid": int(p), "rss": rss, "name": name, "family": family(name, exe, args[0] if args else ""),
                        "lane": lane, "what": what})
        except (OSError, ValueError, IndexError):
            continue        # the process ended meanwhile
    return out


def adjust(pid, value):
    try:
        with open(f"/proc/{pid}/oom_score_adj", "w") as f: f.write(str(value))
    except OSError:
        pass


def protect():
    "the runner's own programs and this guard: the kernel's last choice"
    adjust(os.getpid(), -1000)
    for p in os.listdir("/proc"):
        if not p.isdigit(): continue
        try:
            with open(f"/proc/{p}/cmdline", "rb") as f: first = f.read(400).split(b"\0")[0].decode("utf8", "replace")
        except OSError:
            continue
        if any(os.path.basename(first).startswith(n) for n in PROTECT): adjust(p, -900)


class Sender(threading.Thread):
    "sends the newest text of the note; never blocks the guard"

    def __init__(self, token, repo, run):
        super().__init__(daemon=True)
        self.url = f"https://api.github.com/repos/{repo}/contents/killed/{run}.txt"
        self.head = {"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json",
                     "User-Agent": "tc-memguard", "Content-Type": "application/json"}
        self.text = None; self.wake = threading.Event(); self.sha = None; self.sent = 0; self.ok = 0

    def push(self, text):
        self.text = text; self.wake.set()

    def call(self, method, url, body=None):
        import urllib.request
        req = urllib.request.Request(url, data=json.dumps(body).encode() if body else None, headers=self.head, method=method)
        with urllib.request.urlopen(req, timeout=8) as r: return json.loads(r.read().decode())

    def run(self):
        while True:
            self.wake.wait(); self.wake.clear(); text = self.text
            if not text or self.sent >= MAX_SENDS: continue
            self.sent += 1
            for attempt in range(4):
                body = {"message": "killed", "branch": "live", "content": base64.b64encode(text.encode()).decode()}
                if self.sha: body["sha"] = self.sha
                try:
                    self.sha = self.call("PUT", self.url, body)["content"]["sha"]; self.ok += 1; break
                except Exception:
                    time.sleep(0.4 * (attempt + 1))
                    try: self.sha = self.call("GET", self.url + "?ref=live")["sha"]
                    except Exception: pass


def write_state(line):
    try:
        tmp = STATE_DIR + "/state.new"
        with open(tmp, "w") as f: f.write(line + "\n")
        os.chmod(tmp, 0o644); os.replace(tmp, STATE_DIR + "/state")
    except OSError:
        pass


def guard(run, sender):
    events = []; lowest = None; ended = 0; last_end = 0; last_note = 0; last_none = 0; last_state = ""; tick = 0
    def note():
        head = [f"run {run} | written {time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime())} UTC | lowest free memory {lowest} MB | processes ended by the guard {ended}",
                f"levels: note under {NOTE_MB} MB, end the biggest Lean process under {KILL_MB} MB", ""]
        sender.push("\n".join(head + events[-160:]) + "\n")
    while True:
        av, swap, swapfree = meminfo(); now = time.time()
        if tick % 60 == 0: protect()
        tick += 1
        if av is None:
            line = "guard unknown (free memory not readable)"
        else:
            lowest = av if lowest is None else min(lowest, av)
            if av < NOTE_MB:
                procs = None
                if now - last_note >= NOTE_GAP_S:
                    procs = scan(); last_note = now
                    events.append(f"{time.strftime('%H:%M:%S', time.gmtime(now))} free {av} MB (swap free {swapfree} of {swap} MB): the biggest processes")
                    events.extend(table(procs)); note()
                if av < KILL_MB and now - last_end >= KILL_GAP_S:
                    procs = scan()
                    for p in procs:
                        if p["family"]: adjust(p["pid"], 800)
                    v = pick(procs); stamp = time.strftime('%H:%M:%S', time.gmtime(now))
                    if v:
                        try:
                            os.kill(v["pid"], signal.SIGKILL); ended += 1; last_end = now
                            events.append(f"{stamp} free {av} MB: ENDED {v['name']} pid {v['pid']} with {v['rss']:.0f} MB, lane {v['lane']}{' | ' + v['what'] if v['what'] else ''}")
                        except OSError as e:
                            events.append(f"{stamp} free {av} MB: could not end {v['name']} pid {v['pid']}: {type(e).__name__}")
                        events.extend(table(procs)); note()
                    elif now - last_none >= 60:
                        last_none = now
                        events.append(f"{stamp} free {av} MB: nothing ended, no Lean process with {MIN_VICTIM_MB} MB or more")
                        events.extend(table(procs)); note()
            line = f"guard on {lowest} {ended} {int(last_end)} swap {swap}"
        if line != last_state: write_state(line); last_state = line
        time.sleep(0.5 if av is not None and av < NOTE_MB else 1)


def selftest():
    P = lambda pid, rss, name, exe="", args=(), cwd="": dict(pid=pid, rss=rss, name=name, family=family(name, exe, args[0] if args else ""),
                                                           lane=describe(name, exe, list(args), cwd)[0], what=describe(name, exe, list(args), cwd)[1])
    tc = "/home/runner/.elan/toolchains/leanprover--lean4---v4.38.0-rc2/bin/"
    procs = [P(10, 9000, "node", "/usr/bin/node", ["claude", "--token", "ghp_" + "a" * 36]),
             P(11, 7000, "lean", tc + "lean", ["lean", "-o", "x.olean", "TauCeti/Order/Thin.lean"], "/home/runner/.local/share/tauceti/state/worker82/repo"),
             P(12, 800, "lake", tc + "lake", ["lake", "build", "--iofail"], "/w/worker81/x"),
             P(13, 5000, "Runner.Worker", "/home/runner/actions-runner/cached/bin/Runner.Worker", ["Runner.Worker"]),
             P(14, 400, "lean", tc + "lean", ["lean", "A.lean"]),
             P(15, 6000, "0123456789abcde", "/home/runner/.cache/tauceti/local-axioms/" + "ab" * 32, ["x", "/tmp/modules.txt", "TauCeti"])]
    assert pick(procs)["pid"] == 11, "the biggest Lean process is chosen, never node or the runner"
    assert pick([p for p in procs if p["pid"] != 11])["pid"] == 15, "the verifier's native checker counts as Lean family"
    assert pick([procs[0], procs[3], procs[4]]) is None, "nothing but small Lean processes: nothing is ended"
    assert pick([dict(procs[1], pid=1)]) is None
    assert family("ab" * 32, "/opt/local-lint-cache/" + "ab" * 32) and family("cd" * 32, "/opt/local-axioms-cache/" + "cd" * 32), "the checkers inside the worker's sandbox"
    assert not family("ab" * 31, "/opt/x/" + "ab" * 31) and not family("node", "/opt/local-lint-cache/node")
    assert procs[1]["lane"] == "worker82" and procs[1]["what"] == "TauCeti/Order/Thin.lean" and procs[2]["lane"] == "worker81"
    assert procs[0]["what"] == "" and "ghp_" not in "\n".join(table(procs)), "no arguments of other programs"
    assert "[cut]" in clean("lean --x=" + "Q" * 40) and "QQQQ" not in clean("lean --x=" + "Q" * 40)
    assert not family("python3", "/usr/bin/python3.12") and family("clang", tc + "clang") and not family("Runner.Worker", "/x/Runner.Worker")
    assert len(table(procs * 3)) == 10 and table(procs)[0].startswith("  9000 MB node pid 10 lane -")
    print("memguard: selftest ok")
    return 0


def main(argv):
    if argv == ["--selftest"]: return selftest()
    if len(argv) != 3 or argv[0] != "start" or not argv[1].isdigit() or not re.fullmatch(r"[\w.-]+/[\w.-]+", argv[2]):
        print(__doc__.strip().splitlines()[-2].strip(), file=sys.stderr); return 2
    if os.geteuid() != 0:
        print("memguard: not root, not started", file=sys.stderr); return 3
    token = sys.stdin.readline().strip()
    os.makedirs(STATE_DIR, mode=0o755, exist_ok=True)
    if os.fork(): return 0                      # the caller goes on at once
    os.setsid()
    if os.fork(): os._exit(0)
    null = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2): os.dup2(null, fd)
    os.chdir("/")
    for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP): signal.signal(s, signal.SIG_IGN)
    try:
        import ctypes
        ctypes.CDLL(None, use_errno=True).mlockall(3)      # stays in memory when the machine starts to swap
    except Exception:
        pass
    sender = Sender(token, argv[2], argv[1]); sender.start()
    while True:
        try: guard(argv[1], sender)
        except Exception as e:
            write_state(f"guard error {type(e).__name__}"); time.sleep(5)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
