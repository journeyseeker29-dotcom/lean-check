#!/usr/bin/env python3
"""Test of the lanes at the official worker's limit of open pull requests (tc-worker.yml: round, lane). No AI, no secret,
made-up data.

It takes round(), refill(), lane() and the lines that start the lanes out of .github/workflows/tc-worker.yml of this
branch, word for word, and runs them in bash with stand-ins: `tauceti` (a script that writes the official worker's log
lines and ends with the planned code; no model, no network), `gh` (a file as the list of waiting repairs), and shell
functions for time (sleep returns at once, a planned number of seconds is added to SECONDS after each worker), disk and the
lane's set-up. find, tail and grep, which the new lines use, are the real ones. Every case that must be unchanged runs
twice, with the functions of this branch and with those of the commit before it (BASE), and both must give the same
output, exit code, lane files, calls and worker arguments.

  S  the change only adds lines, all of them inside round() and lane(); the step's shell text still parses
  A  the worker says "N open PRs in selected scope (>= 200) - backpressure, not authoring" in a lane's FIRST round: one
     look, one plain line, the lane ends with 69 (two lanes; one lane; GitHub as the server; the worker's "at least N";
     after one ordinary look; with kept work); beside it the old way: 30 looks
  B  the same in the SECOND round: the lane ends well (0), no waiting repair is asked for, nothing is kept
  E  the other lane of the machine goes on: it finishes its round, asks for a waiting repair and is not refused
  C  ordinary quick 75 (the list of open pull requests is changing) and then a good round; the worker's "open PR count
     incomplete"; an old limit line further up in the log; a limit line that an earlier try left as the last line; 30
     looks without end: all unchanged
  D  75 after an agent ran (long: the lane ends with 75; short: the start begins again): unchanged
  F  list mode (nothing free; a next item named; the limit line): unchanged
  G  repair rounds (one; one that ends with 75 and the limit line; a pair): unchanged
  H  dry run with the limit line: unchanged
  J  a proof lane that goes on with a waiting repair: unchanged

Exit 0 only if every point passed. usage: python3 -I -X utf8 klaus-test/test_open_limit.py [file of the old workflow]
"""
import difflib, os, re, shutil, subprocess, sys, tempfile, urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH_ = ".github/workflows/tc-worker.yml"
BASE = "75151b7f6d0e7de294c8d43e0bc3751a1125e4a4"      # free-choice before the change
RAW = "https://raw.githubusercontent.com/journeyseeker29-dotcom/lean-check/%s/" + PATH_
LINE = "tc-worker: 200 or more of our pull requests are open; %s begins no new proof"
ADDED = 12
# jq.exe on Windows ends its lines with CR LF; the list of waiting repairs is read through `jq | base64 -d`
WINDOWS = r"""jq() { local o r; o=$(command jq "$@"); r=$?; printf '%s\n' "${o//$'\r'/}"; return $r; }"""
BASH = (shutil.which("bash") or "bash") if os.name == "nt" else "bash"      # on Windows: the first bash of PATH (Git Bash), not system32

HARNESS = r"""set +e
T='@T@'
export RUNNER_TEMP="$T/rt" HOME="$T/home" PATH="$T/bin:$PATH" GITHUB_RUN_ID=5999
mkdir -p "$RUNNER_TEMP" "$HOME"
# stand-ins for what is not under test: time, disk, the set-up of a lane
sleep() { echo "sleep $1" >> "$T/sleeps"; case "$1" in 720|1500) local k; for k in $(seq 1 400); do command sleep 0.2; done; exit ;; esac; }
timeout() { shift 3; local w=worker1 k r a=("$@"); for k in "${!a[@]}"; do [ "${a[$k]}" != --worker-id ] || w=${a[$((k + 1))]}; done
  "$@"; r=$?; k=$(cat "$T/advance-$w" 2>/dev/null); SECONDS=$((SECONDS + ${k:-0})); return $r; }
df() { echo Avail; echo 99999; }
du() { :; }; flock() { :; }; pkill() { :; }; pgrep() { :; }; mountpoint() { return 1; }
seedstore() { echo "seedstore $1" >> "$T/calls"; }
lanetmp() { LT=(); }
keepwork() { echo "keepwork $1" >> "$T/calls"; }
@WINDOWS@
@FUNCTIONS@
@MAIN@
"""

