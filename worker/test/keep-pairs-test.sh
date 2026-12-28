#!/usr/bin/env bash
# TEST, branch keep-pairs only: kept work (input keep) for several workers of one machine, and resume of one of them.
# MODE=offline  worker/test/keep-pairs-offline.py (stand-in folders, no network) and a syntax check of the workflow.
# MODE=pairs    the same, and then the workflow's OWN step scripts (taken out of tc-worker.yml of this commit by
#               keep-steps.py) with stand-ins on the PATH: `tauceti` (the official worker and its AI author) is a script
#               that writes made-up Lean files into a stand-in checkout; `gh` is the real one but never touches the list
#               of waiting repairs or the status files of machines; `df` says that the disk has room for a second round.
#               Two workers (any97, any98) write different files for 11 minutes; any97 ends without a pull request,
#               any98 "files" and begins a second round that ends without one. The archives are stored in the private
#               report repository as real ones are (saved/<this run>-any97..., made-up content), read back and checked,
#               and the step Earlier work resumes from them. No AI, no Lean, no official worker, no claim, no pull request.
set -u
W=.github/workflows/tc-worker.yml; T="$RUNNER_TEMP/keeptest"; R=journeyseeker29-dotcom/tc-run-reports; RUN=$GITHUB_RUN_ID
mkdir -p "$T/bin" "$T/stub"; fail=0
ok() { echo "ok    $1"; }; no() { echo "FAIL  $1"; fail=1; }
is() { if eval "$2"; then ok "$1"; else no "$1"; fi; }

python3 -I -X utf8 worker/test/keep-pairs-offline.py "$W" || fail=1
python3 -I -X utf8 - "$W" <<'PY' || fail=1
import sys
try:
    import yaml
except ImportError:
    print("skip  the workflow file as YAML (this machine has no yaml module)")
    sys.exit(0)
d = yaml.safe_load(open(sys.argv[1], encoding="utf-8"))
steps = [s.get("name") for s in d["jobs"]["work"]["steps"]]
inputs = d[True]["workflow_dispatch"]["inputs"]
good = all(n in steps for n in ("Input check", "Earlier work", "Worker round")) and inputs["keep"]["type"] == "boolean" and "resume" in inputs
print(("ok    " if good else "FAIL  ") + f"the workflow file is sound YAML with {len(steps)} steps and the inputs keep and resume")
sys.exit(0 if good else 1)
PY
for s in "Input check" "Earlier work" "Worker round"; do
  f="$T/$(printf '%s' "$s" | tr ' ' '-').sh"
  python3 -I -X utf8 worker/test/keep-steps.py "$W" "$s" > "$f" && bash -n "$f" && ok "step script parses: $s" || no "step script parses: $s"
done
if [ "${MODE:-}" != pairs ]; then [ $fail = 0 ] && echo "keep-pairs-test: all checks passed (offline)" || echo "keep-pairs-test: FAILED"; exit $fail; fi

