#!/bin/bash
# [SELF=<PR>] s0.sh <full 40-hex sha> <body.md>  - all static checks of a pull request and its description, one command.
# Runs seven checks at the same time, always all of them: q3cover (q3cover.py), bodynames (bodynames.py), dupcheck (dupcheck.sh), size
#   (importers.py), style, imports (redundant_imports.py: a redundant import that the merge base does not have FAILs, an
#   older one is a WARN), describe (describe.py: what the body says against the diff; warnings only, also when it cannot
#   decide). Without a body text q3cover, bodynames and describe cannot run: FAIL.
#   s0: <check> PASS | WARN | FAIL | ERROR - <first reasons>       full output: the log named in the last line
# Exit 1 = a check FAILs or BLOCKs, or the body file is missing or empty; 2 = no FAIL, but a check could not run, or
# usage; 0 = neither (warnings are printed and do not change it).
# A check passes only with exit 0 and its own summary; a crash, a missing script or an unknown exit code is ERROR.
# size: the modules a full build compiles = all changed TauCeti/*.lean modules and the union of their transitive importers.
#   Over full_build.max_modules FAIL (whole-library build), unless at most full_build.max_rebuilt are compiled again (rebuilds.py); from limits.serial_lane_importers
#   WARN (long lane), below PASS; with the full-build command (env FORK_PR = its pull request). Numbers: gate-rules.json.
#   A deleted or renamed TauCeti/*.lean module is a FAIL: the project's scope step then builds the whole library.
# style: the added lines of changed .lean files: over limits.line_length characters, blanks at the end, a tab, no newline
#   at the end of the file = FAIL with file:line. A long line with `http` or an import is allowed, as in the project's
#   long_lines.py; one that is a single code span / formula or a table row is a WARN (allowed there in docstrings only).
# The merge base is taken against <upstream>/main, fetched now.
# Environment as in dupcheck.sh: DUPCHECK_REPO (clone), DUPCHECK_UPSTREAM / DUPCHECK_FORK (remote names),
#   DUPCHECK_NO_FETCH=1 = no fetch at all (main = <upstream>/main as the caller fetched it); SELF goes to dupcheck.sh.
#   bodynames.py: BODYNAMES_MATHLIB / BODYNAMES_ROADMAP / BODYNAMES_TAGS (setup.sh sets them).
OWNER=${GITHUB_REPOSITORY_OWNER:-<owner>}          # the account that has the fork and lean-check
die() { echo "s0: ERROR - $* (no verdict)"; [ "${fail:-0}" = 1 ] && exit 1; exit 2; }
have() { GIT_NO_LAZY_FETCH=1 git cat-file -e "$1^{commit}" 2>/dev/null; }

# The clone has no file contents until they are asked for: get those of the given commits that are missing, in one fetch.
get_files() {
  local c list
  list=$(for c in "$@"; do GIT_NO_LAZY_FETCH=1 git ls-tree -r "$c" || exit 1; done) || return 1
  list=$(awk '$2 == "blob" {print $3}' <<< "$list" | sort -u \
    | GIT_NO_LAZY_FETCH=1 git cat-file --batch-check='%(objectname) %(objecttype)' 2>/dev/null | awk '$2 == "missing" {print $1}')
  [ -z "$list" ] || git -c fetch.negotiationAlgorithm=noop fetch -q --no-tags --no-write-fetch-head --filter=blob:none "$up" --stdin <<< "$list"
}

