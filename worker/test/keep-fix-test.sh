#!/usr/bin/env bash
# TEST, branches keep-fix* only: kept repairs (worker/keepfix.sh, worker/keepfix.py and their places in tc-worker.yml).
# MODE=offline  worker/test/keep-fix-offline.py (stand-in folders, no network) and a syntax check of the workflow.
# MODE=fix      the same, and then the workflow's OWN step scripts (taken out of tc-worker.yml of this commit by
#               keep-steps.py) with stand-ins on the PATH: `tauceti` (the official worker and its AI author) is a script
#               that writes made-up Lean files into a stand-in checkout; `gh` is the real one but never touches the list
#               of waiting repairs or the status files of machines; `curl` answers the question for the head commit of the
#               made-up pull requests 9999901 to 9999905 from a file and never asks the project's server for them.
#               A: two repair lanes work for 11 minutes; one ends without a push, one "pushes". Their archives are stored
#               in the private report repository as real ones are (made-up content), read back and checked.
#               B: a second machine repairs both: the first gets the stored files and the note, the pushed one nothing.
#               C: the wrapper alone: with the note of the repair-page trial (its real program on a branch that has it),
#               with someone else's standing instructions, with an unreadable head, with a refusal by GitHub.
#               At the end the made-up archives are deleted again. No AI, no Lean, no official worker, no claim, no pull request.
set -u
W=.github/workflows/tc-worker.yml; T="$RUNNER_TEMP/keepfixtest"; R=journeyseeker29-dotcom/tc-run-reports; RUN=$GITHUB_RUN_ID
D="$HOME/.local/share/tauceti"; K="$RUNNER_TEMP/repair-kept"; L=/usr/local/lib
mkdir -p "$T/bin" "$T/stub"; fail=0
ok() { echo "ok    $1"; }; no() { echo "FAIL  $1"; fail=1; }
is() { if eval "$2"; then ok "$1"; else no "$1"; fi; }

mkdir -p "$T/off" && python3 -I -X utf8 worker/test/keep-fix-offline.py worker/keepfix.py "$T/off/w" || fail=1
bash -n worker/keepfix.sh && ok "worker/keepfix.sh parses" || no "worker/keepfix.sh parses"
python3 -I -X utf8 - "$W" <<'PY' || fail=1
import sys
try:
    import yaml
except ImportError:
    print("skip  the workflow file as YAML (this machine has no yaml module)")
    sys.exit(0)
d = yaml.safe_load(open(sys.argv[1], encoding="utf-8"))
steps = [s.get("name") for s in d["jobs"]["work"]["steps"]]
i = steps.index("Kept repairs (program)") if "Kept repairs (program)" in steps else -1
good = i >= 0 and i < steps.index("Worker round") and d["jobs"]["work"]["steps"][i].get("continue-on-error") is True
print(("ok    " if good else "FAIL  ") + f"the workflow file is sound YAML with {len(steps)} steps; the program of kept repairs is installed before the round and cannot fail the job")
sys.exit(0 if good else 1)
PY
steps="Kept repairs (program)|Worker round"; grep -q '^      - name: Repair page (program)$' "$W" && steps="$steps|Repair page (program)"
printf '%s\n' "$steps" | tr '|' '\n' | while read -r s; do
  f="$T/$(printf '%s' "$s" | tr -c 'A-Za-z\n' '-').sh"
  python3 -I -X utf8 worker/test/keep-steps.py "$W" "$s" > "$f" && bash -n "$f" && ok "step script parses: $s" || { no "step script parses: $s"; touch "$T/failed"; }
done
[ ! -e "$T/failed" ] || fail=1
if [ "${MODE:-}" != fix ]; then [ $fail = 0 ] && echo "keep-fix-test: all checks passed (offline)" || echo "keep-fix-test: FAILED"; exit $fail; fi

# ---- the programs, installed by the workflow's own step
SRC="https://raw.githubusercontent.com/$GITHUB_REPOSITORY/$GITHUB_SHA/worker" bash -e "$T/Kept-repairs--program-.sh"
is "the step Kept repairs (program) installs program, wrapper and note, owned by root, and sets the mark" \
  '[ -e $L/tc-keepfix.sh.ok ] && cmp -s worker/keepfix.sh $L/tc-keepfix.sh && cmp -s worker/keepfix.py $L/tc-keepfix.py && cmp -s worker/keepfix-note.txt $L/tc-keepfix-note.txt && [ "$(stat -c %U $L/tc-keepfix.sh)" = root ] && [ ! -w $L/tc-keepfix.py ]'
