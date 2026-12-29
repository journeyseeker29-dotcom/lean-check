#!/usr/bin/env bash
# Tests of worker/vkeep.sh (fetch, take, pack) with stand-ins for gh, lake, lean, zstd, pgrep and python3: no network,
# no Lake, no login. Made-up caches and packs in a temporary folder that is removed at the end.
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
vkeep.UNPACKER = [sys.executable, "-I", "-c", "import sys,shutil; shutil.copyfileobj(open(sys.argv[1],'rb'), sys.stdout.buffer)"]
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
cat > "$W/mk.py" <<'EOF'
import json, os, sys, zipfile
def hexname(i): return f"{i:016x}"
def store(root, compiled, restored=4):
    os.makedirs(os.path.join(root, "outputs", "TauCeti")); os.makedirs(os.path.join(root, "artifacts"))
    def art(name, data): open(os.path.join(root, "artifacts", name), "wb").write(data)
    def mapping(i, obj): json.dump(obj, open(os.path.join(root, "outputs", "TauCeti", hexname(i) + ".json"), "w"))
    for i in range(int(compiled)):
        a, b = hexname(1000 + i) + ".olean", hexname(2000 + i) + ".ilean"
        art(a, b"olean %d" % i * 50); art(b, b"ilean %d" % i); mapping(i, {"data": {"o": a, "i": b}})
    for i in range(int(restored)):
        a = hexname(3000 + i) + ".olean"
        art(a, b"restored"); art(hexname(4000 + i) + ".ltar", b"archive"); mapping(100 + i, {"data": {"l": hexname(4000 + i) + ".ltar", "o": a}})
def zipit(out, member, src):
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z: z.write(src, member)
def tree(root):
    print(sum(len(fs) for _, _, fs in os.walk(root)))
dict(store=store, zip=zipit, tree=tree)[sys.argv[1]](*sys.argv[2:])
EOF
mk() { "$PYX" -I "$W/mk.py" "$@"; }
count() { mk tree "$1"; }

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

# ---- a first part: 25 compiled modules, 4 restored ones; packed by run 800 with the program itself
mk store "$W/first" 25
printf '%s\n' "$W/first" > "$G/lake-says"
call pack GITHUB_RUN_ID=800
check "pack: 25 compiled modules are packed" 'said "are packed for a later part: 25 compiled modules, 50 files" && said "resume_from=800" && [ "$rc" = 0 ]'
check "pack: the path is handed to the upload step" '[ "$(cat "$W/output")" = "path=$RT/kept-out/kept.tar.zst" ] && [ -s "$RT/kept-out/kept.tar.zst" ] && [ ! -e "$RT/kept-out/kept.tar.zst.part" ]'
cp "$RT/kept-out/kept.tar.zst" "$W/good.pack"; mk zip "$W/good.zip" kept.tar.zst "$W/good.pack"
call pack GITHUB_RUN_ID=800 JOB_T0=
check "pack: an unknown start of the job still leaves time" 'said "are packed for a later part: 25 compiled modules" && said " of 240 s"'
rm -f "$W/output"
call pack JOB_T0="$(( $(date +%s) - 4900 ))"
check "pack: nothing when the job limit is near" 'said "are not kept (the job limit is too near: " && [ "$rc" = 0 ] && [ ! -e "$W/output" ] && [ ! -e "$RT/kept-out/kept.tar.zst.part" ]'
call pack JOB_LIMIT_S=21300 JOB_T0="$(( $(date +%s) - 19000 ))"
check "pack: lane long counts 355 minutes" 'said "are packed for a later part" && said " of 900 s"'
call pack PR=5x
check "pack: odd input" 'said "are not kept (odd input)" && [ "$rc" = 0 ]'
mk store "$W/few" 10; printf '%s\n' "$W/few" > "$G/lake-says"; rm -f "$W/output"
call pack
check "pack: fewer than 20 compiled modules are not kept" 'said "are not kept (Lake compiled fewer than 20 modules on this machine)" && [ ! -e "$W/output" ] && [ ! -e "$RT/kept-out/kept.tar.zst" ]'
printf '%s\n' "$W/nowhere" > "$G/lake-says"
call pack
check "pack: no cache, no pack" 'said "are not kept (Lake'"'"'s cache holds no module of the library)" && [ "$rc" = 0 ]'
rm -f "$G/lake-says"; printf '%s\n' "$W/prefix" > "$G/lean-says"; mk store "$W/prefix/lake/cache" 21
call pack
check "pack: the cache folder of the toolchain when Lake names none" 'said "are packed for a later part: 21 compiled modules"'
rm -f "$G/lean-says"
call pack
check "pack: an unknown cache folder" 'said "are not kept (Lake'"'"'s cache holds no module of the library)"'