TAUCETI = r"""#!/usr/bin/env bash
# stand-in for the official worker. Plan: $T/plan-<worker id>, one line per call: <kind> <exit code> <pretend seconds> <real seconds>
T='@T@'
w=worker1; a=("$@"); for i in "${!a[@]}"; do [ "${a[$i]}" != --worker-id ] || w=${a[$((i + 1))]}; done
n=$(( $(cat "$T/count-$w" 2>/dev/null || echo 0) + 1 )); echo "$n" > "$T/count-$w"
printf '%s\n' "$@" > "$T/args-$w-$n"
line=$(sed -n "${n}p" "$T/plan-$w" 2>/dev/null)
if [ -z "$line" ]; then echo "stand-in: call $n of $w is not in the plan"; echo 0 > "$T/advance-$w"; exit 98; fi
set -- $line; kind=$1; rc=$2; adv=${3:-0}; real=${4:-0}
ld="$HOME/.local/share/tauceti/logs/$w"; mkdir -p "$ld"; f="$ld/work-20261229.log"
sleep 0.2
dash=$(printf '\342\200\224')
say() { printf '2026-12-29 04:26:27 tauceti: %s\n' "$1" | tee -a "$f"; }
survey() { say "github: 2570 open PRs; 622 awaiting-CI (0 mine), 31 awaiting-review (0)"; [ -z "$1" ] || say "$1"
  say "forgejo: 563 open PRs; 0 awaiting-CI (0 mine), 563 unlabeled"; say "resources: 26.8s wall, 2.1s CPU (7.8% average; 100%=one core), max process RSS 125.2 MiB"; }
agent() { echo '{"type":"result","subtype":"success"}' > "$ld/agent-20261229-$n.log"; }
limit="roadmap: 204 open PRs in selected scope (>= 200) $dash backpressure, not authoring"
case "$kind" in
  bp) survey; say "$limit" ;;
  bpatleast) survey "github: account open-PR count unavailable; roadmap authoring waits for it"
    say "roadmap: at least 203 open PRs in selected scope (>= 200) $dash backpressure, not authoring" ;;
  incomplete) survey "github: account open-PR count unavailable; roadmap authoring waits for it"
    say "roadmap: open PR count incomplete in selected scope (150 known, limit 200) $dash backpressure, not authoring" ;;
  moving) survey "GitHub target-marker inventory lacks the current markers of #74064; new authoring waits for complete target coverage"
    say "no eligible PR work on the selected forges" ;;
  silent) : ;;
  listnone) survey; say "roadmap: the target list offers nothing to author (every target has a pull request)" ;;
  listnext) survey; say "roadmap: none of the 3 eligible target(s) of grh.md tried this round could be claimed; the next round starts at Area/item)" ;;
  agent) survey; agent; say "roadmap: the session of call $n has ended" ;;
  agentbp) survey; agent; say "$limit" ;;
  *) echo "stand-in: unknown kind $kind"; exit 97 ;;
esac
[ "$real" = 0 ] || sleep "$real"
echo "$adv" > "$T/advance-$w"
exit "$rc"
"""

GH = r"""#!/usr/bin/env bash
# stand-in for gh: the list of waiting repairs is the file $T/queue; nothing else is answered
T='@T@'
echo "gh $1 $2 $3" | cut -c1-110 >> "$T/calls"
case "$*" in
  *"-X PUT"*) for x in "$@"; do case "$x" in content=*) printf '%s' "${x#content=}" | base64 -d > "$T/queue" ;; esac; done; exit 0 ;;
  *contents/queue/*) printf '{"sha":"abc","content":"%s"}\n' "$(base64 -w0 "$T/queue")" ;;
  *) echo "gh stand-in: unexpected call: $*" >&2; exit 1 ;;
esac
"""

DEFAULTS = dict(KIND="roadmap", FORGE="project", DRY="false", TARGETS="", AREA="any5", SECOND="", AGAIN="0", BILLING="subscription",
                MODEL="m", EFFORT="high", SKIP="", RESUME="", INSTRUCTIONS="false", CHECK="false", CLAIM_TTL="21600", GRANT="10")
results = []


def point(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name + ((": " + detail) if detail and not ok else ""), flush=True)


def one(pattern, text, what):
    found = re.findall(pattern, text, re.M | re.S)
    if len(found) != 1:
        raise SystemExit("test_open_limit: %s found %d times in the workflow, expected once" % (what, len(found)))
    return found[0]


