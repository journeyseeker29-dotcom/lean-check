#!/usr/bin/env bash
# Tests of worker/vkeep.sh (fetch, take, pack) with stand-ins for gh, lake, lean, zstd, pgrep and python3: no network,
# no Lake, no login. Made-up build folders (klaus-test/fix.py) and packs in a temporary folder that is removed at the end.
# Run: bash klaus-test/test_vkeepsh.sh <full path of a Python 3 interpreter>
# (the interpreter is named by its full path: a bare `python3` may be an installer on a Windows PC)
set -u
here=$(cd "$(dirname "$0")" && pwd); PYX=${1:?the full path of a Python 3 interpreter}
[ -x "$PYX" ] || { echo "FAIL no interpreter at $PYX"; exit 1; }
W=$(mktemp -d) || exit 1
trap 'rm -rf "$W"' EXIT
B="$W/bin"; G="$W/gh"; RT="$W/rt"; mkdir -p "$B" "$G" "$RT/TauCeti"
H=$(printf 'a%.0s' $(seq 40)); H2=$(printf 'b%.0s' $(seq 40)); ok=0
SR=${SYSTEMROOT:-}

# ---- stand-ins (the paths are written into them: vkeep.sh starts python3 with an empty environment)
cat > "$B/python3" <<EOF
#!/bin/sh
[ -z "$SR" ] || export SYSTEMROOT="$SR"
[ "\$1" = -I ] && [ "\$2" = /usr/local/lib/tc-vkeep.py ] || exit 97
shift 2; exec "$PYX" -I "$W/run.py" "$here/../worker/vkeep.py" "\$@"
EOF
# the program itself, with a stand-in for zstd (a plain copy), so that the test needs no zstd
cat > "$W/run.py" <<'EOF'
import importlib.util, sys
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("vkeep", sys.argv[1])
vkeep = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vkeep)
vkeep.PACKER = [sys.executable, "-I", "-c", "import sys,shutil; shutil.copyfileobj(sys.stdin.buffer, sys.stdout.buffer)"]
vkeep.UNPACKER = [sys.executable, "-I", "-c", "import os,sys,shutil\ntry:\n shutil.copyfileobj(open(sys.argv[1],'rb'), sys.stdout.buffer)\n sys.stdout.buffer.flush()\nexcept OSError:\n os._exit(0)"]
sys.exit(vkeep.main(sys.argv[1:]))
EOF
cat > "$B/gh" <<EOF
#!/bin/sh
echo "gh \$*" >> "$G/calls.log"
[ "\$1" = api ] || exit 1
case "\$2" in
  repos/me/lean-check/actions/runs/*/artifacts\?name=tc-verify-kept\&per_page=20) x=\${2#repos/me/lean-check/actions/runs/}; f="$G/arts-\${x%%/*}.json" ;;
  repos/me/lean-check/actions/runs/*) f="$G/run-\${2##*/}.json" ;;
  repos/me/lean-check/actions/artifacts/*/zip) x=\${2%/zip}; f="$G/zip-\${x##*/}" ;;
  *) exit 1 ;;