# ---- fetch: the good case, then one thing wrong at a time
mkdir -p "$W/second"; printf '%s\n' "$W/second" > "$G/lake-says"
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
good; mk zip "$G/zip-555" other.tar.zst "$W/good.pack"; call fetch
check "fetch: refused, an artifact without the pack" 'warned "the artifact holds no pack"'
good; echo "no zip at all" > "$G/zip-555"; call fetch
check "fetch: refused, an artifact that is no zip" 'warned "the artifact holds no pack"'

# ---- take
good; rm -rf "$W/second"; mkdir -p "$W/second/artifacts"; echo mine > "$W/second/artifacts/00000000000003e8.olean"; call fetch; call take
check "take: the modules are in Lake's cache" '[ "$rc" = 0 ] && said "build outputs kept by run 800 are in Lake'"'"'s cache: 25 compiled modules, 49 files" && ! said "::warning::" && [ ! -e "$RT/kept-in" ]'
check "take: a file that was there is not replaced" '[ "$(cat "$W/second/artifacts/00000000000003e8.olean")" = mine ] && [ "$(count "$W/second")" = 75 ]'
call take
check "take: nothing to take, not a word" '[ "$rc" = 0 ] && [ ! -s "$W/out" ]'
good; rm -rf "$W/second"; mkdir -p "$W/second"; call fetch; call take GITHUB_RUN_ID=901 FROM=801
check "take: refused, another run is named than the one that was fetched" 'warned "odd state after the fetch" && [ "$(count "$W/second")" = 0 ]'
good; call fetch; rm "$RT/kept-in/pack"; call take
check "take: refused, the pack is gone" 'warned "odd state after the fetch"'
# a pack whose label names another head, another pull request, another run: the run's name on GitHub is right, the label is not
for odd in "HEAD=$H2" "PR=6" "GITHUB_RUN_ID=799"; do
  printf '%s\n' "$W/first" > "$G/lake-says"; call pack GITHUB_RUN_ID=800 "$odd"
  check "take: a pack with another label is made ($odd)" 'said "are packed for a later part"'
  mk zip "$W/odd.zip" kept.tar.zst "$RT/kept-out/kept.tar.zst"
  good; cp "$W/odd.zip" "$G/zip-555"; artjson 800 555 "$(wc -c < "$W/odd.zip")" false 800
  rm -rf "$W/second"; mkdir -p "$W/second"; printf '%s\n' "$W/second" > "$G/lake-says"
  call fetch; check "take: such a pack is fetched ($odd)" 'said "are fetched"'
  call take
  check "take: refused, the label inside the pack names something else ($odd)" 'warned "not packed by that run for this pull request and head commit, too old, or not sound" && [ "$(count "$W/second")" = 0 ]'
done
good; call fetch; echo "broken" > "$RT/kept-in/pack"; call take
check "take: refused, a broken pack" 'warned "not packed by that run for this pull request and head commit, too old, or not sound" && [ "$(count "$W/second")" = 0 ]'
good; call fetch; rm -f "$G/lake-says" "$G/lean-says"; call take
check "take: refused, Lake's cache folder is not known" 'warned "Lake'"'"'s cache folder is not known"'
good; rm -rf "$W/prefix"; printf '%s\n' "$W/prefix" > "$G/lean-says"; call fetch; call take
check "take: the cache folder of the toolchain when Lake names none" 'said "are in Lake'"'"'s cache: 25 compiled modules, 50 files" && [ "$(count "$W/prefix/lake/cache")" = 75 ]'
# ---- a second part packs what it took, and a third part takes that
rm -f "$G/lean-says"; printf '%s\n' "$W/second" > "$G/lake-says"; good; rm -rf "$W/second"; mkdir -p "$W/second"; call fetch; call take; rm -f "$W/output"; call pack
check "a part that took a pack packs it again" 'said "are packed for a later part: 25 compiled modules" && said "resume_from=900"'
mk zip "$W/third.zip" kept.tar.zst "$RT/kept-out/kept.tar.zst"
good; runjson 900 .github/workflows/tc-verify.yml workflow_dispatch me/lean-check 1 completed "tc-verify | fork PR 5 @ $H"
cp "$W/third.zip" "$G/zip-556"; artjson 900 556 "$(wc -c < "$W/third.zip")" false 900
mkdir -p "$W/third"; printf '%s\n' "$W/third" > "$G/lake-says"
call fetch GITHUB_RUN_ID=901 FROM=900; call take GITHUB_RUN_ID=901 FROM=900
check "a third part takes the pack of the second" 'said "build outputs kept by run 900 are in Lake'"'"'s cache: 25 compiled modules, 50 files"'
# ---- never: a build, the login in an output or a pack, a failing exit
check "Lake is only asked for its cache folder" '! grep -v "^lake env printenv LAKE_CACHE_DIR$" "$G/calls.log" | grep -q "^lake "'
check "the login is in no pack" '! grep -rqF secret-token-xyz "$W/good.pack" "$W/third.zip" "$W/second" "$W/third"'
call nothing
check "an unknown action does nothing" '[ "$rc" = 0 ] && [ ! -s "$W/out" ]'
echo "test_vkeepsh: $ok checks passed"
