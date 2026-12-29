#!/usr/bin/env bash
# Tests of worker/warm.sh with made-up stores and stand-ins for gh and curl (no network, no Lake): what it refuses, what
# it takes, when it packs, and that an ordinary repair asks the project's server nothing. Run: bash klaus-test/test_warmsh.sh
set -u
here=$(cd "$(dirname "$0")" && pwd); t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
case "$(uname -s)" in MINGW*|MSYS*) t=$(cygpath -m "$t"); here=$(cygpath -m "$here") ;; esac
mkdir -p "$t/bin" "$t/lib" "$t/rt" "$t/home" "$t/stub"
n=0; bad=0
ok() { n=$((n + 1)); if ! eval "$2"; then echo "FAIL $1"; bad=1; fi; }
# the programs as installed, with the folder of the installation and the lower limit of a pack changed for the test
sed "s|^act=\${1:-}; lib=/usr/local/lib;|act=\${1:-}; lib=$t/lib;|" "$here/../worker/warm.sh" > "$t/lib/tc-warm.sh"
grep -q "lib=$t/lib;" "$t/lib/tc-warm.sh" || { echo "FAIL the test copy of warm.sh"; exit 1; }
sed 's/^MIN = 200 /MIN = 3 /' "$here/../worker/warm.py" > "$t/lib/tc-warm.py"
cat > "$t/bin/gh" <<'G'
#!/usr/bin/env bash
# stand-in: answers from files, and writes down every call
echo "gh $*" >> "$STUB/calls"
[ "$1" = api ] || exit 1
shift; q=; u=
while [ $# -gt 0 ]; do case "$1" in --jq) q=$2; shift 2 ;; -H) shift 2 ;; *) u=$1; shift ;; esac; done
case "$u" in
  */actions/artifacts\?*) f="$STUB/artifacts.json" ;;
  */actions/artifacts/*/zip) [ -f "$STUB/a.zip" ] && cat "$STUB/a.zip"; exit ;;
  */actions/runs/*) f="$STUB/run.json" ;;
  repos/TauCetiProject/TauCeti/pulls/*) f="$STUB/pull.json" ;;
  *) exit 1 ;;
esac
[ -f "$f" ] || exit 1
if [ -n "$q" ]; then jq -r "$q" "$f"; else cat "$f"; fi
G
printf '#!/usr/bin/env bash\necho "curl $*" >> "$STUB/calls"\n[ -f "$STUB/pull.json" ] && cat "$STUB/pull.json"\n' > "$t/bin/curl"
if ! command -v zstd > /dev/null; then   # a machine without zstd (this test only): the test copy of the program copies instead of packing
  python3 -I - "$t/lib/tc-warm.py" <<'P'
import re, sys
s = open(sys.argv[1], encoding="utf-8").read()
s, a = re.subn(r"(?m)^PACKER = .*$", 'PACKER = [sys.executable, "-I", "-c", "import sys,shutil; shutil.copyfileobj(sys.stdin.buffer, sys.stdout.buffer)"]', s)
s, b = re.subn(r"(?m)^UNPACKER = .*$", 'UNPACKER = [sys.executable, "-I", "-c", "import sys,shutil; shutil.copyfileobj(open(sys.argv[1], chr(114) + chr(98)), sys.stdout.buffer)"]', s)
assert a == 1 and b == 1
open(sys.argv[1], "w", encoding="utf-8", newline="\n").write(s)
P
  echo "test_warmsh: no zstd on this machine, the test copy copies instead of packing"
fi
chmod +x "$t/bin"/*
pathdir="$t/bin"
case "$(uname -s)" in MINGW*|MSYS*)
  pathdir=$(cygpath -u "$t/bin")
  # Windows only: warm.sh starts python3 with an empty environment, and the python3 of the Windows app folder then
  # installs a Python of its own into the current folder (and writes to the registry and the Start menu). The test
  # therefore names the interpreter that runs this test, by its full path.
  real=$(python -I -c "import sys; print(sys.executable)" | tr -d '\r' | cygpath -u -f -)
  [ -x "$real" ] || { echo "FAIL no Python interpreter for the test"; exit 1; }
  printf '#!/usr/bin/env bash\nexec "%s" "$@"\n' "$real" > "$t/bin/python3"; chmod +x "$t/bin/python3" ;;
esac
export PATH="$pathdir:$PATH" STUB="$t/stub" RUNNER_TEMP="$t/rt" HOME="$t/home" GITHUB_REPOSITORY=o/r GITHUB_RUN_ID=200 GITHUB_OUTPUT="$t/out.txt"
H1=$(printf 'a%.0s' $(seq 40)); H2=$(printf 'b%.0s' $(seq 40))
wm() { bash "$t/lib/tc-warm.sh" "$@"; }
calls() { grep -c "$1" "$STUB/calls" 2> /dev/null || true; }
st() { printf '%s' "$HOME/.local/share/tauceti/state/$1/home/.cache/lake"; }
mk() {  # <worker id> <compiled modules>: a store with that many modules that Lake compiled itself, and one unpacked from an archive
  python3 -I - "$(st "$1")" "$2" <<'P'
import json, os, sys
root, n = sys.argv[1], int(sys.argv[2])
os.makedirs(root + "/outputs/TauCeti", exist_ok=True); os.makedirs(root + "/artifacts", exist_ok=True)
for i in range(n):
    a = "%016x.olean" % (1000 + i)
    open(root + "/artifacts/" + a, "wb").write(b"olean %d" % i)
    json.dump({"data": {"o": [a], "m": True}}, open(root + "/outputs/TauCeti/%016x.json" % i, "w"))
open(root + "/artifacts/%016x.ltar" % 5000, "wb").write(b"archive")
open(root + "/artifacts/%016x.olean" % 5001, "wb").write(b"unpacked")
json.dump({"data": {"l": "%016x.ltar" % 5000, "o": ["%016x.olean" % 5001]}}, open(root + "/outputs/TauCeti/%016x.json" % 900, "w"))
P
}
lanefile() { mkdir -p "$RUNNER_TEMP/repair-kept"; printf '%s %s %s %s\n' "$2" "$3" "$4" "$(date +%s)" > "$RUNNER_TEMP/repair-kept/$1.lane"; }
arts() {  # <run of the artifact> <repository id of its head> <expired>
  printf '{"artifacts":[{"id":7,"expired":%s,"size_in_bytes":%s,"created_at":"2026-12-29T00:00:00Z","workflow_run":{"id":%s,"repository_id":1,"head_repository_id":%s}}]}\n' "$3" "$(stat -c %s "$STUB/a.zip")" "$1" "$2" > "$STUB/artifacts.json"
}
runjson() { printf '{"path":"%s","event":"%s","repository":{"id":1},"head_repository":{"id":1}}\n' "$1" "$2" > "$STUB/run.json"; }
pull() { printf '{"head":{"sha":"%s"}}\n' "$1" > "$STUB/pull.json"; }
files() { find "$1" -type f | wc -l; }

# --- end: an ordinary repair (few compiled modules) keeps nothing and asks nobody
mk worker81 2; lanefile worker81 123 github "$H1"; pull "$H1"; : > "$STUB/calls"
wm begin worker81 > "$t/o1" 2>&1
ok "begin without any artifact says nothing" '[ ! -s "$t/o1" ]'
ok "begin asks our repository once for the artifact" '[ "$(calls "actions/artifacts?name=warm-github-123")" = 1 ]'
: > "$STUB/calls"; wm end worker81 > "$t/o2" 2>&1
ok "end of an ordinary repair says nothing" '[ ! -s "$t/o2" ]'
ok "end of an ordinary repair makes no request at all" '[ ! -s "$STUB/calls" ]'
ok "end of an ordinary repair leaves no pack" '[ "$(ls "$RUNNER_TEMP/warm/out" 2> /dev/null | wc -l)" = 0 ]'
# --- end: a lane that compiled much and did not push packs
mk worker81 6; lanefile worker81 123 github "$H1"; wm begin worker81 > /dev/null 2>&1; : > "$STUB/calls"
wm end worker81 > "$t/o3" 2>&1
ok "end packs: $(cat "$t/o3")" 'grep -q "build outputs of fix123 packed for a later repair: 6 compiled modules, 6 files" "$t/o3"'
ok "the pack is there" '[ -s "$RUNNER_TEMP/warm/out/warm-github-123.tar.zst" ]'
ok "the head was asked once, after the pack" '[ "$(calls "pulls/123")" = 1 ]'
ok "a second end without a begin does nothing" 'wm end worker81 > "$t/o4" 2>&1; [ ! -s "$t/o4" ]'
cp "$RUNNER_TEMP/warm/out/warm-github-123.tar.zst" "$t/pack123"
# --- end: the round has pushed (the head moved): the pack is dropped
rm -f "$RUNNER_TEMP/warm/out"/*; lanefile worker81 123 github "$H1"; wm begin worker81 > /dev/null 2>&1; pull "$H2"
wm end worker81 > "$t/o5" 2>&1
ok "a round that pushed keeps no pack" '[ ! -s "$t/o5" ] && [ "$(ls "$RUNNER_TEMP/warm/out" | wc -l)" = 0 ]'
# --- end on the project's server asks its API (curl), not GitHub
pull "$H1"; lanefile worker81 123 project "$H1"; wm begin worker81 > /dev/null 2>&1; : > "$STUB/calls"; wm end worker81 > "$t/o6" 2>&1
ok "project server: packed under its own name" '[ -s "$RUNNER_TEMP/warm/out/warm-project-123.tar.zst" ] && [ "$(calls "^curl ")" = 1 ]'
# --- two packs a machine
mk worker82 6; lanefile worker82 124 github "$H1"; wm begin worker82 > /dev/null 2>&1; wm end worker82 > /dev/null 2>&1
mk worker83 6; lanefile worker83 125 github "$H1"; wm begin worker83 > /dev/null 2>&1; wm end worker83 > "$t/o7" 2>&1
ok "a third pack of a machine is not made, and that is said" 'grep -q "this machine keeps two packs" "$t/o7" && [ "$(ls "$RUNNER_TEMP/warm/out" | wc -l)" = 2 ]'
: > "$GITHUB_OUTPUT"; wm names > "$t/o8" 2>&1
ok "names: two packs for the two upload steps" '[ "$(grep -c "^n[12]=warm-\(github\|project\)-12[34]$" "$GITHUB_OUTPUT")" = 2 ] && [ "$(grep -c "^p[12]=.*\.tar\.zst$" "$GITHUB_OUTPUT")" = 2 ] && [ "$(wc -l < "$GITHUB_OUTPUT")" = 4 ]'
ln -s "$t/pack123" "$RUNNER_TEMP/warm/out/warm-github-999.tar.zst" 2> /dev/null
[ -L "$RUNNER_TEMP/warm/out/warm-github-999.tar.zst" ] || rm -f "$RUNNER_TEMP/warm/out/warm-github-999.tar.zst"     # a system without links: no such case
echo x > "$RUNNER_TEMP/warm/out/warm-evil-1.tar.zst"
rm -f "$RUNNER_TEMP/warm/out/warm-project-123.tar.zst"; : > "$GITHUB_OUTPUT"; wm names > /dev/null 2>&1
ok "names: a link or an odd name is never handed to an upload step" '[ "$(grep -c "^n" "$GITHUB_OUTPUT")" = 1 ] && ! grep -q "evil\|999" "$GITHUB_OUTPUT"'
rm -rf "$RUNNER_TEMP/warm/out"

# --- begin: a fresh lane on another machine (run 300)
export GITHUB_RUN_ID=300
python3 -I -c "import sys, zipfile; z = zipfile.ZipFile(sys.argv[1], 'w'); z.write(sys.argv[2], 'warm-github-123.tar.zst'); z.close()" "$STUB/a.zip" "$t/pack123"
fresh() { rm -rf "$(st worker84)" "$RUNNER_TEMP/warm/worker84".*; mkdir -p "$(st worker84)/artifacts"; lanefile worker84 123 github "${1:-$H1}"; }
try() { fresh "${1:-$H1}"; wm begin worker84 > "$t/ob" 2>&1; }
runjson .github/workflows/tc-worker.yml workflow_dispatch
arts 200 1 true;  try; ok "an expired artifact is passed over" '[ ! -s "$t/ob" ] && [ "$(files "$(st worker84)")" = 0 ]'
arts 300 1 false; try; ok "an artifact of this very run is passed over" '[ ! -s "$t/ob" ] && [ "$(files "$(st worker84)")" = 0 ]'
arts 200 2 false; try; ok "an artifact of a run from another repository (a fork) is passed over" '[ ! -s "$t/ob" ] && [ "$(files "$(st worker84)")" = 0 ]'
arts 200 1 false
runjson .github/workflows/try.yml workflow_dispatch; try
ok "a pack of a run of another workflow is refused: $(cat "$t/ob")" 'grep -q "not one of this workflow" "$t/ob" && [ "$(files "$(st worker84)")" = 0 ]'
runjson .github/workflows/tc-worker.yml pull_request; try
ok "a pack of a run that a pull request started is refused" 'grep -q "not one of this workflow" "$t/ob" && [ "$(files "$(st worker84)")" = 0 ]'
runjson .github/workflows/tc-worker.yml workflow_dispatch
try "$H2"; ok "a pack for another head commit is refused: $(cat "$t/ob")" 'grep -q "not for this head commit" "$t/ob" && [ "$(files "$(st worker84)")" = 0 ]'
fresh; rm -rf "$(st worker84)/artifacts"; wm begin worker84 > "$t/ob" 2>&1
ok "a store that was not set up from the copy gets nothing" 'grep -q "has not been set up" "$t/ob"'
try; ok "a sound pack is taken: $(cat "$t/ob")" 'grep -q "kept build outputs of an earlier repair of fix123 are in the store of worker84: 6 compiled modules, 6 files" "$t/ob"'
ok "the store holds the 6 modules and their mappings" '[ "$(files "$(st worker84)")" = 12 ]'
ok "nothing of the fetch is left behind" '[ ! -e "$RUNNER_TEMP/warm/worker84.in" ]'
: > "$STUB/calls"; lanefile worker84 123 github "$H1"; wm begin worker84 > "$t/ob" 2>&1
ok "a second round of the same repair fetches nothing again" '[ ! -s "$t/ob" ] && [ ! -s "$STUB/calls" ]'
wm end worker84 > "$t/oe" 2>&1
ok "the store that took the pack packs it again for a third machine: $(cat "$t/oe")" 'grep -q "packed for a later repair: 6 compiled modules" "$t/oe"'
ok "an odd worker id does nothing" 'wm begin "../x" > "$t/ox" 2>&1; wm end "worker81;ls" >> "$t/ox" 2>&1; [ ! -s "$t/ox" ]'
ok "no lane note of kept repairs: nothing is fetched and nothing is packed" 'rm -f "$RUNNER_TEMP/repair-kept/worker84.lane"; : > "$STUB/calls"; wm begin worker84 > "$t/ox" 2>&1; wm end worker84 >> "$t/ox" 2>&1; [ ! -s "$t/ox" ] && [ ! -s "$STUB/calls" ]'
[ $bad = 0 ] && echo "test_warmsh: $n checks passed" || { echo "test_warmsh: FAILED"; exit 1; }