def dedent(block):
    return "\n".join(l[10:] if l.startswith(" " * 10) else l.lstrip() for l in block.split("\n"))


def pieces(text):
    f = {k: one(r"^          %s\(\) \{.*?\n          \}\n" % k, text, k + "()") for k in ("round", "refill", "lane")}
    single = one(r'^          if \[ -z "\$SECOND" \]; then lane "\$AREA" 1; exit \$\?; fi\n', text, "the start of a single lane")
    many = one(r"^          pids=\(\); for x in .*?\n          exit \$bad\n", text, "the start of several lanes")
    return f, dedent("".join(f[k] for k in ("round", "refill", "lane"))), dedent(single + many)


def old_text():
    if len(sys.argv) > 1:
        return open(sys.argv[1], encoding="utf8", newline="").read().replace("\r\n", "\n")
    r = subprocess.run(["git", "-C", HERE, "show", BASE + ":" + PATH_], capture_output=True, timeout=60)
    if r.returncode == 0 and r.stdout:
        return r.stdout.decode("utf8")
    with urllib.request.urlopen(RAW % BASE, timeout=60) as a:
        return a.read().decode("utf8")


def sh_path(p):
    if os.name != "nt":
        return p
    return subprocess.run(["cygpath", "-u", p], capture_output=True, timeout=30, check=True).stdout.decode().strip()


def write(path, text):
    with open(path, "w", encoding="utf8", newline="\n") as f:
        f.write(text)
    os.chmod(path, 0o755)


def norm(s, tsh):
    s = s.replace(tsh, "<T>")
    s = re.sub(r"\b1[0-9]{9}\b", "<t>", s)
    s = re.sub(r"after \d+ (s|minutes)", r"after N \1", s)
    return s


def run(root, tag, funcs, main, plans, env=None, queue="", seed=None, keep=False):
    """one made-up machine. plans: worker id -> list of "<kind> <code> <pretend s> <real s>". Returns what it left."""
    t = os.path.join(root, tag)
    os.makedirs(os.path.join(t, "bin"))
    tsh = sh_path(t)
    write(os.path.join(t, "bin", "tauceti"), TAUCETI.replace("@T@", tsh))
    write(os.path.join(t, "bin", "gh"), GH.replace("@T@", tsh))
    write(os.path.join(t, "queue"), queue)
    for w, lines in plans.items():
        write(os.path.join(t, "plan-" + w), "".join(l + "\n" for l in lines))
    for w, lines in (seed or {}).items():          # log lines of an earlier time, older than every try
        d = os.path.join(t, "home", ".local", "share", "tauceti", "logs", w)
        os.makedirs(d)
        write(os.path.join(d, "work-20261229.log"), "".join("2026-12-29 03:00:00 tauceti: " + l + "\n" for l in lines))
        old = os.path.getmtime(os.path.join(d, "work-20261229.log")) - 600
        os.utime(os.path.join(d, "work-20261229.log"), (old, old))
    if keep:
        os.makedirs(os.path.join(t, "rt", "keep"))
    write(os.path.join(t, "harness.sh"), HARNESS.replace("@T@", tsh).replace("@WINDOWS@", WINDOWS if os.name == "nt" else "").replace("@FUNCTIONS@", funcs).replace("@MAIN@", main))
    e = dict(os.environ)
    e.update(DEFAULTS)
    e.update(env or {})
    e.pop("WID", None)
    r = subprocess.run([BASH, tsh + "/harness.sh"], capture_output=True, timeout=300, env=e, cwd=t)
    rt = os.path.join(t, "rt")
    rd = lambda p: open(p, encoding="utf8", errors="replace").read() if os.path.exists(p) else ""
    out = r.stdout.decode("utf8", "replace") + r.stderr.decode("utf8", "replace")
    res = dict(
        rc=r.returncode, out=norm(out, tsh),
        lanes={n[5:]: norm(rd(os.path.join(rt, n)).strip(), tsh) for n in sorted(os.listdir(rt)) if n.startswith("lane-")},
        marks=sorted(n for n in os.listdir(rt) if n.startswith(("listend-", "openlimit-"))),
        calls=norm(rd(os.path.join(t, "calls")), tsh).splitlines(),
        sleeps=rd(os.path.join(t, "sleeps")).split("\n"),
        count={n[6:]: int(rd(os.path.join(t, n)).strip()) for n in sorted(os.listdir(t)) if n.startswith("count-")},
        args={n[5:]: norm(rd(os.path.join(t, n)), tsh) for n in sorted(os.listdir(t)) if n.startswith("args-")},
    )
    write(os.path.join(root, tag + ".txt"), "exit %d\n%s\n%r\n%r\n%r\n" % (res["rc"], res["out"], res["lanes"], res["calls"], res["count"]))
    return res


