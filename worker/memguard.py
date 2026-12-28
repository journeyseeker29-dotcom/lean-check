#!/usr/bin/env python3
"""Memory guard of a worker machine (tc-worker.yml, step "Memory guard").

Why: 28 Dec 2026, five machines were ended by GitHub from outside when their memory ran out. The cause (the guard's own
note of run 52400666581): `lake build` of ONE lane compiled several huge files of the library at the same time
(GroupTheory/SpecificGroups/Sporadic/..., 5-7 GB each and still growing); a pull request that touches something below
them rebuilds them.

What it does, as root, in its own session, beside the round (it never touches the official worker or what it checks):
  every second   reads MemAvailable and the list of processes (twice a second under 8500 MB free).
  turns          (the real fix) huge compilations run one after the other on the machine, across both lanes. A `lean`
                 that compiles a file of the list HEAVY is paused (SIGSTOP) right at its start while another listed one
                 runs, and continued (SIGCONT) when that one has ended. Under 6500 MB free the same holds for every
                 `lean` compilation of 1000 MB or more, listed or not, until 8500 MB are free again (then one more is
                 let go every 5 s). One always runs on: the listed one that runs, else the oldest; lake is never paused; a
                 paused process loses nothing, its build only takes longer.
  never left paused: the one that runs has ended -> the oldest paused one goes on; paused for 45 minutes -> continued and
                 never paused again; its lake has gone -> continued; an error in the guard -> all continued; the guard
                 itself ended or killed -> a second small process (the keeper) continues all; a new start -> all continued.
  under 4000 MB  notes the ten biggest processes (name, memory, lane, for Lean the file) and sends them at once to
                 killed/<run>.txt on branch live of the private report repository (at most once in 5 minutes).
  under 1500 MB  and free memory plus free swap under 3000 MB: last resort. It ends (SIGKILL) the biggest process of the
                 Lean family (lean, lake, the toolchain's programs, the verifier's native checkers) that holds at least
                 500 MB, at most one every 3 seconds, and sends the note again with what it ended. No such process: it ends nothing
                 and says so in the note. While swap is left nothing is ended: two files of the library need 13.9 GB
                 alone (measured 28 Dec 2026, runs 52406422662 and 52406432337) and fit only with the swap.
  always         the runner's own programs are made the last choice of the kernel (oom_score_adj -900), Lean
                 processes seen in a low-memory scan the first (800).
An ended process is a failed check, never a pass: lake reports the module as failed, and the verifier's stages take
any exit other than 0 (a signal gives a negative one) as failure. A paused and continued process is the same process:
nothing of its result changes. The guard changes no file of a lane.
Its state is one line in /run/tc-memguard/state, which the 5-minute status report copies:
  guard on <lowest free MB seen> <processes ended> <time of the last one or 0> swap <MB> paused <now> <pauses so far>
Security: the token of the report repository comes on stdin and stays in this root process (never in arguments, the
environment or a file). Sent are names, numbers and for Lean-family processes the .lean file or the first words of the
command line, with long random-looking strings cut; nothing is printed into the public log.

usage: memguard.py --selftest
       <token on stdin> | sudo python3 -I memguard.py start <run id> <owner/report-repo>
"""
import base64, json, os, re, signal, sys, threading, time