# run <check> <pattern of a finding that fails> <pattern of a warning> <pattern of its summary> <command..>
run() {
  local name=$1 bad=$2 soft=$3 summary=$4 out rc state reasons n; shift 4
  out=$("$@" 2>&1); rc=$?
  { echo "=== $name (exit $rc)"; echo "$out"; } >> "$log"
  state=ERROR reasons="exit $rc: $(tail -n 1 <<< "$out")"
  if [ $rc = 1 ] && grep -qE "$bad" <<< "$out"; then
    state=FAIL reasons=$(grep -E "$bad" <<< "$out")
  elif [ $rc = 0 ] || { [ $rc = 3 ] && [ "$name" = dupcheck ]; }; then
    if grep -qE "$bad" <<< "$out" || ! grep -qE "$summary" <<< "$out"; then :
    elif grep -qE "$soft" <<< "$out"; then state=WARN reasons=$(grep -E "$soft" <<< "$out")
    elif [ $rc = 0 ]; then state=PASS reasons=$(grep -E "$summary" <<< "$out" | tail -n 1)
    fi
  fi
  n=$(wc -l <<< "$reasons")
  reasons=$(sed -n 1,3p <<< "$reasons" | tr -d '\r' | awk 'NR > 1 {printf " | "} {printf "%s", $0}')
  [ "$n" -gt 3 ] && reasons="$reasons | and $((n - 3)) more"
  echo "s0: $name $state - $reasons"
  case $state in FAIL) fail=1;; ERROR) error=1;; esac
}

# slot: at most two runs of the heavy part on one machine at a time (each starts hundreds of processes; six together made
# every one of them slower and let GitHub calls time out). A slot of a run that has ended is taken over.
slot() {
  local d k i pid; d="${TMPDIR:-/tmp}/s0-slots.$(id -u)"; mkdir -p "$d" || return 0
  for ((i = 0; i < 300; i++)); do
    for k in 1 2; do
      pid=$(cat "$d/$k/pid" 2>/dev/null)
      if [ -d "$d/$k" ] && { [ -n "$pid" ] && ! kill -0 "$pid" 2>/dev/null; }; then rm -rf "$d/$k"; fi
      if mkdir "$d/$k" 2>/dev/null; then echo $$ > "$d/$k/pid"; trap 'rm -rf "'"$d/$k"'"' EXIT; return 0; fi
    done
    sleep 2
  done
  echo "s0: no free slot after 10 min, going on without one"
}

# bg <number> <check..>: run in the background; its lines, its log and its verdict wait in $log.<number>.*
bg() {
  local i=$1 main_log=$log; shift
  ( fail=0 error=0 log=$main_log.$i.log; : > "$log"; t0=$SECONDS
    "$@" > "$main_log.$i.out" 2>&1; echo "=== took $((SECONDS - t0)) s" >> "$log"; echo "$fail $error" > "$main_log.$i.rc" ) &
}

# collect <numbers>: wait for all, print in order; a check that left no verdict is an ERROR
collect() {
  local i f e; wait
  for i in "$@"; do
    cat "$log.$i.out"; cat "$log.$i.log" >> "$log"
    if read -r f e < "$log.$i.rc" && [[ "$f$e" =~ ^[01][01]$ ]]; then
      [ "$f" = 0 ] || fail=1; [ "$e" = 0 ] || error=1
    else echo "s0: check $i ERROR - ended without a verdict"; error=1; fi
    rm -f "$log.$i.out" "$log.$i.log" "$log.$i.rc"
  done
}