def same(a, b, ordered=True):
    """is everything that two runs left the same? Returns the names of what differs."""
    diff = [k for k in ("rc", "lanes", "marks", "count", "args") if a[k] != b[k]]
    for k in ("out", "calls", "sleeps"):
        x, y = (a[k].splitlines() if k == "out" else a[k]), (b[k].splitlines() if k == "out" else b[k])
        if (x != y) if ordered else (sorted(x) != sorted(y)):
            diff.append(k)
    return diff


def main():
    new = open(os.path.join(HERE, *PATH_.split("/")), encoding="utf8", newline="").read()
    if os.name == "nt":      # a checkout on Windows may carry CRLF in the folder (core.autocrlf); the commit has LF
        new = new.replace("\r\n", "\n")
    old = old_text()
    nf, nfun, nmain = pieces(new)
    of, ofun, omain = pieces(old)

    # S: the change itself
    ops = [o for o in difflib.SequenceMatcher(None, old.split("\n"), new.split("\n"), autojunk=False).get_opcodes() if o[0] != "equal"]
    added = [l for o in ops for l in new.split("\n")[o[3]:o[4]]]
    point("S1 the change only adds lines (%d), none is removed or altered" % len(added), ops and all(o[0] == "insert" for o in ops) and len(added) == ADDED)
    rest = (new.replace(nf["round"], of["round"]).replace(nf["lane"], of["lane"]))
    point("S2 outside round() and lane() the file is the old one, byte for byte; refill() and the lane starts are unchanged",
          rest == old and nf["refill"] == of["refill"] and nmain == omain and nf["round"] != of["round"] and nf["lane"] != of["lane"])
    point("S3 the file is ASCII and has no carriage return, as before", new.isascii() and "\r" not in new and old.isascii())
    step = one(r"^      - name: Worker round\n.*?^        run: \|\n(.*?)^      - name: ", new, "the step Worker round")
    with tempfile.TemporaryDirectory() as d:
        write(os.path.join(d, "step.sh"), dedent(step))
        r = subprocess.run([BASH, "-n", sh_path(d) + "/step.sh"], capture_output=True, timeout=60)
    point("S4 bash -n accepts the whole step Worker round", r.returncode == 0, r.stderr.decode("utf8", "replace")[-600:])

    root = tempfile.mkdtemp(prefix="open-limit-")
    try:
        cases(root, nfun, nmain, ofun, omain)
    finally:
        keepdir = os.environ.get("OPEN_LIMIT_KEEP")
        if keepdir:
            shutil.rmtree(keepdir, ignore_errors=True)
            shutil.copytree(root, keepdir, ignore=shutil.ignore_patterns("bin", "home", "rt"))
        shutil.rmtree(root, ignore_errors=True)
    bad = [n for n, ok in results if not ok]
    print("test_open_limit: %d of %d points passed%s" % (len(results) - len(bad), len(results), "" if not bad else "; FAILED: " + "; ".join(bad)))
    return 1 if bad else 0