NOTE_MB, KILL_MB, MIN_VICTIM_MB, KILL_GAP_S, NOTE_GAP_S, MAX_SENDS = 4000, 1500, 500, 3, 300, 20
PAUSE_MB, RESUME_MB, BIG_MB, RELEASE_GAP_S, MAX_PAUSE_S, SWAP_KEEP_MB = 6500, 8500, 1000, 5, 2700, 1500
STATE_DIR = "/run/tc-memguard"
PROTECT = ("Runner.Listener", "Runner.Worker", "provjobd", "hosted-compute-agent")
LANE = re.compile(r"\b(worker\d+|any\d+|fix\d+)\b")
CHECKER = re.compile(r"[0-9a-f]{64}")
SECRET = re.compile(r"gh[opsu]_\w+|github_pat_\w+|sk-ant-[\w-]+|[A-Za-z0-9_\-+=%]{24,}")
# Files known not to fit side by side (note of run 52400666581, 28 Dec 2026). Each compiled alone on main 147373006
# (runs 52406422662, 52406427255, 52406432337): Conway/Two/Order 13.9 GB 112 s, Fischer/TwentyTwo/Order/Graph 13.9 GB 105 s,
# Tits/Order 10.6 GB 80 s, Rudvalis/Order 9.9 GB 48 s, Janko/Three/Sylow 8.0 GB 64 s, Fischer/TwentyTwo/Sylow 7.6 GB 55 s,
# Held/Order 7.2 GB 40 s. Dixon/ClassData/Alternating/Five: 8.8 GiB in the official worker's own measurement (3 Nov 2026).
# A new one is added here when a note names it; until then the rule for 1000 MB and more under 6500 MB free holds it.
HEAVY = re.compile(r"/TauCeti/(?:GroupTheory/SpecificGroups/(?:Sporadic/(?:Fischer/TwentyTwo/Order/Graph|Fischer/TwentyTwo/Sylow"
                   r"|Janko/Three/Sylow|Rudvalis/Order|Held/Order|Conway/Two/Order)|CFSG/BasicProperties/Tits/Order)"
                   r"|RepresentationTheory/CharacterTable/Dixon/ClassData/Alternating/Five)\.lean$")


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
    "(lane, what, file) of one process (pure). Arguments are shown for the Lean family only; file = the .lean file a `lean` compiles"
    found = LANE.search(cwd + " " + " ".join(args)[:4000])
    what = file = ""
    if family(name, exe, args[0] if args else ""):
        file = next((a for a in args[1:] if a.endswith(".lean")), "")
        what = file or " ".join(a[:40] for a in args[1:4])
    return (found.group(1) if found else "-", clean(what), file if name == "lean" else "")


def pick(procs):
    "the process to end: the biggest of the Lean family with at least MIN_VICTIM_MB, or None (pure)"
    lean = [p for p in procs if p["family"] and p["rss"] >= MIN_VICTIM_MB and p["pid"] > 1]
    return max(lean, key=lambda p: p["rss"]) if lean else None


def admit(procs, pressure, ours, exempt):
    """Whose turn it is (pure). procs: all processes; pressure: little memory free; ours: {pid: ...} paused by this guard;
    exempt: pids never paused (again). Returns (pause, go_on, release): lists of processes.
    Managed are `lean` compilations that are listed in HEAVY, or (under pressure) hold BIG_MB or more, or are paused by us.
    Of the managed ones exactly one runs: the listed one that is running (it is the one that needs the memory; the oldest
    if there are several), else the oldest that is running; if none is running, the oldest paused one goes on.
    release: paused by us but no longer managed (no pressure any more and not listed): the caller lets them go one by one."""
    lean = sorted((p for p in procs if p["name"] == "lean" and p["file"]), key=lambda p: (p["start"], p["pid"]))
    managed = [p for p in lean if p["pid"] not in exempt and
               (HEAVY.search(p["file"]) or (pressure and (p["rss"] >= BIG_MB or p["pid"] in ours)))]
    running = [p for p in managed if p["pid"] not in ours]
    keep = next((p for p in running if HEAVY.search(p["file"])), running[0] if running else None)
    pause = [p for p in running if p is not keep]
    waiting = [p for p in managed if p["pid"] in ours]
    go_on = waiting[:1] if not running else []
    ids = {p["pid"] for p in managed}
    release = [p for p in lean if p["pid"] in ours and p["pid"] not in ids]
    return pause, go_on, release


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


_known = {}     # (pid, start, comm) -> (name, family, lane, what, file): the command line is read once per process