style_check() {
  "$py" -I -X utf8 - "$base" "$sha" "$rules" <<'PY'
import json, re, subprocess, sys
base, sha, rules = sys.argv[1:]
limit = json.load(open(rules, encoding="utf-8"))["limits"]["line_length"]
assert type(limit) is int and limit > 0, "limits.line_length"
p = subprocess.run(["git", "-c", "core.quotepath=off", "diff", "--no-ext-diff", "--no-textconv", "--no-color", "--text", "--no-renames", "-U0",
                    "--src-prefix=a/", "--dst-prefix=b/", "--diff-filter=d", base, sha, "--", "*.lean"], capture_output=True)
if p.returncode or p.stderr.strip():
    sys.exit("git diff: " + p.stderr.decode("utf-8", "replace").strip()[-200:])
SPAN = re.compile(r"(?:(?:[*+-]|\d+[.)])\s+)?[(\[]*(?:\{[^{}`]*\}|\$\$?)?(`+)(?:(?!\1).)+\1[\])}.,;:!?]*(?:\s*-/)?")
bad, soft, files, n, path, old, new, at = [], [], 0, 0, "", 0, 0, 0
for raw in p.stdout.split(b"\n"):
    if raw.startswith(b"\\"):                               # "\ No newline at end of file" belongs to the line before it
        if last == b"+":
            bad.append(f"{path}:{at - 1}: no newline at the end of the file")
        continue
    if old or new:                                          # inside a hunk: a line may look like a header
        last = raw[:1]
        if last == b"-":
            old -= 1
            continue
        line, where = raw[1:].decode("utf-8"), f"{path}:{at}: "
        new, at, n = new - 1, at + 1, n + 1
        if len(line) > limit and "http" not in line and not re.match(r"(?:public\s+)?(?:meta\s+)?import\s", line):
            s = line.strip()
            alone = SPAN.fullmatch(s) or s.startswith("|") and s.endswith("|")
            (soft if alone else bad).append(f"{where}{len(line)} characters, over {limit}")
        if line != line.rstrip():
            bad.append(where + "blanks at the end of the line")
        if "\t" in line:
            bad.append(where + "a tab")
        if re.match(r"\s*(?:·\s*)?have _\w", line):        # the underscore hides an unused fact from the linter
            bad.append(where + "`have _name`: delete it, or give it a real name and say in a comment what uses it")
    elif raw.startswith(b"+++ "):
        path, files = raw[6:].decode("utf-8").rstrip("\t"), files + 1
    elif raw.startswith(b"@@ "):
        m = re.match(rb"@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", raw)
        old, at, new = int(m[1] or 1), int(m[2]), int(m[3] or 1)
for x in bad:
    print("FAIL " + x)
for x in soft:
    print("WARN " + x + ", allowed only in a docstring")
print(f"style: {n} added line(s) in {files} .lean file(s), {len(bad)} fault(s)")
sys.exit(1 if bad else 0)
PY
}

