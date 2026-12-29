#!/usr/bin/env python3
"""Test of the lanes' own /tmp (tc-worker.yml: lanetmp, and the line that starts the worker). No AI, no secret, made-up data.

Run on a GitHub runner by the workflow try (test=test_lane_tmp.py). It takes the new shell lines out of
.github/workflows/tc-worker.yml of this branch, word for word, and runs them with a stand-in for the official worker
(a small script named tauceti that calls no model and no network). What it proves, each time beside the old way
(the same lines with an empty LT) as the control:
  0  the folder is set up; a process started in it has the user, groups, limits, environment, folder and rights of one
     started the old way; sudo still works in it; /tmp there is root's, mode 1777
  1  two lanes write /tmp/pr-body.md at the same time and each reads back its own (the old way: one reads the other's)
  2  exit codes 0, 75, 76, 1 and 124 (time limit, SIGINT) arrive unchanged; the stop of a start that hangs (pgrep on
     `^timeout .*--worker-id`, then TERM and KILL to the group) finds the group and ends all of it
  3  the memory guard (worker/memguard.py, as root) sees a stand-in `lean` of each lane, pauses the second, continues it
  4  the live view (follow.py) and the kept work (keep.py), taken from the workflow, find the lanes' texts and files
  5  the worker's own OverlayFS probe (bwrap, its arguments) works inside a lane and sees that lane's /tmp
  6  fallbacks: no sudo, the namespace cannot be made, the environment would differ, the folder cannot be entered any
     more, the limit of mount namespaces, a set-up that waits (time limit): one plain line each time, and the stand-in
     runs the old way with its exit code
  7  the disk watch (the `du` line of the workflow) still counts what a lane wrote into its /tmp
  8  the official worker's own code, installed as the workflow installs it: its OverlayFS check, its private copy of a
     credential under /tmp (made-up text) and `tauceti doctor --host` give the same inside a lane as outside
  9  the same lines of the other prepared branches (lane-tmp-main, lane-tmp-repair-page), when they can be fetched

Exit 0 only if every point passed. usage: python3 -I -X utf8 klaus-test/test_lane_tmp.py
"""
import hashlib, os, re, subprocess, sys, urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WF = os.path.join(HERE, ".github", "workflows", "tc-worker.yml")
OTHERS = ("lane-tmp-main", "lane-tmp-repair-page")
RAW = "https://raw.githubusercontent.com/journeyseeker29-dotcom/lean-check/%s/.github/workflows/tc-worker.yml"
REQUIRED = ("0a 0b 0c 0d 0e 0f 0g 0h 0i 1a 1b 1c 1d 1e 2a 2b 2c 2d 2e 2f 2g 2h 3a 3b 3c 3d 4a 4b 4c 5a 5b 6a 6b 6c 6d 6e 6f 6g 7a 8a 8b 8c").split()