page=; if [ -f "$T/Repair-page--program-.sh" ]; then
  SRC="https://raw.githubusercontent.com/$GITHUB_REPOSITORY/$GITHUB_SHA/worker" bash -e "$T/Repair-page--program-.sh" && [ -e $L/tc-repair-page.ok ] && page=1
  is "this branch has the repair-page trial: its program is installed too" '[ -n "$page" ]'
fi

# ---- the stand-ins
GH=$(command -v gh); CURL=$(command -v curl)
cat > "$T/bin/gh" <<SH2
#!/usr/bin/env bash
# TEST: the real gh, but the list of waiting repairs and the status files of machines are never read or written, and a
# copy of the made-up pull request 9999905 is refused as GitHub refuses too many writes
put=; for x in "\$@"; do case "\$x" in *contents/queue/*|*contents/live/*) exit 1 ;; PUT) put=1 ;; esac; done
for x in "\$@"; do case "\$put\$x" in 1*saved/fix-project-9999905.*) echo x >> "$T/stub/refused"; echo "gh: You have exceeded a secondary rate limit (HTTP 403)" >&2; exit 1 ;; esac; done
exec "$GH" "\$@"
SH2
cat > "$T/bin/curl" <<SH2
#!/usr/bin/env bash
# TEST: the head commit of a made-up pull request comes from a file; the project's server is never asked for it
for x in "\$@"; do case "\$x" in https://git.taucetiproject.org/api/v1/repos/TauCetiProject/TauCeti/pulls/99999[0-9][0-9])
  h=\$(cat "$T/stub/head-\${x##*/}" 2>/dev/null) || exit 22; printf '{"number": %s, "head": {"sha": "%s"}}\n' "\${x##*/}" "\$h"; exit 0 ;; esac; done
exec "$CURL" "\$@"
SH2
cat > "$T/bin/tauceti" <<'SH2'
#!/usr/bin/env bash
# TEST: stand-in for the official worker and its AI author in a repair round: `tauceti work ... --pr <N> --worker-id <id>`.
# It changes made-up Lean files in the stand-in checkout of that worker and ends as the plan below fixes. Calls nothing.
[ "${1:-}" = work ] || exit 0
wid=worker1; pr=; prev=; for x in "$@"; do [ "$prev" = --worker-id ] && wid=$x; [ "$prev" = --pr ] && pr=$x; prev=$x; done
co="$HOME/.local/share/tauceti/state/$wid/sources/x/checkout"; c="$HOME/.local/share/tauceti/state/$wid/home/.claude"
n=$(( $(cat "$STUB/count-$wid" 2>/dev/null || echo 0) + 1 )); echo "$n" > "$STUB/count-$wid"
t0=$(cat "$STUB/t0"); till() { local s=$(( t0 + $1 - $(date +%s) )); [ "$s" -le 0 ] || sleep "$s"; }
case "$wid-$n-$pr" in
  worker81-1-9999901)   # repairs for 11 minutes and ends without a push
    echo "theorem alpha_stub : True := trivial -- repaired" > "$co/TauCeti/Stub/Alpha.lean"; echo "plan of the repair of 9999901" > "$co/notes-alpha.md"
    till 640; echo "-- late line of worker81" >> "$co/TauCeti/Stub/Alpha.lean"; till 660; exit 1 ;;
  worker82-1-9999902)   # repairs for 9 minutes and "pushes": the pull request gets another head commit, the round ends with 0
    echo "theorem beta_stub : True := trivial -- repaired" > "$co/TauCeti/Stub/Beta.lean"
    till 640; echo "-- written after the last copy of pushed work" >> "$co/TauCeti/Stub/Beta.lean"; echo 2222222222222222222222222222222222222222 > "$STUB/head-9999902"; till 650; exit 0 ;;
  worker8[12]-2-*)      # the second machine: what does the agent of this lane find?
    if [ -f "$c/CLAUDE.md" ]; then cp "$c/CLAUDE.md" "$STUB/seen-$pr.md"; f=$(sed -nE 's/.*lie in `([^`]+)`.*/\1/p' "$c/CLAUDE.md" | head -n 1)
      [ -n "$f" ] && [ -d "$f" ] && ( cd "$f" && find . -type f | sort > "$STUB/seen-$pr.files"; cat ./TauCeti/Stub/*.lean > "$STUB/seen-$pr.lean" 2>/dev/null )
    else echo none > "$STUB/seen-$pr.none"; fi
    exit 1 ;;
esac
exit 1
SH2
chmod 755 "$T/bin/gh" "$T/bin/curl" "$T/bin/tauceti"
checkout() {  # <worker id> <pull request> <file of the pull request>: a stand-in checkout on the head commit of a made-up pull request
  local co="$D/state/$1/sources/x/checkout"; mkdir -p "$co/TauCeti/Stub"; g() { git -C "$co" -c user.name=stand-in -c user.email=stand-in@example.invalid "$@"; }
  g init -q -b main; echo "-- stand-in base file" > "$co/TauCeti/Basic.lean"; g add -A; g commit -q -m base; g update-ref refs/remotes/origin/main HEAD
  g checkout -q -b "roadmap/stub-$2"; echo "theorem ${3}_stub : True := trivial" > "$co/TauCeti/Stub/$3.lean"; echo "$1" > "$co/TauCeti/Stub/who.lean"; g add -A; g commit -q -m "pull request $2"
  g rev-parse HEAD > "$T/stub/head-$2"
}
checkout worker81 9999901 Alpha; checkout worker82 9999902 Beta
H1=$(cat "$T/stub/head-9999901"); H2=$(cat "$T/stub/head-9999902")
round() {  # <run id> <log>: the step Worker round, as the workflow would run it for two repairs on the project's own server (no login of any AI in its environment)
  env -u CLAUDE_CODE_OAUTH_TOKEN -u ANTHROPIC_API_KEY PATH="$T/bin:$PATH" STUB="$T/stub" GITHUB_RUN_ID="$1" BILLING=subscription AREA=fix9999901 MODEL=claude-opus-5-6 \
    EFFORT=high DRY=false KIND=fix FORGE=project INSTRUCTIONS=false SKIP= SECOND=fix9999902 AGAIN=0 PAGE=false CLAIM_TTL=1500 \
    TAUCETI_SHARED_ARTIFACTS=0 TAUCETI_INHERIT_CLAUDE_CONFIG=0 setsid bash -e "$T/Worker-round.sh" > "$2" 2>&1 & pid=$!
  wait $pid; rc=$?; pkill -s $pid 2>/dev/null; sleep 2; pkill -KILL -s $pid 2>/dev/null
  echo "---- output of the step Worker round (stand-in workers) ----"; cat "$2"; echo "---- end of that output, exit $rc after $(( $(date +%s) - $(cat "$T/stub/t0") )) s ----"
}
get() { "$GH" api -H "Accept: application/vnd.github.raw" "repos/$R/contents/saved/$1.tar.gz?ref=live" > "$T/$1.tar.gz" 2>/dev/null; }

# ---- A: two repair lanes, 11 minutes
date +%s > "$T/stub/t0"; round "$RUN" "$T/a.log"
is "A: the step ends with 1 (one lane ended without a push)" '[ $rc = 1 ]'
is "A: status lines: the work of both repairs was stored" 'grep -q "tc-worker: work of fix9999901 stored (2 files, " "$T/a.log" && grep -q "tc-worker: work of fix9999902 stored (1 files, " "$T/a.log"'
is "A: the repair that ended without a push got a last copy (stored twice)" '[ "$(grep -c "tc-worker: work of fix9999901 stored" "$T/a.log")" = 2 ]'
is "A: the repair that pushed got none (stored once)" '[ "$(grep -c "tc-worker: work of fix9999902 stored" "$T/a.log")" = 1 ]'
is "A: no name of a file or branch of the archives in the output" '! grep -Eq "Alpha|Beta|notes-alpha|roadmap/stub" "$T/a.log"'
is "A: nothing is handed over when there is no stored work, and nothing is said about it" '! grep -q "earlier repair" "$T/a.log" && [ ! -e "$D/state/worker81/home/.claude/CLAUDE.md" ]'
for p in 9999901 9999902; do get "fix-project-$p" && ok "A: archive saved/fix-project-$p.tar.gz is in the report repository" || no "A: archive saved/fix-project-$p.tar.gz is in the report repository"; done
python3 -I -X utf8 - "$T" "$RUN" "$H1" "$H2" <<'PY' || fail=1
import os, sys, tarfile, time
T, RUN, H1, H2 = sys.argv[1:5]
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


a, b = read("fix-project-9999901"), read("fix-project-9999902")
la, lb = a["BASE"].split("\n"), b["BASE"].split("\n")
check("A: 9999901: the two files its lane changed, nothing of the other lane and nothing unchanged", sorted(a) == ["BASE", "TauCeti/Stub/Alpha.lean", "notes-alpha.md"])
check("A: 9999901: the last copy holds the late line", "late line of worker81" in a.get("TauCeti/Stub/Alpha.lean", ""))
check("A: 9999901: BASE names the head it began from, the pull request, the server, the run, the lane and the time",
      la[0] == H1 and {"pr 9999901", "forge project", "run " + RUN, "lane worker81", "files 2"} <= set(la) and any(l.startswith("time ") and 0 <= time.time() - int(l[5:]) < 900 for l in la))
check("A: 9999902: its own file only, against its own head", sorted(b) == ["BASE", "TauCeti/Stub/Beta.lean"] and lb[0] == H2 and "lane worker82" in lb)
check("A: 9999902: pushed work got no last copy (the line written after the 10-minute copy is not there)", "after the last copy" not in b.get("TauCeti/Stub/Beta.lean", "x after the last copy"))
sys.exit(1 if bad else 0)
PY

# ---- B: a second machine repairs the same two pull requests
rm -rf "$K"; for w in worker81 worker82; do git -C "$D/state/$w/sources/x/checkout" checkout -q -f; git -C "$D/state/$w/sources/x/checkout" clean -qfd; done
date +%s > "$T/stub/t0"; round "${RUN}7" "$T/b.log"
is "B: status line: the stored work of 9999901 is handed to its lane" 'grep -Eq "tc-worker: stored work of an earlier repair of fix9999901 handed to worker81: 2 files, [0-9]+ kB, copied [0-9]+ minutes ago, unchecked" "$T/b.log"'
is "B: the agent of that lane found the note where it reads its standing instructions" '[ -s "$T/stub/seen-9999901.md" ] && grep -q "pull request #9999901" "$T/stub/seen-9999901.md" && grep -q "$H1" "$T/stub/seen-9999901.md" && grep -q "$K/9999901" "$T/stub/seen-9999901.md"'
is "B: the note calls the files unchecked and keeps the review findings as the task" 'grep -q "They are unchecked" "$T/stub/seen-9999901.md" && grep -q "review findings on the pull request remain the task" "$T/stub/seen-9999901.md" && ! grep -q "__" "$T/stub/seen-9999901.md"'
is "B: the files lie outside every checkout, with the last content of the earlier round" '[ "$(tr "\n" " " < "$T/stub/seen-9999901.files")" = "./BASE ./TauCeti/Stub/Alpha.lean ./notes-alpha.md " ] && grep -q "late line of worker81" "$T/stub/seen-9999901.lean"'
is "B: the pull request that was pushed to gets nothing, and nothing is said about it" '[ -e "$T/stub/seen-9999902.none" ] && ! grep -q "fix9999902 .*handed\|not handed over" "$T/b.log"'
is "B: after the round the note and the unpacked files are gone" '[ ! -e "$D/state/worker81/home/.claude/CLAUDE.md" ] && [ ! -e "$K/9999901" ] && [ ! -e "$K/worker81.lane" ]'
is "B: an unchanged checkout stores nothing again" '! grep -q "tc-worker: work of fix" "$T/b.log"'
echo "---- the note, as the agent of the lane read it ----"; cat "$T/stub/seen-9999901.md" 2>/dev/null; echo "---- end of the note ----"

# ---- C: the wrapper alone
kf() { PATH="$T/bin:$PATH" GITHUB_RUN_ID="${RUN}8" bash $L/tc-keepfix.sh "$@"; }
c="$D/state/worker990/home/.claude"; P="$RUNNER_TEMP/repair-page"; mkdir -p "$c" "$P"
if [ -n "$page" ]; then
  cat > "$T/page.py" <<'PY'
import sys
a = sys.argv; open(a[a.index("--out") + 1], "w").write("# Repair page: pull request %s, head %s\n\nstand-in page\n" % (a[a.index("--pr") + 1], open(a[-1]).read().strip()))
print("repair-page: ok 1 finding")
PY
  # the trial's own wrapper with a stand-in program: it gets the head commit as one more argument after --out
  sed 's|--out "$d/$pr.md"|--out "$d/$pr.md" "'"$T/stub/head-9999901"'"|' $L/tc-repair-page.sh > "$T/page.sh"
  PATH="$T/bin:$PATH" bash "$T/page.sh" make 9999901 worker990 "$T/page.py" > "$T/c1.out" 2>&1; cat "$T/c1.out"
  is "C1: the repair-page trial's own wrapper has placed its note (stand-in page)" 'grep -q "repair page for fix9999901: .*note placed for worker990" "$T/c1.out" && cmp -s "$c/CLAUDE.md" "$P/worker990.note"'
else
  printf '%s\n' "# A prepared page for this round" "" "stand-in for the note of the repair-page trial" > "$P/worker990.note"; cp "$P/worker990.note" "$c/CLAUDE.md"
fi
cp "$c/CLAUDE.md" "$T/c1.before"
kf begin fix9999901 worker990 project > "$T/c1.log" 2>&1; cat "$T/c1.log"
is "C1: with the note of the repair-page trial in place, ours is put below it" 'grep -q "handed to worker990" "$T/c1.log" && [ "$(head -c "$(wc -c < "$T/c1.before")" "$c/CLAUDE.md" | cmp - "$T/c1.before" && echo same)" = same ] && grep -q "Unfinished files of an earlier repair round" "$c/CLAUDE.md"'
is "C1: the trial's copy of its note is the same file again, so its check still finds the note as placed" 'cmp -s "$c/CLAUDE.md" "$P/worker990.note"'
if [ -n "$page" ]; then
  PATH="$T/bin:$PATH" bash $L/tc-repair-page.sh check worker990 > "$T/c1.check" 2>&1; cat "$T/c1.check"
  is "C1: the trial's own check: the note was in place until the end of the round, and it removes note and page" 'grep -q "the note for worker990 was in place until the end of the round" "$T/c1.check" && [ ! -e "$c/CLAUDE.md" ] && [ ! -e "$P/worker990.note" ] && [ ! -e "$P/9999901.md" ]'
  kf end worker990 > "$T/c1.end" 2>&1
else
  kf end worker990 > "$T/c1.end" 2>&1
  is "C1: our end leaves a file that carries the trial's note to the trial" '[ -e "$c/CLAUDE.md" ]'; rm -f "$c/CLAUDE.md" "$P/worker990.note"
fi
is "C1: after our end the unpacked files are gone" '[ ! -e "$K/9999901" ] && [ ! -e "$K/worker990.lane" ] && [ ! -e "$K/worker990.placed" ]'
echo "someone else's file" > "$c/CLAUDE.md"; kf begin fix9999901 worker990 project > "$T/c2.log" 2>&1; cat "$T/c2.log"
is "C2: a folder that already holds standing instructions is left alone, nothing is unpacked, one line says so" '[ "$(cat "$c/CLAUDE.md")" = "someone else'"'"'s file" ] && [ ! -e "$K/9999901" ] && grep -q "not handed over (that worker.s folder already holds standing instructions): this repair runs as always" "$T/c2.log"'
kf end worker990 >/dev/null 2>&1; is "C2: our end does not remove it either" '[ "$(cat "$c/CLAUDE.md")" = "someone else'"'"'s file" ]'; rm -f "$c/CLAUDE.md"
kf begin fix9999904 worker990 project > "$T/c3.log" 2>&1; x=$?; cat "$T/c3.log"
is "C3: an unreadable head commit: nothing is kept or handed over in that round, one line, exit 0" '[ $x = 0 ] && grep -q "the work of fix9999904 is not kept in this round" "$T/c3.log" && [ ! -e "$K/worker990.lane" ] && [ ! -e "$c/CLAUDE.md" ]'
kf begin nonsense worker990 project; x=$?; kf end "../x"; y=$?; kf nothing; z=$?
is "C3: malformed calls end with 0 and do nothing" '[ $x = 0 ] && [ $y = 0 ] && [ $z = 0 ]'
checkout worker991 9999905 Gamma; echo "-- repaired" >> "$D/state/worker991/sources/x/checkout/TauCeti/Stub/Gamma.lean"
kf begin fix9999905 worker991 project > "$T/c4.log" 2>&1; kf tick >> "$T/c4.log" 2>&1; kf tick >> "$T/c4.log" 2>&1; kf end worker991 >> "$T/c4.log" 2>&1; x=$?; cat "$T/c4.log"
is "C4: GitHub refuses a copy: one line, no second try by this machine for 30 minutes, exit 0" '[ $x = 0 ] && [ "$(grep -c "takes no copy of kept work at the moment" "$T/c4.log")" = 1 ] && [ "$(wc -l < "$T/stub/refused")" = 1 ] && [ -s "$K/off" ]'
rm -f "$K/off"

# ---- the made-up archives are deleted again
for p in 9999901 9999902; do
  s=$("$GH" api "repos/$R/contents/saved/fix-project-$p.tar.gz?ref=live" --jq .sha 2>/dev/null) && "$GH" api -X DELETE "repos/$R/contents/saved/fix-project-$p.tar.gz" -f branch=live -f message="test archive removed" -f sha="$s" >/dev/null 2>&1 &&
    ok "the made-up archive of $p is deleted again" || no "the made-up archive of $p is deleted again"
done
[ $fail = 0 ] && echo "keep-fix-test: all checks passed (fix)" || echo "keep-fix-test: FAILED"
exit $fail