def scan(least=100):
    "every `lean`/`lake` and every process with at least `least` MB: pid, ppid, start, state, rss, name, family, lane, what, file"
    page = os.sysconf("SC_PAGE_SIZE") / 1048576
    out = []; alive = set()
    for p in os.listdir("/proc"):
        if not p.isdigit(): continue
        d = "/proc/" + p
        try:
            with open(d + "/stat") as f: s = f.read()
            comm = s[s.index("(") + 1:s.rindex(")")]; f2 = s[s.rindex(")") + 2:].split()
            state, ppid, start, rss = f2[0], int(f2[1]), int(f2[19]), int(f2[21]) * page
            if rss < least and comm not in ("lean", "lake"): continue
            key = (int(p), start, comm); alive.add(key)
            if key not in _known:
                try: exe = os.readlink(d + "/exe")
                except OSError: exe = ""
                with open(d + "/cmdline", "rb") as f: args = f.read(8000).decode("utf8", "replace").split("\0")
                try: cwd = os.readlink(d + "/cwd")
                except OSError: cwd = ""
                name = os.path.basename(exe.replace(" (deleted)", "")) or comm
                _known[key] = (name, family(name, exe, args[0] if args else "")) + describe(name, exe, args, cwd)
            name, fam, lane, what, file = _known[key]
            out.append({"pid": int(p), "ppid": ppid, "start": start, "state": state, "rss": rss, "name": name, "family": fam,
                        "lane": lane, "what": what, "file": file})
        except (OSError, ValueError, IndexError):
            continue        # the process ended meanwhile
    for key in [k for k in _known if k not in alive]: del _known[key]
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


def start_of(pid):
    try:
        with open(f"/proc/{pid}/stat") as f: s = f.read()
        return int(s[s.rindex(")") + 2:].split()[19])
    except (OSError, ValueError, IndexError):
        return None


def signal_same(pid, start, sig):
    "the signal only for the very process that was meant (same start time)"
    if start_of(pid) != start: return False
    try: os.kill(pid, sig); return True
    except OSError: return False


def continue_all():
    "everything this guard (or one before it) paused goes on: the list on disk, and every stopped `lean` compilation"
    try:
        with open(STATE_DIR + "/paused") as f: listed = [l.split() for l in f]
    except OSError:
        listed = []
    for x in listed:
        if len(x) == 2 and x[0].isdigit() and x[1].isdigit(): signal_same(int(x[0]), int(x[1]), signal.SIGCONT)
    try:
        for p in scan():
            if p["name"] == "lean" and p["file"] and p["state"] == "T": signal_same(p["pid"], p["start"], signal.SIGCONT)
    except Exception:
        pass
    write_paused({})


def write_paused(ours):
    try:
        tmp = STATE_DIR + "/paused.new"
        with open(tmp, "w") as f: f.write("".join(f"{pid} {o['start']}\n" for pid, o in ours.items()))
        os.replace(tmp, STATE_DIR + "/paused")
    except OSError:
        pass


def keeper(read_end):
    "a second process: when the guard is gone, for whatever reason, everything it paused goes on"
    try:
        while os.read(read_end, 1): pass
    except OSError:
        pass
    continue_all(); os._exit(0)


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