esac
[ -f "\$f" ] && exec cat "\$f"
exit 1
EOF
cat > "$B/lake" <<EOF
#!/bin/sh
echo "lake \$*" >> "$G/calls.log"
[ "\$*" = "env printenv LAKE_CACHE_DIR" ] && [ -f "$G/lake-says" ] && exec cat "$G/lake-says"
exit 1
EOF
cat > "$B/lean" <<EOF
#!/bin/sh
echo "lean \$*" >> "$G/calls.log"
[ "\$*" = "--print-prefix" ] && [ -f "$G/lean-says" ] && exec cat "$G/lean-says"
exit 1
EOF
printf '#!/bin/sh\necho 0\nexit 1\n' > "$B/pgrep"
chmod +x "$B"/*
BD="$RT/TauCeti/.lake/build"
mk() { "$PYX" -I "$here/fix.py" "$@"; }
count() { mk tree "$1"; }
first() {  # <compiled modules>: the build folder of a part that has built, and Lake's cache beside it
  rm -rf "$RT/TauCeti/.lake" "$W/fx"; mk build "$W/fx" "$1"; mkdir -p "$RT/TauCeti/.lake" "$RT/TauCeti/.git"; mv "$W/fx/build" "$BD"; printf '%s\n' "$W/fx/store" > "$G/lake-says"
}
empty() { rm -rf "$RT/TauCeti/.lake"; mkdir -p "$RT/TauCeti/.git"; }   # the checkout of a later part before its build

fail() { echo "FAIL $1"; echo "--- output of the last call:"; cat "$W/out" 2>/dev/null; exit 1; }
check() { if eval "$2"; then ok=$((ok + 1)); else fail "$1"; fi; }
# call <action> [NAME=value ...]: one call of vkeep.sh in the environment of a job, output in $W/out, exit code in $rc
call() {
  local act=$1; shift
  env PATH="$B:$PATH" RUNNER_TEMP="$RT" GITHUB_REPOSITORY=me/lean-check GITHUB_RUN_ID=900 GH_TOKEN=secret-token-xyz \
      GITHUB_WORKFLOW_REF="me/lean-check/.github/workflows/tc-verify.yml@refs/heads/verify-resume" GITHUB_OUTPUT="$W/output" \
      PR=5 HEAD="$H" PR_REPO=me/TauCeti FROM=800 JOB_LIMIT_S=5400 JOB_T0="$(date +%s)" "$@" bash "$here/../worker/vkeep.sh" "$act" > "$W/out" 2>&1
  rc=$?
}
said() { grep -qF -- "$1" "$W/out"; }
warned() { [ "$rc" = 0 ] && [ "$(grep -c '^::warning::tc-verify: the build outputs kept by run .* are NOT used (' "$W/out")" = 1 ] && said "$1" && [ ! -e "$RT/kept-in" ]; }
runjson() {  # <id> <path> <event> <full name> <head repository id> <status> <title>
  jq -n --arg p "$2" --arg e "$3" --arg f "$4" --argjson h "$5" --arg s "$6" --arg t "$7" \
    '{path: $p, event: $e, repository: {id: 1, full_name: $f}, head_repository: {id: $h}, status: $s, display_title: $t}' > "$G/run-$1.json"
}
artjson() {  # <run id> <artifact id> <size> <expired> <run id that the artifact names>
  jq -n --argjson a "$2" --argjson s "$3" --argjson x "$4" --argjson r "$5" \
    '{total_count: 1, artifacts: [{id: $a, name: "tc-verify-kept", expired: $x, size_in_bytes: $s, created_at: "2026-12-29T07:00:00Z", workflow_run: {id: $r}}]}' > "$G/arts-$1.json"
}
good() {  # the earlier part as it should be: run 800, artifact 555 with a pack of 25 modules for pull request 5 at $H
  rm -rf "$G"/run-* "$G"/arts-* "$G"/zip-* "$RT/kept-in" "$RT/kept-out" "$W/output"
  runjson 800 .github/workflows/tc-verify.yml workflow_dispatch me/lean-check 1 completed "tc-verify | fork PR 5 @ $H"
  artjson 800 555 "$(wc -c < "$W/good.zip")" false 800
  cp "$W/good.zip" "$G/zip-555"
}

# ---- a first part: 25 compiled modules, 4 published ones and some that must stay out; packed by run 800 with the program itself
first 25
call pack GITHUB_RUN_ID=800
check "pack: 25 compiled modules are packed" 'said "are packed for a later part: 25 compiled modules of the 32 in the build folder, 205 files" && said "resume_from=800" && [ "$rc" = 0 ]'
check "pack: the path is handed to the upload step" '[ "$(cat "$W/output")" = "path=$RT/kept-out/kept.tar.zst" ] && [ -s "$RT/kept-out/kept.tar.zst" ] && [ ! -e "$RT/kept-out/kept.tar.zst.part" ]'
cp "$RT/kept-out/kept.tar.zst" "$W/good.pack"; mk zip "$W/good.pack" "$W/good.zip"
call pack GITHUB_RUN_ID=800 JOB_T0=
check "pack: an unknown start of the job still leaves time" 'said "are packed for a later part: 25 compiled modules" && said " of 240 s"'
rm -f "$W/output"
call pack JOB_T0="$(( $(date +%s) - 4900 ))"
check "pack: nothing when the job limit is near" 'said "are not kept (the job limit is too near: " && [ "$rc" = 0 ] && [ ! -e "$W/output" ] && [ ! -e "$RT/kept-out/kept.tar.zst.part" ]'
call pack JOB_LIMIT_S=21300 JOB_T0="$(( $(date +%s) - 19000 ))"
check "pack: lane long counts 355 minutes" 'said "are packed for a later part" && said " of 900 s"'
call pack PR=5x
check "pack: odd input" 'said "are not kept (odd input)" && [ "$rc" = 0 ]'
first 10; rm -f "$W/output"
call pack
check "pack: fewer than 20 compiled modules are not kept" 'said "are not kept (Lake compiled fewer than 20 modules on this machine: 10 of the 17 modules in the build folder)" && [ ! -e "$W/output" ] && [ ! -e "$RT/kept-out/kept.tar.zst" ]'
first 25; printf '%s\n' "$W/nowhere" > "$G/lake-says"
call pack
check "pack: no mappings of the published modules, no pack" 'said "are not kept (Lake'"'"'s cache with the mappings of the published modules is not known" && [ "$rc" = 0 ] && [ ! -e "$W/output" ]'
rm -f "$G/lake-says"; printf '%s\n' "$W/prefix" > "$G/lean-says"; mkdir -p "$W/prefix/lake/cache/outputs"; cp -r "$W/fx/store/outputs/TauCeti" "$W/prefix/lake/cache/outputs/"
call pack
check "pack: the cache folder of the toolchain when Lake names none" 'said "are packed for a later part: 25 compiled modules of the 32"'
rm -f "$G/lean-says" "$W/output"
call pack
check "pack: an unknown cache folder" 'said "are not kept (Lake'"'"'s cache with the mappings of the published modules is not known" && [ ! -e "$W/output" ]'
empty; printf '%s\n' "$W/fx/store" > "$G/lake-says"
call pack
check "pack: no build folder, no pack" 'said "are not kept (there is no build folder)" && [ "$rc" = 0 ] && [ ! -e "$W/output" ]'

# ---- fetch: the good case, then one thing wrong at a time
good; call fetch
check "fetch: the pack of the run that was named is fetched" '[ "$rc" = 0 ] && said "build outputs kept by run 800 are fetched" && ! said "::warning::" && cmp -s "$RT/kept-in/pack" "$W/good.pack" && [ ! -e "$RT/kept-in/a.zip" ]'
good; runjson 800 .github/workflows/tc-verify.yml workflow_dispatch me/lean-check 1 completed "tc-verify | #5 @ $H"; call fetch PR_REPO=TauCetiProject/TauCeti
check "fetch: a pull request of the project is named with #" 'said "build outputs kept by run 800 are fetched"'
good; runjson 800 .github/workflows/tc-verify.yml workflow_dispatch me/lean-check 1 completed "tc-verify | #5 @ $H"; call fetch
check "fetch: refused, a run for the project's pull request of the same number" 'warned "not a full check of this pull request at this head commit"'
good; : > "$G/calls.log"; call fetch FROM=900
check "fetch: refused, this run itself (GitHub is not asked)" 'warned "that is this run" && [ ! -s "$G/calls.log" ]'
good; call fetch FROM=80x
check "fetch: refused, odd run id" 'warned "odd input"'
good; call fetch HEAD=abc
check "fetch: refused, odd head" 'warned "odd input"'
good; call fetch GITHUB_WORKFLOW_REF=
check "fetch: refused, own workflow file unknown" 'warned "this workflow'"'"'s own file is not known"'
good; rm "$G/run-800.json"; call fetch
check "fetch: refused, GitHub shows no such run" 'warned "GitHub does not show that run"'
good; echo "not json" > "$G/run-800.json"; call fetch
check "fetch: refused, an answer that is no JSON" 'warned "GitHub does not show that run"'
good; runjson 800 .github/workflows/tc-verify.yml workflow_dispatch other/lean-check 1 completed "tc-verify | fork PR 5 @ $H"; call fetch
check "fetch: refused, a run of another repository" 'warned "its run is not one of this repository"'
good; runjson 800 .github/workflows/tc-verify.yml workflow_dispatch me/lean-check 2 completed "tc-verify | fork PR 5 @ $H"; call fetch
check "fetch: refused, a run from a fork" 'warned "its run is not one of this repository"'
good; runjson 800 .github/workflows/try.yml workflow_dispatch me/lean-check 1 completed "tc-verify | fork PR 5 @ $H"; call fetch
check "fetch: refused, a run of another workflow" 'warned "its run is not one of this workflow"'
good; runjson 800 .github/workflows/tc-verify.yml push me/lean-check 1 completed "tc-verify | fork PR 5 @ $H"; call fetch
check "fetch: refused, not started by workflow_dispatch" 'warned "its run was not started by workflow_dispatch"'
good; runjson 800 .github/workflows/tc-verify.yml workflow_dispatch me/lean-check 1 in_progress "tc-verify | fork PR 5 @ $H"; call fetch
check "fetch: refused, a run that has not ended" 'warned "its run has not ended"'
good; runjson 800 .github/workflows/tc-verify.yml workflow_dispatch me/lean-check 1 completed "tc-verify | fork PR 5 @ $H2"; call fetch
check "fetch: refused, another head commit" 'warned "not a full check of this pull request at this head commit"'
good; runjson 800 .github/workflows/tc-verify.yml workflow_dispatch me/lean-check 1 completed "tc-verify | fork PR 6 @ $H"; call fetch
check "fetch: refused, another pull request" 'warned "not a full check of this pull request at this head commit"'
good; runjson 800 .github/workflows/tc-verify.yml workflow_dispatch me/lean-check 1 completed "tc-verify fast | fork PR 5 fast @ $H"; call fetch
check "fetch: refused, a fast run" 'warned "not a full check of this pull request at this head commit"'
good; runjson 800 .github/workflows/tc-verify.yml workflow_dispatch me/lean-check 1 completed "tc-verify | fork PR 5 @ $H and more"; call fetch
check "fetch: refused, a longer name" 'warned "not a full check of this pull request at this head commit"'
good; echo '{"total_count": 0, "artifacts": []}' > "$G/arts-800.json"; call fetch
check "fetch: refused, the run kept nothing" 'warned "that run kept no build outputs, or they have expired"'
good; rm "$G/arts-800.json"; call fetch
check "fetch: refused, no list of artifacts" 'warned "that run kept no build outputs, or they have expired"'
good; artjson 800 555 1000 true 800; call fetch
check "fetch: refused, an expired artifact" 'warned "that run kept no build outputs, or they have expired"'
good; artjson 800 555 1000 false 801; call fetch
check "fetch: refused, an artifact of another run" 'warned "that run kept no build outputs, or they have expired"'
good; artjson 800 555 4300000000 false 800; call fetch
check "fetch: refused, an artifact that is too large" 'warned "that run kept no build outputs, or they have expired"'
good; artjson 800 555 0 false 800; call fetch
check "fetch: refused, an empty artifact" 'warned "that run kept no build outputs, or they have expired"'
good; rm "$G/zip-555"; call fetch
check "fetch: refused, the artifact cannot be fetched" 'warned "they could not be fetched"'
good; mk zip "$W/good.pack" "$G/zip-555" other.tar.zst; call fetch
check "fetch: refused, an artifact without the pack" 'warned "the artifact holds no pack"'
good; echo "no zip at all" > "$G/zip-555"; call fetch
check "fetch: refused, an artifact that is no zip" 'warned "the artifact holds no pack"'

# ---- take
good; empty; call fetch; call take
check "take: the modules are in the build folder" '[ "$rc" = 0 ] && said "build outputs kept by run 800 are in the build folder: 25 compiled modules, 175 files" && said " 0 modules passed over" && ! said "::warning::" && [ ! -e "$RT/kept-in" ] && [ "$(count "$BD")" = 205 ]'
call take
check "take: nothing to take, not a word" '[ "$rc" = 0 ] && [ ! -s "$W/out" ]'
good; empty; mkdir -p "$BD/lib/lean/TauCeti/A"; echo mine > "$BD/lib/lean/TauCeti/A/M3.olean"; call fetch; call take
check "take: a file that was there is not replaced, its module is passed over" 'said "24 compiled modules" && said " 1 modules passed over" && [ "$(cat "$BD/lib/lean/TauCeti/A/M3.olean")" = mine ] && [ "$(count "$BD")" = 198 ] && [ ! -e "$BD/lib/lean/TauCeti/A/M3.trace" ]'
good; empty; call fetch; call take GITHUB_RUN_ID=901 FROM=801
check "take: refused, another run is named than the one that was fetched" 'warned "odd state after the fetch" && [ ! -e "$BD" ]'
good; call fetch; rm "$RT/kept-in/pack"; call take
check "take: refused, the pack is gone" 'warned "odd state after the fetch"'
# a pack whose label names another head, another pull request, another run: the run's name on GitHub is right, the label is not
for odd in "HEAD=$H2" "PR=6" "GITHUB_RUN_ID=799"; do
  first 25; call pack GITHUB_RUN_ID=800 "$odd"
  check "take: a pack with another label is made ($odd)" 'said "are packed for a later part"'
  mk zip "$RT/kept-out/kept.tar.zst" "$W/odd.zip"
  good; cp "$W/odd.zip" "$G/zip-555"; artjson 800 555 "$(wc -c < "$W/odd.zip")" false 800
  empty; call fetch; check "take: such a pack is fetched ($odd)" 'said "are fetched"'
  call take
  check "take: refused, the label inside the pack names something else ($odd)" 'warned "not packed by that run for this pull request and head commit, too old, or not sound" && [ "$(count "$BD")" = 0 ]'
done
good; empty; call fetch; echo "broken" > "$RT/kept-in/pack"; call take
check "take: refused, a broken pack" 'warned "not packed by that run for this pull request and head commit, too old, or not sound" && [ "$(count "$BD")" = 0 ]'
good; empty; rm -rf "$RT/TauCeti/.git"; call fetch; call take
check "take: refused, no checkout" 'warned "the build folder cannot be used" && [ ! -e "$BD" ]'
# ---- a second part packs what it took, and a third part takes that
good; empty; call fetch; call take; mkdir -p "$W/st2/outputs/TauCeti"; printf '%s\n' "$W/st2" > "$G/lake-says"; rm -f "$W/output"; call pack
check "a part that took a pack packs it again" 'said "are packed for a later part: 25 compiled modules of the 25 in the build folder" && said "resume_from=900"'
mk zip "$RT/kept-out/kept.tar.zst" "$W/third.zip"
good; runjson 900 .github/workflows/tc-verify.yml workflow_dispatch me/lean-check 1 completed "tc-verify | fork PR 5 @ $H"
cp "$W/third.zip" "$G/zip-556"; artjson 900 556 "$(wc -c < "$W/third.zip")" false 900
empty; call fetch GITHUB_RUN_ID=901 FROM=900; : > "$G/calls.log"; call take GITHUB_RUN_ID=901 FROM=900
check "a third part takes the pack of the second" 'said "build outputs kept by run 900 are in the build folder: 25 compiled modules, 175 files" && [ "$(count "$BD")" = 205 ]'
check "take asks neither Lake nor GitHub" '[ ! -s "$G/calls.log" ]'
# ---- never: a build, the login in an output or a pack, a failing exit
first 25; : > "$G/calls.log"; call pack
check "Lake is only asked for its cache folder" 'grep -q "^lake env printenv LAKE_CACHE_DIR$" "$G/calls.log" && ! grep -v "^lake env printenv LAKE_CACHE_DIR$" "$G/calls.log" | grep -q "^lake "'
check "the login is in no pack" '! grep -rqF secret-token-xyz "$W/good.pack" "$W/third.zip" "$RT/kept-out" "$BD"'
call nothing
check "an unknown action does nothing" '[ "$rc" = 0 ] && [ ! -s "$W/out" ]'
echo "test_vkeepsh: $ok checks passed"