def cases(root, nfun, nmain, ofun, omain):
    N = lambda tag, plans, **k: run(root, tag + "-new", nfun, nmain, plans, **k)
    O = lambda tag, plans, **k: run(root, tag + "-old", ofun, omain, plans, **k)
    ended = lambda r, lane, code: re.fullmatch(r"ended <t> code %d" % code, r["lanes"].get(lane, "")) is not None
    said = lambda r, lane: r["out"].count(LINE % lane)
    looks = lambda r: r["out"].count("waits for a settled list of open pull requests")

    def unchanged(name, plans, ordered=True, **k):
        a, b = N(name.split()[0], plans, **k), O(name.split()[0], plans, **k)
        d = same(a, b, ordered)
        point(name + ": the same as before", not d and "is not in the plan" not in a["out"] and not any(said(a, x) for x in a["lanes"]),
              "differs in " + ", ".join(d) + "\n--- new\n" + a["out"] + "\n--- old\n" + b["out"])
        return a

    # A: the limit in a lane's first round
    two = dict(AREA="any3", SECOND="any14")
    r = N("A1", {"worker3": ["bp 75"], "worker14": ["bp 75"]}, env=two)
    point("A1 two lanes, first round: one look each, the plain line once each, no wait for a settled list",
          r["count"] == {"worker14": 1, "worker3": 1} and said(r, "any3") == 1 and said(r, "any14") == 1 and looks(r) == 0 and "sleep 45" not in r["sleeps"], r["out"])
    point("A1 both lane files say `ended <time> code 69`, the machine ends as failed (1), no waiting repair is asked for",
          ended(r, "any3", 69) and ended(r, "any14", 69) and r["rc"] == 1 and r["marks"] == ["openlimit-any14", "openlimit-any3"] and not any(c.startswith("gh") for c in r["calls"]), repr((r["lanes"], r["rc"], r["marks"], r["calls"])))
    point("A1 the round's own line names the code: `round of any3 ended with 69`", "tc-worker: round of any3 ended with 69 after" in r["out"], r["out"])
    o = O("A1", {"worker3": ["bp 75"] * 30, "worker14": ["bp 75"] * 30}, env=two)
    point("A1 control, the old way: 30 looks in each lane, then code 75 and a failed machine",
          o["count"] == {"worker14": 30, "worker3": 30} and looks(o) == 58 and ended(o, "any3", 75) and ended(o, "any14", 75) and o["rc"] == 1 and o["sleeps"].count("sleep 45") == 58, repr((o["count"], looks(o), o["lanes"], o["rc"])))
    r = N("A2", {"worker5": ["bp 75"]})
    point("A2 one lane, first round: one look, the step ends with 69", r["count"] == {"worker5": 1} and r["rc"] == 69 and ended(r, "any5", 69) and said(r, "any5") == 1, r["out"])
    r = N("A3", {"worker5": ["bp 75"]}, env=dict(FORGE="github"))
    o = O("A3", {"worker5": ["bp 75"] * 6}, env=dict(FORGE="github"))
    point("A3 GitHub as the server: one look and 69 (the old way: six starts, 75)",
          r["count"] == {"worker5": 1} and r["rc"] == 69 and o["count"] == {"worker5": 6} and o["rc"] == 75 and o["out"].count("starting it again") == 5, r["out"] + o["out"])
    r = N("A4", {"worker5": ["bpatleast 75"]})
    point("A4 the worker's line `at least 203 open PRs ... (>= 200)`: the same end", r["count"] == {"worker5": 1} and r["rc"] == 69 and said(r, "any5") == 1, r["out"])
    r = N("A5", {"worker5": ["moving 75", "bp 75"]})
    point("A5 first an ordinary look (changing list), then the limit: two calls, one wait, then the end",
          r["count"] == {"worker5": 2} and looks(r) == 1 and said(r, "any5") == 1 and r["rc"] == 69, r["out"])
    r = N("A6", {"worker5": ["bp 75"]}, keep=True)
    o = O("A6", {"worker5": ["bp 75"] * 30}, keep=True)
    point("A6 kept work: the last copy is asked for once, as the old way does at its end",
          r["calls"].count("keepwork any5") == 1 and o["calls"].count("keepwork any5") == 1 and r["rc"] == 69, repr((r["calls"], o["calls"])))
    r = N("A7", {"worker5": ["agentbp 75 2000"]})
    o = O("A7", {"worker5": ["agentbp 75 2000"]})
    point("A7 (not possible in the worker today) an agent ran and the last line is the limit: one call both ways, 69 instead of 75",
          r["count"] == o["count"] == {"worker5": 1} and r["rc"] == 69 and o["rc"] == 75, r["out"] + o["out"])

    # B: the limit in the second round
    r = N("B1", {"worker5": ["agent 0 600", "bp 75"]}, env=dict(AGAIN="150"))
    point("B1 second round: two calls, the plain line once, the lane file says code 0, the step ends well",
          r["count"] == {"worker5": 2} and said(r, "any5") == 1 and looks(r) == 0 and ended(r, "any5", 0) and r["rc"] == 0 and r["marks"] == ["openlimit-any5"], r["out"] + repr(r["lanes"]))
    point("B1 no waiting repair is asked for and no third round begins (as after an ended list)",
          not any(c.startswith("gh") for c in r["calls"]) and r["out"].count("tc-worker: round of any5 ended with 0 after") == 2, r["out"] + repr(r["calls"]))
    o = O("B1", {"worker5": ["agent 0 600"] + ["bp 75"] * 30}, env=dict(AGAIN="150"))
    point("B1 control, the old way: 30 more looks, then 75", o["count"] == {"worker5": 31} and o["rc"] == 75 and ended(o, "any5", 75), repr((o["count"], o["rc"], o["lanes"])))
    r = N("B2", {"worker5": ["agent 0 600", "bp 75"]}, env=dict(AGAIN="150"), keep=True)
    point("B2 kept work: nothing is copied for the round that began no proof", "keepwork any5" not in r["calls"] and r["rc"] == 0, repr(r["calls"]))

    # E: the other lane of the machine
    r = N("E1", {"worker3": ["bp 75"], "worker14": ["agent 0 600 3"]}, env=two)
    a, b = r["out"].find(LINE % "any3"), r["out"].find("tc-worker: round of any14 ended with 0")
    point("E1 first round of any3 at the limit while any14 works: any3 ends at once (69), any14 finishes its round (0)",
          r["count"] == {"worker14": 1, "worker3": 1} and ended(r, "any3", 69) and ended(r, "any14", 0) and 0 <= a < b and r["rc"] == 1, r["out"] + repr(r["lanes"]))
    point("E1 any14 then asks for a waiting repair and is not refused because of the other lane",
          sum(c.startswith("gh api") for c in r["calls"]) == 1 and "no refill" not in r["out"], r["out"] + repr(r["calls"]))
    r = N("E2", {"worker3": ["agent 0 60", "bp 75"], "worker14": ["agent 0 9100 3"]}, env=dict(two, AGAIN="150"))
    point("E2 second round of any3 at the limit while any14 works: both lanes end well, the machine ends well",
          r["count"] == {"worker14": 1, "worker3": 2} and ended(r, "any3", 0) and ended(r, "any14", 0) and r["rc"] == 0 and said(r, "any3") == 1 and said(r, "any14") == 0, r["out"] + repr(r["lanes"]))
    r = N("E3", {"worker3": ["agent 0 600 3"], "worker14": ["bp 75"], "worker901": ["agent 0 600"]}, env=two, queue="22222\n")
    point("E3 any14 at the limit in its first round, any3 ends its round well: any3 takes the waiting repair 22222 and goes on with it",
          ended(r, "any14", 69) and ended(r, "any3", 0) and ended(r, "fix22222", 0) and r["count"] == {"worker14": 1, "worker3": 1, "worker901": 1} and r["rc"] == 1, r["out"] + repr((r["lanes"], r["count"])))

    # C: the ordinary quick 75 and everything near it
    r = unchanged("C1 ordinary quick 75 (changing list), then a good round", {"worker5": ["moving 75", "agent 0 600"]})
    point("C1 it waited once for a settled list and ended well", looks(r) == 1 and r["rc"] == 0 and r["count"] == {"worker5": 2}, r["out"])
    r = unchanged("C2 the worker's `open PR count incomplete ... backpressure, not authoring` (a count that could not be read)", {"worker5": ["incomplete 75", "agent 0 600"]})
    point("C2 it looked again and ended well", looks(r) == 1 and r["rc"] == 0, r["out"])
    stale = ["roadmap: 204 open PRs in selected scope (>= 200) \u2014 backpressure, not authoring"]
    r = unchanged("C3 a limit line of an earlier time further up in the log, then an ordinary quick 75", {"worker5": ["moving 75", "agent 0 600"]}, seed={"worker5": stale})
    point("C3 it looked again and ended well", looks(r) == 1 and r["rc"] == 0, r["out"])
    r = unchanged("C4 a limit line of an earlier time is the LAST line of the log and this try wrote nothing", {"worker5": ["silent 75", "agent 0 600"]}, seed={"worker5": stale})
    point("C4 it looked again and ended well", looks(r) == 1 and r["rc"] == 0, r["out"])
    r = unchanged("C5 a list that never settles", {"worker5": ["moving 75"] * 30})
    point("C5 30 looks, then 75", r["count"] == {"worker5": 30} and r["rc"] == 75 and ended(r, "any5", 75), repr((r["count"], r["rc"])))
    r = unchanged("C6 two lanes, each an ordinary quick 75 and a good round", {"worker3": ["moving 75", "agent 0 600"], "worker14": ["moving 75", "agent 0 600"]}, ordered=False, env=two)
    point("C6 the machine ends well", r["rc"] == 0 and ended(r, "any3", 0) and ended(r, "any14", 0), r["out"])

    # D: 75 after an agent ran
    r = unchanged("D1 75 after an agent ran for a long time", {"worker5": ["agent 75 2000"]})
    point("D1 one call, the lane ends with 75", r["count"] == {"worker5": 1} and r["rc"] == 75 and ended(r, "any5", 75), r["out"])
    r = unchanged("D2 75 after an agent ran for five minutes, then a good round", {"worker5": ["agent 75 300", "agent 0 600"]})
    point("D2 the start began again and ended well", r["out"].count("start of any5 failed (75) after N s, starting it again") == 1 and r["rc"] == 0 and "sleep 90" in r["sleeps"], r["out"])

    # F: list mode
    lst = dict(TARGETS="grh")
    r = unchanged("F1 list mode, nothing free", {"worker5": ["listnone 75"]}, env=lst)
    point("F1 the list ends for the lane, well", "tc-worker: nothing on the list is free for any5" in r["out"] and r["rc"] == 0 and r["marks"] == ["listend-any5"] and r["count"] == {"worker5": 1}, r["out"])
    r = unchanged("F2 list mode, the worker names an item for its next round", {"worker5": ["listnext 75", "agent 0 600"]}, env=lst)
    point("F2 a second look, then a good round", looks(r) == 1 and r["rc"] == 0 and any("--roadmap-targets" in a for a in r["args"].values()), r["out"])
    r = unchanged("F3 list mode at the limit", {"worker5": ["bp 75"] * 30}, env=lst)
    point("F3 the looks go on there as before (30, then 75)", r["count"] == {"worker5": 30} and r["rc"] == 75, repr((r["count"], r["rc"])))

    # G: repairs
    fix = dict(KIND="fix", AREA="fix12345")
    r = unchanged("G1 a repair round", {"worker1": ["agent 0 600"]}, env=fix)
    point("G1 it ends well and asks for a waiting repair", r["rc"] == 0 and ended(r, "fix12345", 0) and any("--pr\n12345" in a for a in r["args"].values()) and sum(c.startswith("gh api") for c in r["calls"]) == 1, r["out"] + repr(r["calls"]))
    r = unchanged("G2 a repair round that ends with 75 and whose last log line is the limit line (made up)", {"worker1": ["bp 75", "agent 0 600"]}, env=fix)
    point("G2 it looks again as before", looks(r) == 1 and r["rc"] == 0 and r["marks"] == [], r["out"])
    r = unchanged("G3 two repairs on one machine", {"worker81": ["agent 0 600"], "worker82": ["agent 75 2000"]}, ordered=False, env=dict(KIND="fix", AREA="fix111", SECOND="fix222"))
    point("G3 one ends well, one with 75, the machine as failed", ended(r, "fix111", 0) and ended(r, "fix222", 75) and r["rc"] == 1, r["out"])

    # H: dry run
    r = unchanged("H1 a dry run at the limit", {"worker5": ["bp 75"]}, env=dict(DRY="true"))
    point("H1 one call with --dry-run, 75", r["count"] == {"worker5": 1} and r["rc"] == 75 and "--dry-run" in r["args"]["worker5-1"], r["out"])

    # J: the waiting repairs
    r = unchanged("J1 a proof lane that ended well goes on with a waiting repair", {"worker5": ["agent 0 600"], "worker901": ["agent 0 600"]}, queue="22222\n")
    point("J1 it took 22222 as worker901 and ended well", "tc-worker: lane 1 goes on with fix22222" in r["out"] and ended(r, "fix22222", 0) and r["rc"] == 0 and "--pr\n22222" in r["args"].get("worker901-1", ""), r["out"])
    r = unchanged("J2 with again_min 150, a first round that took longer than that", {"worker5": ["agent 0 9100"], "worker901": ["agent 0 600"]}, env=dict(AGAIN="150"), queue="22222\n")
    point("J2 no second proof round, the lane takes the repair", ended(r, "fix22222", 0) and r["rc"] == 0 and r["count"] == {"worker5": 1, "worker901": 1}, r["out"])


if __name__ == "__main__":
    sys.exit(main())