def blob(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def one(pattern, text, what, flags=re.M):
    found = re.findall(pattern, text, flags)
    if len(found) != 1:
        sys.exit(f"test_lane_tmp: REFUSED: {what} found {len(found)} times in the workflow, expected once")
    return found[0]


def dedent(block, n):
    return "".join(line[n:] if line.strip() else "\n" for line in block.splitlines(True))


def pieces(text):
    """The new lines of one tc-worker.yml, word for word: {name: shell text}."""
    got = {}
    got["lanetmp"] = dedent(one(r"^(          lanetmp\(\) \{.*?\n          \}\n)", text, "the function lanetmp", re.M | re.S), 10)
    one(r'^            local LT=\(\); lanetmp "\$2"\n            seedstore ', text, "the call of lanetmp in lane()")
    got["round"] = dedent(one(r'^(              \[ \$\{#LT\[@\]\} = 0 \] \|\| [^\n]*\n              (?:CLAIM_TTL=\$ttl )?timeout --signal=INT --kill-after=120 '
                              r'\$\(\(19200 - SECONDS\)\) "\$\{LT\[@\]\}" tauceti work "\$\{args\[@\]\}"; rc=\$\?\n)', text, "the start of the worker"), 14)
    got["find"] = one(r'(p=\$\(pgrep -f "\^timeout \.\*--worker-id worker\$\{area#any\}\( \|\$\)" \| head -1\))', text, "the search for the group") + "\n"
    kill = one(r'(kill -TERM -- "-\$p"; sleep 20; kill -KILL -- "-\$p" 2>/dev/null)', text, "the stop of the group")
    got["kill"] = kill.replace("sleep 20", "sleep 2") + "\n"          # the one change: 2 s between TERM and KILL instead of 20
    return got


def main():
    work = os.path.join(os.environ.get("RUNNER_TEMP") or sys.exit("test_lane_tmp: REFUSED: not on a runner (RUNNER_TEMP)"), "lane-test")
    os.makedirs(work, exist_ok=True)
    data = open(WF, "rb").read()
    text = data.decode("utf-8")
    print(f"workflow under test: {WF} (git blob {blob(data)})")
    own = pieces(text)
    own["follow"] = dedent(one(r'cat > "\$RUNNER_TEMP/follow\.py" <<\'PY\'\n(.*?\n)          PY\n', text, "follow.py", re.M | re.S), 10)
    own["keep"] = dedent(one(r'cat > "\$RUNNER_TEMP/keep\.py" <<\'PY\'\n(.*?\n)          PY\n', text, "keep.py", re.M | re.S), 10)
    own["du"] = one(r'(timeout 200 nice -n 19 ionice -c3 du -xm --max-depth=6 "\$HOME" /tmp 2>/dev/null \| sort -rn \| awk \'\$1>1500\' \| head -45 '
                    r'\| sed "s\|\$HOME\|~\|; s\|\^\|du \|")', text, "the du line of the disk watch") + "\n"
    for name, body in own.items():
        with open(os.path.join(work, name + (".py" if name in ("follow", "keep") else ".sh")), "w", encoding="utf-8", newline="\n") as f:
            f.write(body)
    others = []
    for branch in OTHERS:
        try:
            with urllib.request.urlopen(RAW % branch, timeout=30) as r:
                other = r.read()
            got = pieces(other.decode("utf-8"))
        except SystemExit as error:
            print(f"NOTE 9 {branch}: {error}")
            continue
        except Exception as error:
            print(f"NOTE 9 {branch}: not fetched ({type(error).__name__}); its lines are not tested in this run")
            continue
        print(f"other workflow: {branch} (git blob {blob(other)}); lanetmp the same text: {got['lanetmp'] == own['lanetmp']}; "
              f"find and stop the same text: {got['find'] == own['find'] and got['kill'] == own['kill']}")
        with open(os.path.join(work, f"round-{branch}.sh"), "w", encoding="utf-8", newline="\n") as f:
            f.write(got["round"])
        with open(os.path.join(work, f"same-{branch}"), "w") as f:
            f.write("yes" if got["lanetmp"] == own["lanetmp"] and got["find"] == own["find"] and got["kill"] == own["kill"] else "no")
        others.append(branch)
    body = os.path.join(work, "body.sh")
    with open(body, "w", encoding="utf-8", newline="\n") as f:
        f.write(BODY)
    try:
        rc = subprocess.run(["bash", "--noprofile", "--norc", "-o", "pipefail", body, work, HERE, *others], timeout=600).returncode
    except subprocess.TimeoutExpired:
        rc = "time limit of 600 s"
    sys.stdout.flush()
    lines = []
    try:
        with open(os.path.join(work, "results"), encoding="utf-8", errors="replace") as f:
            lines = [line.rstrip("\n") for line in f if line.strip()]
    except OSError:
        pass
    passed = {line.split()[1] for line in lines if line.startswith("PASS ")}
    failed = [line for line in lines if line.startswith("FAIL ")]
    missing = [i for i in REQUIRED if i not in passed] + [f"9-{b}" for b in others if f"9-{b}" not in passed]
    print("\n==== result table ====")
    for line in lines:
        print(line)
    print(f"==== {sum(1 for x in lines if x.startswith('PASS '))} passed, {len(failed)} failed, not proven: {' '.join(missing) or 'none'}; "
          f"other branches tested: {' '.join(others) or 'none'}; body ended with {rc} ====")
    if failed or missing or rc != 0:
        print("test_lane_tmp: FAIL")
        return 1
    print("test_lane_tmp: OK")
    return 0


BODY = r'''#!/bin/bash
# Body of klaus-test/test_lane_tmp.py. Arguments: <work folder> <repository root> [<other branch>...]. No AI, no secret.
set +e
T=$1; HERE=$2; shift 2; OTHERS="$*"
R="$T/results"; : > "$R"; O="$T/out"; rm -rf "$O"; mkdir -p "$O" "$T/bin"
ok()   { echo "PASS $*" >> "$R"; echo "PASS $*"; }
bad()  { echo "FAIL $*" >> "$R"; echo "FAIL $*"; }
note() { echo "NOTE $*" >> "$R"; echo "NOTE $*"; }
is()   { if [ "$2" = "$3" ]; then ok "$1 [$3]"; else bad "$1: expected [$3], got [$2]"; fi; }      # <id and what> <got> <expected>
yes()  { local w=$1; shift; if "$@"; then ok "$w"; else bad "$w"; fi; }                            # <id and what> <command>
info() { sed -n "s/^$2 //p" "$O/$1.info" 2>/dev/null; }                                           # <tag.worker.scenario> <key>
export STANDIN_OUT="$O" CLAIM_TTL=1500
export STANDIN_Q='env | grep -v "^_="; pwd; id; ulimit -a; grep -E "^(Cap|NoNewPrivs)" /proc/self/status'
export STANDIN_Q2='umask; nice; cat /proc/self/cgroup /proc/self/oom_score_adj /proc/self/loginuid; grep -E "^(Sig(Blk|Ign)|Seccomp|Groups|Uid|Gid):" /proc/self/status; ps -o sid=,tty= -p $$; readlink /proc/self/root; ls /proc/self/fd | wc -l; prlimit --noheadings --raw -o RESOURCE,SOFT,HARD; cat /proc/self/personality /proc/self/timerslack_ns /proc/self/coredump_filter; grep -E "^(Cpus_allowed|Mems_allowed|THP_enabled|Speculation_Store_Bypass):" /proc/self/status; ionice'
DATA="$HOME/.local/share/tauceti"; mkdir -p "$DATA/logs" "$DATA/checkouts"
HOSTNS=$(readlink /proc/self/ns/mnt)

# The stand-in for the official worker: tauceti work ... --worker-id <id> --standin <scenario> --tag <new|old|...>
cat > "$T/bin/tauceti" <<'EOF'
#!/bin/bash
wid=worker1; sc=; tag=x
while [ $# -gt 0 ]; do case "$1" in --worker-id) wid=$2; shift ;; --standin) sc=$2; shift ;; --tag) tag=$2; shift ;; esac; shift; done
o="$STANDIN_OUT/$tag.$wid.$sc"
{ echo "pid $$"; echo "ppid $PPID"; echo "pgid $(ps -o pgid= -p $$ | tr -d ' ')"; echo "parent $(ps -o comm= -p $PPID)"
  echo "mntns $(readlink /proc/self/ns/mnt)"; echo "cwd $(pwd)"; echo "tmp $(stat -c '%u %g %a' /tmp)"; echo "claim ${CLAIM_TTL:-unset}"
  echo "see $(sh -c "$STANDIN_Q" 2>&1 | sha256sum | cut -c1-16)"; echo "more $(sh -c "$STANDIN_Q2" 2>&1 | sha256sum | cut -c1-16)"; echo "sudo $(sudo -n true 2>/dev/null && echo works || echo fails)"
} > "$o.info"
case "$sc" in
  body) echo "description of $wid" > /tmp/pr-body.md; sleep 5; cat /tmp/pr-body.md > "$o.readback"; exit 0 ;;
  rc*)  exit "${sc#rc}" ;;
  int)  sleep 300 & c=$!; trap 'echo int > "$o.signal"; kill $c; exit 130' INT; trap 'echo term > "$o.signal"; kill $c; exit 143' TERM; wait $c ;;
  hang) sleep 301 & echo $! > "$o.child"; sleep 302 ;;
  work) d="$HOME/.local/share/tauceti"; c="$d/checkouts/$wid/TauCeti"; mkdir -p "$d/logs/$wid" "$d/checkouts/$wid"; rm -rf "$c"
        export GIT_AUTHOR_NAME=standin GIT_COMMITTER_NAME=standin GIT_AUTHOR_EMAIL=standin.invalid GIT_COMMITTER_EMAIL=standin.invalid
        git init -q "$c" && cd "$c" && mkdir TauCeti && echo "-- base" > TauCeti/Base.lean && git add -A && git commit -qm base &&
          git update-ref refs/remotes/origin/main HEAD || exit 9
        echo "theorem of_$wid : True := trivial" > "TauCeti/New_$wid.lean"; echo "scratch of $wid" > /tmp/scratch.txt
        printf '%s\n' '[session] claude standin' '[assistant]' "text of $wid, written beside the other lane" '[tool Bash]' \
          "{\"command\": \"bash claim.sh acquire author/Standin/target-of-$wid\"}" '[assistant]' "done $wid" > "$d/logs/$wid/agent-standin.log"
        sleep 2; exit 0 ;;
esac
EOF
chmod 755 "$T/bin/tauceti"; export PATH="$T/bin:$PATH"

. "$T/lanetmp.sh"
ROUND=$(cat "$T/round.sh"); FIND=$(cat "$T/find.sh"); KILL=$(cat "$T/kill.sh")
run_round() {  # <area> <scenario> <tag>: one start of the stand-in, by the workflow's own lines; LT is the caller's. Writes rc.<tag>.<area>.<scenario>
  local area=$1 rc ttl=1500 args=(--only roadmap --roadmap-only "" --worker-id "worker${1#any}" --standin "$2" --tag "$3")
  eval "$ROUND" > "$O/$3.$area.$2.lines" 2>&1; cat "$O/$3.$area.$2.lines"
  echo "$rc" > "$O/rc.$3.$area.$2"
}
rc_of() { cat "$O/rc.$1" 2>/dev/null; }

echo "== the machine"
uname -r; nsenter --version; echo "setcap: $(command -v setcap || echo missing)"; echo "bwrap before: $(command -v bwrap || echo none)"
echo "sudo pty: $(sudo -n sh -c 'grep -rhE "^[[:space:]]*Defaults.*use_pty" /etc/sudoers /etc/sudoers.d 2>/dev/null | head -2' | tr '\n' ' ')"
echo "/tmp: $(stat -c '%u %g %a' /tmp) on $(findmnt -no SOURCE,FSTYPE -T /tmp | tr '\n' ' '); free $(df --output=avail -m / | tail -1 | tr -d ' ') MB; memory $(awk '/MemTotal/{print int($2/1024)}' /proc/meminfo) MB"
echo "stack limit of this shell: soft $(ulimit -Ss) hard $(ulimit -Hs) kB; prlimit says [$(prlimit --stack --noheadings --raw -o SOFT,HARD)]"
u=$(env | cut -d= -f1 | grep -E '^(LD_|MALLOC_|TMPDIR$|GLIBC_TUNABLES$|GCONV_PATH$|GETCONF_DIR$|HOSTALIASES$|LOCALDOMAIN$|LOCPATH$|NIS_PATH$|NLSPATH$|RESOLV_HOST_CONF$|RES_OPTIONS$|TZDIR$)' | tr '\n' ' ')
note "0 variables of this job that a program with file capabilities would not hand on (names): ${u:-none}"

echo "== 0 set-up of two lanes"
LT=(); lanetmp 1 > "$O/setup1.txt" 2>&1; LT1=("${LT[@]}"); cat "$O/setup1.txt"
LT=(); lanetmp 2 > "$O/setup2.txt" 2>&1; LT2=("${LT[@]}"); cat "$O/setup2.txt"
is "0a lane 1: the one line of the set-up" "$(cat "$O/setup1.txt")" "tc-worker: lane 1: its worker gets a /tmp of its own (/tmp/tc-lane-1)"
is "0a lane 2: the one line of the set-up" "$(cat "$O/setup2.txt")" "tc-worker: lane 2: its worker gets a /tmp of its own (/tmp/tc-lane-2)"
echo "the words that start a worker in lane 1: ${LT1[*]}"
# what a process started in lane 1 sees, beside what this shell's children see. Of the environment only names are shown.
shown() { awk '/^[<>] (Cap[A-Za-z]+|NoNewPrivs):/ {print; next} /^[<>] [a-z][a-z ()0-9,-]* +(unlimited|[0-9]+)$/ {print; next}
  /^[<>] [A-Za-z_][A-Za-z0-9_]*=/ {sub(/=.*/, "=(value not shown)"); print; next} /^[<>]/ {print substr($0, 1, 1) " (a line of " length($0) " characters, not shown)"}'; }
BARE=(/usr/local/lib/tc-lane-enter --mount=/run/tc-lane/1 -- env -C "$PWD")
e=/usr/local/lib/tc-lane-enter; n=/run/tc-lane/1; eval "$(grep -m1 '^ *LT=("\$e"' "$T/lanetmp.sh" | sed 's/^ *LT=/FULL=/')"
sh -c "$STANDIN_Q" > "$O/q.out" 2>&1; "${BARE[@]}" sh -c "$STANDIN_Q" > "$O/q.bare" 2>&1; "${FULL[@]}" sh -c "$STANDIN_Q" > "$O/q.full" 2>&1
sh -c "$STANDIN_Q2" > "$O/q2.out" 2>&1; "${FULL[@]}" sh -c "$STANDIN_Q2" > "$O/q2.full" 2>&1
echo "  differences, entered without prlimit (< this shell, > in the lane): $(diff "$O/q.out" "$O/q.bare" | shown | tr '\n' ';' | grep . || echo none)"
echo "  differences, entered with the words of lanetmp: $(diff "$O/q.out" "$O/q.full" | shown | tr '\n' ';' | grep . || echo none)"
echo "  further differences (limits, soft and hard, and the rest), with the words of lanetmp: $(diff "$O/q2.out" "$O/q2.full" | tr '\n' ';' | cut -c1-600 | grep . || echo none)"
rm -f "$O"/q.* "$O"/q2.*
echo "the program: $(ls -l /usr/local/lib/tc-lane-enter | cut -d' ' -f1,3,4) $(sudo -n getcap /usr/local/lib/tc-lane-enter 2>&1 | sed 's|.* ||')"
findmnt -o TARGET,SOURCE,FSTYPE,PROPAGATION /run/tc-lane /run/tc-lane/1 /run/tc-lane/2 2>&1 | sed 's/^/  /'
"${LT1[@]}" findmnt -no TARGET,SOURCE,PROPAGATION /tmp 2>&1 | sed 's/^/  in lane 1: /'

mkdir -p "$T/later"; sudo -n mount -t tmpfs -o size=1m none "$T/later" && echo here > "$T/later/file"

echo "== 1 two lanes write /tmp/pr-body.md at the same time"
rm -f /tmp/pr-body.md
( LT=("${LT1[@]}"); run_round any13 body new ) & a=$!
( sleep 2; LT=("${LT2[@]}"); run_round any4 body new ) & b=$!
wait $a $b
is "1a own /tmp: lane any13 reads back its own description" "$(cat "$O/new.worker13.body.readback")" "description of worker13"
is "1b own /tmp: lane any4 reads back its own description" "$(cat "$O/new.worker4.body.readback")" "description of worker4"
yes "1c own /tmp: the machine's /tmp/pr-body.md was not written" [ ! -e /tmp/pr-body.md ]
is "1d seen from outside: the file of lane 1 lies in /tmp/tc-lane-1" "$(cat /tmp/tc-lane-1/pr-body.md) | $(cat /tmp/tc-lane-2/pr-body.md)" "description of worker13 | description of worker4"
( LT=(); run_round any13 body old ) & a=$!
( sleep 2; LT=(); run_round any4 body old ) & b=$!
wait $a $b
is "1e control, the old way: lane any13 reads the description of the other lane (the fault of run 52435789724)" "$(cat "$O/old.worker13.body.readback")" "description of worker4"
rm -f /tmp/pr-body.md

echo "== 0 a worker in a lane beside one started the old way"
for k in pid ppid pgid parent mntns cwd tmp claim see more sudo; do echo "  $k: own /tmp [$(info new.worker13.body $k)]  old way [$(info old.worker13.body $k)]"; done
is "0b user, groups, limits, environment, folder, capabilities: the same as the old way (one hash of all)" "$(info new.worker13.body see)" "$(info old.worker13.body see)"
is "0c the worker is the direct child of timeout and in its group, as the old way" "$(info new.worker13.body parent) $([ "$(info new.worker13.body pgid)" = "$(info new.worker13.body ppid)" ] && echo leader)" "$(info old.worker13.body parent) $([ "$(info old.worker13.body pgid)" = "$(info old.worker13.body ppid)" ] && echo leader)"
is "0d /tmp in the lane: owner, group, mode as the machine's /tmp" "$(info new.worker13.body tmp)" "$(stat -c '%u %g %a' /tmp)"
is "0e sudo works in the lane, and the folder and the claim time arrive" "$(info new.worker13.body sudo) $(info new.worker13.body cwd) $(info new.worker13.body claim)" "works $PWD $(info old.worker13.body claim)"
yes "0f each lane has a mount namespace of its own; the old way is the machine's" [ "$(info new.worker13.body mntns)" != "$HOSTNS" -a "$(info new.worker4.body mntns)" != "$HOSTNS" -a "$(info new.worker13.body mntns)" != "$(info new.worker4.body mntns)" -a "$(info old.worker13.body mntns)" = "$HOSTNS" ]
is "0g only /tmp differs: the mounts of a lane (sorted, without /tmp) are the machine's" "$("${LT1[@]}" findmnt -rno TARGET,SOURCE,FSTYPE | grep -vE '^/tmp |^/run/tc-lane' | sort | sha256sum | cut -c1-16)" "$(findmnt -rno TARGET,SOURCE,FSTYPE | grep -vE '^/run/tc-lane' | sort | sha256sum | cut -c1-16)"

[ "$("${LT1[@]}" findmnt -rno TARGET,SOURCE,FSTYPE | grep -vE '^/tmp |^/run/tc-lane' | sort | sha256sum)" = "$(findmnt -rno TARGET,SOURCE,FSTYPE | grep -vE '^/run/tc-lane' | sort | sha256sum)" ] ||
  diff <("${LT1[@]}" findmnt -rno TARGET,SOURCE,FSTYPE | sort) <(findmnt -rno TARGET,SOURCE,FSTYPE | sort) | cut -c1-200
is "0h umask, priority, control group, session, terminal, signals, root folder, open files: the same as the old way (one hash of all)" "$(info new.worker13.body more)" "$(info old.worker13.body more)"
is "0i a file system that the machine mounts after the set-up is seen in the lane as well" "$("${LT1[@]}" cat "$T/later/file" 2>&1)" "here"
sudo -n umount "$T/later"

echo "== 2 exit codes and signals"
for c in 0 75 76 1; do
  ( LT=("${LT1[@]}"); run_round any13 rc$c new ); ( LT=(); run_round any13 rc$c old )
done
is "2a exit 0 arrives (own /tmp | old way)" "$(rc_of new.any13.rc0) | $(rc_of old.any13.rc0)" "0 | 0"
is "2b exit 75 arrives (own /tmp | old way)" "$(rc_of new.any13.rc75) | $(rc_of old.any13.rc75)" "75 | 75"
is "2c exit 76 and 1 arrive (own /tmp | old way)" "$(rc_of new.any13.rc76) $(rc_of new.any13.rc1) | $(rc_of old.any13.rc76) $(rc_of old.any13.rc1)" "76 1 | 76 1"
( SECONDS=19194; LT=("${LT1[@]}"); run_round any13 int new ) & a=$!
( SECONDS=19194; LT=(); run_round any4 int old ) & b=$!
wait $a $b
is "2d time limit: 124, and the worker got SIGINT (own /tmp | old way)" "$(rc_of new.any13.int) $(cat "$O/new.worker13.int.signal") | $(rc_of old.any4.int) $(cat "$O/old.worker4.int.signal")" "124 int | 124 int"
stoptest() {  # <tag>: the stop of a start that hangs, by the workflow's own two lines (2 s instead of 20 between TERM and KILL)
  local m=$1 p i sp ch lp members
  ( if [ "$m" = new ]; then LT=("${LT1[@]}"); else LT=(); fi; run_round any13 hang "$m" ) & lp=$!
  for i in $(seq 1 30); do [ -s "$O/$m.worker13.hang.child" ] && break; sleep 0.5; done
  p=$( area=any13; eval "$FIND"; echo "$p" ); sp=$(info $m.worker13.hang pid); ch=$(cat "$O/$m.worker13.hang.child")
  members=" $(pgrep -g "${p:-0}" | tr '\n' ' ')"
  echo "  $m: found pid [$p] $(ps -o comm= -p "${p:-0}"), its group: $members; stand-in $sp, its child $ch"
  case "$members" in *" $sp "*) case "$members" in *" $ch "*) echo yes > "$O/$m.group" ;; esac ;; esac
  [ -n "$p" ] && ( eval "$KILL" )
  wait $lp; echo "$(pgrep -g "${p:-0}" | wc -l)" > "$O/$m.left"
}
stoptest new; stoptest old
is "2e the search finds timeout as leader of a group that holds the worker and its child (own /tmp | old way)" "$(cat "$O/new.group") | $(cat "$O/old.group")" "yes | yes"
is "2f after TERM and KILL to the group nothing of it is left (own /tmp | old way)" "$(cat "$O/new.left") | $(cat "$O/old.left")" "0 | 0"
is "2g the exit code after the stop is the old one" "$(rc_of new.any13.hang)" "$(rc_of old.any13.hang)"
cat "$O"/new.*.lines "$O"/old.*.lines 2>/dev/null | cut -c1-200 | sed 's/^/  printed by a start: /'
yes "2h no line of the lane was printed by the starts above (the folder could be entered every time)" [ -z "$(cat "$O"/new.*.lines "$O"/old.*.lines 2>/dev/null | grep '^tc-worker')" ]

echo "== 4 live view and kept work (follow.py and keep.py of the workflow, from outside the lanes)"
( LT=("${LT1[@]}"); run_round any13 work new ) & a=$!
( LT=("${LT2[@]}"); run_round any4 work new ) & b=$!
wait $a $b
sleep 4 & sp=$!
env -i HOME="$HOME" PATH="$PATH" python3 -I "$T/follow.py" $sp subscription > "$O/follow.txt" 2>&1
sed 's/^/  /' "$O/follow.txt"
yes "4a the live view shows the text and the tool call of both lanes" [ "$(grep -cE '^worker13 [0-9:]+Z \| (text of worker13|tool Bash: bash claim.sh acquire author/Standin/target-of-worker13)' "$O/follow.txt") $(grep -cE '^worker4 [0-9:]+Z \| (text of worker4|tool Bash: bash claim.sh acquire author/Standin/target-of-worker4)' "$O/follow.txt")" = "2 2" ]
for w in 13 4; do
  timeout 150 nice -n 19 env -i HOME="$HOME" PATH="$PATH" python3 -I "$T/keep.py" "worker$w" "$T/keep/k$w" 4242 "any$w" 1 > /dev/null 2>&1; echo $? > "$O/keep$w.rc"
  base64 -d "$T/keep/k$w/new.b64" 2>/dev/null | tar xzO BASE 2>/dev/null | grep -E '^(worker|round|target|files) ' | tr '\n' ';' > "$O/keep$w.base"
  base64 -d "$T/keep/k$w/new.b64" 2>/dev/null | tar tz 2>/dev/null | tr '\n' ' ' > "$O/keep$w.names"
done
is "4b kept work of lane any13: exit 0, its new file, its target" "$(cat "$O/keep13.rc") $(cat "$O/keep13.names")$(cat "$O/keep13.base")" "0 BASE TauCeti/New_worker13.lean files 1;worker any13;round 1;target author/Standin/target-of-worker13;"
is "4c kept work of lane any4: exit 0, its new file, its target" "$(cat "$O/keep4.rc") $(cat "$O/keep4.names")$(cat "$O/keep4.base")" "0 BASE TauCeti/New_worker4.lean files 1;worker any4;round 1;target author/Standin/target-of-worker4;"

echo "== 3 memory guard (worker/memguard.py as root) and a stand-in lean in each lane"
python3 -I "$HERE/worker/memguard.py" --selftest > /dev/null && sudo -n install -o root -g root -m 0444 "$HERE/worker/memguard.py" /usr/local/lib/tc-memguard.py &&
  echo | sudo -n env -i https_proxy=http://127.0.0.1:9 python3 -I /usr/local/lib/tc-memguard.py start 1 x-/x- > /dev/null 2>&1
sleep 2; yes "3a the guard runs" grep -q '^guard on ' /run/tc-memguard/state
f1="$DATA/checkouts/worker13/TauCeti/TauCeti/GroupTheory/SpecificGroups/Sporadic/Held/Order.lean"
f2="$DATA/checkouts/worker4/TauCeti/TauCeti/GroupTheory/SpecificGroups/Sporadic/Rudvalis/Order.lean"
mkdir -p "$(dirname "$f1")" "$(dirname "$f2")" "$T/toolchain/bin"; : > "$f1"; : > "$f2"; cp /usr/bin/tail "$T/toolchain/bin/lean"
state() { awk '{print $3}' "/proc/$1/stat" 2>/dev/null; }
"${LT1[@]}" "$T/toolchain/bin/lean" -f "$f1" > /dev/null 2>&1 & p1=$!
sleep 2
"${LT2[@]}" "$T/toolchain/bin/lean" -f "$f2" > /dev/null 2>&1 & p2=$!
for i in $(seq 1 30); do [ "$(state $p2)" = T ] && break; sleep 0.5; done
echo "  lean of lane 1: pid $p1 state $(state $p1) $(readlink /proc/$p1/ns/mnt); lean of lane 2: pid $p2 state $(state $p2) $(readlink /proc/$p2/ns/mnt); guard: $(cat /run/tc-memguard/state)"
yes "3b both stand-ins run in their lanes' namespaces, and the guard paused the second (state T), not the first" [ "$(state $p2)" = T -a "$(state $p1)" != T -a "$(readlink /proc/$p1/ns/mnt)" = "$(info new.worker13.body mntns)" -a "$(readlink /proc/$p2/ns/mnt)" = "$(info new.worker4.body mntns)" ]
sleep 2
is "3c the guard's state line counts the pause" "$(sed -n 's/.* \(paused [0-9]* [0-9]*\)$/\1/p' /run/tc-memguard/state)" "paused 1 1"
kill $p1; for i in $(seq 1 30); do s=$(state $p2); [ -n "$s" ] && [ "$s" != T ] && break; sleep 0.5; done
echo "  after the first ended: lean of lane 2 state $(state $p2); guard: $(cat /run/tc-memguard/state)"
yes "3d when the first has ended the guard continues the second" [ -n "$(state $p2)" -a "$(state $p2)" != T ]
kill $p2 2>/dev/null; sudo -n pkill -KILL -f '[t]c-memguard.py start'; sleep 1

echo "== 5 the worker's OverlayFS probe (bwrap) inside a lane"
if ! bwrap --version 2>/dev/null | grep -Eq ' 0\.(1[1-9]|[2-9][0-9])'; then
  ( sudo apt-get update -q > /dev/null; sudo apt-get install -y -q meson ninja-build libcap-dev pkg-config > /dev/null; cd "$T" &&
    curl -sSfL --retry 6 --retry-all-errors https://github.com/containers/bubblewrap/releases/download/v0.11.1/bubblewrap-0.11.1.tar.xz -o bwrap.tar.xz &&
    tar xf bwrap.tar.xz && cd bubblewrap-0.11.1 && meson setup _build --prefix=/usr/local -Dman=disabled > /dev/null && ninja -C _build > /dev/null &&
    sudo ninja -C _build install > /dev/null ) 2>&1 | tail -3
fi
sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0 > /dev/null 2>&1; hash -r; echo "  $(command -v bwrap) $(bwrap --version)"
rm -f /tmp/scratch.txt
cat > "$T/probe.sh" <<'EOF'
# the arguments of shared_mathlib.view_command and the test of shared_mathlib.capability; also: which /tmp does the sandbox see?
h=$1; rm -rf "$h"; mkdir -p "$h/lower" "$h/upper" "$h/work"; printf shared > "$h/lower/probe"
bwrap --die-with-parent --bind / / --dev-bind /dev /dev --ro-bind "$h/lower" "$h/lower" --overlay-src "$h/lower" --overlay "$h/upper" "$h/work" "$h/upper" -- \
  sh -c 'test "$(cat "$1/probe")" = shared && printf private > "$1/probe" && ! (printf poison > "$2/probe") 2>/dev/null; echo "rc $? tmp [$(cat /tmp/scratch.txt 2>/dev/null)]"' sh "$h/upper" "$h/lower"
echo "lower $(cat "$h/lower/probe") upper $(cat "$h/upper/probe")"
EOF
is "5a inside lane 1 the probe passes and the sandbox sees the lane's own /tmp" "$("${LT1[@]}" bash "$T/probe.sh" "$DATA/probe-in" 2>&1 | tr '\n' ' ')" "rc 0 tmp [scratch of worker13] lower shared upper private "
is "5b control, outside: the same probe" "$(bash "$T/probe.sh" "$DATA/probe-out" 2>&1 | tr '\n' ' ')" "rc 0 tmp [] lower shared upper private "

echo "== 7 disk watch"
"${LT1[@]}" fallocate -l 4000M /tmp/big.bin
eval "$(cat "$T/du.sh")" > "$O/du.txt"; grep -E '/tmp' "$O/du.txt" | sed 's/^/  /'
yes "7a the du line of the workflow counts the 4000 MB that lane 1 wrote into its /tmp" grep -Eq '^du 400[0-9][[:space:]]+/tmp/tc-lane-1$' "$O/du.txt"
"${LT1[@]}" rm -f /tmp/big.bin

echo "== what differs in a lane (for the record)"
"${LT1[@]}" python3 -I -c 'import os; open("/tmp/x1", "w").close(); os.rename("/tmp/x1", os.path.expanduser("~/x1-lane"))' > "$O/exdev.txt" 2>&1
note "- os.rename from /tmp to the home folder in a lane: $(tail -n 1 "$O/exdev.txt" | cut -c1-80 | grep . || echo works) (outside: $(python3 -I -c 'import os; open("/tmp/x2", "w").close(); os.rename("/tmp/x2", os.path.expanduser("~/x2-out"))' 2>&1 | tail -n 1 | cut -c1-60 | grep . || echo works))"
note "- mv from /tmp to the home folder in a lane: $("${LT1[@]}" sh -c 'echo moved > /tmp/y1 && mv /tmp/y1 ~/y1-lane && cat ~/y1-lane' 2>&1 | tail -n 1 | cut -c1-80)"
t0=$(date +%s%N); for i in $(seq 1 100); do "${LT1[@]}" true; done; t1=$(date +%s%N); for i in $(seq 1 100); do env -C "$PWD" true; done; t2=$(date +%s%N)
note "- time to enter a lane: $(( (t1 - t0) / 100000 )) microseconds a start (without entering: $(( (t2 - t1) / 100000 )))"
note "- what a lane's /tmp holds at its start: nothing; the machine's /tmp holds: $(ls -A /tmp | grep -v '^tc-lane-' | tr '\n' ' ' | cut -c1-300)"

echo "== 6 fallbacks"
( LT=(); lanetmp 7 > "$O/c7.txt" 2>&1 ) & a=$!; ( LT=(); lanetmp 8 > "$O/c8.txt" 2>&1 ) & b=$!; wait $a $b
is "6a two lanes set up at the same moment: both get their folder" "$(cat "$O/c7.txt" "$O/c8.txt" | tr '\n' ' ')" "tc-worker: lane 7: its worker gets a /tmp of its own (/tmp/tc-lane-7) tc-worker: lane 8: its worker gets a /tmp of its own (/tmp/tc-lane-8) "
fallback() {  # <id and what> <place> <tag> <expected reason, a pattern>: after the caller's breakage, set up and start; the old way, one line, exit 75
  local w=$1 n=$2 t=$3 why=$4
  LT=(); lanetmp "$n" > "$O/fb-$t.txt" 2>&1; echo "${#LT[@]}" > "$O/fb-$t.n"; run_round any13 rc75 "$t" >> "$O/fb-$t.txt" 2>&1
  sed 's/^/  /' "$O/fb-$t.txt"
  if [ "$(wc -l < "$O/fb-$t.txt")" = 1 ] && grep -Eq "^tc-worker: lane $n has no /tmp of its own \($why\); its worker starts with the shared /tmp, as before$" "$O/fb-$t.txt" &&
     [ "$(cat "$O/fb-$t.n")" = 0 ] && [ "$(rc_of $t.any13.rc75)" = 75 ] && [ "$(info $t.worker13.rc75 mntns)" = "$HOSTNS" ]; then ok "$w: one plain line, the old way, exit 75 arrives"
  else bad "$w: lines $(wc -l < "$O/fb-$t.txt"), words of LT $(cat "$O/fb-$t.n"), exit $(rc_of $t.any13.rc75), namespace $(info $t.worker13.rc75 mntns)"; fi
}
( sudo() { echo "sudo: a password is required" >&2; return 1; }; fallback "6b no sudo" 3 fbsudo "it could not be made: sudo: a password is required" )
( sudo -n mkdir -p /run/tc-lane/4; fallback "6c the namespace cannot be made (its file cannot be written)" 4 fbmake "it could not be made: .*" )
( export TMPDIR=/var/tmp; fallback "6d the environment would not arrive unchanged (TMPDIR is set)" 5 fbenv "a worker would not start in it as it starts here" )
( LT=(); lanetmp 6 > "$O/fb-late.txt" 2>&1; n=${#LT[@]}; sudo -n umount /run/tc-lane/6; run_round any13 rc75 fblate >> "$O/fb-late.txt" 2>&1; sed 's/^/  /' "$O/fb-late.txt"
  if [ "$n" -gt 0 ] && [ "$(wc -l < "$O/fb-late.txt")" = 2 ] && [ "$(tail -n 1 "$O/fb-late.txt")" = "tc-worker: any13 can no longer enter its own /tmp; its worker starts with the shared /tmp, as before" ] &&
     [ "$(rc_of fblate.any13.rc75)" = 75 ] && [ "$(info fblate.worker13.rc75 mntns)" = "$HOSTNS" ]; then ok "6e the folder cannot be entered any more at a later start: one plain line, the old way, exit 75 arrives"
  else bad "6e later start: lines $(wc -l < "$O/fb-late.txt"), exit $(rc_of fblate.any13.rc75), namespace $(info fblate.worker13.rc75 mntns)"; fi )
old=$(sysctl -n user.max_mnt_namespaces 2>/dev/null); t0=$SECONDS
sudo -n sysctl -w user.max_mnt_namespaces=0 > /dev/null 2>&1
( fallback "6f no further mount namespace is allowed on the machine (limit set to 0)" 9 fblimit "it could not be made: .*" )
sudo -n sysctl -w user.max_mnt_namespaces="$old" > /dev/null 2>&1; echo "  that took $((SECONDS - t0)) s; the limit is $(sysctl -n user.max_mnt_namespaces) again (was $old)"
sudo -n flock /run/lock/tc-lane sleep 50 & t0=$SECONDS; sleep 1
( fallback "6g the set-up has to wait for longer than its time limit (the lock is held for 50 s)" 10 fbwait "it could not be made: .*" )
t1=$((SECONDS - t0)); if [ $t1 -ge 28 ] && [ $t1 -le 45 ]; then echo "  the lane went on after $t1 s"; else bad "6g the lane went on after $t1 s, expected about 31 s"; fi
wait

echo "== 9 the lines of the other prepared branches"
for b in $OTHERS; do
  ROUND=$(cat "$T/round-$b.sh"); echo "  $b: $(tail -n 1 "$T/round-$b.sh" | cut -c1-150)"
  rm -f /tmp/pr-body.md
  ( LT=("${LT1[@]}"); run_round any13 body "$b" ) & a=$!; ( sleep 2; LT=("${LT2[@]}"); run_round any4 body "$b" ) & c=$!; wait $a $c
  ( LT=("${LT1[@]}"); run_round any13 rc75 "$b" ); ( SECONDS=19194; LT=("${LT1[@]}"); run_round any13 int "$b" )
  is "9-$b lanetmp, search and stop are the same text; own descriptions; exit 0, 75, 124; the claim time arrives" \
    "$(cat "$T/same-$b") $(cat "$O/$b.worker13.body.readback") $(cat "$O/$b.worker4.body.readback") $(rc_of $b.any13.body) $(rc_of $b.any13.rc75) $(rc_of $b.any13.int) $(info $b.worker13.body claim)" \
    "yes description of worker13 description of worker4 0 75 124 1500"
done
ROUND=$(cat "$T/round.sh")

echo "== 8 the official worker's own code inside a lane (installed as the workflow installs it; no login, no model)"
export PATH="$HOME/.local/bin:$PATH"
( command -v uv > /dev/null || timeout 180 pipx install uv > /dev/null 2>&1 || timeout 180 pip install --user --break-system-packages uv > /dev/null 2>&1
  timeout 240 uv tool install git+https://github.com/TauCetiProject/TauCetiWorker 2>&1 | tail -2 )
py=$(ls "$HOME"/.local/share/uv/tools/*/bin/python 2>/dev/null | head -1); real="$HOME/.local/bin/tauceti"
if [ -x "$py" ] && [ -x "$real" ]; then
  cat > "$T/own.py" <<'EOF'
import os, shutil, sys
from tauceti_worker import shared_mathlib, worker_sources
os.makedirs(sys.argv[1], exist_ok=True)
print("overlay", shared_mathlib.capability(sys.argv[1]))
path = worker_sources._verified_token_copy("made-up text, not a credential")
print("credential copy accepted under", os.path.dirname(os.path.dirname(path)))
shutil.rmtree(os.path.dirname(path))
EOF
  "${LT1[@]}" "$py" -I "$T/own.py" "$DATA/own-probe" > "$O/own-in.txt" 2>&1; echo "exit $?" >> "$O/own-in.txt"
  "$py" -I "$T/own.py" "$DATA/own-probe" > "$O/own-out.txt" 2>&1; echo "exit $?" >> "$O/own-out.txt"
  sed 's/^/  in lane 1: /' "$O/own-in.txt" | cut -c1-400
  yes "8a the worker's OverlayFS check and its credential copy under /tmp: accepted in a lane" grep -q '^credential copy accepted under /tmp$' "$O/own-in.txt"
  is "8b the same result inside a lane as outside" "$(sed -E 's/tauceti-overlay-probe-[A-Za-z0-9_]+/X/g' "$O/own-in.txt" | sha256sum | cut -c1-16)" "$(sed -E 's/tauceti-overlay-probe-[A-Za-z0-9_]+/X/g' "$O/own-out.txt" | sha256sum | cut -c1-16)"
  ( cd "$T" && "${LT1[@]}" timeout 60 "$real" doctor --host > "$O/doctor-in.txt" 2>&1; echo "exit $?" >> "$O/doctor-in.txt"
    timeout 60 "$real" doctor --host > "$O/doctor-out.txt" 2>&1; echo "exit $?" >> "$O/doctor-out.txt" )
  echo "  doctor in lane 1: $(wc -l < "$O/doctor-in.txt") lines, $(tail -n 1 "$O/doctor-in.txt"); outside: $(wc -l < "$O/doctor-out.txt") lines, $(tail -n 1 "$O/doctor-out.txt")"
  if [ "$(sed -E 's/[0-9]+(\.[0-9]+)? ?(ms|s|MB|GB|GiB|MiB)\b/N/g' "$O/doctor-in.txt" | sha256sum)" = "$(sed -E 's/[0-9]+(\.[0-9]+)? ?(ms|s|MB|GB|GiB|MiB)\b/N/g' "$O/doctor-out.txt" | sha256sum)" ]; then
    ok "8c tauceti doctor --host says the same inside a lane as outside ($(tail -n 1 "$O/doctor-in.txt"))"
  else bad "8c tauceti doctor --host differs inside a lane:"; diff "$O/doctor-out.txt" "$O/doctor-in.txt" | cut -c1-300; fi
else
  note "8 the official worker could not be installed on this machine; its own code was not tried"
fi
rm -f /tmp/pr-body.md
exit 0
'''

if __name__ == "__main__":
    sys.exit(main())