size_check() {
  local nums max long spm short_setup long_setup gone list mods n top lane=normal setup deadline cmd most again
  nums=$("$py" -I -X utf8 -c 'import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8")); f = d["full_build"]
v = [f["max_modules"], d["limits"]["serial_lane_importers"], f["seconds_per_module"], f["setup_s"], f["setup_long_s"], f["max_rebuilt"]]
if not all(type(x) is int and x > 0 for x in v): sys.exit("full_build: not positive whole numbers")
print(*v)' "$rules") || return 2
  read -r max long spm short_setup long_setup most <<< "${nums//$'\r'/}"
  [[ "${FORK_PR:-}" =~ ^[0-9]{0,7}$ ]] || { echo "FORK_PR=$FORK_PR is not a pull request number"; return 2; }
  gone=$(git -c core.quotepath=off diff --name-only --no-renames --diff-filter=D "$base" "$sha" -- 'TauCeti/*.lean') || return 2
  if [ -n "$gone" ]; then
    echo "FAIL deleted or renamed module = whole-library build; keep Foo.lean and put the new file at Foo/Bar.lean: ${gone//$'\n'/, }"
    return 1
  fi
  list=$(git -c core.quotepath=off diff --name-only --no-renames --diff-filter=d "$base" "$sha" -- 'TauCeti/*.lean') || return 2
  [ -n "$list" ] || { echo "size: no TauCeti/*.lean module changed, no full build needed"; return 0; }
  mapfile -t mods < <(sed 's/\.lean$//; s#/#.#g' <<< "$list")
  n=$("$py" -I -X utf8 "$here/importers.py" --union "$sha" "${mods[@]}") || return 2
  n=${n//$'\r'/}; [[ "$n" =~ ^[1-9][0-9]*$ ]] || { echo "importers.py gave no number: $n"; return 2; }
  if [ "$n" -gt "$max" ]; then
    again=$("$py" -I -X utf8 "$here/rebuilds.py" "$sha" "${mods[@]}") || return 2
    again=${again//$'\r'/}; [[ "$again" =~ ^[1-9][0-9]*$ ]] || { echo "rebuilds.py gave no number: $again"; return 2; }
    if [ "$again" -le "$most" ]; then
      deadline=$(( 495 + 3 * n / 80 + 9 * again / 2 )); [ $deadline -ge 2700 ] || deadline=2700
      cmd="gh workflow run tc-verify.yml -R $OWNER/lean-check -f repo=$OWNER/TauCeti -f pr=${FORK_PR:-<fork PR>} -f head=$sha -f lane=normal -f spm_ms=500 -f deadline_s=$deadline"
      echo "WARN $n modules import the change, $again are compiled again, the rest is replayed (whole-library build)"
      echo "size: $again modules to build, normal lane; full build: $cmd"
      return 0
    fi
    top=$("$py" -I -X utf8 "$here/importers.py" "$sha" "${mods[@]}") || return 2
    top=$(sed -nE 's/^(.*): ([0-9]+) transitive importers.*/\2 \1/p' <<< "$top" | sort -rn | awk 'NR <= 3 {printf "%s%s (%s)", s, $2, $1; s = ", "}')
    echo "FAIL $n modules to build, over $max, and $again compiled again, over $most: the verifier would build the whole library; most importers: $top; move the new lemmas to a leaf file"
    return 1
  fi
  setup=$short_setup; [ "$n" -ge "$long" ] && lane=long setup=$long_setup
  deadline=$(( (3 * (setup + spm * n) + 199) / 200 * 100 )); [ $deadline -ge 1800 ] || deadline=1800
  cmd="gh workflow run tc-verify.yml -R $OWNER/lean-check -f repo=$OWNER/TauCeti -f pr=${FORK_PR:-<fork PR>} -f head=$sha -f lane=$lane -f spm_ms=$((1000 * spm)) -f deadline_s=$deadline"
  [ $lane = long ] && echo "WARN $n modules to build, long lane; full build: $cmd"
  echo "size: $n modules to build, $lane lane; full build: $cmd"
}

# imports_check: an import that another import of the same file already passes on, a placement finding: FAIL when the merge
#   base does not have it for that file (in a new file every one), else WARN. `import all` and `meta import`: always WARN
imports_check() {
  local list mods at out rc old
  list=$(git -c core.quotepath=off diff --name-only --diff-filter=AM "$base" "$sha" -- 'TauCeti/*.lean') || return 2
  mods=$(sed 's/\.lean$//; s|/|.|g' <<< "$list")
  [ -n "$mods" ] || { echo "imports: no TauCeti/ .lean file changed"; return 0; }
  for at in "$base" "$sha"; do
    old=$out
    out=$("$py" -I -X utf8 "$here/redundant_imports.py" "$at" $mods 2>&1); rc=$?
    out=${out//$'\r'/}
    [ $rc = 2 ] && grep -q ': REFUSED - ' <<< "$out" && { echo "FAIL could not decide at ${at:0:10}: $(tail -n 1 <<< "$out")"; return 1; }
    [ $rc = 0 ] && grep -q '^imports: ' <<< "$out" || { echo "$out"; return $((rc ? rc : 2)); }
  done
  awk '{ pair = "" } /^WARN [^ ]+: import [^ ]+ is redundant/ { pair = $2 " " $4 }
    pass == 1 { if (pair != "") old[pair] = 1; next }
    pair != "" && !(pair in old) { sub(/^WARN/, "FAIL"); bad = 1 }
    { print }
    END { exit bad }' pass=1 <(echo "$old") pass=2 <(echo "$out")
}

# describe_check: the contradictions of describe.py as warnings; no verdict, a crash or 30 s without an answer = a warning too
describe_check() {
  local out rc
  out=$(DUPCHECK_REPO=$PWD /usr/bin/timeout 30 "$py" -I -X utf8 "$here/describe.py" "$sha" --base "$mainsha" --body "$body" 2>&1); rc=$?
  out=${out//$'\r'/}
  [ $rc = 124 ] && out="no answer in 30 s"
  if [ $rc -le 1 ] && grep -q '^describe: ' <<< "$out"; then sed 's/^CONTRADICTION /WARN /' <<< "$out"
  else echo "WARN could not decide (exit $rc): $(tail -n 1 <<< "$out")"; echo "describe: no verdict"; fi
}

# count_line: two numbers of describe.py, no verdict
count_line() {
  local out pub defs
  out=$(DUPCHECK_REPO=$PWD /usr/bin/timeout 30 "$py" -I -X utf8 "$here/describe.py" "$sha" --base "$mainsha" 2>/dev/null)
  pub=$(sed -nE 's/^- new declarations: ([0-9]+) public.*/\1/p' <<< "$out")
  defs=$(sed -nE 's/^- new definitions \(.*\): ([0-9]+).*/\1/p' <<< "$out")
  echo "s0: public declarations added: ${pub:-unknown}, new definitions: ${defs:-unknown}" | tee -a "$log"
}

main() {
  local here sha=$1 body=$2 up=${DUPCHECK_UPSTREAM:-origin} fork=${DUPCHECK_FORK:-fork} py mainsha base log fail=0 error=0
  [ $# = 2 ] && [[ "$sha" =~ ^[0-9a-f]{40}$ ]] || { echo "usage: s0.sh <full 40-hex sha> <body.md>"; exit 2; }
  here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd) || die "own folder not found"
  rules=$here/gate-rules.json; [ -f "$rules" ] || rules=$here/../gate-rules.json
  if [ -f "$body" ] && grep -q '[^[:space:]]' "$body"; then body=$(cd "$(dirname "$body")" && pwd)/$(basename "$body")
  else echo "s0: body FAIL - '$body' is missing or empty, q3cover and bodynames have nothing to check"; body="" fail=1; fi
  py=$(command -v python || command -v python3) || die "no python"
  cd "${DUPCHECK_REPO:-.}" || die "no clone"
  if [ "${DUPCHECK_NO_FETCH:-0}" = 1 ]; then
    export GIT_NO_LAZY_FETCH=1
  else
    have "$sha" || git fetch -q --no-write-fetch-head "$fork" "$sha" || die "cannot fetch $sha"
    git fetch -q --no-write-fetch-head "$up" "+refs/heads/main:refs/remotes/$up/main" || die "cannot fetch main"
  fi
  have "$sha" || die "$sha is not in the clone"
  mainsha=$(git rev-parse -q --verify "refs/remotes/$up/main") && have "$mainsha" || die "$up/main is not in the clone"
  base=$(git merge-base "$mainsha" "$sha") || die "no merge base of $sha and $up/main"
  [ "${DUPCHECK_NO_FETCH:-0}" = 1 ] || get_files "$mainsha" "$base" "$sha" || die "cannot fetch the missing files"
  log=$(mktemp "${TMPDIR:-/tmp}/s0-${sha:0:10}-XXXXXX") || die "cannot write a log"
  slot
  local ids="3 4 5 6 7 9"
  if [ -n "$body" ]; then
    bg 1 run q3cover '^FAIL ' '^WARN ' '^q3cover: ' "$py" -I -X utf8 "$here/q3cover.py" "$base" "$sha" "$body"
    bg 2 run bodynames '^FAIL ' '^WARN ' '^bodynames: ' "$py" -I -X utf8 "$here/bodynames.py" "$mainsha" "$sha" "$body"
    bg 8 run describe '^FAIL ' '^WARN ' '^describe: ' describe_check
    ids="1 2 3 4 5 6 7 8 9"
  fi
  bg 3 run dupcheck '^BLOCK: ' '^WARN: ' '^dupcheck: (clean|warnings only)' bash "$here/dupcheck.sh" "$sha" "$mainsha"
  bg 4 run size '^FAIL ' '^WARN ' '^size: ' size_check
  bg 5 count_line
  bg 6 run style '^FAIL ' '^WARN ' '^style: ' style_check
  bg 7 run imports '^FAIL ' '^WARN ' '^imports: ' imports_check
  bg 9 run names '^FAIL ' '^WARN ' '^names: ' "$py" -I -X utf8 "$here/nscheck.py" "$base" "$sha"
  collect $ids
  command -v cygpath > /dev/null && log=$(cygpath -m "$log")
  echo "s0: ${sha:0:10} against main ${mainsha:0:10}, merge base ${base:0:10}; log $log"
  [ $fail = 1 ] && exit 1
  [ $error = 1 ] && exit 2
  exit 0
}

main "$@"