def guard(run, sender, ours):
    "ours: {pid: {start, ppid, since, file}} of the processes paused by this guard (the caller continues them if this ends)"
    events = []; lowest = None; ended = 0; last_end = 0; last_note = 0; last_none = 0; last_state = ""; tick = 0
    pressure = False; exempt = set(); pauses = 0; last_release = 0; last_turn_note = 0
    stamp = lambda t: time.strftime('%H:%M:%S', time.gmtime(t))
    def note():
        head = [f"run {run} | written {time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime())} UTC | lowest free memory {lowest} MB | processes ended by the guard {ended} | paused and continued {pauses}",
                f"levels: huge compilations in turn (listed files always, every lean of {BIG_MB} MB or more under {PAUSE_MB} MB free), note under {NOTE_MB} MB, end the biggest Lean process under {KILL_MB} MB when memory plus swap left is under {KILL_MB + SWAP_KEEP_MB} MB", ""]
        sender.push("\n".join(head + events[-160:]) + "\n")
    def go(pid, why):
        o = ours.pop(pid, None)
        if o is None: return
        signal_same(pid, o["start"], signal.SIGCONT); write_paused(ours)
        events.append(f"{stamp(time.time())} CONTINUED lean pid {pid} after {time.time() - o['since']:.0f} s ({why}) | {clean(o['file'])}")
    while True:
        av, swap, swapfree = meminfo(); now = time.time()
        if tick % 60 == 0: protect()
        tick += 1
        if av is None:
            for pid in list(ours): go(pid, "free memory not readable")
            line = "guard unknown (free memory not readable)"
        else:
            lowest = av if lowest is None else min(lowest, av)
            pressure = av < PAUSE_MB or (pressure and av < RESUME_MB)
            procs = scan(); alive = {p["pid"]: p for p in procs}
            # paused ones that are gone, whose lake has gone, or that have waited too long
            for pid, o in list(ours.items()):
                p = alive.get(pid)
                if p is None or p["start"] != o["start"]: ours.pop(pid); write_paused(ours)
                elif p["ppid"] != o["ppid"]: exempt.add(pid); go(pid, "its lake has gone")
                elif now - o["since"] > MAX_PAUSE_S: exempt.add(pid); go(pid, f"paused for {MAX_PAUSE_S // 60} minutes, not paused again")
            pause, go_on, release = admit(procs, pressure, ours, exempt)
            for p in pause:
                holder = next((q for q in procs if q["name"] == "lean" and q["file"] and q["pid"] not in ours and q["pid"] != p["pid"]
                               and q["pid"] not in exempt and (HEAVY.search(q["file"]) or q["rss"] >= BIG_MB)), None)
                if signal_same(p["pid"], p["start"], signal.SIGSTOP):
                    ours[p["pid"]] = {"start": p["start"], "ppid": p["ppid"], "since": now, "file": p["file"]}; pauses += 1; write_paused(ours)
                    events.append(f"{stamp(now)} free {av} MB: PAUSED lean pid {p['pid']} with {p['rss']:.0f} MB, lane {p['lane']} | {p['what']}"
                                  + (f" | runs first: pid {holder['pid']} with {holder['rss']:.0f} MB, lane {holder['lane']}" if holder else ""))
            for p in go_on: go(p["pid"], "its turn")
            if release and now - last_release >= RELEASE_GAP_S: last_release = now; go(release[0]["pid"], f"{av} MB free again")
            if pause and now - last_turn_note >= NOTE_GAP_S:        # the first pause, then at most once in 5 minutes
                last_turn_note = now; events.extend(table(procs)); note()
            if av < NOTE_MB:
                if now - last_note >= NOTE_GAP_S:
                    last_note = now
                    events.append(f"{stamp(now)} free {av} MB (swap free {swapfree} of {swap} MB): the biggest processes")
                    events.extend(table(procs)); note()
                if av < KILL_MB and (swapfree is None or av + swapfree < KILL_MB + SWAP_KEEP_MB) and now - last_end >= KILL_GAP_S:
                    for p in procs:
                        if p["family"]: adjust(p["pid"], 800)
                    v = pick(procs)
                    if v:
                        try:
                            os.kill(v["pid"], signal.SIGKILL); ended += 1; last_end = now
                            events.append(f"{stamp(now)} free {av} MB, swap free {swapfree} MB: ENDED {v['name']} pid {v['pid']} with {v['rss']:.0f} MB, lane {v['lane']}{' | ' + v['what'] if v['what'] else ''}"
                                          + (" (it was paused)" if v["pid"] in ours else ""))
                        except OSError as e:
                            events.append(f"{stamp(now)} free {av} MB: could not end {v['name']} pid {v['pid']}: {type(e).__name__}")
                        events.extend(table(procs)); note()
                    elif now - last_none >= 60:
                        last_none = now
                        events.append(f"{stamp(now)} free {av} MB: nothing ended, no Lean process with {MIN_VICTIM_MB} MB or more")
                        events.extend(table(procs)); note()
            line = f"guard on {lowest} {ended} {int(last_end)} swap {swap} paused {len(ours)} {pauses}"
        if line != last_state: write_state(line); last_state = line
        time.sleep(0.5 if av is not None and av < RESUME_MB else 1)