# ---- the stand-ins
GH=$(command -v gh); DF=$(command -v df)
cat > "$T/bin/gh" <<SH2
#!/usr/bin/env bash
# TEST: the real gh, but the list of waiting repairs and the status files of machines are never read or written
for x in "\$@"; do case "\$x" in *contents/queue/*|*contents/live/*) exit 1 ;; esac; done
exec "$GH" "\$@"
SH2
cat > "$T/bin/df" <<SH2
#!/usr/bin/env bash
# TEST: a lane begins a second round only with more than 60 GB free; the test machine has less
case " \$* " in *" --output=avail "*) echo Avail; echo 99999; exit 0 ;; esac
exec "$DF" "\$@"
SH2
cat > "$T/bin/tauceti" <<'SH2'
#!/usr/bin/env bash
# TEST: stand-in for the official worker and its AI author. `tauceti work ... --worker-id <id>`: a stand-in checkout of that
# worker, made-up Lean files, an agent log with a claim line, and an end that the plan below fixes. Calls nothing.
[ "${1:-}" = work ] || exit 0
wid=worker1; prev=; for x in "$@"; do [ "$prev" = --worker-id ] && wid=$x; prev=$x; done
D="$HOME/.local/share/tauceti"; co="$D/checkouts/$wid/TauCeti"; lg="$D/logs/$wid"; mkdir -p "$lg"
n=$(( $(cat "$STUB/count-$wid" 2>/dev/null || echo 0) + 1 )); echo "$n" > "$STUB/count-$wid"
echo "${CLAIM_TTL:-0}" > "$STUB/ttl-$wid-$n"
t0=$(cat "$STUB/t0"); till() { local s=$(( t0 + $1 - $(date +%s) )); [ "$s" -le 0 ] || sleep "$s"; }
g() { git -C "$co" -c user.name=stand-in -c user.email=stand-in@example.invalid "$@"; }
if [ ! -d "$co/.git" ]; then
  mkdir -p "$co/TauCeti"; git -C "$co" init -q; echo "-- stand-in base file" > "$co/TauCeti/Basic.lean"
  g add -A; g commit -q -m base; g update-ref refs/remotes/origin/main HEAD
fi
mkdir -p "$co/TauCeti/Stub"; echo "stand-in round $n of $wid" > "$lg/work-$n.log"
case "$wid-$n" in
  worker97-1)   # works for 11 minutes, ends without a pull request
    g checkout -q -b roadmap/alpha-stub-worker97
    echo "theorem alpha_stub : True := trivial" > "$co/TauCeti/Stub/Alpha.lean"; echo "plan of worker97" > "$co/notes-alpha.md"
    printf '%s\n' '{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Bash","input":{"command":"\"/x/bin/claim.sh\" acquire \"author/StubArea/alpha-stub\""}}]}}' > "$lg/agent-$n.log"
    till 650; echo "-- late line of worker97" >> "$co/TauCeti/Stub/Alpha.lean"; till 690; exit 1 ;;
  worker98-1)   # works for 9 minutes and "files": ends with 0
    g checkout -q -b roadmap/beta-stub-worker98
    echo "theorem beta_stub : True := trivial" > "$co/TauCeti/Stub/Beta.lean"
    printf '%s\n' '[tool Bash]' '{"command": "\"/x/bin/claim.sh\" acquire \"author/StubArea/beta-stub\""}' > "$lg/agent-$n.log"
    till 650; echo "-- written after the last copy of filed work" >> "$co/TauCeti/Stub/Beta.lean"; till 655; exit 0 ;;
  worker98-2)   # second round: another target, ends without a pull request
    g add -A; g commit -q -m beta; g checkout -q -B roadmap/gamma-stub-worker98 refs/remotes/origin/main
    mkdir -p "$co/TauCeti/Stub"; echo "theorem gamma_stub : True := trivial" > "$co/TauCeti/Stub/Gamma.lean"
    printf '%s\n' '[tool Bash]' '{"command": "\"/x/bin/claim.sh\" acquire \"author/StubArea/gamma-stub\""}' > "$lg/agent-$n.log"
    sleep 25; exit 1 ;;
esac
exit 1
SH2
chmod 755 "$T/bin/gh" "$T/bin/df" "$T/bin/tauceti"

# ---- the step Worker round, as the workflow would run it for a pair with keep (no login of any AI in its environment)
date +%s > "$T/stub/t0"
env -u CLAUDE_CODE_OAUTH_TOKEN -u ANTHROPIC_API_KEY PATH="$T/bin:$PATH" STUB="$T/stub" BILLING=subscription GRANT=10 TARGETS= AREA=any97 MODEL=claude-opus-5-6 \
  EFFORT=high DRY=false KIND=roadmap FORGE=github INSTRUCTIONS=false SKIP= SECOND=any98 AGAIN=150 KEEP=true RESUME= CHECK=false CLAIM_TTL=21600 \
  TAUCETI_SHARED_ARTIFACTS=0 TAUCETI_INHERIT_CLAUDE_CONFIG=0 setsid bash -e "$T/Worker-round.sh" > "$T/round.log" 2>&1 & pid=$!
wait $pid; rc=$?; pkill -s $pid 2>/dev/null; sleep 2; pkill -KILL -s $pid 2>/dev/null
echo "---- output of the step Worker round (stand-in workers) ----"; cat "$T/round.log"; echo "---- end of that output, exit $rc after $(( $(date +%s) - $(cat "$T/stub/t0") )) s ----"
is "the step ends with 1 (two lanes ended without a pull request)" '[ $rc = 1 ]'
is "status line: work of any97 stored" 'grep -q "tc-worker: work of any97 stored after .* (round 1, " "$T/round.log"'
is "status line: work of any98 stored, round 1" 'grep -q "tc-worker: work of any98 stored after .* (round 1, " "$T/round.log"'
is "status line: work of any98 stored, round 2" 'grep -q "tc-worker: work of any98 stored after .* (round 2, " "$T/round.log"'
is "no name of a file, branch or target of the archives in the output besides the live view" '! grep -v " | " "$T/round.log" | grep -Eq "Alpha|Beta|Gamma|alpha-stub|beta-stub|gamma-stub"'
ttl() { cat "$T/stub/ttl-$1" 2>/dev/null || echo 0; }
echo "claim times handed to the rounds: any97 $(ttl worker97-1), any98 $(ttl worker98-1), any98 round 2 $(ttl worker98-2)"
is "claim of a first round: until its time limit on this machine (19400 to 19500 s), not 6 hours" '[ "$(ttl worker97-1)" -gt 19400 ] && [ "$(ttl worker97-1)" -le 19500 ]'
is "claim of the second worker, begun 100 s later, is that much shorter" '[ "$(ttl worker98-1)" -ge 19300 ] && [ "$(ttl worker98-1)" -le 19400 ]'
is "claim of a second round is shorter again" '[ "$(ttl worker98-2)" -ge 18650 ] && [ "$(ttl worker98-2)" -le 18900 ]'

# ---- the archives, read back from the private report repository
get() { "$GH" api -H "Accept: application/vnd.github.raw" "repos/$R/contents/saved/$1.tar.gz?ref=live" > "$T/$1.tar.gz" 2>/dev/null; }
for a in "$RUN-any97" "$RUN-any98" "$RUN-any98-r2"; do get "$a" && ok "archive saved/<run>${a#$RUN}.tar.gz is in the report repository" || no "archive saved/<run>${a#$RUN}.tar.gz is in the report repository"; done
is "no archive under the old single-worker name for this pair" '! get "$RUN"'
python3 -I -X utf8 - "$T" "$RUN" <<'PY' || fail=1
import os, sys, tarfile
T, RUN = sys.argv[1:3]
bad = 0


def check(what, ok):
    global bad
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    bad += not ok


def read(name):
    try:
        with tarfile.open(os.path.join(T, name + ".tar.gz"), "r:gz") as tar:
            return {m.name: tar.extractfile(m).read().decode() for m in tar}
    except (OSError, tarfile.TarError):
        return {"BASE": ""}


a, b, c = read(RUN + "-any97"), read(RUN + "-any98"), read(RUN + "-any98-r2")
la, lb, lc = (x["BASE"].split("\n") for x in (a, b, c))
check("any97: its two files and nothing of any98", sorted(a) == ["BASE", "TauCeti/Stub/Alpha.lean", "notes-alpha.md"])
check("any97: the last copy was made when the round ended without a pull request (the late line is there)", "late line of worker97" in a.get("TauCeti/Stub/Alpha.lean", ""))
check("any97: BASE names worker, round, branch and target", {"worker any97", "round 1", "branch roadmap/alpha-stub-worker97", "target author/StubArea/alpha-stub", "run " + RUN} <= set(la))
check("any98, round 1: its own file and nothing of any97 or of round 2", sorted(b) == ["BASE", "TauCeti/Stub/Beta.lean"])
check("any98, round 1: filed work got no last copy (the line written after the 10-minute copy is not there)", "after the last copy" not in b.get("TauCeti/Stub/Beta.lean", "x after the last copy"))
check("any98, round 1: BASE names its target", {"worker any98", "round 1", "target author/StubArea/beta-stub"} <= set(lb))
check("any98, round 2: an archive of its own with the new file only", sorted(c) == ["BASE", "TauCeti/Stub/Gamma.lean"])
check("any98, round 2: BASE names round 2 and the new target", {"worker any98", "round 2", "branch roadmap/gamma-stub-worker98", "target author/StubArea/gamma-stub"} <= set(lc))
sys.exit(1 if bad else 0)
PY

# ---- resume: the step Earlier work, as the workflow would run it
E="$RUNNER_TEMP/worker/earlier"; C="$HOME/.local/share/tauceti/checkouts"
early() { env PATH="$T/bin:$PATH" RESUME="$1" AREA="$2" bash -e "$T/Earlier-work.sh" 2>&1 | sed 's/^/      /'; return "${PIPESTATUS[0]}"; }
early "$RUN-any97" any97; x=$?
is "resume=<run>-any97 unpacks the work of that worker" '[ $x = 0 ] && cmp -s "$E/TauCeti/Stub/Alpha.lean" "$C/worker97/TauCeti/TauCeti/Stub/Alpha.lean" && [ -s "$E/notes-alpha.md" ] && [ ! -e "$E/TauCeti/Stub/Beta.lean" ]'
is "the unpacked BASE names the target for the agent" 'grep -qx "target author/StubArea/alpha-stub" "$E/BASE"'
early "$RUN" any98; x=$?
is "resume=<run> with area any98 finds that worker archive of the run" '[ $x = 0 ] && [ -s "$E/TauCeti/Stub/Beta.lean" ] && [ ! -e "$E/TauCeti/Stub/Alpha.lean" ] && [ ! -e "$E/TauCeti/Stub/Gamma.lean" ]'
early "$RUN-any98-r2" any98; x=$?
is "resume=<run>-any98-r2 unpacks the second round" '[ $x = 0 ] && [ -s "$E/TauCeti/Stub/Gamma.lean" ] && [ ! -e "$E/TauCeti/Stub/Beta.lean" ]'
early 1 any97; x=$?
is "resume of a run without an archive is refused before anything starts" '[ $x = 1 ] && [ ! -e "$E" ]'
[ $fail = 0 ] && echo "keep-pairs-test: all checks passed (pairs)" || echo "keep-pairs-test: FAILED"
exit $fail