def selftest():
    def P(pid, rss, name, exe="", args=(), cwd="", start=None):
        lane, what, file = describe(name, exe, list(args), cwd)
        return dict(pid=pid, ppid=2, start=pid if start is None else start, state="R", rss=rss, name=name,
                    family=family(name, exe, args[0] if args else ""), lane=lane, what=what, file=file)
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
    # turns
    S = "/home/runner/.local/share/tauceti/state/worker82/sources/abc/checkout/TauCeti/GroupTheory/SpecificGroups/Sporadic/"
    L = lambda pid, rss, f, **k: P(pid, rss, "lean", tc + "lean", ["lean", f, "-o", "x"], **k)
    held, conway, janko = L(20, 300, S + "Held/Order.lean"), L(21, 200, S + "Conway/Two/Order.lean"), L(22, 150, S + "Janko/Three/Sylow.lean")
    small, big1, big2 = L(23, 400, "/x/TauCeti/A.lean"), L(24, 2500, "/x/TauCeti/B.lean"), L(25, 1800, "/x/TauCeti/C.lean")
    lake = P(26, 3000, "lake", tc + "lake", ["lake", "build", S + "Held/Order.lean"])
    ids = lambda r: [[p["pid"] for p in x] for x in r]
    assert held["file"].endswith("Held/Order.lean") and lake["file"] == "" and HEAVY.search(held["file"]) and not HEAVY.search(S + "Held/Basic.lean")
    assert ids(admit([held], False, {}, set())) == [[], [], []], "one listed file alone: nothing happens"
    assert ids(admit([janko, conway, held, small, big1, big2, lake], False, {}, set())) == [[21, 22], [], []], "listed files in turn, the oldest runs; others and lake untouched"
    assert ids(admit([held, conway, janko, small, big1, lake], False, {21: 1, 22: 1}, set())) == [[], [], []], "while the first runs the paused ones wait"
    assert ids(admit([conway, janko, small, big1], False, {21: 1, 22: 1}, set())) == [[], [21], []], "the first has ended: the oldest paused one goes on, one only"
    assert ids(admit([small, big1, big2, lake], False, {}, set())) == [[], [], []], "no pressure: files that are not listed are never paused"
    assert ids(admit([small, big1, big2, lake], True, {}, set())) == [[25], [], []], "pressure: of the big ones only the oldest runs; small ones and lake go on"
    assert ids(admit([small, big1, dict(big2, rss=100)], True, {25: 1}, set())) == [[], [], []], "a paused one stays paused under pressure even when its memory was swapped out"
    assert ids(admit([small, big1, big2], False, {25: 1}, set())) == [[], [], [25]], "pressure gone: the paused one that is not listed is released"
    assert ids(admit([held, conway, big1, big2], True, {}, set())) == [[21, 24, 25], [], []], "pressure and listed together: one runs"
    assert ids(admit([big1, big2, L(27, 9000, S + "Fischer/TwentyTwo/Order/Graph.lean")], True, {}, set())) == [[24, 25], [], []], \
        "pressure: the listed file that runs keeps its turn, older files of the other lane wait for it"
    assert ids(admit([big1, big2, L(27, 9000, S + "Fischer/TwentyTwo/Order/Graph.lean")], True, {27: 1}, set())) == [[25], [], []], \
        "a listed one that is paused takes nobody's turn"
    assert HEAVY.search("/x/TauCeti/RepresentationTheory/CharacterTable/Dixon/ClassData/Alternating/Five.lean") and \
        HEAVY.search("/x/TauCeti/GroupTheory/SpecificGroups/CFSG/BasicProperties/Tits/Order.lean") and \
        not HEAVY.search("/x/TauCeti/RepresentationTheory/CharacterTable/Dixon/ClassData/Alternating/Six.lean")
    assert ids(admit([held, conway, janko], False, {22: 1}, {21})) == [[], [], []], "one that waited too long is never paused again"
    assert ids(admit([dict(conway, state="T"), dict(janko, state="T")], True, {21: 1, 22: 1}, set())) == [[], [21], []], "never all paused"
    assert ids(admit([lake, P(30, 5000, "ab" * 32, "/opt/local-lint-cache/" + "ab" * 32, ["x", "/tmp/m.lean"])], True, {}, set())) == [[], [], []], "only lean compilations are paused"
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
    adjust(os.getpid(), -1000)
    continue_all()                              # what a guard before this one may have left paused
    r, w = os.pipe()
    if os.fork() == 0:
        os.close(w); keeper(r)
    os.close(r)
    try:
        import ctypes
        ctypes.CDLL(None, use_errno=True).mlockall(3)      # stays in memory when the machine starts to swap
    except Exception:
        pass
    sender = Sender(token, argv[2], argv[1]); sender.start()
    while True:
        ours = {}
        try: guard(argv[1], sender, ours)
        except Exception as e:
            for pid, o in list(ours.items()): signal_same(pid, o["start"], signal.SIGCONT)
            continue_all(); write_state(f"guard error {type(e).__name__}"); time.sleep(5)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
